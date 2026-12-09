from __future__ import annotations

import math
import tempfile
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from engine.attacks.benchmark import _execute_benchmark_with_context, _ratio
from engine.attacks.models import (
    AttackScenarioResult,
    ConfusionMatrix,
    IntegrityCheckResult,
    StageLatencyMetrics,
)
from engine.attacks.pipeline import MISSION_CLASSES
from engine.crypto.hashing import hash_file
from engine.model_audit.models import CalibrationReport, ModelEvaluationPopulation, ModelSplitCounts

EVALUATION_PROTOCOL_VERSION = "ap19.v1"
PREDEFINED_EVALUATION_SEEDS: tuple[int, ...] = (42, 43, 44)
MIN_INDEPENDENT_UNITS_FOR_CI = 10
LOCAL_FIXTURE_BENCHMARK_LABEL = "LOCAL_FIXTURE_BENCHMARK_NOT_FIELD_ACCURACY"
DESCRIPTIVE_COUNTS_LABEL = "DESCRIPTIVE_POOLED_FIXTURE_COUNTS_ONLY"
AGGREGATION_RULE = "micro_pooled_counts_across_seeds"
REPEATED_OUTCOMES_RULE = "deduplicated_by_source_sha256_conservative"


class UncertaintyEstimate(BaseModel):
    """Uncertainty interval reported only when sufficient eligible independent units support it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    available: bool
    metric_name: str
    sampling_unit: str
    method: str | None = None
    independent_units: int = Field(ge=0)
    total_observations: int = Field(ge=0)
    repeated_outcomes_rule: str = REPEATED_OUTCOMES_RULE
    descriptive_only: bool = True
    lower: float | None = None
    upper: float | None = None
    unavailable_reason: str | None = None


class HeldOutPredictiveMetrics(BaseModel):
    """Held-out classifier metrics populated only when AP-06 source splits satisfy floors."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_count: int = Field(ge=0)
    sample_count: int = Field(ge=0)
    accuracy: float | None = None
    ece: float | None = None
    ace: float | None = None
    brier_score: float | None = None
    nll_before: float | None = None
    nll_after: float | None = None
    optimal_temperature: float | None = None
    ece_after_scaling: float | None = None
    accuracy_uncertainty: UncertaintyEstimate


class HeldOutEvaluationSummary(BaseModel):
    """Source-grouped split summary preserving AP-06 unavailability guarantees."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    available: bool
    unavailable_reason: str | None = None
    stress_population: Literal["held_out", "in_sample", "synthetic"]
    splits: dict[str, ModelSplitCounts]
    metrics: HeldOutPredictiveMetrics | None = None


class ScenarioDenominators(BaseModel):
    """Exact denominators underlying scenario rates (kept separate from ratios)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    positive_denominator: int | None = None
    negative_denominator: int | None = None
    precision_denominator: int | None = None
    recall_denominator: int | None = None


class AggregatedScenarioResult(BaseModel):
    """Multi-seed summary preserving AP-05 separation between detector, policy, batch shift, and integrity checks."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    attack_name: str
    target_layer: str
    kind: Literal["statistical_detection", "deterministic_check"]
    detector_signals: list[str] = Field(default_factory=list)
    aggregation_rule: str
    aggregation_note: str
    descriptive_counts_label: str = DESCRIPTIVE_COUNTS_LABEL
    detector: ConfusionMatrix | None = None
    detector_denominators: ScenarioDenominators | None = None
    policy_escalation: ConfusionMatrix | None = None
    policy_denominators: ScenarioDenominators | None = None
    integrity_check: IntegrityCheckResult | None = None
    integrity_denominators: ScenarioDenominators | None = None
    batch_shift_triggered_seeds: int | None = None
    batch_shift_total_seeds: int | None = None
    uncertainty: UncertaintyEstimate


class SeedEvaluationResult(BaseModel):
    """Per-seed evaluation output preserving raw single-seed counts and source splits."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seed: int
    total_samples: int
    clean_water_escalations: int
    clean_water_total: int
    clean_batch_shift_detected: bool
    evaluation_population: HeldOutEvaluationSummary
    statistical_detection: list[AttackScenarioResult]
    deterministic_checks: list[AttackScenarioResult]
    stage_latencies: list[StageLatencyMetrics]


