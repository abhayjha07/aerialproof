from __future__ import annotations

from engine.forensics.c2pa_ingest import inspect_c2pa

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field

from engine.forensics.container import inspect_container
from engine.forensics.kinematics import audit_kinematics
from engine.forensics.models import (
    ContainerAnalysisResult,
    DroneTelemetryFrame,
    FlagSeverity,
    ForensicFlag,
    ImageForensicsReport,
    KinematicsAuditResult,
    PatchQualityResult,
    PerceptualHashResult,
    PerceptualMatch,
    RiskSummary,
    SpatialTamperingResult,
)
from engine.forensics.perceptual import (
    BKTree,
    compute_dhash,
    compute_phash,
    format_hash_hex,
)
from engine.forensics.quality import analyze_patch_quality
from engine.forensics.spatial import analyze_spatial, ela_risk_component


class ForensicsConfig(BaseModel):
    """Configurable thresholds for Milestone 2 image and kinematic forensics."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ela_quality: int = Field(default=90, ge=1, le=100)
    ela_grid_size: int = Field(default=8, ge=1)
    ela_ratio_warn: float = Field(default=4.0, gt=1.0)
    ela_ratio_critical: float = Field(default=8.0, gt=1.0)

    srm_block_size: int = Field(default=32, ge=4)
    srm_ratio_warn: float = Field(default=6.0, gt=1.0)
    srm_ratio_critical: float = Field(default=15.0, gt=1.0)
    srm_kurtosis_warn: float = Field(default=12.0, gt=0.0)

    quality_grid_size: int = Field(default=8, ge=1)
    blur_p90_laplacian_threshold: float = Field(default=50.0, ge=0.0)
    max_clip_fraction: float = Field(default=0.25, ge=0.0, le=1.0)
    min_entropy_bits: float = Field(default=2.0, ge=0.0, le=8.0)

    phash_max_distance: int = Field(default=8, ge=0, le=64)
    dhash_max_distance: int = Field(default=8, ge=0, le=64)

    max_horiz_speed_mps: float = Field(default=35.0, gt=0.0)
    max_vert_speed_mps: float = Field(default=15.0, gt=0.0)
    max_jump_meters: float = Field(default=2500.0, gt=0.0)
    min_alt_m: float = 0.0
    max_alt_m: float = 25_000.0


def _compute_risk_summary(
    *,
    container: ContainerAnalysisResult,
    spatial: SpatialTamperingResult | None,
    quality: PatchQualityResult | None,
    perceptual: PerceptualHashResult | None,
    kinematics: KinematicsAuditResult | None,
    flags: Sequence[ForensicFlag],
) -> RiskSummary:
    critical_count = sum(1 for f in flags if f.severity == FlagSeverity.CRITICAL)
    warning_count = sum(1 for f in flags if f.severity == FlagSeverity.WARNING)
    info_count = sum(1 for f in flags if f.severity == FlagSeverity.INFO)

    score = 0.0
    if not container.decode_ok or container.truncated or container.trailing_bytes_count > 0:
        score = max(score, 0.85)
    if container.dqt_anomaly:
        score += 0.25
    if container.metadata_dimension_mismatch:
        score += 0.20

    if spatial is not None:
        score += 0.45 * ela_risk_component(spatial.ela)

    if quality is not None and quality.flags:
        score += 0.15 * len(quality.flags)

    if perceptual is not None and perceptual.near_duplicates:
        score += 0.20

    if kinematics is not None and not kinematics.valid:
        score += 0.45

    score += min(0.5, 0.30 * critical_count + 0.12 * warning_count)
    clamped = round(min(1.0, max(0.0, score)), 6)

    if critical_count > 0 or clamped >= 0.70:
        verdict = "FAIL"
    elif warning_count > 0 or clamped >= 0.30:
        verdict = "WARN"
    else:
        verdict = "PASS"

    return RiskSummary(
        overall_risk_score=clamped,
        verdict=verdict,
        critical_flag_count=critical_count,
        warning_flag_count=warning_count,
        info_flag_count=info_count,
    )


class ForensicsEngine:
    """High-level Milestone 2 orchestrator for UAV image and kinematic forensics."""

    def __init__(self, config: ForensicsConfig | None = None) -> None:
        self._config = config or ForensicsConfig()
        self._phash_tree = BKTree()
        self._dhash_tree = BKTree()
        self._anon_counter = 0

    @property
    def config(self) -> ForensicsConfig:
        return self._config

    @property
    def phash_tree(self) -> BKTree:
        return self._phash_tree

    @property
    def dhash_tree(self) -> BKTree:
        return self._dhash_tree

    def audit_trajectory(
        self, frames: Sequence[DroneTelemetryFrame]
    ) -> KinematicsAuditResult:
        """Audit a sequence of telemetry frames against physical UAV kinematic limits."""
        return audit_kinematics(
            frames,
            max_horiz_speed_mps=self._config.max_horiz_speed_mps,
            max_vert_speed_mps=self._config.max_vert_speed_mps,
            max_jump_meters=self._config.max_jump_meters,
            min_alt_m=self._config.min_alt_m,
            max_alt_m=self._config.max_alt_m,
        )

    def analyze_image(
        self,
        image_bytes: bytes,
        *,
        frame_id: str | None = None,
        telemetry: DroneTelemetryFrame | None = None,
        trajectory_history: Sequence[DroneTelemetryFrame] | None = None,
        register_hash: bool = True,
    ) -> ImageForensicsReport:
        """Run full container, ELA/SRM spatial, patch quality, pHash/BK-Tree, and kinematic audit."""
        if frame_id is not None:
            resolved_frame_id = frame_id
        elif telemetry is not None:
            resolved_frame_id = telemetry.frame_id
        else:
            self._anon_counter += 1
            resolved_frame_id = f"frame-{self._anon_counter:06d}"

        container, image_rgb = inspect_container(image_bytes, telemetry=telemetry)

        spatial: SpatialTamperingResult | None = None
        quality: PatchQualityResult | None = None
        perceptual: PerceptualHashResult | None = None

        if container.decode_ok and image_rgb is not None and image_rgb.shape[0] >= 8 and image_rgb.shape[1] >= 8:
            spatial = analyze_spatial(
                image_rgb,
                ela_quality=self._config.ela_quality,
                ela_grid_size=self._config.ela_grid_size,
                srm_block_size=self._config.srm_block_size,
                ela_ratio_warn=self._config.ela_ratio_warn,
                ela_ratio_critical=self._config.ela_ratio_critical,
                srm_ratio_warn=self._config.srm_ratio_warn,
                srm_ratio_critical=self._config.srm_ratio_critical,
                srm_kurtosis_warn=self._config.srm_kurtosis_warn,
            )
            quality = analyze_patch_quality(
                image_rgb,
                grid_size=self._config.quality_grid_size,
                blur_p90_laplacian_threshold=self._config.blur_p90_laplacian_threshold,
                max_clip_fraction=self._config.max_clip_fraction,
                min_entropy_bits=self._config.min_entropy_bits,
            )

            dhash_val = compute_dhash(image_rgb)
            phash_val = compute_phash(image_rgb)

            matches: list[PerceptualMatch] = []
            for item_id, matched_hash, dist in self._dhash_tree.query(
                dhash_val, self._config.dhash_max_distance
            ):
                if item_id != resolved_frame_id:
                    matches.append(
                        PerceptualMatch(
                            item_id=item_id,
                            hash_hex=format_hash_hex(matched_hash),
                            distance=dist,
                            hash_type="dhash",
                        )
                    )
            for item_id, matched_hash, dist in self._phash_tree.query(
                phash_val, self._config.phash_max_distance
            ):
                if item_id != resolved_frame_id:
                    matches.append(
                        PerceptualMatch(
                            item_id=item_id,
                            hash_hex=format_hash_hex(matched_hash),
                            distance=dist,
                            hash_type="phash",
                        )
                    )

            perceptual_flags: list[ForensicFlag] = []
            if matches:
                closest = min(matches, key=lambda m: m.distance)
                perceptual_flags.append(
                    ForensicFlag(
                        code="NEAR_DUPLICATE_FOUND",
                        severity=FlagSeverity.WARNING,
                        layer="perceptual",
                        message=(
                            f"Near-duplicate perceptual match found against {closest.item_id} "
                            f"({closest.hash_type} distance={closest.distance})"
                        ),
                        metrics={
                            "matched_item_id": closest.item_id,
                            "hash_type": closest.hash_type,
                            "distance": closest.distance,
                            "match_count": len(matches),
                        },
                    )
                )

            if register_hash:
                self._dhash_tree.insert(resolved_frame_id, dhash_val)
                self._phash_tree.insert(resolved_frame_id, phash_val)

            perceptual = PerceptualHashResult(
                dhash=str(dhash_val),
                dhash_hex=format_hash_hex(dhash_val),
                phash=str(phash_val),
                phash_hex=format_hash_hex(phash_val),
                near_duplicates=matches,
                flags=perceptual_flags,
            )

        kinematics: KinematicsAuditResult | None = None
        if trajectory_history is not None or telemetry is not None:
            seq: list[DroneTelemetryFrame] = []
            if trajectory_history is not None:
                for item in trajectory_history:
                    if telemetry is None or item.frame_id != telemetry.frame_id:
                        seq.append(item)
            if telemetry is not None:
                seq.append(telemetry)
            kinematics = self.audit_trajectory(seq)

        all_flags: list[ForensicFlag] = list(container.flags)
        if spatial is not None:
            all_flags.extend(spatial.flags)
        if quality is not None:
            all_flags.extend(quality.flags)
        if perceptual is not None:
            all_flags.extend(perceptual.flags)
        if kinematics is not None:
            all_flags.extend(kinematics.flags)

        risk_summary = _compute_risk_summary(
            container=container,
            spatial=spatial,
            quality=quality,
            perceptual=perceptual,
            kinematics=kinematics,
            flags=all_flags,
        )

        return ImageForensicsReport(
            c2pa=inspect_c2pa(image_bytes),
            frame_id=resolved_frame_id,
            container=container,
            spatial_tampering=spatial,
            patch_quality=quality,
            perceptual_hashes=perceptual,
            kinematics=kinematics,
            risk_summary=risk_summary,
            flags=all_flags,
        )
