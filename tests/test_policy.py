from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from engine.crypto.bundle import BundleVerificationReport
from engine.dataset.models import ContributorTrustProfile, LabelAuditItem, SampleOODScore
from engine.forensics import spatial
from engine.forensics.analyzer import ForensicsEngine
from engine.forensics.models import (
    SRM_ADVISORY_CODES,
    ContainerAnalysisResult,
    FlagSeverity,
    ImageForensicsReport,
    KinematicsAuditResult,
    PatchQualityResult,
    RiskSummary,
)
from engine.model_audit.models import (
    CalibrationReport,
    CanaryReport,
    ModelAuditReport,
    ModelDiffReport,
    ModelIdentityReport,
    TensorSpec,
)
from engine.policy.evaluator import PolicyEngine, SamplePolicyInput
from engine.policy.loader import load_policy


def _make_clean_forensics(
    *,
    trailing_bytes: int = 0,
    decode_ok: bool = True,
    p90_laplacian_var: float = 150.0,
    kinematics_valid: bool = True,
) -> ImageForensicsReport:
    from engine.forensics.models import FlagSeverity, ForensicFlag

    kin_flags = (
        []
        if kinematics_valid
        else [
            ForensicFlag(
                code="TELEPORTATION_JUMP",
                severity=FlagSeverity.CRITICAL,
                layer="kinematics",
                message="Jump > 2500m",
            )
        ]
    )
    return ImageForensicsReport(
        frame_id="f1",
        container=ContainerAnalysisResult(
            decode_ok=decode_ok,
            byte_size=1024,
            trailing_bytes_count=trailing_bytes,
            eoi_offset=1000 if trailing_bytes > 0 else 1022,
        ),
        patch_quality=(
            PatchQualityResult(
                grid_size=8,
                mean_laplacian_var=p90_laplacian_var * 0.6,
                p90_laplacian_var=p90_laplacian_var,
                mean_tenengrad_energy=100.0,
                p90_tenengrad_energy=200.0,
                mean_fft_high_freq_ratio=0.25,
                p90_fft_high_freq_ratio=0.40,
                shadow_clip_fraction=0.01,
                highlight_clip_fraction=0.01,
                luminance_entropy_bits=6.5,
            )
            if decode_ok
            else None
        ),
        kinematics=KinematicsAuditResult(
            valid=kinematics_valid,
            frames_checked=2,
            transitions_checked=1,
            max_observed_horiz_speed_mps=12.0 if kinematics_valid else 15000.0,
            max_observed_jump_meters=120.0 if kinematics_valid else 15000.0,
            flags=kin_flags,
        ),
        risk_summary=RiskSummary(
            overall_risk_score=0.05 if (decode_ok and trailing_bytes == 0 and kinematics_valid) else 0.9,
            verdict="PASS" if (decode_ok and trailing_bytes == 0 and kinematics_valid) else "FAIL",
            critical_flag_count=0 if (decode_ok and trailing_bytes == 0 and kinematics_valid) else 1,
            warning_flag_count=0,
            info_flag_count=0,
        ),
    )


def _make_model_audit(
    *,
    weights_changed: bool = False,
    canary_passed: bool = True,
    ece: float = 0.04,
) -> ModelAuditReport:
    id_rep = ModelIdentityReport(
        file_sha256="a" * 64,
        file_blake3="b" * 64,
        ir_version=9,
        opset_imports={"ai.onnx": 17},
        producer_name="test",
        graph_ast_digest="c" * 64,
        weights_merkle_or_digest="d" * 64,
        initializer_digests={},
        initializer_shapes={},
        initializer_dtypes={},
        op_histogram={"Conv": 1},
        node_count=1,
        parameter_count=10,
        inputs=[TensorSpec(name="x", elem_type=1, shape=[1, 3, 64, 64])],
        outputs=[TensorSpec(name="y", elem_type=1, shape=[1, 4])],
        preprocess_digest="e" * 64,
        composite_model_id="f" * 64,
    )
    return ModelAuditReport(
        identity=id_rep,
        diff_vs_baseline=ModelDiffReport(
            identical=not weights_changed,
            file_hash_changed=weights_changed,
            graph_ast_changed=False,
            weights_changed=weights_changed,
            preprocess_changed=False,
            opset_changed=False,
            changed_initializers=["w"] if weights_changed else [],
            added_initializers=[],
            removed_initializers=[],
            shape_or_dtype_changed_initializers=[],
            op_histogram_delta={},
            summary="mutated" if weights_changed else "identical",
        ),
        canary=CanaryReport(
            canary_set_digest="0" * 64,
            passed=canary_passed,
            max_abs_logit_diff=0.0 if canary_passed else 0.5,
            mean_abs_logit_diff=0.0 if canary_passed else 0.2,
            cosine_similarity_min=1.0 if canary_passed else 0.7,
            tolerance=1e-4,
            per_canary_max_diff=[0.0],
            top1_agreement_rate=1.0 if canary_passed else 0.5,
        ),
        calibration=CalibrationReport(
            ece=ece,
            ace=ece,
            brier_score=0.1,
            nll_before=0.2,
            nll_after=0.2,
            optimal_temperature=1.0,
            ece_after_scaling=ece,
            bin_accuracies=[0.9],
            bin_confidences=[0.9],
            bin_counts=[10],
            overconfidence_gap=0.0,
        ),
        model_reliability_score=0.95 if (not weights_changed and canary_passed and ece <= 0.1) else 0.3,
    )


