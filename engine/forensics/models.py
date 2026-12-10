from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

import numpy as np
from engine.forensics.c2pa_ingest import C2PAAssertion
from pydantic import BaseModel, ConfigDict, Field


class FlagSeverity(StrEnum):
    """Severity level for an image or kinematic forensic finding."""

    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


SRM_ADVISORY_CODES = frozenset({"SRM_NOISE_INCONSISTENCY", "SRM_KURTOSIS_ANOMALY"})


class ForensicFlag(BaseModel):
    """Structured forensic finding with quantitative evidence metrics."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    severity: FlagSeverity
    layer: Literal["container", "spatial", "quality", "perceptual", "kinematics"]
    message: str
    metrics: dict[str, float | int | str | bool] = Field(default_factory=dict)


class DroneTelemetryFrame(BaseModel):
    """UAV platform and sensor telemetry associated with an image frame."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    frame_id: str
    uav_id: str
    contributor_id: str
    timestamp_utc: str
    lat: float
    lon: float
    alt_m: float
    gimbal_pitch_deg: float
    gimbal_yaw_deg: float
    gimbal_roll_deg: float
    iso: int
    shutter_s: float
    exif_xmp: dict[str, Any] | None = None


class QuantizationTableInfo(BaseModel):
    """Parsed JPEG Define Quantization Table (DQT) profile."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    table_id: int
    precision_bits: int
    values: list[int]
    estimated_quality: float
    matches_standard_ijg: bool
    max_abs_diff_from_standard: int
    nearest_table: str | None = None
    distance: float | None = None
    exact_match: bool | None = None


class ContainerAnalysisResult(BaseModel):
    """Container, byte-stream decode, JPEG marker/DQT, and metadata consistency metrics."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    decode_ok: bool
    format_detected: str | None = None
    width: int | None = None
    height: int | None = None
    channels: int | None = None
    byte_size: int
    is_jpeg: bool = False
    truncated: bool = False
    jpeg_markers_found: list[str] = Field(default_factory=list)
    eoi_offset: int | None = None
    trailing_bytes_count: int = 0
    dqt_tables: list[QuantizationTableInfo] = Field(default_factory=list)
    dqt_anomaly: bool = False
    aspect_ratio: float | None = None
    metadata_dimension_mismatch: bool = False
    flags: list[ForensicFlag] = Field(default_factory=list)


class ELAResult(BaseModel):
    """Error Level Analysis metrics and normalized `[0, 1]` float32 spatial error map."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    quality: int
    grid_size: int
    mean_error: float
    max_error: float
    cell_means: list[list[float]]
    cell_maxes: list[list[float]]
    ela_block_max_to_median_ratio: float
    ela_cell_mean_max_to_median_ratio: float
    ela_map: np.ndarray | None = Field(default=None, exclude=True, repr=False)


class SRMNoiseResult(BaseModel):
    """SRM high-pass noise residual statistics across spatial blocks."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    block_size: int
    global_noise_std: float
    block_noise_stds: list[float]
    min_block_noise_std: float
    max_block_noise_std: float
    median_block_noise_std: float
    noise_inconsistency_ratio: float
    residual_excess_kurtosis: float


class SpatialTamperingResult(BaseModel):
    """Combined spatial manipulation metrics (ELA + SRM residuals)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ela: ELAResult
    srm: SRMNoiseResult
    anomaly_score: float = Field(ge=0.0, le=1.0)
    flags: list[ForensicFlag] = Field(default_factory=list)


class PatchQualityMetrics(BaseModel):
    """Sharpness and spectral metrics for a single spatial patch."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    row: int
    col: int
    laplacian_var: float
    tenengrad_energy: float
    fft_high_freq_ratio: float


class PatchQualityResult(BaseModel):
    """UAV-aware patch-wise sharpness, spectral content, and exposure distribution."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    grid_size: int
    mean_laplacian_var: float
    p90_laplacian_var: float
    mean_tenengrad_energy: float
    p90_tenengrad_energy: float
    mean_fft_high_freq_ratio: float
    p90_fft_high_freq_ratio: float
    shadow_clip_fraction: float
    highlight_clip_fraction: float
    luminance_entropy_bits: float
    patches: list[PatchQualityMetrics] = Field(default_factory=list)
    flags: list[ForensicFlag] = Field(default_factory=list)


class PerceptualMatch(BaseModel):
    """Near-duplicate candidate match returned from BK-Tree lookup."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    item_id: str
    hash_hex: str
    distance: int
    hash_type: Literal["dhash", "phash"]


class PerceptualHashResult(BaseModel):
    """64-bit dHash/pHash fingerprints and BK-Tree near-duplicate matches."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Preserve the full 64-bit value across JavaScript JSON parsers.
    dhash: str
    dhash_hex: str
    phash: str
    phash_hex: str
    near_duplicates: list[PerceptualMatch] = Field(default_factory=list)
    flags: list[ForensicFlag] = Field(default_factory=list)


class KinematicTransition(BaseModel):
    """Kinematic plausibility assessment between two consecutive UAV telemetry frames."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    uav_id: str
    from_frame_id: str
    to_frame_id: str
    dt_seconds: float
    distance_meters: float
    altitude_delta_meters: float
    horiz_speed_mps: float | None = None
    vert_speed_mps: float | None = None
    plausible: bool
    violation_reasons: list[str] = Field(default_factory=list)


class KinematicsAuditResult(BaseModel):
    """Aggregate UAV telemetry bounds and trajectory kinematic audit result."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    valid: bool
    frames_checked: int
    transitions_checked: int
    max_observed_horiz_speed_mps: float = 0.0
    max_observed_vert_speed_mps: float = 0.0
    max_observed_jump_meters: float = 0.0
    transitions: list[KinematicTransition] = Field(default_factory=list)
    flags: list[ForensicFlag] = Field(default_factory=list)


class RiskSummary(BaseModel):
    """Overall deterministic forensic risk summary."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    overall_risk_score: float = Field(ge=0.0, le=1.0)
    verdict: Literal["PASS", "WARN", "FAIL"]
    critical_flag_count: int
    warning_flag_count: int
    info_flag_count: int


class ImageForensicsReport(BaseModel):
    """Unified Milestone 2 forensic inspection report for an evidence frame."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    c2pa: C2PAAssertion | None = None

    frame_id: str | None = None
    container: ContainerAnalysisResult
    spatial_tampering: SpatialTamperingResult | None = None
    patch_quality: PatchQualityResult | None = None
    perceptual_hashes: PerceptualHashResult | None = None
    kinematics: KinematicsAuditResult | None = None
    risk_summary: RiskSummary
    flags: list[ForensicFlag] = Field(default_factory=list)
