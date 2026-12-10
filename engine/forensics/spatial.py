from __future__ import annotations

import io

import numpy as np
from PIL import Image
from scipy import signal, stats

from engine.forensics.models import (
    ELAResult,
    FlagSeverity,
    ForensicFlag,
    SpatialTamperingResult,
    SRMNoiseResult,
)

# SRM 5x5 high-pass "KV" third-order noise residual kernel (Fridrich & Kodovsky).
_SRM_KV_KERNEL: np.ndarray = (
    np.array(
        [
            [-1.0, 2.0, -2.0, 2.0, -1.0],
            [2.0, -6.0, 8.0, -6.0, 2.0],
            [-2.0, 8.0, -12.0, 8.0, -2.0],
            [2.0, -6.0, 8.0, -6.0, 2.0],
            [-1.0, 2.0, -2.0, 2.0, -1.0],
        ],
        dtype=np.float64,
    )
    / 12.0
)

# 2nd-order horizontal and vertical derivative kernels.
_DERIV_H_KERNEL: np.ndarray = np.array([[1.0, -2.0, 1.0]], dtype=np.float64)
_DERIV_V_KERNEL: np.ndarray = np.array([[1.0], [-2.0], [1.0]], dtype=np.float64)


def _validate_rgb_image(image_rgb: np.ndarray) -> np.ndarray:
    if not isinstance(image_rgb, np.ndarray):
        raise TypeError(f"Expected numpy.ndarray, got {type(image_rgb).__name__}")
    if image_rgb.ndim != 3 or image_rgb.shape[2] != 3:
        raise ValueError(f"Expected RGB image shape (H, W, 3), got {image_rgb.shape}")
    if image_rgb.shape[0] < 8 or image_rgb.shape[1] < 8:
        raise ValueError(f"Image dimensions too small for spatial analysis: {image_rgb.shape[:2]}")
    if image_rgb.dtype != np.uint8:
        return np.clip(image_rgb, 0, 255).astype(np.uint8)
    return image_rgb


def extract_luminance(image_rgb: np.ndarray) -> np.ndarray:
    """Compute ITU-R BT.601 luminance Y = 0.299*R + 0.587*G + 0.114*B as float64."""
    rgb = _validate_rgb_image(image_rgb).astype(np.float64)
    return 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]


def compute_ela(
    image_rgb: np.ndarray,
    *,
    quality: int = 90,
    grid_size: int = 8,
) -> ELAResult:
    """Compute in-memory JPEG Error Level Analysis (ELA) metrics and normalized [0, 1] float32 map."""
    if not 1 <= quality <= 100:
        raise ValueError(f"ELA quality must be in [1, 100], got {quality}")
    if grid_size < 1:
        raise ValueError(f"grid_size must be >= 1, got {grid_size}")

    rgb = _validate_rgb_image(image_rgb)
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="JPEG", quality=quality)
    buf.seek(0)
    with Image.open(buf) as recomp_img:
        recomp_rgb = np.asarray(recomp_img.convert("RGB"), dtype=np.float32)

    abs_diff = np.abs(rgb.astype(np.float32) - recomp_rgb)
    pixel_ela = abs_diff.mean(axis=2)

    max_err = float(pixel_ela.max())
    mean_err = float(pixel_ela.mean())
    if max_err > 0.0:
        ela_map = (pixel_ela / max_err).astype(np.float32)
    else:
        ela_map = np.zeros_like(pixel_ela, dtype=np.float32)

    eff_rows = min(grid_size, rgb.shape[0])
    eff_cols = min(grid_size, rgb.shape[1])

    cell_means: list[list[float]] = []
    cell_maxes: list[list[float]] = []
    for row_band in np.array_split(pixel_ela, eff_rows, axis=0):
        row_means: list[float] = []
        row_maxes: list[float] = []
        for cell in np.array_split(row_band, eff_cols, axis=1):
            row_means.append(float(cell.mean()))
            row_maxes.append(float(cell.max()))
        cell_means.append(row_means)
        cell_maxes.append(row_maxes)

    flat_maxes = np.array(cell_maxes, dtype=np.float64).ravel()
    flat_means = np.array(cell_means, dtype=np.float64).ravel()

    if max_err == 0.0:
        max_to_median = 1.0
        mean_max_to_median = 1.0
    else:
        med_max = float(np.median(flat_maxes))
        med_mean = float(np.median(flat_means))
        max_to_median = float(np.max(flat_maxes) / max(med_max, 1e-3))
        mean_max_to_median = float(np.max(flat_means) / max(med_mean, 1e-3))

    return ELAResult(
        quality=quality,
        grid_size=grid_size,
        mean_error=mean_err,
        max_error=max_err,
        cell_means=cell_means,
        cell_maxes=cell_maxes,
        ela_block_max_to_median_ratio=max_to_median,
        ela_cell_mean_max_to_median_ratio=mean_max_to_median,
        ela_map=ela_map,
    )


