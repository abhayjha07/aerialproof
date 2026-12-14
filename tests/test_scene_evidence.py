"""Reconstruct Model Lab's Dutch comparison without weights or source imagery."""

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from scipy.special import softmax

from training import registry

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "docs/evaluation/model-v3"


def test_geographic_partitions_and_recorded_targets():
    owners = {}
    targets = {}
    with (REPORT / "manifest.jsonl").open() as stream:
        for line in stream:
            row = json.loads(line)
            for key in ("town", "tile", "sha", "context", "phash", "wide_hash"):
                assert owners.setdefault((key, row[key]), row["split"]) == row["split"]
            if row["split"] == "test":
                assert row["path"] not in targets
                targets[row["path"]] = row["town"], row["label"]
    assert set(owners.values()) == {"train", "validation", "calibration", "test"}
    for row in decisions():
        assert targets.pop(row["path"]) == (row["town"], row["label"])
    assert not targets


def decisions():
    with (REPORT / "decisions.jsonl").open() as stream:
        for line in stream:
            yield json.loads(line)


@pytest.mark.parametrize("version", ["v2", "v3"])
def test_lab_confusion_calibration_and_coverage(version):
    cohort = json.loads((ROOT / "web/src/data/lab.json").read_bytes())["cohorts"][0]
    stats = cohort["models"][version.upper()]["scaled"]
    _, record = registry.resolve(version)
    rows = list(decisions())
    scores = softmax(np.array([r[version] for r in rows]) / record["temperature"], axis=1)
    actual = np.array([r["label"] for r in rows])
    predicted = scores.argmax(axis=1)
    matrix = np.zeros((4, 4), dtype=int)
    np.add.at(matrix, (actual, predicted), 1)
    assert matrix.tolist() == stats["confusion"]
    correct = predicted == actual
    assert correct.mean() == pytest.approx(stats["accuracy"])
    top = scores.max(axis=1)
    bins = np.minimum((top * 10).astype(int), 9)
    ece = sum(abs((top[bins == i] - correct[bins == i]).sum()) for i in range(10)) / len(rows)
    assert ece == pytest.approx(stats["ece"], abs=1e-6)
    for point in stats["thresholds"]:
        accepted = top >= point["threshold"]
        assert accepted.mean() == pytest.approx(point["coverage"])
        if accepted.any():
            assert correct[accepted].mean() == pytest.approx(point["accuracy"])


def test_v2_rejects_missing_scale_and_resized_context(monkeypatch):
    _, info = registry.resolve("v2")
    monkeypatch.setattr(registry, "load", lambda _: (None, info))
    for size, scale in [(64, None), (64, 0.25), (128, 0.125)]:
        image = Image.fromarray(np.indices((size, size))[0].astype(np.uint8)).convert("RGB")
        result = registry.predict(image, "v2", orthophoto_gsd_m=scale)
        assert result["decision"] == "inconclusive" and "scores" not in result
