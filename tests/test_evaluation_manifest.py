from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from cli.evaluation_manifest import Manifest, Original, inspect_manifest
from engine.crypto.hashing import hash_file


@pytest.fixture
def images(tmp_path):
    root = tmp_path / "external"
    reference = tmp_path / "reference"
    root.mkdir()
    reference.mkdir()
    rng = np.random.default_rng(12)
    # Smooth repeated pixels leave a stable low-frequency signature across JPEG encodings.
    for index in range(3):
        tile = rng.integers(0, 256, (16, 16, 3), dtype=np.uint8)
        pixels = tile.repeat(8, axis=0).repeat(8, axis=1)
        Image.fromarray(pixels).save(root / f"scene-{index}.jpg", quality=93)
    with Image.open(root / "scene-0.jpg") as source:
        source.save(reference / "reencoded.jpg", quality=78)
    (reference / "copied.jpg").write_bytes((root / "scene-1.jpg").read_bytes())
    return root, reference


def record(root: Path, index: int, *, group: str, split: str = "evaluation", label: str = "Grass"):
    path = f"scene-{index}.jpg"
    return Original(
        path=path, sha256=hash_file(root / path).sha256, label=label,
        split=split, group=group, group_evidence="Synthetic test flight metadata",
    )


def manifest(*samples) -> Manifest:
    return Manifest(
        schema_version=1, dataset="test-double", version="1", source="fixture",
        license="fixture", attribution="fixture", samples=list(samples),
    )


def test_manifest_groups_originals_and_flags_reference_overlap(images):
    root, references = images
    report = inspect_manifest(manifest(
        record(root, 0, group="flight-a"),
        record(root, 1, group="flight-a", label="Water"),
        record(root, 2, group="flight-b"),
    ), root, references)

    evaluation = report["splits"]["evaluation"]
    assert evaluation["images"] == 3 and evaluation["groups"] == 2
    assert evaluation["by_class"]["Grass"] == {"images": 2, "groups": 2}
    assert evaluation["by_class"]["Water"] == {"images": 1, "groups": 1}
    matches = {(pair["left"], pair["right"]): pair["kind"] for pair in report["overlap_pairs"]}
    assert matches["scene-0.jpg", "reencoded.jpg"] == "review_perceptual_match"
    assert matches["scene-1.jpg", "copied.jpg"] == "exact"
    assert report["status"] == "blocked"
    assert report["metrics"] is report["intervals"] is None


def test_manifest_rejects_split_leakage_even_with_distinct_hashes(images):
    root, references = images
    proposed = manifest(
        record(root, 0, group="same-flight", split="train"),
        record(root, 1, group="same-flight"),
    )
    with pytest.raises(ValueError, match="crosses split boundaries"):
        inspect_manifest(proposed, root, references)


def test_manifest_rejects_unknown_groups_bad_labels_and_changed_bytes(images):
    root, references = images
    for candidate, reason in [
        (record(root, 0, group="unknown"), "Missing flight"),
        (record(root, 0, group="flight-a", label="Flooded"), "Unmapped classifier label"),
        (record(root, 0, group="flight-a").model_copy(update={"sha256": "0" * 64}), "SHA-256 differs"),
    ]:
        with pytest.raises(ValueError, match=reason):
            inspect_manifest(manifest(candidate), root, references)


def test_manifest_screen_completion_keeps_metrics_and_intervals_unavailable(images):
    root, references = images
    screened = manifest()
    # Four distinct originals with label coverage in one event are one group.
    rng = np.random.default_rng(613)
    labels = ["Building-non-flooded", "Grass", "Road-non-flooded", "Water"]
    for index, label in enumerate(labels):
        path = root / f"fresh-{index}.jpg"
        Image.fromarray(rng.integers(0, 256, (64, 64, 3), dtype=np.uint8)).save(path)
        screened.samples.append(Original(
            path=path.name, sha256=hash_file(path).sha256, label=label, split="evaluation",
            group="one-event", group_evidence="Synthetic fixture event boundary",
        ))
    result = inspect_manifest(screened, root, references)
    assert result["status"] == "screen_complete"
    assert result["splits"]["evaluation"]["groups"] == 1
    assert result["metrics"] is result["intervals"] is None


def test_same_split_similarity_flags_incorrectly_separated_groups(images):
    root, references = images
    (root / "scene-3.jpg").write_bytes((references / "reencoded.jpg").read_bytes())
    proposed = manifest(
        record(root, 0, group="flight-a"),
        record(root, 3, group="flight-b"),
    )
    report = inspect_manifest(proposed, root, references)
    assert any(
        match["left"] == "scene-0.jpg"
        and match["right"] == "scene-3.jpg"
        and match["kind"] == "review_perceptual_match"
        for match in report["overlap_pairs"]
    )


@pytest.mark.parametrize("field, left, right", [
    ("parent", "Tile-04", "tile-04"),
    ("bounds_wgs84", (4, 5, 6, 7), (5, 6, 7, 8)),
    ("bounds_wgs84", (4, 5, 6, 7), (6, 5, 8, 7)),
])
def test_validation_cannot_share_tile_or_boundary(images, field, left, right):
    root, refs = images
    rows = [record(root, i, group=str(i), split=split).model_copy(update={field: value})
            for i, (split, value) in enumerate([("validation", left), ("calibration", right)])]
    with pytest.raises(ValueError, match="parent|geographic"):
        inspect_manifest(manifest(*rows), root, refs)


def test_reencoded_validation_leak_into_calibration(images):
    root, refs = images
    (root / "scene-2.jpg").write_bytes((refs / "reencoded.jpg").read_bytes())
    result = inspect_manifest(manifest(record(root, 0, group="a", split="validation"),
                                       record(root, 2, group="b", split="calibration")), root, refs)
    assert result["overlap_pairs"][0]["kind"] == "review_perceptual_match"