def _make_bundle_report(*, verified: bool = True) -> BundleVerificationReport:
    return BundleVerificationReport(
        status="VERIFIED" if verified else "TAMPERED",
        verified=verified,
        bundle_path="mission.aproof",
        bundle_signature_valid=verified,
        dag_integrity_valid=verified,
        merkle_proofs_valid=verified,
    )


def test_yaml_policy_loader_and_canonical_digest(tmp_path: Path) -> None:
    policy_a, digest_a = load_policy()
    policy_b, digest_b = load_policy()
    assert digest_a == digest_b
    assert len(digest_a) == 64
    assert len(policy_a.known_limitations) >= 2

    # Mutating 1 YAML threshold changes canonical digest deterministically.
    raw = yaml.safe_load(
        (Path(__file__).resolve().parent.parent / "engine" / "policy" / "default_policy.yaml").read_text(
            encoding="utf-8"
        )
    )
    raw["thresholds"]["ece_review_max"] = 0.05
    custom_path = tmp_path / "strict_policy.yaml"
    custom_path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    policy_c, digest_c = load_policy(custom_path)
    assert policy_c.thresholds.ece_review_max == 0.05
    assert digest_c != digest_a


def test_policy_five_axis_gating_and_triage_ranking() -> None:
    engine = PolicyEngine()

    clean_sample = SamplePolicyInput(
        sample_id="s-clean",
        contributor_id="c-good",
        forensics=_make_clean_forensics(),
        ood=SampleOODScore(
            sample_id="s-clean",
            contributor_id="c-good",
            mahalanobis_distance=2.1,
            knn_cosine_distance=0.01,
            combined_ood_score=0.4,
            is_ood=False,
        ),
        contributor_profile=ContributorTrustProfile(
            contributor_id="c-good",
            alpha=1.0,
            beta=25.0,
            posterior_risk_mean=1.0 / 26.0,
            posterior_variance=(1.0 * 25.0) / ((26.0**2) * 27.0),
            total_samples=16,
            flagged_samples=0,
            quarantined=False,
        ),
        predicted_probs=[0.96, 0.02, 0.01, 0.01],
    )

    review_sample = SamplePolicyInput(
        sample_id="s-review",
        contributor_id="c-warn",
        forensics=_make_clean_forensics(p90_laplacian_var=18.0),
        ood=SampleOODScore(
            sample_id="s-review",
            contributor_id="c-warn",
            mahalanobis_distance=18.0,
            knn_cosine_distance=0.22,
            combined_ood_score=4.5,
            is_ood=True,
        ),
        label_item=LabelAuditItem(
            sample_id="s-review",
            contributor_id="c-warn",
            given_label="Water",
            suggested_label="Grass",
            label_quality_score=0.12,
            suspected_flip=True,
            confident_joint=[[0.5, 0.1], [0.0, 0.4]],
        ),
        contributor_profile=ContributorTrustProfile(
            contributor_id="c-warn",
            alpha=6.0,
            beta=14.0,
            posterior_risk_mean=0.30,
            posterior_variance=(6.0 * 14.0) / ((20.0**2) * 21.0),
            total_samples=10,
            flagged_samples=5,
            quarantined=False,
        ),
        predicted_probs=[0.35, 0.30, 0.20, 0.15],
    )

    hard_fail_sample = SamplePolicyInput(
        sample_id="s-hard-fail",
        contributor_id="c-rogue",
        forensics=_make_clean_forensics(trailing_bytes=64),
        ood=SampleOODScore(
            sample_id="s-hard-fail",
            contributor_id="c-rogue",
            mahalanobis_distance=65.0,
            knn_cosine_distance=0.80,
            combined_ood_score=22.0,
            is_ood=True,
        ),
        predicted_probs=[0.25, 0.25, 0.25, 0.25],
    )

    report = engine.evaluate_mission(
        [clean_sample, review_sample, hard_fail_sample],
        model_audit=_make_model_audit(),
        bundle_report=_make_bundle_report(verified=True),
    )

    by_id = {m.sample_id: m for m in report.sample_maps}
    assert by_id["s-clean"].decision == "VERIFIED_FOR_REVIEW"
    assert by_id["s-review"].decision == "MANUAL_REVIEW_REQUIRED"
    assert by_id["s-hard-fail"].decision == "INSUFFICIENT_EVIDENCE"
    assert "HG_TRAILING_EOI_PAYLOAD" in by_id["s-hard-fail"].hard_gate_failures
    assert "HG_SEVERE_OOD_OUTLIER" in by_id["s-hard-fail"].hard_gate_failures

    assert set(by_id["s-clean"].axes.keys()) == {
        "data_integrity",
        "metadata_quality",
        "image_quality",
        "model_reliability",
        "provenance",
    }

    # Verify triage ranking order: hard fail > review > clean.
    ranks = [item.sample_id for item in report.triage_queue]
    assert ranks == ["s-hard-fail", "s-review", "s-clean"]
    assert report.triage_queue[0].triage_priority_score > report.triage_queue[1].triage_priority_score
    assert report.triage_queue[1].triage_priority_score > report.triage_queue[2].triage_priority_score
    assert any("threshold" in exp.lower() or "eoi" in exp.lower() for exp in report.triage_queue[0].explanations)
    limitation_text = " ".join(report.scope_ledger.known_limitations).lower()
    required_limitations = [
        "no hardware root-of-trust",
        "malicious insider holding the active ed25519 signing key",
        "does not reliably detect diffusion or gan",
        "do not formally prove that a model is benign or backdoor-free",
        "cannot detect tail truncation or full-chain rewrite",
        "external timestamp anchoring",
    ]
    assert all(limit in limitation_text for limit in required_limitations)


