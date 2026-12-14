"""Manifest validation and overlap screening shared by the offline CLI tools."""

from __future__ import annotations

import hashlib
import io
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from typing import Literal

import numpy as np
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field

from engine.attacks.pipeline import MISSION_CLASSES
from engine.forensics.perceptual import compute_phash, hamming_distance

ROOT = Path(__file__).resolve().parents[1]
SPLITS = ("train", "validation", "calibration", "evaluation")
PHASH_REVIEW_DISTANCE = 6
Fingerprint = tuple[str, str, str, int]


class Original(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    label: str
    split: Literal["train", "validation", "calibration", "evaluation"]
    group: str = Field(min_length=1)
    group_evidence: str = Field(min_length=1)
    label_evidence: str | None = None
    parent: str | None = None
    bounds_wgs84: tuple[float, float, float, float] | None = None


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    dataset: str
    version: str
    source: str
    license: str
    attribution: str
    samples: list[Original]
    exclusions: dict[str, int] = Field(default_factory=dict)


def original_path(image_root: Path, entry: Original) -> Path:
    root = image_root.resolve()
    path = (root / entry.path).resolve()
    if Path(entry.path).is_absolute() or not path.is_relative_to(root):
        raise ValueError(f"Expected a path relative to the dataset root: {entry.path}")
    return path


def _fingerprint(path: Path, expected_digest: str | None = None) -> tuple[str, int]:
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if expected_digest is not None and digest != expected_digest:
        raise ValueError(f"SHA-256 differs from the manifest for {path}")
    with Image.open(io.BytesIO(raw)) as image:
        rgb = np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
    return digest, compute_phash(rgb)


def inspect_manifest(
    manifest: Manifest, image_root: Path, reference_dir: Path, *,
    development_manifest: Manifest | None = None,
) -> dict:
    """Check declared groups and screen visual similarity before scoring."""
    images = {split: Counter() for split in SPLITS}
    groups = {split: defaultdict(set) for split in SPLITS}
    split_by_group: dict[str, str] = {}
    images_by_group: dict[str, dict[str, Counter]] = {split: defaultdict(Counter) for split in SPLITS}
    group_by_path: dict[str, str] = {}
    blockers = []
    parent_splits: dict[str, str] = {}
    footprints = []
    for source in (development_manifest, manifest):
        if source is None:
            continue
        for row in source.samples:
            if row.parent is not None:
                parent = row.parent.strip().casefold()
                if not parent or parent_splits.setdefault(parent, row.split) != row.split:
                    raise ValueError(f"Missing parent or parent crosses split boundaries: {row.path}")
            if row.bounds_wgs84 is not None:
                w, s, e, n = row.bounds_wgs84
                if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
                    raise ValueError("Invalid WGS84 footprint")
                for split, (west, south, east, north) in footprints:
                    if split != row.split and w <= east and e >= west and s <= north and n >= south:
                        raise ValueError(f"Touching or overlapping geographic splits: {row.path}")
                footprints.append((row.split, row.bounds_wgs84))

    def collect(source: Manifest, root: Path) -> list[Fingerprint]:
        fingerprints = []
        seen_paths: set[Path] = set()
        for entry in sorted(source.samples, key=lambda row: row.path):
            path = original_path(root, entry)
            if path in seen_paths:
                raise ValueError(f"Expected a unique path relative to the dataset root: {entry.path}")
            seen_paths.add(path)
            if entry.label not in MISSION_CLASSES:
                raise ValueError(f"Unmapped classifier label: {entry.label}")
            group = entry.group.strip()
            if not group or group.casefold() in {"unknown", "unavailable"} or not entry.group_evidence.strip():
                raise ValueError(f"Missing flight, scene or event evidence for {entry.path}")
            if split_by_group.setdefault(group.casefold(), entry.split) != entry.split:
                raise ValueError(f"Group {group!r} crosses split boundaries")
            digest, phash = _fingerprint(path, entry.sha256)
            fingerprints.append((entry.path, entry.split, digest, phash))
            group_by_path[entry.path] = group
            images[entry.split][entry.label] += 1
            groups[entry.split][entry.label].add(group)
            images_by_group[entry.split][group][entry.label] += 1
        return fingerprints

    # Collect the candidate fingerprints last so relative paths shared by the
    # two directories still refer to the candidate in its internal group map.
    if development_manifest is None:
        reference_paths = sorted(reference_dir.glob("*.jpg"))
        if not reference_paths:
            raise ValueError("The reference inventory has no JPEGs")
        references = [(p.name, "reference", *_fingerprint(p)) for p in reference_paths]
    else:
        references = collect(development_manifest, reference_dir)
    fingerprints = collect(manifest, image_root)

    matches = []

    def compare(left: Fingerprint, right: Fingerprint, *, review_similarity: bool) -> None:
        left_path, left_split, left_sha, left_hash = left
        right_path, right_split, right_sha, right_hash = right
        exact = left_sha == right_sha
        distance = hamming_distance(left_hash, right_hash)
        if exact or (review_similarity and distance <= PHASH_REVIEW_DISTANCE):
            matches.append({
                "left": left_path, "left_split": left_split,
                "right": right_path, "right_split": right_split,
                "kind": "exact" if exact else "review_perceptual_match",
                "phash_distance": distance,
            })

    for left, right in combinations(fingerprints, 2):
        compare(left, right, review_similarity=group_by_path[left[0]] != group_by_path[right[0]])
    if development_manifest is not None:
        for left, right in combinations(references, 2):
            if left[1] != right[1]:
                compare(left, right, review_similarity=True)
    for entry in fingerprints:
        for reference in references:
            if entry[1] == "evaluation" or (development_manifest and entry[1] != reference[1]):
                compare(entry, reference, review_similarity=True)
    if matches:
        blockers.append("Exclude exact duplicates and resolve candidate perceptual matches before scoring.")
    if missing := [label for label in MISSION_CLASSES if not images["evaluation"][label]]:
        blockers.append(f"No evaluation originals for {', '.join(missing)}.")

    return {
        "dataset": manifest.dataset,
        "version": manifest.version,
        "status": "blocked" if blockers else "screen_complete",
        "blockers": blockers,
        "splits": {
            split: {
                "images": sum(images[split].values()),
                "groups": len(set().union(*groups[split].values())),
                "by_group": {
                    group: {"images": sum(counts.values()), "by_class": dict(sorted(counts.items()))}
                    for group, counts in sorted(images_by_group[split].items())
                },
                "by_class": {
                    label: {"images": images[split][label], "groups": len(groups[split][label])}
                    for label in MISSION_CLASSES
                },
            }
            for split in SPLITS
        },
        "reference_images": len(references),
        "overlap_pairs": matches,
        "phash_review_distance": PHASH_REVIEW_DISTANCE,
        "metrics": None,
        "intervals": None,
    }
