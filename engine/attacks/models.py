from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from engine.crypto.bundle import BundleVerificationReport
from engine.dataset.models import DatasetAuditReport
from engine.forensics.models import DroneTelemetryFrame, ImageForensicsReport
from engine.model_audit.models import ModelAuditReport
from engine.policy.models import MissionPolicyReport

AttackName = Literal[
    "splice",
    "trailing_bytes",
    "telemetry_spoof",
    "near_dup_flood",
    "ood_injection",
    "label_flip",
    "silent_model_swap",
    "post_hoc_report_tamper",
    "telemetry_hash_tamper",
]


class ConfusionMatrix(BaseModel):
    """Counts and derived rates for one decision rule and one population."""

    true_positives: int
    false_positives: int
    false_negatives: int
    true_negatives: int
    precision: float | None
    recall: float | None
    f1: float | None


class IntegrityCheckResult(BaseModel):
    signal: str
    injected_rejections: int
    injected_total: int
    clean_rejections: int
    clean_total: int


class AttackScenarioResult(BaseModel):
    """Attributable detections and policy decisions for one synthetic scenario."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    attack_name: str
    target_layer: str
    detector_signals: list[str] = Field(default_factory=list)
    detector: ConfusionMatrix | None = None
    policy_escalation: ConfusionMatrix | None = None
    integrity_check: IntegrityCheckResult | None = None
    batch_shift_detected: bool | None = None
    latency_ms: float = Field(ge=0.0)


class StageLatencyMetrics(BaseModel):
    """Latency percentiles (ms) for an AerialProof pipeline stage."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    stage_name: str
    p50_ms: float = Field(ge=0.0)
    p95_ms: float = Field(ge=0.0)
    mean_ms: float = Field(ge=0.0)


class BenchmarkReport(BaseModel):
    """Synthetic benchmark results with separate scoring populations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scoring_version: Literal[2] = 2
    seed: int
    total_samples: int
    clean_water_escalations: int
    clean_water_total: int
    clean_batch_shift_detected: bool
    deterministic_checks: list[AttackScenarioResult]
    statistical_detection: list[AttackScenarioResult]
    scenarios: list[AttackScenarioResult]
    stage_latencies: list[StageLatencyMetrics]
    markdown_table: str


class SampleVisualMaps(BaseModel):
    """Base64-encoded PNG/JPEG overlays for RGB, ELA heatmap, SRM residual, and optional thumbnail."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rgb_b64: str
    ela_b64: str
    srm_b64: str
    thumbnail_b64: str | None = Field(default=None, exclude=True)


class MissionSampleArtifact(BaseModel):
    """Complete per-sample evidence package produced by `MissionRunner`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sample_id: str
    contributor_id: str
    uav_id: str
    label: str | None = None
    predicted_label: str
    predicted_probs: list[float]
    is_clean_water: bool = False
    is_attacked: bool = False
    attack_tag: str | None = None
    source_file_sha256: str | None = None
    telemetry: DroneTelemetryFrame
    forensics: ImageForensicsReport
    visuals: SampleVisualMaps
    lineage_node_hashes: list[str] = Field(default_factory=list)
    raw_artifact_node_hash: str
    inference_node_hash: str


class MissionRunArtifact(BaseModel):
    """Complete end-to-end 6-stage mission artifact spanning Milestones 1-5."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mission_id: str
    mission_name: str
    seed: int
    enabled_attacks: list[str]
    samples: list[MissionSampleArtifact]
    dataset_audit: DatasetAuditReport
    model_audit: ModelAuditReport
    policy_report: MissionPolicyReport
    bundle_verification: BundleVerificationReport
    ledger_verified: bool
    ledger_event_count: int
    dag_nodes: list[dict[str, Any]]
    dag_edges: list[dict[str, str]]
    public_key_pem: str
    bundle_path: str
    ledger_db_path: str
    stage_timings_ms: dict[str, float]
