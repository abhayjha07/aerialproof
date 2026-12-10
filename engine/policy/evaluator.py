from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from engine.crypto.bundle import BundleVerificationReport
from engine.dataset.models import (
    ContributorTrustProfile,
    LabelAuditItem,
    SampleOODScore,
    ShiftReport,
)
from engine.forensics.models import FlagSeverity, ImageForensicsReport
from engine.forensics.spatial import ela_risk_component
from engine.model_audit.models import ModelAuditReport
from engine.policy.loader import load_policy
from engine.policy.models import (
    AssuranceScopeLedger,
    AuditDecision,
    AxisAssessment,
    AxisName,
    AxisStatus,
    EvidenceConfidenceMap,
    MissionPolicyReport,
    PolicyConfig,
    TriageQueueItem,
)
from engine.provenance.dag import DAGVerificationResult
from engine.provenance.ledger import LedgerVerificationResult


@dataclass(frozen=True, slots=True)
class SamplePolicyInput:
    """All Milestone 1-4 audit artifacts linked to a single sample for policy evaluation."""

    sample_id: str
    contributor_id: str
    forensics: ImageForensicsReport | None = None
    ood: SampleOODScore | None = None
    label_item: LabelAuditItem | None = None
    contributor_profile: ContributorTrustProfile | None = None
    predicted_probs: Sequence[float] | None = None
    sample_node_hash: str | None = None


def _normalized_entropy(probs: Sequence[float] | None) -> float:
    if probs is None or len(probs) < 2:
        return 0.0
    total = float(sum(max(0.0, p) for p in probs))
    if total <= 0.0:
        return 0.0
    norm = [max(0.0, p) / total for p in probs]
    raw_h = -sum(p * math.log(max(p, 1e-12)) for p in norm if p > 0.0)
    max_h = math.log(len(norm))
    return float(min(1.0, max(0.0, raw_h / max(max_h, 1e-12))))


def _status_from_gates(hard: list[str], review: list[str]) -> AxisStatus:
    if hard:
        return "FAIL"
    if review:
        return "REVIEW"
    return "PASS"


