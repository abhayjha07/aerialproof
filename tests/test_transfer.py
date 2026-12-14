"""No network, model weights, torch or geospatial stack needed."""

import numpy as np
import pytest

from training.acquire import WIDTH, sources
from training.data import phash, validate
from training.metrics import calibrate, paired, selective


def row():
    return {
        "split": "train",
        "town": "amsterdam",
        "year": 2025,
        "tile": "amsterdam-00",
        "label": 0,
        "x": 0,
        "y": 0,
        "purity": 1.0,
        "path": "amsterdam-00-0-0.png",
        "sha": "a",
        "phash": "0",
    }


def test_no_tile_or_city_overlap():
    tiles = list(sources())
    assert len({t[2] for t in tiles}) == len(tiles)
    for i, (split, town, _, x, y, year) in enumerate(tiles):
        assert (year == 2024) == (split == "test")
        for other, name, _, xx, yy, _ in tiles[:i]:
            assert max(abs(xx - x), abs(yy - y)) >= WIDTH
            if other != split:
                assert name != town
                assert np.hypot(xx - x, yy - y) > 10000


@pytest.mark.parametrize(
    "change",
    [
        {"split": "test"},
        {"town": "breda"},
        {"purity": 0.9},
        {"year": 2024},
        {"label": 4},
        {"label": None},
        {"x": -1},
    ],
)
def test_reject_bad_crop(change):
    with pytest.raises(ValueError):
        validate([dict(row(), **change)])


def test_reject_duplicates_and_overlap():
    assert validate([row()]) == {"train": [1, 0, 0, 0]}
    for x, h in [(40, "ffff"), (90, "3f")]:
        with pytest.raises(ValueError):
            validate(
                [
                    row(),
                    dict(row(), x=x, path=f"amsterdam-00-{x}-0.png", sha="b", phash=h),
                ]
            )
    assert phash(np.zeros((64, 64, 3), np.uint8)) == 0


def test_calibration_partition_and_threshold():
    rows = [
        {"label": i % 4, "split": "calibration", "town": str(i % 3)} for i in range(120)
    ]
    logits = np.tile(np.eye(4), (30, 1))
    t, threshold = calibrate(rows, logits)
    assert 0.25 <= t < 1 and threshold == 0.5
    assert calibrate(rows, logits * 0)[1] is None
    assert selective([0], [[1, 1, 1, 1]], threshold)["inconclusive"] == 1
    assert paired(rows, logits, logits)["macro_f1"] == [0, 0]
    rows[0]["split"] = "test"
    with pytest.raises(ValueError):
        calibrate(rows, logits)