@pytest.mark.parametrize(
    ("ela_ratio", "footer", "expected", "expected_gate"),
    [
        (1.0, b"", "VERIFIED_FOR_REVIEW", None),
        (9.0, b"", "MANUAL_REVIEW_REQUIRED", "RG_ELA_SPLICE_RESIDUAL"),
        (1.0, b"fixture bytes after JPEG EOI", "INSUFFICIENT_EVIDENCE", "HG_TRAILING_EOI_PAYLOAD"),
    ],
)
def test_default_srm_hint_preserves_independent_decisions_and_scores(
    monkeypatch, ela_ratio, footer, expected, expected_gate,
):
    source = Path(__file__).resolve().parents[1] / "assets/demo_uav/flood_01_nc_107.jpg"
    raw = source.read_bytes() + footer
    original_ela = spatial.compute_ela
    original_srm = spatial.compute_srm_noise
    srm_ratio, kurtosis = 1.0, 0.0

    def measured_ela(*args, **kwargs):
        return original_ela(*args, **kwargs).model_copy(
            update={"ela_block_max_to_median_ratio": ela_ratio}
        )

    def measured_srm(*args, **kwargs):
        return original_srm(*args, **kwargs).model_copy(update={
            "noise_inconsistency_ratio": srm_ratio,
            "residual_excess_kurtosis": kurtosis,
        })

    monkeypatch.setattr(spatial, "compute_ela", measured_ela)
    monkeypatch.setattr(spatial, "compute_srm_noise", measured_srm)
    forensics = ForensicsEngine()
    baseline = forensics.analyze_image(raw, frame_id="sample", register_hash=False)
    srm_ratio, kurtosis = 35.0, 30.0
    with_hint = forensics.analyze_image(raw, frame_id="sample", register_hash=False)
    assert with_hint.spatial_tampering.anomaly_score > baseline.spatial_tampering.anomaly_score
    assert {f.code: f.severity for f in with_hint.flags if f.code in SRM_ADVISORY_CODES} == {
        code: FlagSeverity.INFO for code in SRM_ADVISORY_CODES
    }
    assert with_hint.risk_summary.model_dump(exclude={"info_flag_count"}) == (
        baseline.risk_summary.model_dump(exclude={"info_flag_count"})
    )
    if footer:
        assert with_hint.container.trailing_bytes_count == len(footer)
        assert with_hint.risk_summary.verdict == "FAIL"

    policy = PolicyEngine()
    control, observed = [
        policy.evaluate_mission([SamplePolicyInput("sample", "local", forensics=report)])
        for report in (baseline, with_hint)
    ]
    assert observed.sample_maps == control.sample_maps
    assert observed.triage_queue == control.triage_queue
    result = observed.sample_maps[0]
    assert result.decision == expected
    assert result.review_triggers + result.hard_gate_failures == ([expected_gate] if expected_gate else [])


