from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Literal

import numpy as np
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field


class DatasetSample(BaseModel):
    """Dataset specimen with image source, contributor attribution, and optional label."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    sample_id: str
    contributor_id: str
    uav_id: str
    split: str = "train"
    image_path: Path | None = None
    image_bytes: bytes | None = Field(default=None, exclude=True, repr=False)
    image_rgb: np.ndarray | None = Field(default=None, exclude=True, repr=False)
    label: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    def load_rgb(self) -> np.ndarray:
        """Decode or validate sample image as `(H, W, 3)` uint8 RGB array."""
        if self.image_rgb is not None:
            arr = self.image_rgb
            if arr.ndim != 3 or arr.shape[2] != 3:
                raise ValueError(
                    f"Sample {self.sample_id!r} image_rgb must be (H, W, 3), got {arr.shape}"
                )
            if arr.dtype != np.uint8:
                return np.clip(arr, 0, 255).astype(np.uint8)
            return arr
        if self.image_bytes is not None:
            with Image.open(io.BytesIO(self.image_bytes)) as img:
                return np.asarray(img.convert("RGB"), dtype=np.uint8)
        if self.image_path is not None:
            with Image.open(self.image_path) as img:
                return np.asarray(img.convert("RGB"), dtype=np.uint8)
        raise ValueError(
            f"DatasetSample {self.sample_id!r} provides no image_rgb, image_bytes, or image_path"
        )


class SampleOODScore(BaseModel):
    """Per-sample Mahalanobis + k-NN cosine out-of-distribution score."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sample_id: str
    contributor_id: str
    mahalanobis_distance: float
    knn_cosine_distance: float
    combined_ood_score: float
    is_ood: bool
    nearest_class: str | None = None


class ShiftReport(BaseModel):
    """Dataset-level RBF MMD² + permutation p-value + PSI distribution shift report."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mmd_squared: float
    permutation_p_value: float
    psi_scores: dict[str, float]
    max_psi: float
    shift_detected: bool
    bandwidth_gamma: float
    n_reference: int
    n_candidate: int


class LabelAuditItem(BaseModel):
    """Per-sample Confident Learning label integrity result."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sample_id: str
    contributor_id: str
    given_label: str
    suggested_label: str
    label_quality_score: float = Field(ge=0.0, le=1.0)
    suspected_flip: bool
    confident_joint: list[list[float]]


class LabelAuditSummary(BaseModel):
    """Dataset-level Confident Learning summary metrics and per-sample items."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    class_names: list[str]
    class_thresholds: dict[str, float]
    confident_joint: list[list[float]]
    confident_joint_counts: list[list[int]]
    class_imbalance_entropy_bits: float
    estimated_label_noise_rate: float = Field(ge=0.0, le=1.0)
    suspected_flip_count: int
    items: list[LabelAuditItem]


class ContributorTrustProfile(BaseModel):
    """Conjugate Beta-Binomial contributor risk posterior and quarantine status."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    contributor_id: str
    alpha: float
    beta: float
    posterior_risk_mean: float = Field(gt=0.0, lt=1.0)
    posterior_variance: float = Field(gt=0.0)
    total_samples: int = Field(ge=0)
    flagged_samples: int = Field(ge=0)
    quarantined: bool


class DatasetAuditReport(BaseModel):
    """Unified Milestone 3 dataset, OOD, distribution shift, label, and trust audit report."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    total_reference_samples: int
    total_candidate_samples: int
    ood_scores: list[SampleOODScore]
    ood_count: int
    ood_rate: float = Field(ge=0.0, le=1.0)
    shift_report: ShiftReport
    label_audit: LabelAuditSummary | None = None
    contributor_profiles: list[ContributorTrustProfile]
    quarantined_contributors: list[str] = Field(default_factory=list)
    overall_verdict: Literal["PASS", "WARN", "FAIL"]
    summary_flags: list[str] = Field(default_factory=list)
