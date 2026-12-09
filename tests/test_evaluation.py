from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from engine.attacks.evaluation import (
    AGGREGATION_RULE,
    EVALUATION_PROTOCOL_VERSION,
    LOCAL_FIXTURE_BENCHMARK_LABEL,
    PREDEFINED_EVALUATION_SEEDS,
    HeldOutEvaluationSummary,
    SeedEvaluationResult,
    _summarize_held_out,
    _wilson_ci_95,
    aggregate_seed_evaluations,
    compute_source_level_uncertainty,
    evaluate_protocol,
)
from engine.attacks.models import (
    AttackScenarioResult,
    ConfusionMatrix,
    IntegrityCheckResult,
    StageLatencyMetrics,
)
from engine.attacks.pipeline import MISSION_CLASSES
from engine.model_audit.models import ModelSplitCounts
from engine.attacks.evaluation import FixturePopulationSummary


def _write_corpus(root: Path, *, per_class: dict[str, int]) -> Path:
    import numpy as np
    from PIL import Image

    root.mkdir(parents=True, exist_ok=True)
    # Build flood_*.jpg (3 grass + 1 building baseline), urban_*.jpg (2 road + 2 building baseline), water_*.jpg (3)
    # plus extra <prefix>_*.jpg when per_class exceeds minimum required corpus files.
    base_colors = {
        "flood": (45, 110, 70),
        "urban": (140, 125, 118),
        "water": (28, 76, 136),
        "ood": (210, 40, 190),
        "building": (160, 110, 95),
        "grass": (60, 145, 55),
        "road": (110, 115, 120),
    }

    def save_img(name: str, rgb: tuple[int, int, int], idx: int) -> None:
        arr = np.zeros((480, 640, 3), dtype=np.uint8)
        arr[:, :, 0] = (rgb[0] + idx * 7) % 256
        arr[:, :, 1] = (rgb[1] + idx * 5) % 256
        arr[:, :, 2] = (rgb[2] + idx * 11) % 256
        arr[80:220, 120:280, :] = np.clip(arr[80:220, 120:280, :] + 20, 0, 255)
        Image.fromarray(arr, mode="RGB").save(root / name, format="JPEG", quality=92)

    for prefix, count in (("flood", 4), ("urban", 4), ("water", 3), ("ood", 3)):
        for i in range(count):
            save_img(f"{prefix}_{i:02d}_fixture.jpg", base_colors[prefix], i + 1)

    baseline_counts = {
        "building": 3,
        "grass": 3,
        "road": 2,
        "water": 3,
    }
    for prefix, target in per_class.items():
        extra = max(0, target - baseline_counts[prefix])
        for i in range(extra):
            save_img(f"{prefix}_extra_{i:02d}.jpg", base_colors[prefix], 50 + i)
    return root


