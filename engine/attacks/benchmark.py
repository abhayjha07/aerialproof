from __future__ import annotations

import tempfile
import time
from collections.abc import Iterable
from pathlib import Path

import numpy as np

from engine.attacks.models import (
    AttackScenarioResult,
    BenchmarkReport,
    ConfusionMatrix,
    IntegrityCheckResult,
    MissionRunArtifact,
    StageLatencyMetrics,
)
from engine.attacks.pipeline import MissionRunner
from engine.attacks.injectors import inject_telemetry_hash_tamper_attack
from engine.crypto.bundle import verify_bundle
from engine.policy.models import EvidenceConfidenceMap

_ATTACK_SPECS: tuple[tuple[str, str, str], ...] = (
    ("splice", "Stage 2: Spatial ELA / SRM", "sample"),
    ("trailing_bytes", "Stage 2: JPEG EOI Container", "sample"),
    ("telemetry_spoof", "Stage 2: UAV Kinematics", "sample"),
    ("near_dup_flood", "Stage 2: BK-Tree pHash + Trust", "sample"),
    ("ood_injection", "Stage 3: Ledoit-Wolf + k-NN OOD", "sample"),
    ("label_flip", "Stage 3: Confident Learning + Trust", "sample"),
    ("silent_model_swap", "Stage 4: ONNX AST/Weights + Canary", "mission"),
    ("post_hoc_report_tamper", "Stage 5: Bundle Ed25519 + Merkle", "mission"),
    ("telemetry_hash_tamper", "Stage 1: Signed Telemetry Content Hash + Ed25519", "telemetry"),
)
# Only the policy gates tied to the labeled condition earn detector credit.
# Dataset shift is batch-wide and contributor quarantine is contributor-wide.
_SAMPLE_SIGNALS = {
    "splice": ("RG_ELA_SPLICE_RESIDUAL", "RG_SRM_NOISE_RESIDUAL"),
    "trailing_bytes": ("HG_TRAILING_EOI_PAYLOAD",),
    "telemetry_spoof": ("HG_KINEMATIC_VIOLATION", "RG_VERTICAL_SPEED_ANOMALY"),
    "near_dup_flood": ("RG_NEAR_DUPLICATE_CLUSTER",),
    "ood_injection": ("HG_SEVERE_OOD_OUTLIER", "RG_OOD_BORDERLINE"),
    "label_flip": ("RG_LABEL_FLIP_SUSPECTED",),
}


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _confusion(outcomes: Iterable[tuple[bool, bool]]) -> ConfusionMatrix:
    tp = fp = fn = tn = 0
    for labeled, predicted in outcomes:
        if predicted:
            if labeled:
                tp += 1
            else:
                fp += 1
        elif labeled:
            fn += 1
        else:
            tn += 1

    return ConfusionMatrix(
        true_positives=tp, false_positives=fp, false_negatives=fn, true_negatives=tn,
        precision=_ratio(tp, tp + fp),
        recall=_ratio(tp, tp + fn),
        f1=_ratio(2 * tp, 2 * tp + fp + fn),
    )


def _score_images(
    samples: Iterable[tuple[bool, EvidenceConfidenceMap]], signals: tuple[str, ...]
) -> tuple[ConfusionMatrix | None, ConfusionMatrix]:
    rows = list(samples)
    detector = _confusion(
        (labeled, any(signal in (*row.hard_gate_failures, *row.review_triggers) for signal in signals))
        for labeled, row in rows
    ) if signals else None
    escalation = _confusion(
        (labeled, row.decision != "VERIFIED_FOR_REVIEW") for labeled, row in rows
    )
    return detector, escalation


def run_adversarial_benchmark(
    seed: int = 42,
    *,
    workspace_dir: Path | None = None,
    real_images_dir: Path | None = None,
) -> BenchmarkReport:
    """Run baseline and nine attack scenarios independently."""
    if workspace_dir is not None:
        return _execute_benchmark(Path(workspace_dir), seed, real_images_dir=real_images_dir)
    with tempfile.TemporaryDirectory(prefix="aerialproof_bench_") as tmp:
        return _execute_benchmark(Path(tmp), seed, real_images_dir=real_images_dir)


