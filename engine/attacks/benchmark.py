from __future__ import annotations

import tempfile
import time
from pathlib import Path

import numpy as np

from engine.attacks.models import (
    AttackScenarioResult,
    BenchmarkReport,
    StageLatencyMetrics,
)
from engine.attacks.pipeline import MissionRunner
from engine.attacks.injectors import inject_telemetry_hash_tamper_attack
from engine.crypto.bundle import verify_bundle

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
_DETERMINISTIC = {"post_hoc_report_tamper", "silent_model_swap", "trailing_bytes", "telemetry_hash_tamper"}


def _prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    prec = float(tp) / float(tp + fp) if (tp + fp) > 0 else 1.0
    rec = float(tp) / float(tp + fn) if (tp + fn) > 0 else 1.0
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0.0 else 0.0
    return round(prec, 4), round(rec, 4), round(f1, 4)


def run_adversarial_benchmark(
    seed: int = 42,
    *,
    workspace_dir: Path | None = None,
) -> BenchmarkReport:
    """Run baseline and nine synthetic attack scenarios independently."""
    if workspace_dir is not None:
        return _execute_benchmark(Path(workspace_dir), seed)
    with tempfile.TemporaryDirectory(prefix="aerialproof_bench_") as tmp:
        return _execute_benchmark(Path(tmp), seed)


def _execute_benchmark(root_dir: Path, seed: int) -> BenchmarkReport:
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
    )
    _record_timings(clean_run.stage_timings_ms)

    clean_map_by_id = {m.sample_id: m for m in clean_run.policy_report.sample_maps}
    water_samples = [s for s in clean_run.samples if s.is_clean_water]
    water_fps = sum(
        1
        for s in water_samples
        if clean_map_by_id[s.sample_id].decision != "VERIFIED_FOR_REVIEW"
    )
    clean_water_fpr = (
        round(float(water_fps) / float(len(water_samples)), 4) if water_samples else 0.0
    )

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
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        _record_timings(run.stage_timings_ms)
        total_samples_evaluated += len(run.samples)

        maps_by_id = {m.sample_id: m for m in run.policy_report.sample_maps}
        flags_seen: set[str] = set()

        if scope == "sample":
            attacked = [s for s in run.samples if s.is_attacked]
            clean = [s for s in run.samples if not s.is_attacked]

            # Note: batch-wide shift/quarantine gates may fire on non-attacked samples from same contributor
            # or batch shift; attribute sample-level detection directly by specific sample triggers/decisions.
            tp = 0
            fn = 0
            for s in attacked:
                m = maps_by_id[s.sample_id]
                flags_seen.update(m.hard_gate_failures + m.review_triggers)
                if m.decision != "VERIFIED_FOR_REVIEW":
                    tp += 1
                else:
                    fn += 1

            # For FP, count clean samples flagged specifically for sample-local or contributor-local errors
            # excluding global batch shift (RG_DATASET_SHIFT) triggered intentionally by injected OOD attacks.
            fp = 0
            for s in clean:
                m = maps_by_id[s.sample_id]
                local_triggers = [
                    g
                    for g in (m.hard_gate_failures + m.review_triggers)
                    if g != "RG_DATASET_SHIFT"
                ]
                if local_triggers:
                    fp += 1
            injected_count = len(attacked)
        elif scope == "telemetry":
            tampered_path = root_dir / f"{attack_name}.aproof"
            inject_telemetry_hash_tamper_attack(Path(run.bundle_path), tampered_path)
            verification = verify_bundle(tampered_path)
            detected = not verification.verified
            injected_count, tp, fn = 1, int(detected), int(not detected)
            fp = 1 if not clean_run.bundle_verification.verified else 0
            flags_seen.update(f"{failure.layer.upper()}_INTEGRITY_FAILED" for failure in verification.failures)
        else:
            injected_count = 1
            if attack_name == "silent_model_swap":
                detected = (
                    "MODEL_WEIGHTS_MUTATED" in run.model_audit.flags
                    or "CANARY_DIVERGENCE" in run.model_audit.flags
                )
                flags_seen.update(run.model_audit.flags)
                fp = (
                    1
                    if (
                        "MODEL_WEIGHTS_MUTATED" in clean_run.model_audit.flags
                        or "CANARY_DIVERGENCE" in clean_run.model_audit.flags
                    )
                    else 0
                )
            else:  # post_hoc_report_tamper
                detected = not run.bundle_verification.verified
                flags_seen.add(f"BUNDLE_{run.bundle_verification.status}")
                fp = 1 if not clean_run.bundle_verification.verified else 0

            tp = 1 if detected else 0
            fn = 0 if detected else 1

        prec, rec, f1 = _prf(tp, fp, fn)
        scenarios.append(
            AttackScenarioResult(
                attack_name=attack_name,
                target_layer=target_layer,
                injected_count=injected_count,
                true_positives=tp,
                false_positives=fp,
                false_negatives=fn,
                n=injected_count,
                precision=prec,
                recall=rec,
                f1=f1,
                detected_flags=sorted(flags_seen),
                latency_ms=elapsed_ms,
            )
        )

    total_tp = sum(s.true_positives for s in scenarios)
    total_inj = sum(s.injected_count for s in scenarios)
    overall_detection = round(float(total_tp) / float(max(total_inj, 1)), 4)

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

    deterministic = [s for s in scenarios if s.attack_name in _DETERMINISTIC]
    statistical = [s for s in scenarios if s.attack_name not in _DETERMINISTIC]
    note = "Single-seed synthetic baseline checks; Phase 5 multi-seed curves, AUROC, and bootstrap 95% CIs are pending."
    lines = ["Deterministic (by construction)", "", "| Scenario | n | TP | FP | FN | Precision | Recall | Detection | F1 |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for sc in deterministic:
        lines.append(f"| `{sc.attack_name}` | {sc.n} | {sc.true_positives} | {sc.false_positives} | {sc.false_negatives} | {sc.precision:.3f} | {sc.recall:.3f} | {sc.recall:.3f} | {sc.f1:.3f} |")
    lines += ["", f"Statistical detection — {note}", "", "| Scenario | n | TP | FP | FN | Precision | Recall | Detection | F1 |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for sc in statistical:
        lines.append(f"| `{sc.attack_name}` | {sc.n} | {sc.true_positives} | {sc.false_positives} | {sc.false_negatives} | {sc.precision:.3f} | {sc.recall:.3f} | {sc.recall:.3f} | {sc.f1:.3f} |")
    lines += ["", note]
    markdown_table = "\n".join(lines)

    return BenchmarkReport(
        seed=seed,
        total_samples=total_samples_evaluated,
        clean_water_false_positive_rate=clean_water_fpr,
        overall_detection_rate=overall_detection,
        deterministic_guarantees=deterministic,
        statistical_detection=statistical,
        scenarios=scenarios,
        stage_latencies=stage_latencies,
        markdown_table=markdown_table,
    )