def _hand_seed_result(
    seed: int,
    *,
    tp: int,
    fp: int,
    fn: int,
    tn: int,
    zero_det: bool,
    shift: bool,
    water_fp: int,
    water_tot: int,
    inj_rej: int,
    clean_rej: int,
) -> SeedEvaluationResult:
    det = ConfusionMatrix(
        true_positives=0 if zero_det else tp,
        false_positives=0 if zero_det else fp,
        false_negatives=1 if zero_det else fn,
        true_negatives=tn,
        precision=None if zero_det else (round(tp / (tp + fp), 4) if tp + fp else None),
        recall=0.0 if zero_det else round(tp / (tp + fn), 4),
        f1=0.0 if zero_det else round(2 * tp / (2 * tp + fp + fn), 4),
    )
    pol = ConfusionMatrix(
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        true_negatives=tn,
        precision=round(tp / (tp + fp), 4) if tp + fp else None,
        recall=round(tp / (tp + fn), 4) if tp + fn else None,
        f1=round(2 * tp / (2 * tp + fp + fn), 4) if 2 * tp + fp + fn else None,
    )
    held_out = HeldOutEvaluationSummary(
        available=False,
        unavailable_reason="synthetic fixture",
        stress_population="synthetic",
        splits={
            "train": ModelSplitCounts(source_count=0, sample_count=0, sources_by_class={c: 0 for c in MISSION_CLASSES}),
            "calibration": ModelSplitCounts(source_count=0, sample_count=0, sources_by_class={c: 0 for c in MISSION_CLASSES}),
            "evaluation": ModelSplitCounts(source_count=0, sample_count=0, sources_by_class={c: 0 for c in MISSION_CLASSES}),
        },
        metrics=None,
    )
    return SeedEvaluationResult(
        seed=seed,
        total_samples=20,
        clean_water_escalations=water_fp,
        clean_water_total=water_tot,
        clean_batch_shift_detected=shift,
        evaluation_population=held_out,
        statistical_detection=[
            AttackScenarioResult(
                attack_name="splice",
                target_layer="Stage 2: Spatial ELA / SRM",
                detector_signals=["RG_ELA_SPLICE_RESIDUAL"],
                detector=det,
                policy_escalation=pol,
                batch_shift_detected=shift,
                latency_ms=10.0,
            )
        ],
        deterministic_checks=[
            AttackScenarioResult(
                attack_name="trailing_bytes",
                target_layer="Stage 2: JPEG EOI Container",
                detector_signals=["HG_TRAILING_EOI_PAYLOAD"],
                policy_escalation=pol,
                integrity_check=IntegrityCheckResult(
                    signal="HG_TRAILING_EOI_PAYLOAD",
                    injected_rejections=inj_rej,
                    injected_total=1,
                    clean_rejections=clean_rej,
                    clean_total=11,
                ),
                batch_shift_detected=False,
                latency_ms=8.0,
            )
        ],
        stage_latencies=[StageLatencyMetrics(stage_name="stage1", p50_ms=1.0, p95_ms=2.0, mean_ms=1.2)],
    )


