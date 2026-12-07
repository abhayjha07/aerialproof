from __future__ import annotations

from engine.forensics.analyzer import ForensicsConfig, ForensicsEngine
from engine.forensics.container import analyze_container, inspect_container
from engine.forensics.kinematics import EARTH_RADIUS_METERS, audit_kinematics, haversine_meters
from engine.forensics.models import (
    ContainerAnalysisResult,
    DroneTelemetryFrame,
    ELAResult,
    FlagSeverity,
    ForensicFlag,
    ImageForensicsReport,
    KinematicsAuditResult,
    KinematicTransition,
    PatchQualityMetrics,
    PatchQualityResult,
    PerceptualHashResult,
    PerceptualMatch,
    QuantizationTableInfo,
    RiskSummary,
    SpatialTamperingResult,
    SRMNoiseResult,
)
from engine.forensics.perceptual import (
    BKTree,
    compute_dhash,
    compute_phash,
    format_hash_hex,
    hamming_distance,
)
from engine.forensics.quality import analyze_patch_quality
from engine.forensics.spatial import (
    analyze_spatial,
    compute_ela,
    compute_srm_noise,
    extract_luminance,
)

__all__ = [
    "BKTree",
    "ContainerAnalysisResult",
    "DroneTelemetryFrame",
    "EARTH_RADIUS_METERS",
    "ELAResult",
    "FlagSeverity",
    "ForensicFlag",
    "ForensicsConfig",
    "ForensicsEngine",
    "ImageForensicsReport",
    "KinematicTransition",
    "KinematicsAuditResult",
    "PatchQualityMetrics",
    "PatchQualityResult",
    "PerceptualHashResult",
    "PerceptualMatch",
    "QuantizationTableInfo",
    "RiskSummary",
    "SRMNoiseResult",
    "SpatialTamperingResult",
    "analyze_container",
    "analyze_patch_quality",
    "analyze_spatial",
    "audit_kinematics",
    "compute_dhash",
    "compute_ela",
    "compute_phash",
    "compute_srm_noise",
    "extract_luminance",
    "format_hash_hex",
    "hamming_distance",
    "haversine_meters",
    "inspect_container",
]