def compute_srm_noise(
    image_rgb: np.ndarray,
    *,
    block_size: int = 32,
) -> SRMNoiseResult:
    """Compute SRM high-pass luminance noise residuals and spatial noise inconsistency."""
    if block_size < 4:
        raise ValueError(f"block_size must be >= 4, got {block_size}")

    lum = extract_luminance(image_rgb)
    r_kv = signal.convolve2d(lum, _SRM_KV_KERNEL, mode="same", boundary="symm")
    r_h = signal.convolve2d(lum, _DERIV_H_KERNEL, mode="same", boundary="symm")
    r_v = signal.convolve2d(lum, _DERIV_V_KERNEL, mode="same", boundary="symm")

    # Signed blended high-pass residual preserves zero-mean symmetry for excess kurtosis.
    blended = 0.6 * r_kv + 0.2 * r_h + 0.2 * r_v
    global_std = float(np.std(blended))

    h, w = blended.shape
    n_rows = max(1, h // block_size)
    n_cols = max(1, w // block_size)
    block_stds: list[float] = []
    for row_band in np.array_split(blended, n_rows, axis=0):
        for blk in np.array_split(row_band, n_cols, axis=1):
            block_stds.append(float(np.std(blk)))

    stds_arr = np.array(block_stds, dtype=np.float64)
    vars_arr = stds_arr**2
    min_std = float(np.min(stds_arr))
    max_std = float(np.max(stds_arr))
    med_std = float(np.median(stds_arr))
    max_var = float(np.max(vars_arr))
    med_var = float(np.median(vars_arr))

    if max_var <= 0.25:
        inconsistency_ratio = 1.0
    else:
        inconsistency_ratio = max(1.0, float(max_var / max(med_var, 0.25)))

    if global_std <= 1e-9:
        kurt = 0.0
    else:
        kurt_val = float(stats.kurtosis(blended.ravel(), fisher=True, bias=False))
        kurt = kurt_val if np.isfinite(kurt_val) else 0.0

    return SRMNoiseResult(
        block_size=block_size,
        global_noise_std=global_std,
        block_noise_stds=block_stds,
        min_block_noise_std=min_std,
        max_block_noise_std=max_std,
        median_block_noise_std=med_std,
        noise_inconsistency_ratio=inconsistency_ratio,
        residual_excess_kurtosis=kurt,
    )


def ela_risk_component(ela: ELAResult) -> float:
    """Preserve the previous ELA contribution while keeping SRM out of verdicts."""
    return 0.45 * min(1.0, max(0.0, (ela.ela_block_max_to_median_ratio - 1.5) / 10.0))


def analyze_spatial(
    image_rgb: np.ndarray,
    *,
    ela_quality: int = 90,
    ela_grid_size: int = 8,
    srm_block_size: int = 32,
    ela_ratio_warn: float = 4.0,
    ela_ratio_critical: float = 8.0,
    srm_ratio_warn: float = 6.0,
    srm_ratio_critical: float = 15.0,
    srm_kurtosis_warn: float = 12.0,
) -> SpatialTamperingResult:
    """Run both ELA and SRM noise residual analysis and emit spatial anomaly flags."""
    ela = compute_ela(image_rgb, quality=ela_quality, grid_size=ela_grid_size)
    srm = compute_srm_noise(image_rgb, block_size=srm_block_size)
    flags: list[ForensicFlag] = []

    if ela.ela_block_max_to_median_ratio >= ela_ratio_critical:
        flags.append(
            ForensicFlag(
                code="ELA_SPLICE_ANOMALY",
                severity=FlagSeverity.CRITICAL,
                layer="spatial",
                message=(
                    f"Severe ELA block error heterogeneity (max/median={ela.ela_block_max_to_median_ratio:.2f})"
                ),
                metrics={
                    "ela_block_max_to_median_ratio": ela.ela_block_max_to_median_ratio,
                    "ela_cell_mean_max_to_median_ratio": ela.ela_cell_mean_max_to_median_ratio,
                    "ela_max_error": ela.max_error,
                },
            )
        )
    elif ela.ela_block_max_to_median_ratio >= ela_ratio_warn:
        flags.append(
            ForensicFlag(
                code="ELA_SPLICE_ANOMALY",
                severity=FlagSeverity.WARNING,
                layer="spatial",
                message=(
                    f"Elevated ELA block error ratio (max/median={ela.ela_block_max_to_median_ratio:.2f})"
                ),
                metrics={
                    "ela_block_max_to_median_ratio": ela.ela_block_max_to_median_ratio,
                    "ela_cell_mean_max_to_median_ratio": ela.ela_cell_mean_max_to_median_ratio,
                    "ela_max_error": ela.max_error,
                },
            )
        )

    if srm.noise_inconsistency_ratio >= srm_ratio_critical:
        flags.append(
            ForensicFlag(
                code="SRM_NOISE_INCONSISTENCY",
                severity=FlagSeverity.INFO,
                layer="spatial",
                message=(
                    f"High block-to-block SRM noise variance inconsistency "
                    f"(ratio={srm.noise_inconsistency_ratio:.2f})"
                ),
                metrics={
                    "noise_inconsistency_ratio": srm.noise_inconsistency_ratio,
                    "residual_excess_kurtosis": srm.residual_excess_kurtosis,
                    "max_block_noise_std": srm.max_block_noise_std,
                    "median_block_noise_std": srm.median_block_noise_std,
                },
            )
        )
    elif srm.noise_inconsistency_ratio >= srm_ratio_warn:
        flags.append(
            ForensicFlag(
                code="SRM_NOISE_INCONSISTENCY",
                severity=FlagSeverity.INFO,
                layer="spatial",
                message=(
                    f"Elevated SRM block noise variance inconsistency "
                    f"(ratio={srm.noise_inconsistency_ratio:.2f})"
                ),
                metrics={
                    "noise_inconsistency_ratio": srm.noise_inconsistency_ratio,
                    "residual_excess_kurtosis": srm.residual_excess_kurtosis,
                },
            )
        )

    if abs(srm.residual_excess_kurtosis) >= srm_kurtosis_warn:
        flags.append(
            ForensicFlag(
                code="SRM_KURTOSIS_ANOMALY",
                severity=FlagSeverity.INFO,
                layer="spatial",
                message=(
                    f"Heavy-tailed SRM noise residual excess kurtosis "
                    f"({srm.residual_excess_kurtosis:.2f})"
                ),
                metrics={"residual_excess_kurtosis": srm.residual_excess_kurtosis},
            )
        )

    # This combined diagnostic stays available alongside the overlays.
    srm_component = min(1.0, max(0.0, (srm.noise_inconsistency_ratio - 1.5) / 18.0))
    kurt_component = min(1.0, max(0.0, abs(srm.residual_excess_kurtosis) / 25.0))
    anomaly_score = round(
        float(min(1.0, ela_risk_component(ela) + 0.40 * srm_component + 0.15 * kurt_component)),
        6,
    )

    return SpatialTamperingResult(
        ela=ela,
        srm=srm,
        anomaly_score=anomaly_score,
        flags=flags,
    )