class FixturePopulationSummary(BaseModel):
    """Independent source vs. derived sample accounting for the evaluated fixture corpus."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    benchmark_label: str = LOCAL_FIXTURE_BENCHMARK_LABEL
    fixture_mode: Literal["curated_corpus", "synthetic_rng"]
    corpus_path: str | None = None
    independent_source_count: int = Field(ge=0)
    independent_aerial_source_count: int = Field(ge=0)
    independent_ood_source_count: int = Field(ge=0)
    independent_aerial_sources_by_class: dict[str, int]
    derived_model_train_views_per_seed: int = Field(ge=0)
    derived_mission_candidates_per_seed: int = Field(ge=0)
    total_derived_samples_across_seeds: int = Field(ge=0)
    source_counting_note: str


class EvaluationProtocolReport(BaseModel):
    """Versioned multi-seed offline fixture evaluation report."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    protocol_version: Literal["ap19.v1"] = EVALUATION_PROTOCOL_VERSION
    benchmark_label: str = LOCAL_FIXTURE_BENCHMARK_LABEL
    descriptive_counts_label: str = DESCRIPTIVE_COUNTS_LABEL
    seeds: list[int]
    population: FixturePopulationSummary
    held_out_summary: HeldOutEvaluationSummary
    aggregation_rule: str
    aggregation_note: str
    clean_water_escalations_total: int
    clean_water_total: int
    clean_water_escalation_rate: float | None
    clean_water_uncertainty: UncertaintyEstimate
    clean_batch_shift_triggered_seeds: int
    statistical_detection: list[AggregatedScenarioResult]
    deterministic_checks: list[AggregatedScenarioResult]
    per_seed: list[SeedEvaluationResult]
    limitations: list[str]


def _wilson_ci_95(
    successes: int,
    total: int,
    metric_name: str,
    *,
    sampling_unit: str = "eligible_original_image",
    total_observations: int | None = None,
) -> UncertaintyEstimate:
    observed = total if total_observations is None else total_observations
    if total < MIN_INDEPENDENT_UNITS_FOR_CI:
        return UncertaintyEstimate(
            available=False,
            metric_name=metric_name,
            sampling_unit=sampling_unit,
            independent_units=total,
            total_observations=observed,
            descriptive_only=True,
            unavailable_reason=(
                f"Unavailable: {total} eligible independent unit(s) (across {observed} observation(s)); "
                f"at least {MIN_INDEPENDENT_UNITS_FOR_CI} independent units are required for a 95% Wilson CI."
            ),
        )
    z = 1.959963984540054
    p = successes / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total) / denom
    return UncertaintyEstimate(
        available=True,
        metric_name=metric_name,
        sampling_unit=sampling_unit,
        method="wilson_95",
        independent_units=total,
        total_observations=observed,
        descriptive_only=False,
        lower=max(0.0, round(center - half, 4)),
        upper=min(1.0, round(center + half, 4)),
    )


