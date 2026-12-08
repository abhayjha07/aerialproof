from __future__ import annotations

from pathlib import Path

from engine.attacks.benchmark import run_adversarial_benchmark
from engine.attacks.pipeline import MissionRunner


def test_mission_runner_clean_baseline_and_all_eight_attacks(tmp_path: Path) -> None:
    runner = MissionRunner(tmp_path)
    clean_art = runner.run_mission(seed=42, enabled_attacks=())
    assert clean_art.bundle_verification.verified is True
    assert clean_art.ledger_verified is True
    assert clean_art.policy_report.decision_counts["VERIFIED_FOR_REVIEW"] == len(clean_art.samples)

    # Combined multi-attack mission detects all injected vectors cleanly.
    multi_art = runner.run_mission(
        seed=42,
        enabled_attacks=[
            "splice",
            "trailing_bytes",
            "telemetry_spoof",
            "near_dup_flood",
            "ood_injection",
            "label_flip",
        ],
    )
    assert multi_art.bundle_verification.verified is True
    assert multi_art.ledger_verified is True
    assert multi_art.policy_report.decision_counts["INSUFFICIENT_EVIDENCE"] >= 5
    assert multi_art.policy_report.decision_counts["MANUAL_REVIEW_REQUIRED"] >= 1
    assert "contrib-flipper" in multi_art.policy_report.quarantined_contributors


def test_adversarial_benchmark_eight_vectors_and_markdown_table(tmp_path: Path) -> None:
    report = run_adversarial_benchmark(seed=42, workspace_dir=tmp_path)
    assert len(report.scenarios) == 8
    assert report.clean_water_false_positive_rate <= 0.15
    assert report.overall_detection_rate >= 0.90

    by_name = {sc.attack_name: sc for sc in report.scenarios}
    for name, sc in by_name.items():
        assert sc.f1 >= 0.85, f"Scenario {name} F1={sc.f1} below 0.85"

    # Hard cryptographic/model/container/kinematic attacks must achieve exact 1.0 F1.
    for hard_name in (
        "trailing_bytes",
        "telemetry_spoof",
        "silent_model_swap",
        "post_hoc_report_tamper",
    ):
        assert by_name[hard_name].f1 == 1.0, f"{hard_name} F1={by_name[hard_name].f1}"

    assert len(report.stage_latencies) == 6
    assert "| Attack Vector | Target Layer |" in report.markdown_table
    for name in by_name:
        assert f"`{name}`" in report.markdown_table
