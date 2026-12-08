from __future__ import annotations

import hashlib

import cv2
import numpy as np
import onnxruntime as ort

from engine.crypto.jcs import canonicalize
from engine.model_audit.identity import compute_preprocess_digest
from engine.model_audit.models import CanaryBaseline, CanaryReport, PreprocessSpec

_INTERP_MODES: dict[str, int] = {
    "bilinear": cv2.INTER_LINEAR,
    "bicubic": cv2.INTER_CUBIC,
    "nearest": cv2.INTER_NEAREST,
}


def generate_canary_batch(
    count: int = 8,
    height: int = 64,
    width: int = 64,
    seed: int = 42,
) -> np.ndarray:
    """Generate a deterministic multi-regime synthetic RGB canary batch `(N, H, W, 3)` uint8."""
    if count < 1:
        raise ValueError(f"count must be >= 1, got {count}")
    if height < 4 or width < 4:
        raise ValueError(f"height and width must be >= 4, got ({height}, {width})")

    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float64)
    ny = yy / max(height - 1, 1)
    nx = xx / max(width - 1, 1)
    cx = (width - 1) / 2.0
    cy = (height - 1) / 2.0
    rad = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)

    batch = np.empty((count, height, width, 3), dtype=np.uint8)
    for idx in range(count):
        regime = idx % 6
        phase = float(idx) * 0.7

        if regime == 0:
            # High-frequency multi-scale checkerboard
            cell = 4 + (idx % 3) * 2
            chk = ((xx // cell + yy // cell) % 2) * 210.0 + 22.0
            rgb = np.stack([chk, 255.0 - chk, 128.0 + 0.3 * (chk - 128.0)], axis=-1)
        elif regime == 1:
            # Radial frequency chirp
            chirp = 127.5 + 115.0 * np.sin((rad**1.35) * 0.45 + phase)
            rgb = np.stack(
                [
                    chirp,
                    127.5 + 115.0 * np.cos((rad**1.25) * 0.35 + phase),
                    255.0 - chirp,
                ],
                axis=-1,
            )
        elif regime == 2:
            # Sharp vertical & horizontal step edges
            r_ch = np.where(nx > (0.35 + 0.05 * (idx % 4)), 235.0, 25.0)
            g_ch = np.where(ny > (0.45 - 0.04 * (idx % 3)), 220.0, 35.0)
            b_ch = np.where((nx + ny) > 1.0, 200.0, 45.0)
            rgb = np.stack([r_ch, g_ch, b_ch], axis=-1)
        elif regime == 3:
            # Orthogonally crossed RGB color ramps
            rgb = np.stack(
                [
                    255.0 * nx,
                    255.0 * ny,
                    255.0 * np.clip(1.0 - 0.5 * (nx + ny), 0.0, 1.0),
                ],
                axis=-1,
            )
        elif regime == 4:
            # Multi-harmonic sinusoidal texture
            tex = (
                128.0
                + 60.0 * np.sin(2.0 * np.pi * nx * 4.0 + phase)
                + 55.0 * np.cos(2.0 * np.pi * ny * 5.0 - phase)
            )
            rgb = np.stack([tex, np.roll(tex, 5, axis=1), 255.0 - tex], axis=-1)
        else:
            # Low-contrast radiometric ramp + mild deterministic sensor jitter
            ramp = 90.0 + 75.0 * (0.6 * nx + 0.4 * ny)
            jitter = rng.normal(0.0, 3.5, size=(height, width, 3))
            rgb = np.stack([ramp, ramp * 0.95, ramp * 1.05], axis=-1) + jitter

        batch[idx] = np.clip(rgb, 0.0, 255.0).astype(np.uint8)

    return batch


def apply_preprocess(images_rgb: np.ndarray, spec: PreprocessSpec) -> np.ndarray:
    """Deterministically resize, reorder channels, normalize, and transpose RGB images."""
    arr = np.asarray(images_rgb)
    if arr.ndim == 3:
        arr = arr[np.newaxis, ...]
    if arr.ndim != 4 or arr.shape[3] != 3:
        raise ValueError(f"Expected RGB image batch shape (N, H, W, 3), got {arr.shape}")

    interp = _INTERP_MODES[spec.interpolation]
    n = arr.shape[0]
    processed = np.empty((n, spec.target_height, spec.target_width, 3), dtype=np.float32)

    for idx in range(n):
        img = arr[idx]
        if img.shape[0] != spec.target_height or img.shape[1] != spec.target_width:
            img = cv2.resize(
                img,
                (spec.target_width, spec.target_height),
                interpolation=interp,
            )
        if spec.channel_order == "BGR":
            img = img[:, :, ::-1]
        processed[idx] = img.astype(np.float32)

    mean = np.array(spec.mean, dtype=np.float32).reshape(1, 1, 1, 3)
    std = np.array(spec.std, dtype=np.float32).reshape(1, 1, 1, 3)
    processed = (processed * np.float32(spec.scale_factor) - mean) / std

    if spec.layout == "NCHW":
        return np.ascontiguousarray(np.transpose(processed, (0, 3, 1, 2)), dtype=np.float32)
    return np.ascontiguousarray(processed, dtype=np.float32)


def _compute_canary_digest(canary_images_rgb: np.ndarray) -> str:
    arr = np.ascontiguousarray(canary_images_rgb, dtype=np.uint8)
    header = canonicalize({"shape": list(arr.shape), "dtype": "uint8"})
    return hashlib.sha256(header + arr.tobytes()).hexdigest()


def capture_canary_baseline(
    session: ort.InferenceSession,
    preprocess: PreprocessSpec,
    canary_images_rgb: np.ndarray,
    *,
    composite_model_id: str | None = None,
) -> tuple[CanaryBaseline, np.ndarray]:
    """Run ONNX session on deterministic canary inputs to capture a golden lockfile."""
    tensor = apply_preprocess(canary_images_rgb, preprocess)
    raw_out = session.run(None, {preprocess.input_name: tensor})[0]
    outputs = np.ascontiguousarray(raw_out, dtype=np.float64)

    baseline = CanaryBaseline(
        canary_set_digest=_compute_canary_digest(canary_images_rgb),
        composite_model_id=composite_model_id,
        preprocess_digest=compute_preprocess_digest(preprocess),
        sample_count=int(outputs.shape[0]),
        output_shape=[int(d) for d in outputs.shape],
        output_sha256=hashlib.sha256(outputs.tobytes()).hexdigest(),
    )
    return baseline, outputs


def run_canary_check(
    session: ort.InferenceSession,
    preprocess: PreprocessSpec,
    canary_images_rgb: np.ndarray,
    expected_outputs: np.ndarray | None = None,
    tolerance: float = 1e-4,
) -> CanaryReport:
    """Verify ONNX outputs against golden canary outputs (or dual-run self-determinism)."""
    if tolerance < 0.0:
        raise ValueError(f"tolerance must be >= 0, got {tolerance}")

    canary_digest = _compute_canary_digest(canary_images_rgb)
    tensor = apply_preprocess(canary_images_rgb, preprocess)
    actual = np.asarray(session.run(None, {preprocess.input_name: tensor})[0], dtype=np.float64)

    if expected_outputs is None:
        reference = np.asarray(
            session.run(None, {preprocess.input_name: tensor})[0], dtype=np.float64
        )
    else:
        reference = np.asarray(expected_outputs, dtype=np.float64)

    if actual.shape != reference.shape:
        return CanaryReport(
            canary_set_digest=canary_digest,
            passed=False,
            max_abs_logit_diff=float("inf"),
            mean_abs_logit_diff=float("inf"),
            cosine_similarity_min=-1.0,
            tolerance=tolerance,
            per_canary_max_diff=[],
            top1_agreement_rate=0.0,
        )

    n = actual.shape[0]
    actual_flat = actual.reshape(n, -1)
    ref_flat = reference.reshape(n, -1)

    abs_diff = np.abs(actual_flat - ref_flat)
    per_sample_max = [float(np.max(abs_diff[i])) for i in range(n)]
    max_diff = float(np.max(abs_diff))
    mean_diff = float(np.mean(abs_diff))

    cos_sims: list[float] = []
    for i in range(n):
        a_vec = actual_flat[i]
        r_vec = ref_flat[i]
        denom = float(np.linalg.norm(a_vec) * np.linalg.norm(r_vec))
        if denom <= 1e-12:
            cos_sims.append(1.0 if np.allclose(a_vec, r_vec) else 0.0)
        else:
            cos_sims.append(float(np.clip(np.dot(a_vec, r_vec) / denom, -1.0, 1.0)))

    if actual.ndim >= 2 and actual.shape[1] >= 1:
        top1_agreement = float(
            np.mean(np.argmax(actual, axis=1) == np.argmax(reference, axis=1))
        )
    else:
        top1_agreement = float(np.allclose(actual, reference, atol=tolerance))

    passed = bool(max_diff <= tolerance)
    return CanaryReport(
        canary_set_digest=canary_digest,
        passed=passed,
        max_abs_logit_diff=max_diff,
        mean_abs_logit_diff=mean_diff,
        cosine_similarity_min=min(cos_sims) if cos_sims else 1.0,
        tolerance=tolerance,
        per_canary_max_diff=per_sample_max,
        top1_agreement_rate=top1_agreement,
    )