def compute_source_level_uncertainty(
    metric_name: str,
    outcomes: Sequence[tuple[str | None, bool]],
    *,
    sampling_unit: str = "eligible_original_image",
    unavailable_override: str | None = None,
) -> UncertaintyEstimate:
    """Compute a 95% Wilson CI strictly from unique eligible source outcomes for one metric.

    Repeated seeds, crops, and burst frames sharing the same `source_file_sha256` are
    collapsed to at most 1 unit so repeats never inflate the CI denominator. Conflicting
    outcomes for the same source or entries lacking an independent source ID disallow CI.
    """
    total_observations = len(outcomes)
    if unavailable_override is not None:
        return UncertaintyEstimate(
            available=False,
            metric_name=metric_name,
            sampling_unit=sampling_unit,
            independent_units=0,
            total_observations=total_observations,
            descriptive_only=True,
            unavailable_reason=unavailable_override,
        )

    by_source: dict[str, set[bool]] = defaultdict(set)
    unidentified = 0
    for source_id, outcome in outcomes:
        if not source_id:
            unidentified += 1
        else:
            by_source[source_id].add(bool(outcome))

    if unidentified == total_observations:
        return UncertaintyEstimate(
            available=False,
            metric_name=metric_name,
            sampling_unit=sampling_unit,
            independent_units=0,
            total_observations=total_observations,
            descriptive_only=True,
            unavailable_reason=(
                f"Unavailable for {metric_name}: 0 eligible independent original sources "
                f"({total_observations} observation(s) from synthetic/simulated inputs); "
                "repeated runs are descriptive only."
            ),
        )

    if unidentified > 0:
        return UncertaintyEstimate(
            available=False,
            metric_name=metric_name,
            sampling_unit=sampling_unit,
            independent_units=len(by_source),
            total_observations=total_observations,
            descriptive_only=True,
            unavailable_reason=(
                f"Unavailable for {metric_name}: {unidentified} of {total_observations} observation(s) "
                "lack an independent source identity."
            ),
        )

    conflicting = [src for src, vals in by_source.items() if len(vals) > 1]
    independent_units = len(by_source)
    if conflicting:
        return UncertaintyEstimate(
            available=False,
            metric_name=metric_name,
            sampling_unit=sampling_unit,
            independent_units=independent_units,
            total_observations=total_observations,
            descriptive_only=True,
            unavailable_reason=(
                f"Unavailable for {metric_name}: {len(conflicting)} of {independent_units} source(s) "
                "produced conflicting outcomes across derived views/seeds."
            ),
        )

    if independent_units < MIN_INDEPENDENT_UNITS_FOR_CI:
        return UncertaintyEstimate(
            available=False,
            metric_name=metric_name,
            sampling_unit=sampling_unit,
            independent_units=independent_units,
            total_observations=total_observations,
            descriptive_only=True,
            unavailable_reason=(
                f"Unavailable for {metric_name}: only {independent_units} eligible independent original(s) "
                f"contributed across {total_observations} observation(s) (repeated seeds, crops, and burst "
                f"views do not add independent units; >= {MIN_INDEPENDENT_UNITS_FOR_CI} required)."
            ),
        )

    successes = sum(1 for vals in by_source.values() if next(iter(vals)))
    return _wilson_ci_95(
        successes,
        independent_units,
        metric_name,
        sampling_unit=sampling_unit,
        total_observations=total_observations,
    )


def _catalog_corpus_sources(corpus_dir: Path) -> tuple[int, int, int, dict[str, int]]:
    img_dir = Path(corpus_dir)
    if not img_dir.is_dir():
        raise FileNotFoundError(f"Evaluation corpus directory does not exist: {img_dir}")

    flood_files = sorted(img_dir.glob("flood_*.jpg"))
    urban_files = sorted(img_dir.glob("urban_*.jpg"))
    water_files = sorted(img_dir.glob("water_*.jpg"))
    ood_files = sorted(img_dir.glob("ood_*.jpg"))[:3]
    if len(flood_files) < 4 or len(urban_files) < 4 or len(water_files) < 3 or len(ood_files) < 3:
        raise ValueError(
            f"Incomplete aerial corpus in {img_dir}: "
            f"flood={len(flood_files)}, urban={len(urban_files)}, "
            f"water={len(water_files)}, ood={len(ood_files)}"
        )

    source_paths: dict[str, list[Path]] = {
        "Building-non-flooded": [urban_files[2], urban_files[3], flood_files[3]],
        "Grass": list(flood_files[:3]),
        "Road-non-flooded": list(urban_files[:2]),
        "Water": list(water_files[:3]),
    }
    extra_prefixes = dict(zip(MISSION_CLASSES, ("building", "grass", "road", "water"), strict=True))
    base_pool = {label: list(paths) for label, paths in source_paths.items()}
    for label, prefix in extra_prefixes.items():
        source_paths[label].extend(
            path for path in sorted(img_dir.glob(f"{prefix}_*.jpg")) if path not in base_pool[label]
        )

    seen_aerial: set[str] = set()
    by_class: dict[str, int] = {label: 0 for label in MISSION_CLASSES}
    for label in MISSION_CLASSES:
        for path in source_paths[label]:
            sha = hash_file(path).sha256
            if sha not in seen_aerial:
                seen_aerial.add(sha)
                by_class[label] += 1

    seen_ood = {hash_file(path).sha256 for path in ood_files if hash_file(path).sha256 not in seen_aerial}
    total_unique = len(seen_aerial | seen_ood)
    return total_unique, len(seen_aerial), len(seen_ood), by_class


