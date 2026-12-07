from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from engine.dataset.models import DatasetSample

FLOODNET_CLASSES: tuple[str, ...] = (
    "Background",
    "Building-flooded",
    "Building-non-flooded",
    "Road-flooded",
    "Road-non-flooded",
    "Water",
    "Tree",
    "Vehicle",
    "Pool",
    "Grass",
)

_IMAGE_EXTENSIONS: frozenset[str] = frozenset({".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp"})


def _resolve_path(raw_path: str | Path | None, base_dir: Path) -> Path | None:
    if raw_path is None or raw_path == "":
        return None
    p = Path(raw_path)
    return p if p.is_absolute() else (base_dir / p)


def _record_to_sample(record: dict[str, Any], idx: int, base_dir: Path, default_split: str = "train") -> DatasetSample:
    sample_id = str(record.get("sample_id") or record.get("id") or f"sample-{idx:05d}")
    contributor_id = str(record.get("contributor_id") or record.get("contributor") or "default-contributor")
    uav_id = str(record.get("uav_id") or record.get("uav") or "uav-unknown")
    split = str(record.get("split") or default_split)
    raw_img = record.get("image_path") or record.get("image") or record.get("filename")
    image_path = _resolve_path(raw_img, base_dir)
    raw_label = record.get("label") if "label" in record else record.get("class")
    label = str(raw_label) if raw_label not in (None, "") else None

    reserved = {
        "sample_id",
        "id",
        "contributor_id",
        "contributor",
        "uav_id",
        "uav",
        "split",
        "image_path",
        "image",
        "filename",
        "label",
        "class",
        "metadata",
    }
    meta: dict[str, Any] = {}
    if isinstance(record.get("metadata"), dict):
        meta.update(record["metadata"])
    for key, val in record.items():
        if key not in reserved:
            meta[key] = val

    return DatasetSample(
        sample_id=sample_id,
        contributor_id=contributor_id,
        uav_id=uav_id,
        split=split,
        image_path=image_path,
        label=label,
        metadata=meta,
    )


def load_floodnet_manifest(
    manifest_path: Path,
    *,
    root_dir: Path | None = None,
    default_split: str = "train",
) -> list[DatasetSample]:
    """Load FloodNet-compatible dataset samples from a JSON or CSV manifest."""
    path = Path(manifest_path)
    if not path.is_file():
        raise FileNotFoundError(f"Manifest file not found: {path}")
    base_dir = Path(root_dir) if root_dir is not None else path.parent
    suffix = path.suffix.lower()

    if suffix == ".json":
        raw = json.loads(path.read_text(encoding="utf-8"))
        records = raw["samples"] if isinstance(raw, dict) and "samples" in raw else raw
        if not isinstance(records, list):
            raise ValueError("JSON manifest must be a list of records or {'samples': [...]}")
        return [_record_to_sample(rec, i, base_dir, default_split) for i, rec in enumerate(records)]

    if suffix == ".csv":
        samples: list[DatasetSample] = []
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for idx, row in enumerate(reader):
                samples.append(_record_to_sample(dict(row), idx, base_dir, default_split))
        return samples

    raise ValueError(f"Unsupported manifest extension {suffix!r} (expected .json or .csv)")


def _infer_label_from_mask(mask_path: Path) -> str | None:
    try:
        with Image.open(mask_path) as mask_img:
            arr = np.asarray(mask_img, dtype=np.int64)
        if arr.ndim == 3:
            arr = arr[:, :, 0]
        vals, counts = np.unique(arr, return_counts=True)
        # Prefer dominant foreground semantic class if non-background pixels exist.
        fg_pairs = [(int(v), int(c)) for v, c in zip(vals, counts, strict=True) if 0 < int(v) < len(FLOODNET_CLASSES)]
        if fg_pairs:
            best_cls = max(fg_pairs, key=lambda pair: pair[1])[0]
            return FLOODNET_CLASSES[best_cls]
        dominant = int(vals[int(np.argmax(counts))])
        if 0 <= dominant < len(FLOODNET_CLASSES):
            return FLOODNET_CLASSES[dominant]
    except Exception:
        return None
    return None


