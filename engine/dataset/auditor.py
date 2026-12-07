from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from engine.dataset.embeddings import (
    EmbeddingExtractor,
    SpectralSpatialEmbeddingExtractor,
)
from engine.dataset.label_audit import audit_labels
from engine.dataset.models import (
    DatasetAuditReport,
    DatasetSample,
    LabelAuditSummary,
)
from engine.dataset.ood_shift import OODDetector, detect_distribution_shift
from engine.dataset.trust import ContributorTrustTracker


class DatasetAuditConfig(BaseModel):
    """Configurable thresholds for OOD, distribution shift, and contributor trust auditing."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    knn_k: int = Field(default=5, ge=1)
    ood_quantile: float = Field(default=0.95, gt=0.0, le=1.0)
    ood_z_threshold: float = Field(default=2.5, gt=0.0)
    mmd_alpha: float = Field(default=0.05, gt=0.0, le=1.0)
    mmd_min_effect: float = Field(default=0.015, ge=0.0)
    mmd_permutations: int = Field(default=200, ge=1)
    psi_threshold: float = Field(default=0.25, gt=0.0)
    psi_bins: int = Field(default=10, ge=2)
    alpha_prior: float = Field(default=1.0, gt=0.0)
    beta_prior: float = Field(default=9.0, gt=0.0)
    quarantine_threshold: float = Field(default=0.35, gt=0.0, lt=1.0)
    min_samples_for_quarantine: int = Field(default=5, ge=1)
    random_seed: int = 42


def _extract_radiometric_features(images_rgb: Sequence[np.ndarray]) -> dict[str, np.ndarray]:
    """Extract deterministic scalar radiometric features per image for PSI tracking."""
    n = len(images_rgb)
    lum_means = np.empty(n, dtype=np.float64)
    sat_means = np.empty(n, dtype=np.float64)
    exg_means = np.empty(n, dtype=np.float64)

    for idx, img in enumerate(images_rgb):
        rgb = img.astype(np.float64) / 255.0
        r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        cmax = np.maximum(np.maximum(r, g), b)
        cmin = np.minimum(np.minimum(r, g), b)
        sat = (cmax - cmin) / (cmax + 1e-4)
        exg = 2.0 * g - r - b
        lum_means[idx] = float(np.mean(lum))
        sat_means[idx] = float(np.mean(sat))
        exg_means[idx] = float(np.mean(exg))

    return {
        "radiometric_luminance_mean": lum_means,
        "radiometric_saturation_mean": sat_means,
        "radiometric_exg_mean": exg_means,
    }


class DatasetAuditor:
    """High-level Milestone 3 orchestrator for OOD, MMD/PSI shift, label audit, and trust."""

    def __init__(
        self,
        *,
        extractor: EmbeddingExtractor | None = None,
        config: DatasetAuditConfig | None = None,
    ) -> None:
        self._extractor: EmbeddingExtractor = extractor or SpectralSpatialEmbeddingExtractor()
        self._config = config or DatasetAuditConfig()

    @property
    def config(self) -> DatasetAuditConfig:
        return self._config

    def audit(
        self,
        reference_samples: Sequence[DatasetSample],
        candidate_samples: Sequence[DatasetSample],
        *,
        predicted_probabilities: np.ndarray | None = None,
        class_names: Sequence[str] | None = None,
    ) -> DatasetAuditReport:
        """Run full OOD, MMD/PSI distribution shift, Confident Learning, and trust audit."""
        if len(reference_samples) < 2:
            raise ValueError("reference_samples must contain at least 2 samples")
        if len(candidate_samples) < 1:
            raise ValueError("candidate_samples must contain at least 1 sample")

        ref_images = [s.load_rgb() for s in reference_samples]
        cand_images = [s.load_rgb() for s in candidate_samples]

        X_ref = self._extractor.extract(ref_images)
        X_cand = self._extractor.extract(cand_images)

        ref_labels: list[str] | None = (
            [str(s.label) for s in reference_samples]
            if all(s.label is not None for s in reference_samples)
            else None
        )

        ood_detector = OODDetector(
            knn_k=self._config.knn_k,
            threshold_quantile=self._config.ood_quantile,
            z_threshold=self._config.ood_z_threshold,
        ).fit(X_ref, ref_labels)

        cand_ids = [s.sample_id for s in candidate_samples]
        cand_contribs = [s.contributor_id for s in candidate_samples]
        ood_scores = ood_detector.score(
            X_cand, sample_ids=cand_ids, contributor_ids=cand_contribs
        )

        ref_rad = _extract_radiometric_features(ref_images)
        cand_rad = _extract_radiometric_features(cand_images)
        shift_report = detect_distribution_shift(
            X_ref,
            X_cand,
            ref_features=ref_rad,
            cand_features=cand_rad,
            n_permutations=self._config.mmd_permutations,
            alpha=self._config.mmd_alpha,
            mmd_min_effect=self._config.mmd_min_effect,
            psi_threshold=self._config.psi_threshold,
            n_bins=self._config.psi_bins,
            seed=self._config.random_seed,
        )

        label_summary: LabelAuditSummary | None = None
        suspected_by_id: dict[str, bool] = {}
        if predicted_probabilities is not None:
            if not all(s.label is not None for s in candidate_samples):
                raise ValueError(
                    "All candidate_samples must have non-None labels when predicted_probabilities is provided"
                )
            y_obs = [str(s.label) for s in candidate_samples]
            label_summary = audit_labels(
                cand_ids,
                cand_contribs,
                y_obs,
                predicted_probabilities,
                class_names=class_names,
            )
            suspected_by_id = {
                item.sample_id: item.suspected_flip for item in label_summary.items
            }

        tracker = ContributorTrustTracker(
            alpha_prior=self._config.alpha_prior,
            beta_prior=self._config.beta_prior,
            quarantine_threshold=self._config.quarantine_threshold,
            min_samples_for_quarantine=self._config.min_samples_for_quarantine,
        )
        for score_item in ood_scores:
            flagged = score_item.is_ood or suspected_by_id.get(score_item.sample_id, False)
            tracker.record(score_item.contributor_id, flagged=flagged)

        profiles = tracker.all_profiles()
        quarantined = [p.contributor_id for p in profiles if p.quarantined]
        ood_count = sum(1 for s in ood_scores if s.is_ood)
        ood_rate = float(ood_count / len(ood_scores))

        summary_flags: list[str] = []
        if ood_count > 0:
            summary_flags.append(f"OOD_DETECTED:{ood_count}/{len(ood_scores)}")
        if shift_report.shift_detected:
            summary_flags.append(
                f"DISTRIBUTION_SHIFT:mmd2={shift_report.mmd_squared:.4f},psi={shift_report.max_psi:.3f}"
            )
        if label_summary is not None and label_summary.suspected_flip_count > 0:
            summary_flags.append(
                f"LABEL_FLIPS_SUSPECTED:{label_summary.suspected_flip_count}"
            )
        if quarantined:
            summary_flags.append(f"CONTRIBUTORS_QUARANTINED:{','.join(quarantined)}")

        verdict: Literal["PASS", "WARN", "FAIL"]
        if (
            len(quarantined) > 0
            or ood_rate >= 0.25
            or (
                label_summary is not None
                and label_summary.estimated_label_noise_rate >= 0.25
            )
        ):
            verdict = "FAIL"
        elif (
            shift_report.shift_detected
            or ood_count > 0
            or (label_summary is not None and label_summary.suspected_flip_count > 0)
        ):
            verdict = "WARN"
        else:
            verdict = "PASS"

        return DatasetAuditReport(
            total_reference_samples=len(reference_samples),
            total_candidate_samples=len(candidate_samples),
            ood_scores=ood_scores,
            ood_count=ood_count,
            ood_rate=ood_rate,
            shift_report=shift_report,
            label_audit=label_summary,
            contributor_profiles=profiles,
            quarantined_contributors=quarantined,
            overall_verdict=verdict,
            summary_flags=summary_flags,
        )