def _summarize_held_out(
    evaluation_population: ModelEvaluationPopulation,
    calibration: CalibrationReport | None,
) -> HeldOutEvaluationSummary:
    eval_split = evaluation_population.splits.get("evaluation")
    cal_split = evaluation_population.splits.get("calibration")
    eval_sources = eval_split.source_count if eval_split else 0
    eval_samples = eval_split.sample_count if eval_split else 0
    cal_sources = cal_split.source_count if cal_split else 0

    if eval_sources == 0 or cal_sources == 0 or calibration is None:
        return HeldOutEvaluationSummary(
            available=False,
            unavailable_reason=evaluation_population.unavailable_reason
            or "Held-out evaluation metrics require both independent calibration and evaluation splits.",
            stress_population=evaluation_population.stress_population,
            splits=evaluation_population.splits,
            metrics=None,
        )

    total_bins = sum(calibration.bin_counts)
    correct_count = (
        int(sum(round(acc * cnt) for acc, cnt in zip(calibration.bin_accuracies, calibration.bin_counts)))
        if total_bins > 0
        else 0
    )
    accuracy = _ratio(correct_count, total_bins)
    if total_bins != eval_sources or eval_samples != eval_sources:
        uncertainty = UncertaintyEstimate(
            available=False,
            metric_name="held_out_accuracy",
            sampling_unit="eligible_held_out_original_image",
            independent_units=eval_sources,
            total_observations=total_bins,
            descriptive_only=True,
            unavailable_reason=(
                f"Unavailable: evaluation observations ({total_bins}, samples={eval_samples}) do not match "
                f"one-outcome-per-source ({eval_sources}) for independent CI computation."
            ),
        )
    else:
        uncertainty = _wilson_ci_95(
            correct_count,
            eval_sources,
            "held_out_accuracy",
            sampling_unit="eligible_held_out_original_image",
            total_observations=eval_sources,
        )
    return HeldOutEvaluationSummary(
        available=True,
        unavailable_reason=None,
        stress_population=evaluation_population.stress_population,
        splits=evaluation_population.splits,
        metrics=HeldOutPredictiveMetrics(
            source_count=eval_sources,
            sample_count=eval_samples,
            accuracy=accuracy,
            ece=calibration.ece,
            ace=calibration.ace,
            brier_score=calibration.brier_score,
            nll_before=calibration.nll_before,
            nll_after=calibration.nll_after,
            optimal_temperature=calibration.optimal_temperature,
            ece_after_scaling=calibration.ece_after_scaling,
            accuracy_uncertainty=uncertainty,
        ),
    )


def _denominators_from_confusion(matrix: ConfusionMatrix) -> ScenarioDenominators:
    pos = matrix.true_positives + matrix.false_negatives
    neg = matrix.false_positives + matrix.true_negatives
    return ScenarioDenominators(
        positive_denominator=pos,
        negative_denominator=neg,
        precision_denominator=matrix.true_positives + matrix.false_positives,
        recall_denominator=pos,
    )


def _pool_confusion(matrices: Sequence[ConfusionMatrix]) -> tuple[ConfusionMatrix, ScenarioDenominators]:
    tp = sum(m.true_positives for m in matrices)
    fp = sum(m.false_positives for m in matrices)
    fn = sum(m.false_negatives for m in matrices)
    tn = sum(m.true_negatives for m in matrices)
    pooled = ConfusionMatrix(
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        true_negatives=tn,
        precision=_ratio(tp, tp + fp),
        recall=_ratio(tp, tp + fn),
        f1=_ratio(2 * tp, 2 * tp + fp + fn),
    )
    return pooled, _denominators_from_confusion(pooled)