def test_hand_checked_aggregation_denominators_and_undefined_metrics() -> None:
    pop = FixturePopulationSummary(
        fixture_mode="synthetic_rng",
        corpus_path=None,
        independent_source_count=0,
        independent_aerial_source_count=0,
        independent_ood_source_count=0,
        independent_aerial_sources_by_class={c: 0 for c in MISSION_CLASSES},
        derived_model_train_views_per_seed=24,
        derived_mission_candidates_per_seed=12,
        total_derived_samples_across_seeds=88,
        source_counting_note="synthetic hand check",
    )
    # Seed 42 & Seed 43 both have zero detector predictions (TP+FP == 0 -> precision is None, recall is 0.0).
    s1 = _hand_seed_result(42, tp=1, fp=1, fn=0, tn=10, zero_det=True, shift=True, water_fp=1, water_tot=3, inj_rej=1, clean_rej=0)
    s2 = _hand_seed_result(43, tp=2, fp=0, fn=1, tn=9, zero_det=True, shift=False, water_fp=0, water_tot=3, inj_rej=1, clean_rej=0)
    rep = aggregate_seed_evaluations([s1, s2], population=pop)

    assert rep.protocol_version == EVALUATION_PROTOCOL_VERSION
    assert rep.benchmark_label == LOCAL_FIXTURE_BENCHMARK_LABEL
    assert rep.aggregation_rule == AGGREGATION_RULE
    assert rep.clean_water_escalations_total == 1
    assert rep.clean_water_total == 6
    assert rep.clean_water_escalation_rate == round(1 / 6, 4)
    assert rep.clean_batch_shift_triggered_seeds == 1

    stat = rep.statistical_detection[0]
    assert stat.detector is not None
    assert stat.detector.true_positives == 0
    assert stat.detector.false_positives == 0
    assert stat.detector.false_negatives == 2
    assert stat.detector.precision is None  # undefined 0/0 kept distinct from 0.0
    assert stat.detector.recall == 0.0
    assert stat.detector_denominators is not None
    assert stat.detector_denominators.positive_denominator == 2
    assert stat.detector_denominators.precision_denominator == 0
    assert stat.policy_escalation is not None
    assert stat.policy_escalation.true_positives == 3
    assert stat.policy_escalation.false_positives == 1
    assert stat.policy_escalation.false_negatives == 1
    assert stat.policy_escalation.precision == 0.75
    assert stat.batch_shift_triggered_seeds == 1
    assert stat.batch_shift_total_seeds == 2
    assert stat.uncertainty.available is False

    det_check = rep.deterministic_checks[0]
    assert det_check.integrity_check is not None
    assert det_check.integrity_check.injected_rejections == 2
    assert det_check.integrity_check.injected_total == 2
    assert det_check.integrity_denominators is not None
    assert det_check.integrity_denominators.negative_denominator == 22
    assert det_check.uncertainty.available is False

    # Wilson 95% CI activates only when >= 10 independent units support it.
    ci_small = _wilson_ci_95(7, 8, "held_out_accuracy")
    assert ci_small.available is False and ci_small.lower is None and ci_small.upper is None
    ci_ok = _wilson_ci_95(9, 10, "held_out_accuracy")
    assert ci_ok.available is True and ci_ok.method == "wilson_95"
    assert ci_ok.lower is not None and ci_ok.upper is not None and 0.0 < ci_ok.lower < 0.9 < ci_ok.upper <= 1.0

    # Repeated views / seeds from 1..3 originals never inflate independent_units to 10+.
    repeated_one_source = [("sha-only-1", True)] * 15
    u_rep = compute_source_level_uncertainty("scenario_recall", repeated_one_source)
    assert u_rep.available is False
    assert u_rep.independent_units == 1
    assert u_rep.total_observations == 15
    assert u_rep.descriptive_only is True
    assert u_rep.lower is None and u_rep.upper is None

    # Conflicting replicate outcomes on a source prevent a defensible binary CI even at >= 10 sources.
    conflicting_sources = [(f"src-{i}", True) for i in range(10)] + [("src-0", False)]
    u_conflict = compute_source_level_uncertainty("scenario_recall", conflicting_sources)
    assert u_conflict.available is False
    assert u_conflict.independent_units == 10
    assert u_conflict.total_observations == 11
    assert "conflicting outcomes" in (u_conflict.unavailable_reason or "")

    # 10+ distinct consistent originals ARE eligible.
    eligible_10 = [(f"src-{i}", i != 0) for i in range(10)]
    u_ok = compute_source_level_uncertainty("scenario_recall", eligible_10)
    assert u_ok.available is True
    assert u_ok.independent_units == 10
    assert u_ok.method == "wilson_95"
    assert u_ok.descriptive_only is False


