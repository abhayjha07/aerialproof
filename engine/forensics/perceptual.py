from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy import fft
from PIL import Image

try:
    import cv2
except ImportError:  # Pyodide fallback uses NumPy/Pillow/SciPy only.
    cv2 = None  # type: ignore[assignment]

from engine.forensics.spatial import _validate_rgb_image


def _to_grayscale_u8(image_rgb: np.ndarray) -> np.ndarray:
    rgb = _validate_rgb_image(image_rgb)
    if cv2 is not None:
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    return np.clip(np.rint(0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]), 0, 255).astype(np.uint8)


def _resize(gray: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    if cv2 is not None:
        return cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
    return np.asarray(Image.fromarray(gray).resize(size, resample=Image.Resampling.BOX))


def compute_dhash(image_rgb: np.ndarray) -> int:
    """Compute a 64-bit horizontal difference hash (dHash) over a 9x8 grayscale thumbnail."""
    gray = _to_grayscale_u8(image_rgb)
    resized = _resize(gray, (9, 8))
    diff = resized[:, 1:] > resized[:, :-1]
    hash_val = 0
    for bit in diff.ravel():
        hash_val = (hash_val << 1) | int(bool(bit))
    return hash_val


def compute_phash(image_rgb: np.ndarray) -> int:
    """Compute a 64-bit DCT perceptual hash (pHash) excluding the (0, 0) DC component."""
    gray = _to_grayscale_u8(image_rgb).astype(np.float64)
    resized = _resize(gray, (32, 32))
    dct = fft.dctn(resized, type=2, norm="ortho")
    low_freq = dct[:8, :8].ravel()
    ac_coeffs = low_freq[1:]
    median_val = float(np.median(ac_coeffs))

    hash_val = 0
    for idx, coeff in enumerate(low_freq):
        bit = 0 if idx == 0 else int(coeff > median_val)
        hash_val = (hash_val << 1) | bit
    return hash_val


def hamming_distance(h1: int, h2: int) -> int:
    """Compute exact Hamming bit distance between two non-negative integer hashes."""
    if h1 < 0 or h2 < 0:
        raise ValueError(f"Perceptual hashes must be non-negative integers, got {h1}, {h2}")
    return (h1 ^ h2).bit_count()


def format_hash_hex(hash_val: int) -> str:
    """Format a 64-bit integer hash as a 16-character lowercase hex string."""
    if hash_val < 0 or hash_val >= (1 << 64):
        raise ValueError(f"Hash value out of 64-bit range: {hash_val}")
    return f"{hash_val:016x}"


@dataclass(slots=True)
class _BKNode:
    hash_val: int
    item_ids: list[str] = field(default_factory=list)
    children: dict[int, _BKNode] = field(default_factory=dict)


class BKTree:
    """Deterministic Burkhard-Keller Tree for fast near-duplicate Hamming search."""

    def __init__(self) -> None:
        self._root: _BKNode | None = None
        self._count: int = 0

    def __len__(self) -> int:
        return self._count

    def insert(self, item_id: str, hash_val: int) -> None:
        """Insert `(item_id, hash_val)` into the BK-Tree."""
        if hash_val < 0:
            raise ValueError(f"hash_val must be non-negative, got {hash_val}")
        if self._root is None:
            self._root = _BKNode(hash_val=hash_val, item_ids=[item_id])
            self._count += 1
            return

        node = self._root
        while True:
            dist = hamming_distance(hash_val, node.hash_val)
            if dist == 0:
                if item_id not in node.item_ids:
                    node.item_ids.append(item_id)
                    self._count += 1
                return
            child = node.children.get(dist)
            if child is None:
                node.children[dist] = _BKNode(hash_val=hash_val, item_ids=[item_id])
                self._count += 1
                return
            node = child

    def query(self, hash_val: int, max_distance: int) -> list[tuple[str, int, int]]:
        """Return `(item_id, stored_hash, distance)` within `max_distance`, sorted by distance."""
        if hash_val < 0:
            raise ValueError(f"hash_val must be non-negative, got {hash_val}")
        if max_distance < 0:
            raise ValueError(f"max_distance must be >= 0, got {max_distance}")
        if self._root is None:
            return []

        matches: list[tuple[str, int, int]] = []
        stack: list[_BKNode] = [self._root]
        while stack:
            node = stack.pop()
            dist = hamming_distance(hash_val, node.hash_val)
            if dist <= max_distance:
                for item_id in node.item_ids:
                    matches.append((item_id, node.hash_val, dist))
            low = dist - max_distance
            high = dist + max_distance
            for edge_dist, child in node.children.items():
                if low <= edge_dist <= high:
                    stack.append(child)

        matches.sort(key=lambda entry: (entry[2], entry[0], entry[1]))
        return matches