def aggregate_seed_evaluations(
    per_seed: Sequence[SeedEvaluationResult],
    *,
    population: FixturePopulationSummary,
    scenario_outcomes: dict[str, list[tuple[str | None, bool, bool]]] | None = None,
    water_outcomes: Sequence[tuple[str | None, bool]] | None = None,
) -> EvaluationProtocolReport:
    """Aggregate per-seed AP-05 outputs cleanly without inventing independence across repeated seeds."""
    if not per_seed:
        raise ValueError("aggregate_seed_evaluations requires at least one seed result")

    seed_list = [item.seed for item in per_seed]
    n_seeds = len(per_seed)
    water_escalations_total = sum(item.clean_water_escalations for item in per_seed)
    water_total = sum(item.clean_water_total for item in per_seed)

    agg_note = (
        f"Descriptive micro-pooled counts across {n_seeds} seed(s) ({seed_list}) drawn from the local fixture pool "
        f"(corpus-wide independent_source_count={population.independent_source_count}). Repeated seeds, crops, and burst "
        "frames are collapsed by original SHA-256 for any CI check and never inflate independent denominators."
    )

    clean_water_uncertainty = compute_source_level_uncertainty(
        "clean_water_escalation_rate",
        list(water_outcomes) if water_outcomes is not None else [],
        sampling_unit=(
            "eligible_clean_water_original_image"
            if population.fixture_mode == "curated_corpus"
            else "synthetic_rng_tile"
        ),
        unavailable_override=(
            None
            if water_outcomes is not None
            else (
                "Unavailable: per-sample clean-water source mapping was not supplied to aggregation "
                f"(pooled descriptive count {water_escalations_total}/{water_total})."
            )
        ),
    )

    first_stat_names = [s.attack_name for s in per_seed[0].statistical_detection]
    statistical_agg: list[AggregatedScenarioResult] = []
    for name in first_stat_names:
        items = [
            next(s for s in seed_res.statistical_detection if s.attack_name == name)
            for seed_res in per_seed
        ]
        det_matrices = [item.detector for item in items if item.detector is not None]
        pol_matrices = [item.policy_escalation for item in items if item.policy_escalation is not None]
        detector, det_denoms = _pool_confusion(det_matrices) if det_matrices else (None, None)
        policy_esc, pol_denoms = _pool_confusion(pol_matrices) if pol_matrices else (None, None)
        shift_count = sum(1 for item in items if item.batch_shift_detected)

        pos_outcomes = [
            (src, detected)
            for src, is_pos, detected in (scenario_outcomes or {}).get(name, [])
            if is_pos
        ]
        if name == "telemetry_spoof":
            uncertainty = compute_source_level_uncertainty(
                "scenario_recall",
                pos_outcomes,
                sampling_unit="simulated_telemetry_frame",
                unavailable_override=(
                    f"Unavailable for {name}: GPS and timestamp spoofs run on simulated tracks "
                    f"({len(pos_outcomes)} observation(s)); 0 independent hardware/flight telemetry logs contributed."
                ),
            )
        elif population.fixture_mode == "synthetic_rng":
            uncertainty = compute_source_level_uncertainty(
                "scenario_recall",
                pos_outcomes,
                sampling_unit="synthetic_rng_tile",
                unavailable_override=(
                    f"Unavailable for {name}: synthetic_rng fixture has 0 independent original sources "
                    f"across {n_seeds} seed(s)."
                ),
            )
        else:
            uncertainty = compute_source_level_uncertainty(
                "scenario_recall",
                pos_outcomes,
                sampling_unit="eligible_positive_original_image",
            )

        statistical_agg.append(
            AggregatedScenarioResult(
                attack_name=name,
                target_layer=items[0].target_layer,
                kind="statistical_detection",
                detector_signals=list(items[0].detector_signals),
                aggregation_rule=AGGREGATION_RULE,
                aggregation_note=agg_note,
                detector=detector,
                detector_denominators=det_denoms,
                policy_escalation=policy_esc,
                policy_denominators=pol_denoms,
                batch_shift_triggered_seeds=shift_count,
                batch_shift_total_seeds=n_seeds,
                uncertainty=uncertainty,
            )
        )

    first_det_names = [s.attack_name for s in per_seed[0].deterministic_checks]
    deterministic_agg: list[AggregatedScenarioResult] = []
    for name in first_det_names:
        items = [
            next(s for s in seed_res.deterministic_checks if s.attack_name == name)
            for seed_res in per_seed
        ]
        checks = [item.integrity_check for item in items if item.integrity_check is not None]
        inj_rej = sum(c.injected_rejections for c in checks)
        inj_tot = sum(c.injected_total for c in checks)
        cln_rej = sum(c.clean_rejections for c in checks)
        cln_tot = sum(c.clean_total for c in checks)
        pooled_check = IntegrityCheckResult(
            signal=checks[0].signal,
            injected_rejections=inj_rej,
            injected_total=inj_tot,
            clean_rejections=cln_rej,
            clean_total=cln_tot,
        )
        pol_matrices = [item.policy_escalation for item in items if item.policy_escalation is not None]
        policy_esc, pol_denoms = _pool_confusion(pol_matrices) if pol_matrices else (None, None)
        uncertainty = compute_source_level_uncertainty(
            "deterministic_rejection_rate",
            [],
            sampling_unit="deterministic_fixture_assertion",
            unavailable_override=(
                f"Unavailable for {name}: deterministic byte/cryptographic assertions repeated across {n_seeds} "
                f"seed(s) ({inj_rej}/{inj_tot} injected rejections) are not independent random samples."
            ),
        )
        deterministic_agg.append(
            AggregatedScenarioResult(
                attack_name=name,
                target_layer=items[0].target_layer,
                kind="deterministic_check",
                detector_signals=list(items[0].detector_signals),
                aggregation_rule=AGGREGATION_RULE,
                aggregation_note=agg_note,
                policy_escalation=policy_esc,
                policy_denominators=pol_denoms,
                integrity_check=pooled_check,
                integrity_denominators=ScenarioDenominators(
                    positive_denominator=inj_tot,
                    negative_denominator=cln_tot,
                    precision_denominator=(inj_rej + cln_rej),
                    recall_denominator=inj_tot,
                ),
                uncertainty=uncertainty,
            )
        )

    held_out_rep = per_seed[0].evaluation_population
    limitations = [
        "LOCAL_FIXTURE_BENCHMARK_NOT_FIELD_ACCURACY: evaluates local repo fixtures/synthetic injectors, not operational field accuracy.",
        "Threshold and policy rules are evaluated as shipped without tuning on the test fixture.",
        "Pooled per-run counts are descriptive across repeated seeds; repeated seeds, augmented burst frames, and cropped views never increase independent source denominators.",
        "A corpus-wide source count never qualifies a specific scenario CI: only distinct original images contributing to that specific metric count as independent units.",
    ]
    if not held_out_rep.available and held_out_rep.unavailable_reason:
        limitations.append(f"Held-out predictive metrics unavailable: {held_out_rep.unavailable_reason}")
    elif n_seeds > 1:
        limitations.append(
            "Top-level held_out_summary reflects the first seed's non-overlapping evaluation split so repeated seeds do not duplicate original sources."
        )

    return EvaluationProtocolReport(
        seeds=seed_list,
        population=population,
        held_out_summary=held_out_rep,
        aggregation_rule=AGGREGATION_RULE,
        aggregation_note=agg_note,
        clean_water_escalations_total=water_escalations_total,
        clean_water_total=water_total,
        clean_water_escalation_rate=_ratio(water_escalations_total, water_total),
        clean_water_uncertainty=clean_water_uncertainty,
        clean_batch_shift_triggered_seeds=sum(
            1 for item in per_seed if item.clean_batch_shift_detected
        ),
        statistical_detection=statistical_agg,
        deterministic_checks=deterministic_agg,
        per_seed=list(per_seed),
        limitations=limitations,
    )


