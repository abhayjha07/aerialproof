from __future__ import annotations

import io
import math
from collections.abc import Callable

import cv2
import numpy as np
from PIL import Image

from engine.model_audit.models import PerturbationConditionResult, PerturbationReport


def compute_jsd(p: np.ndarray, q: np.ndarray, eps: float = 1e-12) -> np.ndarray:
    """Compute per-sample Jensen-Shannon Divergence in nats `[0, ln(2)]` for 2D or 4D probs."""
    p_arr = np.asarray(p, dtype=np.float64)
    q_arr = np.asarray(q, dtype=np.float64)
    if p_arr.shape != q_arr.shape:
        raise ValueError(f"Shape mismatch in compute_jsd: {p_arr.shape} vs {q_arr.shape}")
    if p_arr.ndim < 2 or p_arr.shape[1] < 2:
        raise ValueError(
            f"Expected probability tensor with ndim>=2 and C>=2 at axis=1, got {p_arr.shape}"
        )
    if not (np.all(np.isfinite(p_arr)) and np.all(np.isfinite(q_arr))):
        raise ValueError("Probability arrays must contain finite values")
    if np.any(p_arr < 0.0) or np.any(q_arr < 0.0):
        raise ValueError("Probability arrays must be non-negative")

    p_sum = np.sum(p_arr, axis=1, keepdims=True)
    q_sum = np.sum(q_arr, axis=1, keepdims=True)
    if np.any(p_sum <= 0.0) or np.any(q_sum <= 0.0):
        raise ValueError("Each probability vector along axis=1 must have positive mass")

    p_norm = p_arr / p_sum
    q_norm = q_arr / q_sum

    p_s = np.clip(p_norm, eps, None)
    p_s = p_s / np.sum(p_s, axis=1, keepdims=True)
    q_s = np.clip(q_norm, eps, None)
    q_s = q_s / np.sum(q_s, axis=1, keepdims=True)

    m = 0.5 * (p_s + q_s)
    kl_pm = np.sum(p_s * (np.log(p_s) - np.log(m)), axis=1)
    kl_qm = np.sum(q_s * (np.log(q_s) - np.log(m)), axis=1)
    jsd_elem = np.clip(0.5 * (kl_pm + kl_qm), 0.0, math.log(2.0))

    if jsd_elem.ndim > 1:
        reduce_axes = tuple(range(1, jsd_elem.ndim))
        return np.mean(jsd_elem, axis=reduce_axes)
    return jsd_elem