def discover_floodnet_samples(
    dataset_root: Path,
    *,
    splits: Sequence[str] = ("train", "val", "test"),
    default_contributor_id: str = "floodnet-corpus",
    default_uav_id: str = "uav-floodnet",
) -> list[DatasetSample]:
    """Discover FloodNet samples from directory splits (`<split>-org-img`, class folders, or manifests)."""
    root = Path(dataset_root)
    if not root.is_dir():
        raise FileNotFoundError(f"Dataset root directory not found: {root}")

    for candidate_name in ("manifest.json", "labels.csv"):
        top_manifest = root / candidate_name
        if top_manifest.is_file():
            return load_floodnet_manifest(top_manifest, root_dir=root)

    discovered: list[DatasetSample] = []
    for split in splits:
        split_dir = root / split
        if not split_dir.is_dir():
            continue

        split_manifest = None
        for m_name in ("manifest.json", "labels.csv"):
            m_path = split_dir / m_name
            if m_path.is_file():
                split_manifest = m_path
                break
        if split_manifest is not None:
            discovered.extend(
                load_floodnet_manifest(split_manifest, root_dir=split_dir, default_split=split)
            )
            continue

        org_dir = split_dir / f"{split}-org-img"
        lbl_dir = split_dir / f"{split}-label-img"
        if org_dir.is_dir():
            for img_path in sorted(org_dir.iterdir()):
                if not img_path.is_file() or img_path.suffix.lower() not in _IMAGE_EXTENSIONS:
                    continue
                label: str | None = None
                mask_path: Path | None = None
                if lbl_dir.is_dir():
                    for cand_mask in (
                        lbl_dir / f"{img_path.stem}_lab.png",
                        lbl_dir / f"{img_path.stem}.png",
                    ):
                        if cand_mask.is_file():
                            mask_path = cand_mask
                            label = _infer_label_from_mask(cand_mask)
                            break
                meta: dict[str, Any] = {}
                if mask_path is not None:
                    meta["mask_path"] = str(mask_path)
                discovered.append(
                    DatasetSample(
                        sample_id=f"{split}-{img_path.stem}",
                        contributor_id=default_contributor_id,
                        uav_id=default_uav_id,
                        split=split,
                        image_path=img_path,
                        label=label,
                        metadata=meta,
                    )
                )
            continue

        # Class-subdirectory layout: <root>/<split>/<class_name>/*.jpg
        subdirs = sorted(d for d in split_dir.iterdir() if d.is_dir())
        if subdirs:
            for class_dir in subdirs:
                for img_path in sorted(class_dir.iterdir()):
                    if not img_path.is_file() or img_path.suffix.lower() not in _IMAGE_EXTENSIONS:
                        continue
                    discovered.append(
                        DatasetSample(
                            sample_id=f"{split}-{class_dir.name}-{img_path.stem}",
                            contributor_id=default_contributor_id,
                            uav_id=default_uav_id,
                            split=split,
                            image_path=img_path,
                            label=class_dir.name,
                        )
                    )
            continue

        # Flat directory fallback
        for img_path in sorted(split_dir.iterdir()):
            if not img_path.is_file() or img_path.suffix.lower() not in _IMAGE_EXTENSIONS:
                continue
            discovered.append(
                DatasetSample(
                    sample_id=f"{split}-{img_path.stem}",
                    contributor_id=default_contributor_id,
                    uav_id=default_uav_id,
                    split=split,
                    image_path=img_path,
                )
            )

    return discovered