def _execute_benchmark(
    root_dir: Path,
    seed: int,
    *,
    real_images_dir: Path | None = None,
) -> BenchmarkReport:
    report, _, _, _ = _execute_benchmark_with_context(
        root_dir, seed, real_images_dir=real_images_dir
    )
    return report


def _execute_benchmark_with_context(
    root_dir: Path,
    seed: int,
    *,
    real_images_dir: Path | None = None,
) -> tuple[
    BenchmarkReport,
    MissionRunArtifact,
    dict[str, list[tuple[str | None, bool, bool]]],
    list[tuple[str | None, bool]],
]:
    runner = MissionRunner(root_dir)
    stage_samples: dict[str, list[float]] = {}

    def _record_timings(timings: dict[str, float]) -> None:
        for st_name, ms in timings.items():
            stage_samples.setdefault(st_name, []).append(ms)

    # 1. Clean baseline run (measures clean calm-water FPR + clean FP reference).
    clean_run = runner.run_mission(
        mission_name="benchmark-clean-baseline",
        seed=seed,
        enabled_attacks=(),
        mission_id=f"bench-clean-{seed}",
        real_images_dir=real_images_dir,
    )
    _record_timings(clean_run.stage_timings_ms)

    clean_map_by_id = {m.sample_id: m for m in clean_run.policy_report.sample_maps}
    water_samples = [s for s in clean_run.samples if s.is_clean_water]
    water_outcomes: list[tuple[str | None, bool]] = [
        (s.source_file_sha256, clean_map_by_id[s.sample_id].decision != "VERIFIED_FOR_REVIEW")
        for s in water_samples
    ]
    water_fps = sum(1 for _, escalated in water_outcomes if escalated)
    scenario_outcomes: dict[str, list[tuple[str | None, bool, bool]]] = {}
    scenarios: list[AttackScenarioResult] = []
    total_samples_evaluated = len(clean_run.samples)

    # 2. Run each attack vector independently.
    for attack_name, target_layer, scope in _ATTACK_SPECS:
        t0 = time.perf_counter()
        run = runner.run_mission(
            mission_name=f"benchmark-{attack_name}",
            seed=seed,
            enabled_attacks=() if scope == "telemetry" else (attack_name,),
            mission_id=f"bench-{attack_name}-{seed}",
            real_images_dir=real_images_dir,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        _record_timings(run.stage_timings_ms)
        total_samples_evaluated += len(run.samples)

        maps_by_id = {m.sample_id: m for m in run.policy_report.sample_maps}
        scenario = AttackScenarioResult(
            attack_name=attack_name, target_layer=target_layer, latency_ms=elapsed_ms
        )
        if scope == "sample":
            signals = _SAMPLE_SIGNALS.get(attack_name, ())
            detector, escalation = _score_images(
                ((s.attack_tag == attack_name, maps_by_id[s.sample_id]) for s in run.samples),
                signals,
            )
            scenario_outcomes[attack_name] = [
                (
                    s.source_file_sha256,
                    s.attack_tag == attack_name,
                    any(
                        sig in (*maps_by_id[s.sample_id].hard_gate_failures, *maps_by_id[s.sample_id].review_triggers)
                        for sig in signals
                    ),
                )
                for s in run.samples
            ]
            scenario = scenario.model_copy(update={
                "detector_signals": list(signals),
                "detector": detector,
                "policy_escalation": escalation,
                "batch_shift_detected": run.dataset_audit.shift_report.shift_detected,
            })
            if attack_name == "trailing_bytes" and detector is not None:
                scenario = scenario.model_copy(update={
                    "detector": None,
                    "integrity_check": IntegrityCheckResult(
                        signal=signals[0],
                        injected_rejections=detector.true_positives,
                        injected_total=detector.true_positives + detector.false_negatives,
                        clean_rejections=detector.false_positives,
                        clean_total=detector.false_positives + detector.true_negatives,
                    ),
                })
        else:
            if attack_name == "silent_model_swap":
                identity_flags = {"MODEL_WEIGHTS_MUTATED", "CANARY_DIVERGENCE"}
                signal = "Model weight mutation or canary divergence"
                detected = bool(identity_flags.intersection(run.model_audit.flags))
                clean_rejected = bool(identity_flags.intersection(clean_run.model_audit.flags))
            else:
                verification = run.bundle_verification
                if scope == "telemetry":
                    tampered_path = root_dir / f"{attack_name}.aproof"
                    inject_telemetry_hash_tamper_attack(Path(run.bundle_path), tampered_path)
                    verification = verify_bundle(tampered_path)
                signal = "Bundle tamper verdict"
                detected = verification.status == "TAMPERED"
                clean_rejected = clean_run.bundle_verification.status == "TAMPERED"
            scenario = scenario.model_copy(update={
                "integrity_check": IntegrityCheckResult(
                    signal=signal,
                    injected_rejections=int(detected), injected_total=1,
                    clean_rejections=int(clean_rejected), clean_total=1,
                ),
            })
        scenarios.append(scenario)

    stage_latencies: list[StageLatencyMetrics] = []
    for st_name in sorted(stage_samples):
        vals = np.array(stage_samples[st_name], dtype=np.float64)
        stage_latencies.append(
            StageLatencyMetrics(
                stage_name=st_name,
                p50_ms=round(float(np.percentile(vals, 50)), 2),
                p95_ms=round(float(np.percentile(vals, 95)), 2),
                mean_ms=round(float(np.mean(vals)), 2),
            )
        )

    deterministic = [s for s in scenarios if s.integrity_check is not None]
    statistical = [s for s in scenarios if s.integrity_check is None]
    clean_shift = clean_run.dataset_audit.shift_report.shift_detected

    report = BenchmarkReport(
        seed=seed,
        total_samples=total_samples_evaluated,
        clean_water_escalations=water_fps,
        clean_water_total=len(water_samples),
        clean_batch_shift_detected=clean_shift,
        deterministic_checks=deterministic,
        statistical_detection=statistical,
        scenarios=scenarios,
        stage_latencies=stage_latencies,
        markdown_table=_format_summary(scenarios, clean_shift),
    )
    return report, clean_run, scenario_outcomes, water_outcomes


def _format_summary(scenarios: list[AttackScenarioResult], clean_shift: bool) -> str:
    lines = ["Synthetic benchmark outcomes (single seed)"]
    for title, field in (
        ("Image detector signals", "detector"),
        ("Image policy escalation (any reason)", "policy_escalation"),
    ):
        lines += [
            "", title, "",
            "| Scenario | TP | FP | FN | TN | Precision | Recall | F1 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for scenario in scenarios:
            if scenario.batch_shift_detected is None or (field == "detector" and scenario.integrity_check):
                continue
            matrix = getattr(scenario, field)
            cells = (
                [
                    matrix.true_positives, matrix.false_positives, matrix.false_negatives,
                    matrix.true_negatives, matrix.precision, matrix.recall, matrix.f1,
                ] if matrix else [None] * 7
            )
            lines.append("| " + " | ".join(
                [scenario.attack_name, *("Unavailable" if value is None else str(value) for value in cells)]
            ) + " |")
    lines += [
        "",
        "Precision = TP/(TP+FP). Recall = TP/(TP+FN). F1 = 2TP/(2TP+FP+FN).",
        "",
        "Deterministic integrity checks",
        "",
        "| Scenario | Signal | Injected flagged / total | Clean flagged / total |",
        "|---|---|---:|---:|",
    ]
    for scenario in scenarios:
        if (check := scenario.integrity_check) is not None:
            lines.append(
                f"| {scenario.attack_name} | {check.signal} | {check.injected_rejections}/{check.injected_total} "
                f"| {check.clean_rejections}/{check.clean_total} |"
            )
    lines += ["", "Batch shift (one result per run)", "", f"- Clean baseline: {clean_shift}"]
    for scenario in scenarios:
        if scenario.batch_shift_detected is not None:
            lines.append(f"- {scenario.attack_name}: {scenario.batch_shift_detected}")
    return "\n".join(lines)
