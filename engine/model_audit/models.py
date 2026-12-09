from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PreprocessSpec(BaseModel):
    """Canonical preprocessing contract bound cryptographically into `composite_model_id`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    input_name: str
    target_width: int = Field(gt=0)
    target_height: int = Field(gt=0)
    channel_order: Literal["RGB", "BGR"] = "RGB"
    mean: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    std: list[float] = Field(default_factory=lambda: [1.0, 1.0, 1.0])
    interpolation: Literal["bilinear", "bicubic", "nearest"] = "bilinear"
    scale_factor: float = 1.0 / 255.0
    layout: Literal["NCHW", "NHWC"] = "NCHW"

    @field_validator("mean")
    @classmethod
    def _validate_mean(cls, values: list[float]) -> list[float]:
        if len(values) != 3 or not all(math.isfinite(v) for v in values):
            raise ValueError("mean must contain exactly 3 finite floats")
        return values

    @field_validator("std")
    @classmethod
    def _validate_std(cls, values: list[float]) -> list[float]:
        if len(values) != 3 or not all(math.isfinite(v) and v > 0.0 for v in values):
            raise ValueError("std must contain exactly 3 positive finite floats")
        return values

    @field_validator("scale_factor")
    @classmethod
    def _validate_scale(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0.0:
            raise ValueError(f"scale_factor must be positive and finite, got {value}")
        return value


class TensorSpec(BaseModel):
    """ONNX input/output tensor type and symbolic/concrete shape descriptor."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    elem_type: int
    shape: list[int | str]


class ModelIdentityReport(BaseModel):
    """Cryptographic ONNX AST, nested subgraph, weight tensor, and preprocess identity."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    file_sha256: str
    file_blake3: str
    ir_version: int
    opset_imports: dict[str, int]
    producer_name: str
    graph_ast_digest: str
    weights_merkle_or_digest: str
    initializer_digests: dict[str, str]
    initializer_shapes: dict[str, list[int]]
    initializer_dtypes: dict[str, int]
    op_histogram: dict[str, int]
    node_count: int
    parameter_count: int
    inputs: list[TensorSpec]
    outputs: list[TensorSpec]
    preprocess_digest: str
    composite_model_id: str


class ModelDiffReport(BaseModel):
    """Structural and parameter comparison between baseline and candidate ONNX identities."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    identical: bool
    file_hash_changed: bool
    graph_ast_changed: bool
    weights_changed: bool
    preprocess_changed: bool
    opset_changed: bool
    changed_initializers: list[str]
    added_initializers: list[str]
    removed_initializers: list[str]
    shape_or_dtype_changed_initializers: list[str]
    op_histogram_delta: dict[str, int]
    summary: str


class CanaryBaseline(BaseModel):
    """Golden canary lockfile metadata capturing reference model response fingerprint."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    canary_set_digest: str
    composite_model_id: str | None = None
    preprocess_digest: str
    sample_count: int
    output_shape: list[int]
    output_sha256: str


class CanaryReport(BaseModel):
    """Deterministic canary inference drift verification report."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    canary_set_digest: str
    passed: bool
    max_abs_logit_diff: float
    mean_abs_logit_diff: float
    cosine_similarity_min: float
    tolerance: float
    per_canary_max_diff: list[float]
    top1_agreement_rate: float


class CalibrationReport(BaseModel):
    """Confidence calibration, sharpness, and post-hoc temperature scaling metrics."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ece: float
    ace: float
    brier_score: float
    nll_before: float
    nll_after: float | None
    optimal_temperature: float | None
    ece_after_scaling: float | None
    bin_accuracies: list[float]
    bin_confidences: list[float]
    bin_counts: list[int]
    overconfidence_gap: float


class PerturbationConditionResult(BaseModel):
    """Stability metrics under a single UAV degradation condition and severity tier."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    condition_name: str
    severity_level: int
    severity_param: str
    flip_rate: float
    mean_jsd: float
    p95_jsd: float
    max_jsd: float
    mean_confidence_drop: float
    mean_iou: float | None = None
    stability_score: float


class PerturbationReport(BaseModel):
    """Multi-severity UAV degradation stress-test summary across all conditions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    overall_stability_score: float
    auc_stability: float
    worst_condition: str
    max_flip_rate: float
    max_jsd: float
    conditions: list[PerturbationConditionResult]


class PatchSensitivityProbe(BaseModel):
    """Empirical localized patch-sensitivity and spectral representation diagnostics."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    patch_positions_tested: int
    patch_max_logit_shift: float
    patch_mean_logit_shift: float
    patch_max_flip_rate: float
    target_hijack_concentration: float
    spectral_signature_max_score: float
    activation_bimodality_score: float
    anomalous_sample_indices: list[int]
    flagged_suspicious: bool
    caveat: str


class ModelSplitCounts(BaseModel):
    source_count: int
    sample_count: int
    sources_by_class: dict[str, int]


class ModelEvaluationPopulation(BaseModel):
    splits: dict[str, ModelSplitCounts]
    unavailable_reason: str | None = None
    stress_population: Literal["held_out", "in_sample", "synthetic"]


class ModelAuditReport(BaseModel):
    """Unified Milestone 4 ONNX model verification and stress-testing report."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    identity: ModelIdentityReport
    diff_vs_baseline: ModelDiffReport | None = None
    canary: CanaryReport | None = None
    calibration: CalibrationReport | None = None
    evaluation_population: ModelEvaluationPopulation | None = None
    perturbation: PerturbationReport | None = None
    sensitivity: PatchSensitivityProbe | None = None
    model_reliability_score: float = Field(ge=0.0, le=1.0)
    flags: list[str] = Field(default_factory=list)
