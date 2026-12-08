from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

AuditDecision = Literal[
    "VERIFIED_FOR_REVIEW",
    "MANUAL_REVIEW_REQUIRED",
    "INSUFFICIENT_EVIDENCE",
]
AxisName = Literal[
    "data_integrity",
    "metadata_quality",
    "image_quality",
    "model_reliability",
    "provenance",
]
AxisStatus = Literal["PASS", "REVIEW", "FAIL"]


class AxisAssessment(BaseModel):
    """Per-axis diagnostic status and triggered gates (never collapsed across axes)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    axis: AxisName
    status: AxisStatus
    score: float = Field(ge=0.0, le=1.0)
    triggered_gates: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class PolicyThresholds(BaseModel):
    """Declarative numeric thresholds governing hard gates, review gates, and triage weights."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Data Integrity & Spatial Forensics
    ela_ratio_review: float = Field(default=4.0, gt=1.0)
    srm_ratio_review: float = Field(default=6.0, gt=1.0)
    srm_kurtosis_review: float = Field(default=12.0, gt=0.0)
    ood_review_score: float = Field(default=2.5, gt=0.0)
    ood_hard_score: float = Field(default=12.0, gt=0.0)
    psi_shift_review: float = Field(default=0.25, gt=0.0)

    # Image Quality
    blur_p90_laplacian_min: float = Field(default=50.0, ge=0.0)
    max_exposure_clip_fraction: float = Field(default=0.25, ge=0.0, le=1.0)
    min_luminance_entropy_bits: float = Field(default=2.0, ge=0.0, le=8.0)

    # Metadata & Kinematics
    max_horiz_speed_mps: float = Field(default=35.0, gt=0.0)
    max_vert_speed_mps: float = Field(default=15.0, gt=0.0)
    max_jump_meters: float = Field(default=2500.0, gt=0.0)
    label_quality_review_min: float = Field(default=0.35, ge=0.0, le=1.0)
    contributor_quarantine_threshold: float = Field(default=0.35, gt=0.0, lt=1.0)

    # Model Reliability
    canary_tolerance: float = Field(default=1e-4, ge=0.0)
    ece_review_max: float = Field(default=0.10, ge=0.0, le=1.0)
    stability_review_min: float = Field(default=0.70, ge=0.0, le=1.0)
    patch_flip_rate_review: float = Field(default=0.35, ge=0.0, le=1.0)
    target_hijack_review: float = Field(default=0.75, ge=0.0, le=1.0)
    spectral_outlier_review: float = Field(default=4.0, gt=0.0)

    # Triage Ranking Weights
    triage_weight_entropy: float = Field(default=0.20, ge=0.0)
    triage_weight_ood: float = Field(default=0.30, ge=0.0)
    triage_weight_forensic: float = Field(default=0.30, ge=0.0)
    triage_weight_contributor: float = Field(default=0.20, ge=0.0)


class PolicyConfig(BaseModel):
    """Versioned YAML policy configuration for AerialProof 5-axis gating."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_version: str
    policy_name: str
    audit_status_notice: str
    thresholds: PolicyThresholds = Field(default_factory=PolicyThresholds)
    hard_gates: list[str]
    review_gates: list[str]
    known_limitations: list[str]


class EvidenceConfidenceMap(BaseModel):
    """Per-sample 5-axis evidence assurance map and deterministic policy decision."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sample_id: str
    contributor_id: str
    decision: AuditDecision
    audit_status_notice: str
    policy_version: str
    policy_digest: str
    axes: dict[str, AxisAssessment]
    hard_gate_failures: list[str] = Field(default_factory=list)
    review_triggers: list[str] = Field(default_factory=list)


class TriageQueueItem(BaseModel):
    """Prioritized analyst triage entry citing exact quantitative threshold violations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rank: int = Field(ge=1)
    sample_id: str
    contributor_id: str
    decision: AuditDecision
    triage_priority_score: float = Field(ge=0.0)
    predictive_entropy: float = Field(ge=0.0)
    ood_score: float = Field(ge=0.0)
    contributor_risk_posterior: float = Field(ge=0.0, le=1.0)
    explanations: list[str] = Field(default_factory=list)


class AssuranceScopeLedger(BaseModel):
    """Explicit disclosure of executed checks, active thresholds, and known blind spots."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_version: str
    policy_digest: str
    checks_executed: list[str]
    active_thresholds_summary: dict[str, Any]
    known_limitations: list[str]


class MissionPolicyReport(BaseModel):
    """Mission-level 5-axis policy evaluation, triage queue, and scope ledger."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_version: str
    policy_digest: str
    audit_status_notice: str
    total_samples: int
    decision_counts: dict[str, int]
    axis_summary: dict[str, dict[str, Any]]
    sample_maps: list[EvidenceConfidenceMap]
    triage_queue: list[TriageQueueItem]
    quarantined_contributors: list[str]
    scope_ledger: AssuranceScopeLedger