def evaluate_protocol(
    *,
    seeds: Sequence[int] = PREDEFINED_EVALUATION_SEEDS,
    real_images_dir: Path | None = None,
    workspace_dir: Path | None = None,
) -> EvaluationProtocolReport:
    """Execute the versioned offline AP-19 evaluation protocol across predefined seeds."""
    resolved_seeds = [int(s) for s in seeds]
    if not resolved_seeds or len(set(resolved_seeds)) != len(resolved_seeds):
        raise ValueError("Evaluation seeds must be a non-empty sequence of unique integers")

    if real_images_dir is not None:
        corpus_path = Path(real_images_dir)
        total_orig, aerial_orig, ood_orig, by_class = _catalog_corpus_sources(corpus_path)
        fixture_mode: Literal["curated_corpus", "synthetic_rng"] = "curated_corpus"
        source_note = (
            f"Cataloged {total_orig} distinct SHA-256 original file(s) ({aerial_orig} aerial across 4 classes + "
            f"{ood_orig} OOD) in {corpus_path}. Repeated seeds and augmented burst/crop frames are tracked under derived counts only."
        )
    else:
        corpus_path = None
        total_orig = aerial_orig = ood_orig = 0
        by_class = {label: 0 for label in MISSION_CLASSES}
        fixture_mode = "synthetic_rng"
        source_note = (
            "Synthetic RNG fixture uses 0 independent natural sources; all reference and mission frames are procedurally generated per seed."
        )

    def _run_all(work_root: Path) -> EvaluationProtocolReport:
        per_seed_results: list[SeedEvaluationResult] = []
        pooled_scenario_outcomes: dict[str, list[tuple[str | None, bool, bool]]] = defaultdict(list)
        pooled_water_outcomes: list[tuple[str | None, bool]] = []
        train_views_per_seed = 0
        mission_cands_per_seed = 0

        for idx, seed in enumerate(resolved_seeds):
            seed_dir = work_root / f"seed_{seed}"
            seed_dir.mkdir(parents=True, exist_ok=True)
            bench, clean_run, scen_outcomes, water_outcomes = _execute_benchmark_with_context(
                seed_dir, seed, real_images_dir=corpus_path
            )
            for atk_name, rows in scen_outcomes.items():
                pooled_scenario_outcomes[atk_name].extend(rows)
            pooled_water_outcomes.extend(water_outcomes)

            pop = clean_run.model_audit.evaluation_population
            held_out = _summarize_held_out(pop, clean_run.model_audit.calibration)
            if idx == 0:
                train_split = pop.splits.get("train")
                train_views_per_seed = train_split.sample_count if train_split else 0
                mission_cands_per_seed = len(clean_run.samples)

            per_seed_results.append(
                SeedEvaluationResult(
                    seed=seed,
                    total_samples=bench.total_samples,
                    clean_water_escalations=bench.clean_water_escalations,
                    clean_water_total=bench.clean_water_total,
                    clean_batch_shift_detected=bench.clean_batch_shift_detected,
                    evaluation_population=held_out,
                    statistical_detection=bench.statistical_detection,
                    deterministic_checks=bench.deterministic_checks,
                    stage_latencies=bench.stage_latencies,
                )
            )

        population = FixturePopulationSummary(
            fixture_mode=fixture_mode,
            corpus_path=str(corpus_path) if corpus_path is not None else None,
            independent_source_count=total_orig,
            independent_aerial_source_count=aerial_orig,
            independent_ood_source_count=ood_orig,
            independent_aerial_sources_by_class=by_class,
            derived_model_train_views_per_seed=train_views_per_seed,
            derived_mission_candidates_per_seed=mission_cands_per_seed,
            total_derived_samples_across_seeds=sum(r.total_samples for r in per_seed_results)
            + train_views_per_seed * len(per_seed_results),
            source_counting_note=source_note,
        )
        return aggregate_seed_evaluations(
            per_seed_results,
            population=population,
            scenario_outcomes=dict(pooled_scenario_outcomes),
            water_outcomes=pooled_water_outcomes,
        )

    if workspace_dir is not None:
        return _run_all(Path(workspace_dir))
    with tempfile.TemporaryDirectory(prefix="aerialproof_ap19_") as tmp:
        return _run_all(Path(tmp))