def _apply_motion_blur(images_rgb: np.ndarray, kernel_len: int, angle_deg: float = 30.0) -> np.ndarray:
    kernel = np.zeros((kernel_len, kernel_len), dtype=np.float32)
    kernel[kernel_len // 2, :] = 1.0
    rot = cv2.getRotationMatrix2D((kernel_len / 2.0 - 0.5, kernel_len / 2.0 - 0.5), angle_deg, 1.0)
    psf = cv2.warpAffine(kernel, rot, (kernel_len, kernel_len))
    psf_sum = float(np.sum(psf))
    if psf_sum > 0.0:
        psf /= psf_sum
    out = np.empty_like(images_rgb)
    for idx in range(images_rgb.shape[0]):
        out[idx] = cv2.filter2D(images_rgb[idx], -1, psf, borderType=cv2.BORDER_REFLECT_101)
    return out


def _apply_jpeg_downlink(images_rgb: np.ndarray, quality: int) -> np.ndarray:
    out = np.empty_like(images_rgb)
    for idx in range(images_rgb.shape[0]):
        buf = io.BytesIO()
        Image.fromarray(images_rgb[idx], mode="RGB").save(buf, format="JPEG", quality=quality)
        buf.seek(0)
        with Image.open(buf) as dec:
            out[idx] = np.asarray(dec.convert("RGB"), dtype=np.uint8)
    return out


def _apply_illumination_gamma(images_rgb: np.ndarray, gamma: float) -> np.ndarray:
    norm = images_rgb.astype(np.float32) / 255.0
    adjusted = np.power(np.clip(norm, 0.0, 1.0), gamma) * 255.0
    return np.clip(np.rint(adjusted), 0.0, 255.0).astype(np.uint8)


def _apply_sensor_noise_rotation(
    images_rgb: np.ndarray,
    sigma: float,
    angle_deg: float,
    rng: np.random.Generator,
) -> np.ndarray:
    out = np.empty_like(images_rgb)
    n, h, w, _ = images_rgb.shape
    rot = cv2.getRotationMatrix2D(((w - 1) / 2.0, (h - 1) / 2.0), angle_deg, 1.0)
    for idx in range(n):
        noisy = images_rgb[idx].astype(np.float32) + rng.normal(
            0.0, sigma, size=(h, w, 3)
        ).astype(np.float32)
        noisy_u8 = np.clip(np.rint(noisy), 0.0, 255.0).astype(np.uint8)
        out[idx] = cv2.warpAffine(noisy_u8, rot, (w, h), borderMode=cv2.BORDER_REFLECT_101)
    return out


def _compute_segmentation_mean_iou(pred_a: np.ndarray, pred_b: np.ndarray, n_classes: int) -> float:
    ious: list[float] = []
    for cls in range(n_classes):
        mask_a = pred_a == cls
        mask_b = pred_b == cls
        union = int(np.sum(mask_a | mask_b))
        if union == 0:
            continue
        inter = int(np.sum(mask_a & mask_b))
        ious.append(float(inter) / float(union))
    return float(np.mean(ious)) if ious else 1.0


def run_perturbation_suite(
    predict_probs_fn: Callable[[np.ndarray], np.ndarray],
    images_rgb: np.ndarray,
    seed: int = 123,
) -> PerturbationReport:
    """Evaluate 4 UAV degradation families x 2 severities on classification or segmentation."""
    clean_imgs = np.asarray(images_rgb, dtype=np.uint8)
    if clean_imgs.ndim == 3:
        clean_imgs = clean_imgs[np.newaxis, ...]
    if clean_imgs.ndim != 4 or clean_imgs.shape[3] != 3:
        raise ValueError(f"Expected images_rgb shape (N, H, W, 3), got {clean_imgs.shape}")
    if clean_imgs.shape[0] < 1:
        raise ValueError("images_rgb must contain at least 1 image")

    clean_probs = np.asarray(predict_probs_fn(clean_imgs), dtype=np.float64)
    if clean_probs.ndim not in (2, 4) or clean_probs.shape[0] != clean_imgs.shape[0]:
        raise ValueError(
            f"predict_probs_fn must return (N, C) or (N, C, H, W), got {clean_probs.shape}"
        )

    clean_pred = np.argmax(clean_probs, axis=1)
    clean_conf = np.max(clean_probs, axis=1)
    is_seg = clean_probs.ndim == 4
    n_classes = int(clean_probs.shape[1])

    rng = np.random.default_rng(seed)

    suite: list[tuple[str, int, str, np.ndarray]] = [
        ("motion_blur", 1, "kernel=5px,angle=30deg", _apply_motion_blur(clean_imgs, 5, 30.0)),
        ("motion_blur", 2, "kernel=11px,angle=30deg", _apply_motion_blur(clean_imgs, 11, 30.0)),
        ("jpeg_downlink", 1, "quality=65", _apply_jpeg_downlink(clean_imgs, 65)),
        ("jpeg_downlink", 2, "quality=35", _apply_jpeg_downlink(clean_imgs, 35)),
        ("illumination_gamma", 1, "gamma=1.65", _apply_illumination_gamma(clean_imgs, 1.65)),
        ("illumination_gamma", 2, "gamma=0.60", _apply_illumination_gamma(clean_imgs, 0.60)),
        (
            "sensor_noise_rotation",
            1,
            "sigma=10,roll=3deg",
            _apply_sensor_noise_rotation(clean_imgs, 10.0, 3.0, rng),
        ),
        (
            "sensor_noise_rotation",
            2,
            "sigma=22,roll=8deg",
            _apply_sensor_noise_rotation(clean_imgs, 22.0, 8.0, rng),
        ),
    ]

    conditions: list[PerturbationConditionResult] = []
    ln2 = math.log(2.0)

    for cond_name, sev_lvl, sev_param, pert_imgs in suite:
        pert_probs = np.asarray(predict_probs_fn(pert_imgs), dtype=np.float64)
        if pert_probs.shape != clean_probs.shape:
            raise ValueError(
                f"Perturbed output shape {pert_probs.shape} != clean shape {clean_probs.shape}"
            )

        jsds = compute_jsd(clean_probs, pert_probs)
        mean_jsd = float(np.mean(jsds))
        p95_jsd = float(np.percentile(jsds, 95))
        max_jsd = float(np.max(jsds))

        pert_pred = np.argmax(pert_probs, axis=1)
        pert_conf = np.max(pert_probs, axis=1)
        flip_rate = float(np.mean(clean_pred != pert_pred))
        conf_drop = float(np.mean(np.maximum(0.0, clean_conf - pert_conf)))

        mean_iou: float | None = (
            _compute_segmentation_mean_iou(clean_pred, pert_pred, n_classes)
            if is_seg
            else None
        )

        stability = float(
            np.clip(1.0 - 0.65 * flip_rate - 0.35 * min(1.0, mean_jsd / ln2), 0.0, 1.0)
        )
        conditions.append(
            PerturbationConditionResult(
                condition_name=cond_name,
                severity_level=sev_lvl,
                severity_param=sev_param,
                flip_rate=flip_rate,
                mean_jsd=mean_jsd,
                p95_jsd=p95_jsd,
                max_jsd=max_jsd,
                mean_confidence_drop=conf_drop,
                mean_iou=mean_iou,
                stability_score=stability,
            )
        )

    overall_stability = float(np.mean([c.stability_score for c in conditions]))

    # Compute trapezoidal normalized AUC across severity tiers 1 -> 2 per degradation family.
    family_aucs: list[float] = []
    by_family: dict[str, dict[int, float]] = {}
    for c in conditions:
        by_family.setdefault(c.condition_name, {})[c.severity_level] = c.stability_score
    for levels in by_family.values():
        if 1 in levels and 2 in levels:
            family_aucs.append(0.5 * (levels[1] + levels[2]))
    auc_stability = float(np.mean(family_aucs)) if family_aucs else overall_stability

    worst = min(conditions, key=lambda c: c.stability_score)
    return PerturbationReport(
        overall_stability_score=overall_stability,
        auc_stability=auc_stability,
        worst_condition=f"{worst.condition_name}:sev{worst.severity_level}",
        max_flip_rate=max(c.flip_rate for c in conditions),
        max_jsd=max(c.max_jsd for c in conditions),
        conditions=conditions,
    )
