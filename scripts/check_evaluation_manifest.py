"""Offline preflight for a proposed external aerial evaluation manifest."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from typing import Literal

import numpy as np
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field

from engine.attacks.pipeline import MISSION_CLASSES
from engine.crypto.hashing import hash_file
from engine.forensics.perceptual import compute_phash, hamming_distance

ROOT = Path(__file__).resolve().parents[1]
SPLITS = ("train", "calibration", "evaluation")
PHASH_REVIEW_DISTANCE = 6
Fingerprint = tuple[str, str, str, int]


class Original(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    label: str
    split: Literal["train", "calibration", "evaluation"]
    group: str = Field(min_length=1)
    group_evidence: str = Field(min_length=1)


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    dataset: str
    version: str
    source: str
    license: str
    attribution: str
    samples: list[Original]


def _fingerprint(path: Path) -> tuple[str, int]:
    digest = hash_file(path).sha256
    with Image.open(path) as image:
        rgb = np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
    return digest, compute_phash(rgb)


def inspect_manifest(manifest: Manifest, image_root: Path, reference_dir: Path) -> dict:
    """Check declared groups and screen visual similarity before scoring."""
    images = {split: Counter() for split in SPLITS}
    groups = {split: defaultdict(set) for split in SPLITS}
    split_by_group: dict[str, str] = {}
    group_by_path: dict[str, str] = {}
    fingerprints: list[Fingerprint] = []
    blockers = []
    image_root = image_root.resolve()
    seen_paths: set[Path] = set()
    for entry in sorted(manifest.samples, key=lambda row: row.path):
        path = (image_root / entry.path).resolve()
        if Path(entry.path).is_absolute() or not path.is_relative_to(image_root) or path in seen_paths:
            raise ValueError(f"Expected a unique path relative to the dataset root: {entry.path}")
        seen_paths.add(path)
        if entry.label not in MISSION_CLASSES:
            raise ValueError(f"Unmapped classifier label: {entry.label}")
        group = entry.group.strip()
        if not group or group.casefold() in {"unknown", "unavailable"} or not entry.group_evidence.strip():
            raise ValueError(f"Missing flight, scene or event evidence for {entry.path}")
        if split_by_group.setdefault(group, entry.split) != entry.split:
            raise ValueError(f"Group {group!r} crosses split boundaries")
        digest, phash = _fingerprint(path)
        if digest != entry.sha256:
            raise ValueError(f"SHA-256 differs from the manifest for {entry.path}")
        fingerprints.append((entry.path, entry.split, digest, phash))
        group_by_path[entry.path] = group
        images[entry.split][entry.label] += 1
        groups[entry.split][entry.label].add(group)

    reference_paths = sorted(reference_dir.glob("*.jpg"))
    if not reference_paths:
        raise ValueError("The reference inventory has no JPEGs")
    references = [(p.name, "reference", *_fingerprint(p)) for p in reference_paths]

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
    for entry in fingerprints:
        if entry[1] == "evaluation":
            for reference in references:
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--image-root", type=Path, required=True)
    parser.add_argument("--reference-dir", type=Path, default=ROOT / "assets/demo_uav")
    args = parser.parse_args()
    try:
        manifest = Manifest.model_validate_json(args.manifest.read_bytes())
        report = inspect_manifest(manifest, args.image_root, args.reference_dir)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Evaluation preflight failed: {exc}\n")
    print(json.dumps(report, indent=2))
    return int(report["status"] == "blocked")


if __name__ == "__main__":
    raise SystemExit(main())
