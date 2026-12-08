from __future__ import annotations

import numpy as np
from scipy import ndimage

try:
    import cv2
except ImportError:  # Pyodide fallback uses SciPy's CPU kernels.
    cv2 = None  # type: ignore[assignment]

from engine.forensics.models import (
    FlagSeverity,
    ForensicFlag,
    PatchQualityMetrics,
    PatchQualityResult,
)
from engine.forensics.spatial import extract_luminance


def _patch_fft_high_freq_ratio(patch: np.ndarray, *, cutoff_radius: float = 0.35) -> float:
    """Compute fraction of AC spectral energy in the outer high-frequency annulus."""
    h, w = patch.shape
    if h < 2 or w < 2:
        return 0.0
    centered = patch - float(np.mean(patch))
    spectrum = np.fft.fftshift(np.fft.fft2(centered))
    power = np.abs(spectrum) ** 2
    total_energy = float(np.sum(power))
    if total_energy <= 1e-12:
        return 0.0

    cy = (h - 1) / 2.0
    cx = (w - 1) / 2.0
    yy, xx = np.ogrid[:h, :w]
    ny = (yy - cy) / max(h / 2.0, 1.0)
    nx = (xx - cx) / max(w / 2.0, 1.0)
    radius = np.sqrt(ny * ny + nx * nx)
    high_energy = float(np.sum(power[radius >= cutoff_radius]))
    return float(min(1.0, max(0.0, high_energy / total_energy)))


def analyze_patch_quality(
    image_rgb: np.ndarray,
    *,
    grid_size: int = 8,
    blur_p90_laplacian_threshold: float = 50.0,
    max_clip_fraction: float = 0.25,
    min_entropy_bits: float = 2.0,
) -> PatchQualityResult:
    """Evaluate UAV-aware KxK patch sharpness (Laplacian, Tenengrad, FFT) and exposure."""
    if grid_size < 1:
        raise ValueError(f"grid_size must be >= 1, got {grid_size}")

    lum = extract_luminance(image_rgb)
    h, w = lum.shape
    eff_rows = min(grid_size, h)
    eff_cols = min(grid_size, w)

    patches: list[PatchQualityMetrics] = []
    lap_vars: list[float] = []
    tenengrads: list[float] = []
    fft_ratios: list[float] = []

    for r_idx, row_band in enumerate(np.array_split(lum, eff_rows, axis=0)):
        for c_idx, patch in enumerate(np.array_split(row_band, eff_cols, axis=1)):
            if cv2 is not None:
                lap = cv2.Laplacian(patch, cv2.CV_64F)
                gx = cv2.Sobel(patch, cv2.CV_64F, 1, 0, ksize=3)
                gy = cv2.Sobel(patch, cv2.CV_64F, 0, 1, ksize=3)
            else:
                lap = ndimage.laplace(patch, mode="reflect")
                gx = ndimage.sobel(patch, axis=1, mode="reflect")
                gy = ndimage.sobel(patch, axis=0, mode="reflect")
            lap_var = float(lap.var())
            tenengrad = float(np.mean(gx * gx + gy * gy))
            fft_ratio = _patch_fft_high_freq_ratio(patch)

            lap_vars.append(lap_var)
            tenengrads.append(tenengrad)
            fft_ratios.append(fft_ratio)
            patches.append(
                PatchQualityMetrics(
                    row=r_idx,
                    col=c_idx,
                    laplacian_var=lap_var,
                    tenengrad_energy=tenengrad,
                    fft_high_freq_ratio=fft_ratio,
                )
            )

    lum_u8 = np.clip(np.rint(lum), 0, 255).astype(np.uint8)
    shadow_clip = float(np.mean(lum_u8 <= 5))
    highlight_clip = float(np.mean(lum_u8 >= 250))

    hist = np.bincount(lum_u8.ravel(), minlength=256).astype(np.float64)
    probs = hist / float(hist.sum())
    nonzero = probs[probs > 0.0]
    entropy_bits = float(-np.sum(nonzero * np.log2(nonzero)))

    mean_lap = float(np.mean(lap_vars))
    p90_lap = float(np.percentile(lap_vars, 90))
    mean_ten = float(np.mean(tenengrads))
    p90_ten = float(np.percentile(tenengrads, 90))
    mean_fft = float(np.mean(fft_ratios))
    p90_fft = float(np.percentile(fft_ratios, 90))

    flags: list[ForensicFlag] = []
    if p90_lap < blur_p90_laplacian_threshold:
        flags.append(
            ForensicFlag(
                code="GLOBAL_BLUR_DETECTED",
                severity=FlagSeverity.WARNING,
                layer="quality",
                message=(
                    f"90th-percentile patch Laplacian variance ({p90_lap:.2f}) below sharpness "
                    f"threshold ({blur_p90_laplacian_threshold:.2f})"
                ),
                metrics={
                    "p90_laplacian_var": p90_lap,
                    "mean_laplacian_var": mean_lap,
                    "p90_fft_high_freq_ratio": p90_fft,
                },
            )
        )

    if shadow_clip > max_clip_fraction or highlight_clip > max_clip_fraction:
        flags.append(
            ForensicFlag(
                code="EXPOSURE_CLIPPING",
                severity=FlagSeverity.WARNING,
                layer="quality",
                message=(
                    f"Excessive exposure clipping (shadow={shadow_clip:.3f}, "
                    f"highlight={highlight_clip:.3f})"
                ),
                metrics={
                    "shadow_clip_fraction": shadow_clip,
                    "highlight_clip_fraction": highlight_clip,
                },
            )
        )

    if entropy_bits < min_entropy_bits:
        flags.append(
            ForensicFlag(
                code="LOW_LUMINANCE_ENTROPY",
                severity=FlagSeverity.WARNING,
                layer="quality",
                message=f"Low luminance histogram entropy ({entropy_bits:.2f} bits)",
                metrics={"luminance_entropy_bits": entropy_bits},
            )
        )

    return PatchQualityResult(
        grid_size=grid_size,
        mean_laplacian_var=mean_lap,
        p90_laplacian_var=p90_lap,
        mean_tenengrad_energy=mean_ten,
        p90_tenengrad_energy=p90_ten,
        mean_fft_high_freq_ratio=mean_fft,
        p90_fft_high_freq_ratio=p90_fft,
        shadow_clip_fraction=shadow_clip,
        highlight_clip_fraction=highlight_clip,
        luminance_entropy_bits=entropy_bits,
        patches=patches,
        flags=flags,
    )