class PolicyEngine:
    """Deterministic 5-axis policy evaluator and triage ranker."""

    def __init__(
        self,
        policy: PolicyConfig | None = None,
        policy_digest: str | None = None,
    ) -> None:
        if policy is None or policy_digest is None:
            loaded_policy, loaded_digest = load_policy()
            self._policy = policy or loaded_policy
            self._policy_digest = policy_digest or loaded_digest
        else:
            self._policy = policy
            self._policy_digest = policy_digest

    @property
    def policy(self) -> PolicyConfig:
        return self._policy

    @property
    def policy_digest(self) -> str:
        return self._policy_digest

    def _is_hard_enabled(self, gate_id: str) -> bool:
        return gate_id in self._policy.hard_gates

    def _is_review_enabled(self, gate_id: str) -> bool:
        return gate_id in self._policy.review_gates

    def _assess_data_integrity(
        self,
        item: SamplePolicyInput,
        shift_report: ShiftReport | None,
    ) -> tuple[AxisAssessment, list[str], list[str], list[str]]:
        t = self._policy.thresholds
        hard: list[str] = []
        review: list[str] = []
        reasons: list[str] = []
        penalty = 0.0

        f = item.forensics
        if f is not None:
            c = f.container
            if (not c.decode_ok or c.truncated) and self._is_hard_enabled(
                "HG_CONTAINER_DECODE_FAILURE"
            ):
                hard.append("HG_CONTAINER_DECODE_FAILURE")
                reasons.append(
                    f"Container decode failure/truncation (decode_ok={c.decode_ok}, truncated={c.truncated})"
                )
                penalty += 0.9
            if c.trailing_bytes_count > 0 and self._is_hard_enabled("HG_TRAILING_EOI_PAYLOAD"):
                hard.append("HG_TRAILING_EOI_PAYLOAD")
                reasons.append(
                    f"JPEG trailing payload detected: {c.trailing_bytes_count} bytes after EOI offset {c.eoi_offset}"
                )
                penalty += 0.9
            if c.dqt_anomaly and self._is_review_enabled("RG_JPEG_DQT_ANOMALY"):
                review.append("RG_JPEG_DQT_ANOMALY")
                reasons.append("Non-standard or modified JPEG quantization table (DQT)")
                penalty += 0.25

            sp = f.spatial_tampering
            if sp is not None:
                if sp.ela.ela_block_max_to_median_ratio >= t.ela_ratio_review and self._is_review_enabled(
                    "RG_ELA_SPLICE_RESIDUAL"
                ):
                    review.append("RG_ELA_SPLICE_RESIDUAL")
                    reasons.append(
                        f"ELA block max/median={sp.ela.ela_block_max_to_median_ratio:.2f} >= threshold {t.ela_ratio_review:.2f}"
                    )
                    penalty += 0.20 + 0.10 * ela_risk_component(sp.ela)
                if (
                    sp.srm.noise_inconsistency_ratio >= t.srm_ratio_review
                    or abs(sp.srm.residual_excess_kurtosis) >= t.srm_kurtosis_review
                ) and self._is_review_enabled("RG_SRM_NOISE_RESIDUAL"):
                    review.append("RG_SRM_NOISE_RESIDUAL")
                    reasons.append(
                        f"SRM noise ratio={sp.srm.noise_inconsistency_ratio:.2f} (threshold {t.srm_ratio_review:.2f}), "
                        f"kurtosis={sp.srm.residual_excess_kurtosis:.2f}"
                    )
                    penalty += 0.30

            ph = f.perceptual_hashes
            if ph is not None and ph.near_duplicates and self._is_review_enabled(
                "RG_NEAR_DUPLICATE_CLUSTER"
            ):
                closest = min(ph.near_duplicates, key=lambda m: m.distance)
                review.append("RG_NEAR_DUPLICATE_CLUSTER")
                reasons.append(
                    f"BK-Tree near-duplicate match {closest.item_id} ({closest.hash_type} dist={closest.distance})"
                )
                penalty += 0.25

        if item.ood is not None:
            if item.ood.combined_ood_score >= t.ood_hard_score and self._is_hard_enabled(
                "HG_SEVERE_OOD_OUTLIER"
            ):
                hard.append("HG_SEVERE_OOD_OUTLIER")
                reasons.append(
                    f"Severe OOD outlier: combined={item.ood.combined_ood_score:.2f} >= hard {t.ood_hard_score:.2f} "
                    f"(Mahalanobis D_M={item.ood.mahalanobis_distance:.2f}, kNN={item.ood.knn_cosine_distance:.4f})"
                )
                penalty += 0.85
            elif (
                item.ood.is_ood or item.ood.combined_ood_score >= t.ood_review_score
            ) and self._is_review_enabled("RG_OOD_BORDERLINE"):
                review.append("RG_OOD_BORDERLINE")
                reasons.append(
                    f"OOD anomaly: combined={item.ood.combined_ood_score:.2f} >= review {t.ood_review_score:.2f} "
                    f"(D_M={item.ood.mahalanobis_distance:.2f})"
                )
                penalty += 0.35

        if shift_report is not None and shift_report.shift_detected and self._is_review_enabled(
            "RG_DATASET_SHIFT"
        ):
            review.append("RG_DATASET_SHIFT")
            reasons.append(
                f"Batch distribution shift detected: MMD2={shift_report.mmd_squared:.4f} "
                f"(p={shift_report.permutation_p_value:.4f}), max_PSI={shift_report.max_psi:.3f}"
            )
            penalty += 0.20

        score = float(max(0.0, min(1.0, 1.0 - penalty)))
        assessment = AxisAssessment(
            axis="data_integrity",
            status=_status_from_gates(hard, review),
            score=score,
            triggered_gates=hard + review,
            reasons=reasons,
        )
        return assessment, hard, review, reasons

    def _assess_metadata_quality(
        self, item: SamplePolicyInput
    ) -> tuple[AxisAssessment, list[str], list[str], list[str]]:
        t = self._policy.thresholds
        hard: list[str] = []
        review: list[str] = []
        reasons: list[str] = []
        penalty = 0.0

        f = item.forensics
        if f is not None:
            if f.container.metadata_dimension_mismatch and self._is_review_enabled(
                "RG_METADATA_DIMENSION_MISMATCH"
            ):
                review.append("RG_METADATA_DIMENSION_MISMATCH")
                reasons.append("Image decoded dimensions/aspect ratio conflict with EXIF/telemetry")
                penalty += 0.30

            kin = f.kinematics
            if kin is not None and not kin.valid:
                has_critical = any(fl.severity == FlagSeverity.CRITICAL for fl in kin.flags)
                if has_critical and self._is_hard_enabled("HG_KINEMATIC_VIOLATION"):
                    hard.append("HG_KINEMATIC_VIOLATION")
                    reasons.append(
                        f"UAV kinematic violation: max_horiz_speed={kin.max_observed_horiz_speed_mps:.2f} m/s "
                        f"(limit {t.max_horiz_speed_mps:.1f}), max_jump={kin.max_observed_jump_meters:.1f} m "
                        f"(limit {t.max_jump_meters:.1f})"
                    )
                    penalty += 0.90
                elif self._is_review_enabled("RG_VERTICAL_SPEED_ANOMALY"):
                    review.append("RG_VERTICAL_SPEED_ANOMALY")
                    reasons.append(
                        f"UAV vertical/altitude warning: max_vert_speed={kin.max_observed_vert_speed_mps:.2f} m/s"
                    )
                    penalty += 0.30

        if item.label_item is not None and item.label_item.suspected_flip and self._is_review_enabled(
            "RG_LABEL_FLIP_SUSPECTED"
        ):
            review.append("RG_LABEL_FLIP_SUSPECTED")
            reasons.append(
                f"Confident Learning suspected label flip: given={item.label_item.given_label!r} -> "
                f"suggested={item.label_item.suggested_label!r} (quality={item.label_item.label_quality_score:.3f})"
            )
            penalty += 0.35

        cp = item.contributor_profile
        if cp is not None and cp.quarantined and self._is_review_enabled(
            "RG_CONTRIBUTOR_QUARANTINED"
        ):
            review.append("RG_CONTRIBUTOR_QUARANTINED")
            reasons.append(
                f"Contributor {cp.contributor_id!r} quarantined: risk_mean={cp.posterior_risk_mean:.3f} "
                f">= threshold {t.contributor_quarantine_threshold:.2f}"
            )
            penalty += 0.40

        score = float(max(0.0, min(1.0, 1.0 - penalty)))
        assessment = AxisAssessment(
            axis="metadata_quality",
            status=_status_from_gates(hard, review),
            score=score,
            triggered_gates=hard + review,
            reasons=reasons,
        )
        return assessment, hard, review, reasons

    def _assess_image_quality(
        self, item: SamplePolicyInput
    ) -> tuple[AxisAssessment, list[str], list[str], list[str]]:
        t = self._policy.thresholds
        hard: list[str] = []
        review: list[str] = []
        reasons: list[str] = []
        penalty = 0.0

        f = item.forensics
        if f is None:
            score = 1.0
        elif f.patch_quality is None:
            score = 0.0
            if self._is_hard_enabled("HG_CONTAINER_DECODE_FAILURE"):
                hard.append("HG_CONTAINER_DECODE_FAILURE")
                reasons.append("No decoded pixels available for image quality inspection")
        else:
            pq = f.patch_quality
            if pq.p90_laplacian_var < t.blur_p90_laplacian_min and self._is_review_enabled(
                "RG_GLOBAL_BLUR"
            ):
                review.append("RG_GLOBAL_BLUR")
                reasons.append(
                    f"p90 patch Laplacian var={pq.p90_laplacian_var:.2f} < min {t.blur_p90_laplacian_min:.2f}"
                )
                penalty += 0.35
            if (
                pq.shadow_clip_fraction > t.max_exposure_clip_fraction
                or pq.highlight_clip_fraction > t.max_exposure_clip_fraction
            ) and self._is_review_enabled("RG_EXPOSURE_CLIPPING"):
                review.append("RG_EXPOSURE_CLIPPING")
                reasons.append(
                    f"Exposure clipping shadow={pq.shadow_clip_fraction:.3f}, highlight={pq.highlight_clip_fraction:.3f} "
                    f"(max {t.max_exposure_clip_fraction:.2f})"
                )
                penalty += 0.30
            if pq.luminance_entropy_bits < t.min_luminance_entropy_bits and self._is_review_enabled(
                "RG_LOW_LUMINANCE_ENTROPY"
            ):
                review.append("RG_LOW_LUMINANCE_ENTROPY")
                reasons.append(
                    f"Luminance entropy={pq.luminance_entropy_bits:.2f} bits < min {t.min_luminance_entropy_bits:.2f}"
                )
                penalty += 0.25
            score = float(max(0.0, min(1.0, 1.0 - penalty)))

        assessment = AxisAssessment(
            axis="image_quality",
            status=_status_from_gates(hard, review),
            score=score,
            triggered_gates=hard + review,
            reasons=reasons,
        )
        return assessment, hard, review, reasons

    def _assess_model_reliability(
        self, model_audit: ModelAuditReport | None
    ) -> tuple[AxisAssessment, list[str], list[str], list[str]]:
        t = self._policy.thresholds
        hard: list[str] = []
        review: list[str] = []
        reasons: list[str] = []
        penalty = 0.0

        if model_audit is not None:
            diff = model_audit.diff_vs_baseline
            if diff is not None:
                if (diff.weights_changed or diff.graph_ast_changed) and self._is_hard_enabled(
                    "HG_MODEL_IDENTITY_DRIFT"
                ):
                    hard.append("HG_MODEL_IDENTITY_DRIFT")
                    reasons.append(f"ONNX identity mismatch vs baseline: {diff.summary}")
                    penalty += 0.90
                if diff.preprocess_changed and self._is_review_enabled("RG_PREPROCESS_SPEC_DRIFT"):
                    review.append("RG_PREPROCESS_SPEC_DRIFT")
                    reasons.append("PreprocessSpec contract drifted from baseline")
                    penalty += 0.30

            if model_audit.canary is not None and not model_audit.canary.passed:
                if self._is_hard_enabled("HG_CANARY_DIVERGENCE"):
                    hard.append("HG_CANARY_DIVERGENCE")
                    reasons.append(
                        f"Canary divergence: max_abs_diff={model_audit.canary.max_abs_logit_diff:.6f} "
                        f"> tolerance {model_audit.canary.tolerance:.6f}"
                    )
                    penalty += 0.90

            if (
                model_audit.calibration is not None
                and model_audit.calibration.ece > t.ece_review_max
                and self._is_review_enabled("RG_POOR_CALIBRATION_ECE")
            ):
                review.append("RG_POOR_CALIBRATION_ECE")
                reasons.append(
                    f"Calibration ECE={model_audit.calibration.ece:.4f} > max {t.ece_review_max:.2f}"
                )
                penalty += 0.25

            if (
                model_audit.perturbation is not None
                and model_audit.perturbation.overall_stability_score < t.stability_review_min
                and self._is_review_enabled("RG_PERTURBATION_INSTABILITY")
            ):
                review.append("RG_PERTURBATION_INSTABILITY")
                reasons.append(
                    f"Perturbation stability={model_audit.perturbation.overall_stability_score:.3f} "
                    f"< min {t.stability_review_min:.2f}"
                )
                penalty += 0.30

            if (
                model_audit.sensitivity is not None
                and model_audit.sensitivity.flagged_suspicious
                and self._is_review_enabled("RG_SENSITIVITY_PROBE_FLAGGED")
            ):
                review.append("RG_SENSITIVITY_PROBE_FLAGGED")
                reasons.append(
                    f"Sensitivity probe suspicious: hijack={model_audit.sensitivity.target_hijack_concentration:.2f}, "
                    f"spectral_z={model_audit.sensitivity.spectral_signature_max_score:.2f}"
                )
                penalty += 0.35

            base_score = model_audit.model_reliability_score
            score = float(max(0.0, min(1.0, min(base_score, 1.0 - penalty))))
        else:
            score = 1.0

        assessment = AxisAssessment(
            axis="model_reliability",
            status=_status_from_gates(hard, review),
            score=score,
            triggered_gates=hard + review,
            reasons=reasons,
        )
        return assessment, hard, review, reasons

    def _assess_provenance(
        self,
        item: SamplePolicyInput,
        bundle_report: BundleVerificationReport | None,
        dag_report: DAGVerificationResult | None,
        ledger_report: LedgerVerificationResult | None,
    ) -> tuple[AxisAssessment, list[str], list[str], list[str]]:
        hard: list[str] = []
        review: list[str] = []
        reasons: list[str] = []
        penalty = 0.0

        if item.forensics and item.forensics.c2pa:
            assertion = item.forensics.c2pa
            reasons.append(f"C2PA {assertion.status}: {assertion.detail}")

        if bundle_report is not None and not bundle_report.verified:
            if self._is_hard_enabled("HG_BUNDLE_TAMPERED"):
                hard.append("HG_BUNDLE_TAMPERED")
                if (
                    item.sample_node_hash is not None
                    and item.sample_node_hash in bundle_report.failed_node_hashes
                ):
                    reasons.append(
                        f"Bundle verification failed at sample node_hash={item.sample_node_hash}"
                    )
                else:
                    reasons.append(
                        f"Bundle verification status={bundle_report.status}: "
                        f"{bundle_report.failures[0].reason if bundle_report.failures else 'integrity check failed'}"
                    )
                penalty += 1.0

        if dag_report is not None and not dag_report.verified:
            if self._is_hard_enabled("HG_DAG_VERIFICATION_FAILED"):
                hard.append("HG_DAG_VERIFICATION_FAILED")
                failed_hashes = [fn.node_hash for fn in dag_report.failed_nodes]
                reasons.append(
                    f"Provenance DAG integrity failed on nodes={failed_hashes[:3]}"
                )
                penalty += 1.0

        if ledger_report is not None and not ledger_report.verified:
            if self._is_hard_enabled("HG_LEDGER_CHAIN_BROKEN"):
                hard.append("HG_LEDGER_CHAIN_BROKEN")
                reasons.append(
                    f"SQLite WAL custody ledger broken at seq={ledger_report.failed_seqs}"
                )
                penalty += 1.0

        score = float(max(0.0, min(1.0, 1.0 - penalty)))
        assessment = AxisAssessment(
            axis="provenance",
            status=_status_from_gates(hard, review),
            score=score,
            triggered_gates=hard + review,
            reasons=reasons,
        )
        return assessment, hard, review, reasons

    def evaluate_sample(
        self,
        item: SamplePolicyInput,
        *,
        shift_report: ShiftReport | None = None,
        model_audit: ModelAuditReport | None = None,
        bundle_report: BundleVerificationReport | None = None,
        dag_report: DAGVerificationResult | None = None,
        ledger_report: LedgerVerificationResult | None = None,
    ) -> tuple[EvidenceConfidenceMap, list[str]]:
        """Evaluate a single sample across all 5 independent axes and emit policy decision."""
        a_data, h1, r1, exp1 = self._assess_data_integrity(item, shift_report)
        a_meta, h2, r2, exp2 = self._assess_metadata_quality(item)
        a_img, h3, r3, exp3 = self._assess_image_quality(item)
        a_mod, h4, r4, exp4 = self._assess_model_reliability(model_audit)
        a_prov, h5, r5, exp5 = self._assess_provenance(
            item, bundle_report, dag_report, ledger_report
        )

        hard_failures = list(dict.fromkeys(h1 + h2 + h3 + h4 + h5))
        review_triggers = list(dict.fromkeys(r1 + r2 + r3 + r4 + r5))
        explanations = exp1 + exp2 + exp3 + exp4 + exp5

        decision: AuditDecision
        if hard_failures:
            decision = "INSUFFICIENT_EVIDENCE"
        elif review_triggers:
            decision = "MANUAL_REVIEW_REQUIRED"
        else:
            decision = "VERIFIED_FOR_REVIEW"

        axes: dict[str, AxisAssessment] = {
            "data_integrity": a_data,
            "metadata_quality": a_meta,
            "image_quality": a_img,
            "model_reliability": a_mod,
            "provenance": a_prov,
        }
        conf_map = EvidenceConfidenceMap(
            sample_id=item.sample_id,
            contributor_id=item.contributor_id,
            decision=decision,
            audit_status_notice=self._policy.audit_status_notice,
            policy_version=self._policy.policy_version,
            policy_digest=self._policy_digest,
            axes=axes,
            hard_gate_failures=hard_failures,
            review_triggers=review_triggers,
        )
        return conf_map, explanations

    def evaluate_mission(
        self,
        samples: Sequence[SamplePolicyInput],
        *,
        shift_report: ShiftReport | None = None,
        model_audit: ModelAuditReport | None = None,
        bundle_report: BundleVerificationReport | None = None,
        dag_report: DAGVerificationResult | None = None,
        ledger_report: LedgerVerificationResult | None = None,
        checks_executed: Sequence[str] | None = None,
    ) -> MissionPolicyReport:
        """Evaluate an entire mission batch and build sorted triage queue and scope ledger."""
        t = self._policy.thresholds
        sample_maps: list[EvidenceConfidenceMap] = []
        raw_triage: list[tuple[float, str, EvidenceConfidenceMap, float, float, float, list[str]]] = []

        for item in samples:
            conf_map, explanations = self.evaluate_sample(
                item,
                shift_report=shift_report,
                model_audit=model_audit,
                bundle_report=bundle_report,
                dag_report=dag_report,
                ledger_report=ledger_report,
            )
            sample_maps.append(conf_map)

            norm_entropy = _normalized_entropy(item.predicted_probs)
            ood_val = item.ood.combined_ood_score if item.ood is not None else 0.0
            ood_norm = min(1.0, ood_val / max(t.ood_hard_score, 1e-6))
            forensic_risk = (
                item.forensics.risk_summary.overall_risk_score
                if item.forensics is not None
                else 0.0
            )
            contrib_risk = (
                item.contributor_profile.posterior_risk_mean
                if item.contributor_profile is not None
                else 0.0
            )

            decision_offset = (
                1.0
                if conf_map.decision == "INSUFFICIENT_EVIDENCE"
                else (0.45 if conf_map.decision == "MANUAL_REVIEW_REQUIRED" else 0.0)
            )
            priority = (
                decision_offset
                + t.triage_weight_entropy * norm_entropy
                + t.triage_weight_ood * ood_norm
                + t.triage_weight_forensic * forensic_risk
                + t.triage_weight_contributor * contrib_risk
            )

            raw_triage.append(
                (
                    round(float(priority), 6),
                    item.sample_id,
                    conf_map,
                    norm_entropy,
                    ood_val,
                    contrib_risk,
                    explanations or ["All 5 evidence axes within policy thresholds"],
                )
            )

        raw_triage.sort(key=lambda entry: (-entry[0], entry[1]))
        triage_queue: list[TriageQueueItem] = [
            TriageQueueItem(
                rank=rank_idx,
                sample_id=conf_map.sample_id,
                contributor_id=conf_map.contributor_id,
                decision=conf_map.decision,
                triage_priority_score=prio,
                predictive_entropy=ent,
                ood_score=ood_v,
                contributor_risk_posterior=c_risk,
                explanations=exps,
            )
            for rank_idx, (prio, _, conf_map, ent, ood_v, c_risk, exps) in enumerate(
                raw_triage, start=1
            )
        ]

        decision_counts: dict[str, int] = {
            "VERIFIED_FOR_REVIEW": sum(
                1 for m in sample_maps if m.decision == "VERIFIED_FOR_REVIEW"
            ),
            "MANUAL_REVIEW_REQUIRED": sum(
                1 for m in sample_maps if m.decision == "MANUAL_REVIEW_REQUIRED"
            ),
            "INSUFFICIENT_EVIDENCE": sum(
                1 for m in sample_maps if m.decision == "INSUFFICIENT_EVIDENCE"
            ),
        }

        axis_names: tuple[AxisName, ...] = (
            "data_integrity",
            "metadata_quality",
            "image_quality",
            "model_reliability",
            "provenance",
        )
        axis_summary: dict[str, dict[str, Any]] = {}
        for ax in axis_names:
            statuses = [m.axes[ax].status for m in sample_maps]
            scores = [m.axes[ax].score for m in sample_maps]
            axis_summary[ax] = {
                "pass_count": sum(1 for s in statuses if s == "PASS"),
                "review_count": sum(1 for s in statuses if s == "REVIEW"),
                "fail_count": sum(1 for s in statuses if s == "FAIL"),
                "mean_diagnostic_score": round(
                    sum(scores) / len(scores), 6
                )
                if scores
                else 1.0,
            }

        quarantined = sorted(
            {
                item.contributor_id
                for item in samples
                if item.contributor_profile is not None and item.contributor_profile.quarantined
            }
        )

        default_checks = [
            "Container decode & JPEG EOI/DQT forensic checks",
            "Spatial ELA & SRM noise residual inspection",
            "UAV-aware p90 patch sharpness & exposure analysis",
            "BK-Tree 64-bit pHash/dHash near-duplicate lookup",
            "UAV flight trajectory & Haversine kinematic plausibility",
            "Ledoit-Wolf Mahalanobis + k-NN cosine OOD & MMD/PSI shift",
            "Confident Learning label integrity & Beta-Binomial trust",
            "ONNX AST/subgraph identity, canary, calibration, perturbation & sensitivity probe",
            "Ed25519 Provenance DAG, RFC 6962 Merkle tree, & SQLite WAL custody ledger",
        ]
        scope_ledger = AssuranceScopeLedger(
            policy_version=self._policy.policy_version,
            policy_digest=self._policy_digest,
            checks_executed=list(checks_executed) if checks_executed is not None else default_checks,
            active_thresholds_summary=self._policy.thresholds.model_dump(mode="json"),
            known_limitations=list(self._policy.known_limitations),
        )

        return MissionPolicyReport(
            policy_version=self._policy.policy_version,
            policy_digest=self._policy_digest,
            audit_status_notice=self._policy.audit_status_notice,
            total_samples=len(sample_maps),
            decision_counts=decision_counts,
            axis_summary=axis_summary,
            sample_maps=sample_maps,
            triage_queue=triage_queue,
            quarantined_contributors=quarantined,
            scope_ledger=scope_ledger,
        )