def test_evaluate_protocol_repeatability_and_source_grouping(tmp_path: Path) -> None:
    # 1. Synthetic RNG protocol repeatability across two independent runs.
    r1 = evaluate_protocol(seeds=(42, 43), workspace_dir=tmp_path / "r1")
    r2 = evaluate_protocol(seeds=(42, 43), workspace_dir=tmp_path / "r2")
    assert r1.seeds == [42, 43]
    assert r1.population.fixture_mode == "synthetic_rng"
    assert r1.population.independent_source_count == 0
    assert r1.held_out_summary.available is False
    assert r1.held_out_summary.metrics is None
    assert [(s.attack_name, s.detector, s.policy_escalation) for s in r1.statistical_detection] == [
        (s.attack_name, s.detector, s.policy_escalation) for s in r2.statistical_detection
    ]

    # 2. Insufficient curated corpus (11 aerial + 3 OOD originals across 2 seeds -> independent_source_count stays 14).
    small_corpus = _write_corpus(tmp_path / "small_corpus", per_class={"building": 3, "grass": 3, "road": 2, "water": 3})
    small_rep = evaluate_protocol(seeds=(42, 43), real_images_dir=small_corpus, workspace_dir=tmp_path / "small_run")
    assert small_rep.population.fixture_mode == "curated_corpus"
    assert small_rep.population.independent_source_count == 14
    assert small_rep.population.independent_aerial_source_count == 11
    assert small_rep.population.independent_ood_source_count == 3
    assert small_rep.population.derived_model_train_views_per_seed == 120
    assert small_rep.held_out_summary.available is False
    assert small_rep.held_out_summary.metrics is None
    assert small_rep.held_out_summary.stress_population == "in_sample"
    assert "At least 5 distinct originals per class" in (small_rep.held_out_summary.unavailable_reason or "")
    assert all(not item.uncertainty.available for item in small_rep.statistical_detection)
    small_by_name = {s.attack_name: s for s in small_rep.statistical_detection}
    assert small_by_name["splice"].uncertainty.independent_units == 1
    assert small_by_name["splice"].uncertainty.total_observations == 2
    assert small_by_name["ood_injection"].uncertainty.independent_units == 3
    assert small_by_name["ood_injection"].uncertainty.total_observations == 6

    # 3. Corpus reaching >= 5 originals per class enables AP-06 holdout splits & predictive metrics (while CI stays unavailable at 8 < 10).
    # Also proves unrelated corpus originals (23 total) NEVER inflate splice/near_dup_flood scenario CIs (still 1 independent positive original!).
    larger_corpus = _write_corpus(tmp_path / "larger_corpus", per_class={"building": 5, "grass": 5, "road": 5, "water": 5})
    larger_rep = evaluate_protocol(seeds=(42,), real_images_dir=larger_corpus, workspace_dir=tmp_path / "larger_run")
    assert larger_rep.population.independent_aerial_source_count == 20
    assert larger_rep.population.independent_source_count == 23
    assert larger_rep.held_out_summary.available is True
    assert larger_rep.held_out_summary.stress_population == "held_out"
    assert larger_rep.held_out_summary.metrics is not None
    assert larger_rep.held_out_summary.metrics.source_count == 8
    assert larger_rep.held_out_summary.metrics.accuracy_uncertainty.available is False
    by_stat = {s.attack_name: s for s in larger_rep.statistical_detection}
    assert by_stat["splice"].uncertainty.available is False
    assert by_stat["splice"].uncertainty.independent_units == 1
    assert by_stat["near_dup_flood"].uncertainty.available is False
    assert by_stat["near_dup_flood"].uncertainty.independent_units == 1
    assert by_stat["ood_injection"].uncertainty.independent_units == 3
    assert by_stat["telemetry_spoof"].uncertainty.independent_units == 0


def test_cli_evaluate_emits_versioned_json_and_preserves_errors(tmp_path: Path) -> None:
    aerialproof_cli = str(Path(sys.executable).parent / "aerialproof")
    out_file = tmp_path / "eval_report.json"
    proc = subprocess.run(
        [aerialproof_cli, "evaluate", "--fixture", "synthetic", "--out", str(out_file), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload == json.loads(out_file.read_text(encoding="utf-8"))
    assert payload["protocol_version"] == EVALUATION_PROTOCOL_VERSION
    assert payload["benchmark_label"] == LOCAL_FIXTURE_BENCHMARK_LABEL
    assert payload["seeds"] == list(PREDEFINED_EVALUATION_SEEDS)
    assert payload["population"]["independent_source_count"] == 0
    assert payload["held_out_summary"]["available"] is False
    assert payload["held_out_summary"]["metrics"] is None

    # Missing explicit corpus directory fails cleanly with exit code 1.
    bad = subprocess.run(
        [aerialproof_cli, "evaluate", "--corpus", str(tmp_path / "missing_corpus")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 1
    assert json.loads(bad.stdout)["ok"] is False
