from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

import cv2
import numpy as np
import onnxruntime as ort
from scipy import fft


@runtime_checkable
class EmbeddingExtractor(Protocol):
    """Protocol for deterministic L2-normalized image embedding extractors."""

    def extract(self, images_rgb: Sequence[np.ndarray]) -> np.ndarray:
        """Extract `(N, D)` L2-normalized `float64` embeddings for a batch of RGB images."""
        ...


def _l2_normalize_rows(matrix: np.ndarray) -> np.ndarray:
    arr = np.asarray(matrix, dtype=np.float64)
    if arr.ndim != 2:
        raise ValueError(f"Expected 2D embedding matrix, got shape {arr.shape}")
    if arr.shape[0] == 0:
        return arr
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    return arr / np.maximum(norms, 1e-12)


class OnnxEmbeddingExtractor:
    """ONNX Runtime embedding extractor using CPU / CoreML execution providers."""

    def __init__(
        self,
        onnx_path: Path,
        *,
        input_name: str | None = None,
        normalize_l2: bool = True,
        imagenet_normalize: bool = False,
    ) -> None:
        self._onnx_path = Path(onnx_path)
        if not self._onnx_path.is_file():
            raise FileNotFoundError(f"ONNX embedding model not found: {self._onnx_path}")
        self._normalize_l2 = normalize_l2
        self._imagenet_normalize = imagenet_normalize

        available = set(ort.get_available_providers())
        preferred = [
            p for p in ("CoreMLExecutionProvider", "CPUExecutionProvider") if p in available
        ]
        if not preferred:
            preferred = ["CPUExecutionProvider"]

        try:
            self._session = ort.InferenceSession(str(self._onnx_path), providers=preferred)
        except Exception:
            self._session = ort.InferenceSession(
                str(self._onnx_path), providers=["CPUExecutionProvider"]
            )

        inputs = self._session.get_inputs()
        if not inputs:
            raise ValueError(f"ONNX model {self._onnx_path} defines no graph inputs")
        if input_name is not None:
            matched = [inp for inp in inputs if inp.name == input_name]
            if not matched:
                raise ValueError(
                    f"Input name {input_name!r} not found in ONNX model inputs: "
                    f"{[inp.name for inp in inputs]}"
                )
            self._input_meta = matched[0]
        else:
            self._input_meta = inputs[0]

        self._input_name: str = self._input_meta.name
        self._output_dim: int | None = self._infer_output_dim()

    def _infer_output_dim(self) -> int | None:
        outputs = self._session.get_outputs()
        if not outputs:
            return None
        shape = outputs[0].shape
        if len(shape) >= 2 and isinstance(shape[-1], int) and shape[-1] > 0:
            return int(shape[-1])
        return None

    def _prepare_batch(self, images_rgb: Sequence[np.ndarray]) -> np.ndarray:
        shape = self._input_meta.shape
        if len(shape) == 4:
            # Determine NCHW vs NHWC layout.
            nchw = shape[1] == 3 or (shape[3] != 3 and not isinstance(shape[3], int))
            if nchw:
                h_dim = shape[2] if isinstance(shape[2], int) and shape[2] > 0 else images_rgb[0].shape[0]
                w_dim = shape[3] if isinstance(shape[3], int) and shape[3] > 0 else images_rgb[0].shape[1]
            else:
                h_dim = shape[1] if isinstance(shape[1], int) and shape[1] > 0 else images_rgb[0].shape[0]
                w_dim = shape[2] if isinstance(shape[2], int) and shape[2] > 0 else images_rgb[0].shape[1]

            batch = np.empty((len(images_rgb), h_dim, w_dim, 3), dtype=np.float32)
            for idx, img in enumerate(images_rgb):
                if img.ndim != 3 or img.shape[2] != 3:
                    raise ValueError(f"Expected RGB image (H, W, 3), got {img.shape}")
                resized = (
                    cv2.resize(img, (w_dim, h_dim), interpolation=cv2.INTER_AREA)
                    if (img.shape[0] != h_dim or img.shape[1] != w_dim)
                    else img
                )
                batch[idx] = resized.astype(np.float32) / 255.0

            if self._imagenet_normalize:
                mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
                std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
                batch = (batch - mean) / std

            return np.transpose(batch, (0, 3, 1, 2)).copy() if nchw else batch

        if len(shape) == 2:
            feat_dim = shape[1] if isinstance(shape[1], int) and shape[1] > 0 else None
            rows = []
            for img in images_rgb:
                flat = img.astype(np.float32).ravel() / 255.0
                if feat_dim is not None and flat.size != feat_dim:
                    # Resize grayscale thumbnail so flattened size matches expected 2D dim cleanly.
                    side = max(1, int(np.sqrt(feat_dim)))
                    resized = cv2.resize(img, (side, side), interpolation=cv2.INTER_AREA).astype(
                        np.float32
                    ).ravel() / 255.0
                    if resized.size >= feat_dim:
                        flat = resized[:feat_dim]
                    else:
                        flat = np.pad(resized, (0, feat_dim - resized.size))
                rows.append(flat)
            return np.stack(rows, axis=0).astype(np.float32)

        raise ValueError(f"Unsupported ONNX input tensor rank {len(shape)}: shape={shape}")

    def extract(self, images_rgb: Sequence[np.ndarray]) -> np.ndarray:
        """Run ONNX Runtime inference on RGB images and return L2-normalized `(N, D)` float64."""
        if len(images_rgb) == 0:
            dim = self._output_dim or 0
            return np.empty((0, dim), dtype=np.float64)

        batch_tensor = self._prepare_batch(images_rgb)
        outputs = self._session.run(None, {self._input_name: batch_tensor})
        emb = np.asarray(outputs[0], dtype=np.float64)
        if emb.ndim > 2:
            emb = emb.reshape(emb.shape[0], -1)
        elif emb.ndim == 1:
            emb = emb.reshape(len(images_rgb), -1)

        return _l2_normalize_rows(emb) if self._normalize_l2 else emb