def _render_synthetic_class_tile(
    label: str,
    *,
    size: int,
    rng: np.random.Generator,
    radiometric_bias: float = 0.0,
) -> np.ndarray:
    """Synthesize a deterministic FloodNet-like aerial RGB patch for a target class."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
    img = np.zeros((size, size, 3), dtype=np.float64)

    if label == "Water":
        ripple = 6.0 * np.sin(xx / 5.0 + rng.uniform(0, 3.14)) + 4.0 * np.cos(yy / 7.0)
        img[:, :, 0] = 28.0 + ripple
        img[:, :, 1] = 82.0 + ripple
        img[:, :, 2] = 128.0 + 1.2 * ripple
    elif label == "Grass":
        tex = 14.0 * np.sin(xx / 2.5) * np.cos(yy / 2.5) + rng.normal(0.0, 6.0, (size, size))
        img[:, :, 0] = 58.0 + 0.6 * tex
        img[:, :, 1] = 148.0 + tex
        img[:, :, 2] = 52.0 + 0.5 * tex
    elif label == "Building-non-flooded":
        img[:, :, :] = np.array([120.0, 118.0, 110.0]) + rng.normal(0.0, 3.0, (size, size, 3))
        x0 = int(rng.integers(14, size // 3))
        y0 = int(rng.integers(14, size // 3))
        w = int(rng.integers(size // 3, size // 2))
        h = int(rng.integers(size // 3, size // 2))
        arr_u8 = np.clip(img, 0, 255).astype(np.uint8)
        cv2.rectangle(arr_u8, (x0, y0), (min(size - 4, x0 + w), min(size - 4, y0 + h)), (210, 195, 175), -1)
        cv2.rectangle(arr_u8, (x0, y0), (min(size - 4, x0 + w), min(size - 4, y0 + h)), (65, 60, 58), 2)
        img = arr_u8.astype(np.float64)
    elif label == "Road-non-flooded":
        img[:, :, :] = np.array([86.0, 88.0, 92.0]) + rng.normal(0.0, 4.0, (size, size, 3))
        arr_u8 = np.clip(img, 0, 255).astype(np.uint8)
        cv2.line(arr_u8, (0, size // 2), (size - 1, size // 2), (235, 225, 140), 3)
        cv2.line(arr_u8, (0, size // 4), (size - 1, size // 4), (175, 175, 175), 2)
        cv2.line(arr_u8, (0, (3 * size) // 4), (size - 1, (3 * size) // 4), (175, 175, 175), 2)
        img = arr_u8.astype(np.float64)
    else:  # Building-flooded or fallback
        muddy = 8.0 * np.sin(xx / 4.0) + rng.normal(0.0, 4.0, (size, size))
        img[:, :, 0] = 92.0 + muddy
        img[:, :, 1] = 88.0 + muddy
        img[:, :, 2] = 68.0 + muddy
        arr_u8 = np.clip(img, 0, 255).astype(np.uint8)
        cv2.rectangle(arr_u8, (size // 4, size // 4), ((3 * size) // 4, (3 * size) // 4), (205, 145, 115), -1)
        cv2.rectangle(arr_u8, (size // 4, size // 4), ((3 * size) // 4, (3 * size) // 4), (45, 42, 38), 2)
        img = arr_u8.astype(np.float64)

    img += rng.normal(0.0, 2.5, size=(size, size, 3)) + radiometric_bias
    return np.clip(img, 0, 255).astype(np.uint8)


def generate_synthetic_floodnet_samples(
    *,
    samples_per_class: int = 12,
    classes: Sequence[str] = (
        "Water",
        "Grass",
        "Building-non-flooded",
        "Road-non-flooded",
    ),
    image_size: int = 128,
    split: str = "train",
    contributor_ids: Sequence[str] = ("contrib-a", "contrib-b"),
    seed: int = 42,
    radiometric_bias: float = 0.0,
) -> list[DatasetSample]:
    """Generate deterministic FloodNet-style UAV RGB test samples offline."""
    rng = np.random.default_rng(seed)
    samples: list[DatasetSample] = []
    idx = 0
    for cls_name in classes:
        for _ in range(samples_per_class):
            contrib = contributor_ids[idx % len(contributor_ids)]
            rgb = _render_synthetic_class_tile(
                cls_name,
                size=image_size,
                rng=rng,
                radiometric_bias=radiometric_bias,
            )
            samples.append(
                DatasetSample(
                    sample_id=f"{split}-{cls_name.lower()}-{idx:04d}",
                    contributor_id=contrib,
                    uav_id=f"uav-{(idx % 3) + 1:02d}",
                    split=split,
                    image_rgb=rgb,
                    label=cls_name,
                    metadata={"synthetic": True, "image_size": image_size},
                )
            )
            idx += 1
    return samples
