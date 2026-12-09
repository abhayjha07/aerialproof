from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from engine.attacks.models import (
    BenchmarkReport,
    MissionSampleArtifact,
    SampleVisualMaps,
)
from engine.crypto.bundle import BundleVerificationReport
from engine.dataset.models import DatasetAuditReport, LabelAuditItem, SampleOODScore
from engine.forensics.models import DroneTelemetryFrame, ImageForensicsReport
from engine.model_audit.models import ModelAuditReport, ModelIdentityReport
from engine.policy.models import EvidenceConfidenceMap, MissionPolicyReport, PolicyConfig

TamperType = Literal[
    "flip_raw_byte",
    "mutate_confidence",
    "swap_model_hash",
    "alter_timestamp",
]


class RunDemoMissionRequest(BaseModel):
    """Request payload for running a live 6-stage demonstration mission."""

    model_config = ConfigDict(extra="forbid")

    seed: int = 42
    enabled_attacks: list[str] = Field(default_factory=list)
    mission_name: str = "floodnet-uav-demo"


class TamperSimulationRequest(BaseModel):
    """Request payload for non-destructive `.aproof` bundle tamper simulation."""

    model_config = ConfigDict(extra="forbid")

    tamper_type: TamperType
    target_node_hash: str | None = None


class TimestampVerificationCapability(BaseModel):
    """Timestamp runtime readiness and operator-supplied trust are separate."""

    runtime_available: bool
    trusted_ca_configured: bool


class HealthResponse(BaseModel):
    """API health and active policy summary."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: str
    engine_pure_python: bool
    policy_version: str
    policy_digest: str
    mission_count: int
    timestamp_verification: TimestampVerificationCapability


class PolicyResponse(BaseModel):
    """Active PolicyConfig and its canonical RFC 8785 digest."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy: PolicyConfig
    policy_digest: str


class MissionSummary(BaseModel):
    """Compact mission summary for listings and creation responses."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mission_id: str
    mission_name: str
    seed: int
    enabled_attacks: list[str]
    total_samples: int
    decision_counts: dict[str, int]
    bundle_status: str
    ledger_verified: bool
    quarantined_contributors: list[str]
    model_reliability_score: float


class MissionSampleOverview(BaseModel):
    """Lightweight per-sample row for mission overview tables."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sample_id: str
    contributor_id: str
    uav_id: str
    label: str | None = None
    predicted_label: str
    predicted_probs: list[float]
    is_attacked: bool
    attack_tag: str | None = None
    decision: str
    thumbnail_rgb_b64: str


class MissionDetailResponse(BaseModel):
    """Full mission assurance summary including 5-axis maps, triage queue, and dataset audit."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mission_id: str
    mission_name: str
    seed: int
    enabled_attacks: list[str]
    policy_report: MissionPolicyReport
    dataset_audit: DatasetAuditReport
    bundle_verification: BundleVerificationReport
    ledger_verified: bool
    ledger_event_count: int
    stage_timings_ms: dict[str, float]
    samples_overview: list[MissionSampleOverview]


class SampleDetailResponse(BaseModel):
    """Detailed single-sample forensic, OOD, label, visual heatmap, and lineage response."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mission_id: str
    sample_id: str
    contributor_id: str
    uav_id: str
    label: str | None = None
    predicted_label: str
    predicted_probs: list[float]
    is_attacked: bool
    attack_tag: str | None = None
    telemetry: DroneTelemetryFrame
    forensics: ImageForensicsReport
    visuals: SampleVisualMaps
    ood_score: SampleOODScore | None = None
    label_audit_item: LabelAuditItem | None = None
    confidence_map: EvidenceConfidenceMap
    lineage_nodes: list[dict[str, Any]]


class DAGResponse(BaseModel):
    """Provenance DAG topology, verification status, Merkle proofs, and Ed25519 public key PEM."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mission_id: str
    nodes: list[dict[str, Any]]
    edges: list[dict[str, str]]
    merkle_proofs: list[dict[str, Any]] = Field(default_factory=list)
    bundle_verification: BundleVerificationReport
    ledger_verified: bool
    ledger_event_count: int
    public_key_pem: str
    key_manifest: dict[str, Any]
    signed_tree_heads: list[dict[str, Any]]
    consistency_proofs: list[list[str]]
    custody_tree_heads: list[dict[str, Any]]
    custody_leaf_hashes: list[str]


class TamperSimulationResponse(BaseModel):
    """Before/after verification comparison for a simulated `.aproof` tamper attack."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mission_id: str
    tamper_type: TamperType
    target_node_hash: str | None = None
    mutation_description: str
    before_report: BundleVerificationReport
    after_report: BundleVerificationReport
    diff_summary: dict[str, Any]


class BenchmarkResponse(BaseModel):
    """Wrapper response for separated deterministic and statistical benchmark suites."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report: BenchmarkReport




class ForensicsUploadResponse(BaseModel):
    """In-memory image inspection result returned by the local Python engine."""

    engine_source: Literal["local_python_fastapi"]
    filename: str
    format: str
    sha256: str
    width: int
    height: int
    rgb_data_url: str
    ela_data_url: str
    srm_data_url: str
    ela_label: str
    ela_block_max_to_median_ratio: float
    srm_noise_inconsistency_ratio: float
    container: dict[str, Any]
    forensics: ImageForensicsReport
    exif: dict[str, Any] | None
    exif_status: Literal["present", "absent", "unreadable"]
    patch_sharpness: dict[str, float]
    limitations: list[str]


class BundleUploadResponse(BaseModel):
    """Local upload verification with the structured bundle report and parsed DAG nodes."""

    report: BundleVerificationReport
    nodes: list[dict[str, Any]]


class ModelAuditUploadResponse(BaseModel):
    """Structural identity of a safely parsed, self-contained ONNX model."""

    identity: ModelIdentityReport
    limitations: list[str]