def test_phase0_repository_hygiene_and_threat_model() -> None:
    root = Path(__file__).resolve().parents[1]
    selected = [
        root / "README.md",
        root / "engine/policy/default_policy.yaml",
        root / "web/src/components/HeroLanding.tsx",
        root / "web/src/components/WorkbenchHeader.tsx",
        root / "web/src/components/tabs/ModelAuditTab.tsx",
        root / "web/src/components/tabs/BenchmarkPolicyTab.tsx",
    ]
    for path in selected:
        text = path.read_text().lower()
        assert "zero-trust" not in text
        assert "trojan probe" not in text
        assert "trojan" not in text

    threat_model = (root / "docs/THREAT_MODEL.md").read_text().lower()
    for heading in (
        "## protected assets",
        "## adversary matrix",
        "## explicit non-goals",
        "post-hoc editor",
        "insider holding the active ed25519 signing key",
        "compromised drone or sensor",
        "data contributor",
        "model supplier",
        "adaptive adversary",
        "camera tee",
        "gan generative inpainting",
        "external anchoring",
    ):
        assert heading in threat_model


@given(
    hard_mode=st.sampled_from(
        ["trailing", "decode", "kinematics", "severe_ood", "model_weights", "canary", "bundle"]
    ),
    p90_lap=st.floats(60.0, 2000.0, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=50, deadline=None)
def test_policy_hard_gate_invariants_property(hard_mode: str, p90_lap: float) -> None:
    engine = PolicyEngine()

    forensics = _make_clean_forensics(
        trailing_bytes=16 if hard_mode == "trailing" else 0,
        decode_ok=(hard_mode != "decode"),
        p90_laplacian_var=p90_lap,
        kinematics_valid=(hard_mode != "kinematics"),
    )
    ood = SampleOODScore(
        sample_id="s1",
        contributor_id="c1",
        mahalanobis_distance=48.0 if hard_mode == "severe_ood" else 1.5,
        knn_cosine_distance=0.75 if hard_mode == "severe_ood" else 0.01,
        combined_ood_score=18.0 if hard_mode == "severe_ood" else 0.3,
        is_ood=(hard_mode == "severe_ood"),
    )
    model_audit = _make_model_audit(
        weights_changed=(hard_mode == "model_weights"),
        canary_passed=(hard_mode != "canary"),
    )
    bundle_rep = _make_bundle_report(verified=(hard_mode != "bundle"))

    sample = SamplePolicyInput(
        sample_id="s1",
        contributor_id="c1",
        forensics=forensics,
        ood=ood,
    )
    conf_map, _ = engine.evaluate_sample(
        sample, model_audit=model_audit, bundle_report=bundle_rep
    )
    assert conf_map.decision == "INSUFFICIENT_EVIDENCE"
    assert len(conf_map.hard_gate_failures) >= 1

    # Zero failures & zero review triggers ALWAYS yields VERIFIED_FOR_REVIEW.
    clean_sample = SamplePolicyInput(
        sample_id="s-ok",
        contributor_id="c1",
        forensics=_make_clean_forensics(p90_laplacian_var=p90_lap),
        ood=SampleOODScore(
            sample_id="s-ok",
            contributor_id="c1",
            mahalanobis_distance=1.5,
            knn_cosine_distance=0.01,
            combined_ood_score=0.3,
            is_ood=False,
        ),
    )
    ok_map, _ = engine.evaluate_sample(
        clean_sample,
        model_audit=_make_model_audit(),
        bundle_report=_make_bundle_report(verified=True),
    )
    assert ok_map.decision == "VERIFIED_FOR_REVIEW"
    assert ok_map.hard_gate_failures == []
    assert ok_map.review_triggers == []