class SpectralSpatialEmbeddingExtractor:
    """Deterministic multi-scale spatial, spectral, and color descriptor extractor."""

    def __init__(self, feature_dim: int = 128) -> None:
        if feature_dim < 32:
            raise ValueError(f"feature_dim must be >= 32, got {feature_dim}")
        self._feature_dim = feature_dim

    @property
    def feature_dim(self) -> int:
        return self._feature_dim

    def _describe_single(self, image_rgb: np.ndarray) -> np.ndarray:
        if image_rgb.ndim != 3 or image_rgb.shape[2] != 3:
            raise ValueError(f"Expected RGB image (H, W, 3), got {image_rgb.shape}")
        rgb_u8 = (
            image_rgb
            if image_rgb.dtype == np.uint8
            else np.clip(image_rgb, 0, 255).astype(np.uint8)
        )
        rgb = rgb_u8.astype(np.float64) / 255.0
        r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]

        parts: list[np.ndarray] = []

        # 1. Per-channel moments (9 dims): mean, std, median
        for ch in (r, g, b):
            parts.append(
                np.array([float(np.mean(ch)), float(np.std(ch)), float(np.median(ch))], dtype=np.float64)
            )

        # 2. Radiometric indices (16 dims): ExG, Green-Red, Blue-Red, Saturation
        exg = 2.0 * g - r - b
        gr_idx = (g - r) / (g + r + 1e-4)
        br_idx = (b - r) / (b + r + 1e-4)
        cmax = np.maximum(np.maximum(r, g), b)
        cmin = np.minimum(np.minimum(r, g), b)
        sat = (cmax - cmin) / (cmax + 1e-4)
        for idx_map in (exg, gr_idx, br_idx, sat):
            parts.append(
                np.array(
                    [
                        float(np.mean(idx_map)),
                        float(np.std(idx_map)),
                        float(np.quantile(idx_map, 0.25)),
                        float(np.quantile(idx_map, 0.75)),
                    ],
                    dtype=np.float64,
                )
            )

        # 3. Normalized 8-bin RGB histograms (24 dims)
        for ch_idx in range(3):
            hist, _ = np.histogram(rgb_u8[:, :, ch_idx], bins=8, range=(0, 256))
            parts.append(hist.astype(np.float64) / max(float(hist.sum()), 1.0))

        # 4. Normalized 8-bin HSV Hue & Saturation histograms (16 dims)
        hsv = cv2.cvtColor(rgb_u8, cv2.COLOR_RGB2HSV)
        h_hist, _ = np.histogram(hsv[:, :, 0], bins=8, range=(0, 180))
        s_hist, _ = np.histogram(hsv[:, :, 1], bins=8, range=(0, 256))
        parts.append(h_hist.astype(np.float64) / max(float(h_hist.sum()), 1.0))
        parts.append(s_hist.astype(np.float64) / max(float(s_hist.sum()), 1.0))

        # 5. Gradient orientation histogram (16 bins) + edge & Laplacian energy (18 dims)
        gray = (0.299 * r + 0.587 * g + 0.114 * b)
        gx = cv2.Sobel(gray, cv2.CV_64F, 1, 0, ksize=3)
        gy = cv2.Sobel(gray, cv2.CV_64F, 0, 1, ksize=3)
        g_mag = np.sqrt(gx * gx + gy * gy)
        g_ang = np.mod(np.arctan2(gy, gx), np.pi)
        ori_hist, _ = np.histogram(g_ang, bins=16, range=(0.0, np.pi), weights=g_mag)
        ori_norm = ori_hist / max(float(np.sum(ori_hist)), 1e-9)
        lap_std = float(np.std(cv2.Laplacian(gray, cv2.CV_64F)))
        parts.append(ori_norm)
        parts.append(np.array([float(np.mean(g_mag)), lap_std], dtype=np.float64))

        # 6. 2x2 Spatial quadrant luminance mean & edge density (8 dims)
        h, w = gray.shape
        hm, wm = max(1, h // 2), max(1, w // 2)
        for q_gray, q_mag in (
            (gray[:hm, :wm], g_mag[:hm, :wm]),
            (gray[:hm, wm:], g_mag[:hm, wm:]),
            (gray[hm:, :wm], g_mag[hm:, :wm]),
            (gray[hm:, wm:], g_mag[hm:, wm:]),
        ):
            parts.append(np.array([float(np.mean(q_gray)), float(np.mean(q_mag))], dtype=np.float64))

        base_vec = np.concatenate(parts)

        # 7. Multi-scale 2D FFT radial bands + low-frequency 2D DCT descriptors for remaining dims.
        gray_64 = cv2.resize(gray, (64, 64), interpolation=cv2.INTER_AREA)
        centered = gray_64 - float(np.mean(gray_64))
        spectrum = np.fft.fftshift(np.fft.fft2(centered))
        log_mag = np.log1p(np.abs(spectrum))
        yy, xx = np.ogrid[:64, :64]
        rad = np.sqrt((yy - 31.5) ** 2 + (xx - 31.5) ** 2)
        n_rings = 16
        ring_edges = np.linspace(0.0, 32.0 * np.sqrt(2.0), n_rings + 1)
        ring_feats = np.zeros(n_rings, dtype=np.float64)
        for k in range(n_rings):
            mask = (rad >= ring_edges[k]) & (rad < ring_edges[k + 1])
            if np.any(mask):
                ring_feats[k] = float(np.mean(log_mag[mask]))
        ring_feats /= max(float(np.sum(ring_feats)), 1e-9)

        dct_low = fft.dctn(gray_64, type=2, norm="ortho")[:6, :6].ravel()[1:]  # 35 AC coeffs
        dct_norm = dct_low / max(float(np.linalg.norm(dct_low)), 1e-9)

        full_vec = np.concatenate([base_vec, ring_feats, dct_norm])
        if full_vec.size >= self._feature_dim:
            return full_vec[: self._feature_dim]
        return np.pad(full_vec, (0, self._feature_dim - full_vec.size))

    def extract(self, images_rgb: Sequence[np.ndarray]) -> np.ndarray:
        """Compute `(N, feature_dim)` L2-normalized float64 spectral-spatial embeddings."""
        if len(images_rgb) == 0:
            return np.empty((0, self._feature_dim), dtype=np.float64)
        rows = [self._describe_single(img) for img in images_rgb]
        return _l2_normalize_rows(np.stack(rows, axis=0))
