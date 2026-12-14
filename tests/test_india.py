"""Offline checks, no download and no model binaries."""

import numpy as np
import pytest

from training.data import sha
from training.india import freeze


def row():
    return {
        "split": "diagnostic",
        "town": "A",
        "epsg": 32643,
        "x": 500000,
        "y": 2400000,
        "gsd": [0.125, 0.125],
        "label": 2,
        "purity": 0.8,
        "path": "chips/test.png",
        "key": "test",
        "sha": sha(b"image"),
        "phash": "0",
        "center_hash": "f0",
    }


def test_provenance(tmp_path, monkeypatch):
    monkeypatch.setattr(freeze, "ROOT", tmp_path)
    (tmp_path / "chips").mkdir()
    (tmp_path / "chips/test.png").write_bytes(b"image")
    freeze.check(row(), "A")
    for error in [
        {"town": "B"},
        {"split": "train"},
        {"epsg": 4326},
        {"gsd": [0.125, 0.126]},
        {"purity": 0.799},
        {"sha": "changed"},
    ]:
        with pytest.raises(ValueError):
            freeze.check(row() | error, "A")


def test_target_overlap_and_duplicate():
    ref = {k: np.array([], dtype=np.uint64) for k in ("phash", "center_hash")}
    changed = {"sha": "b", "phash": "ff", "center_hash": "ffffff"}
    assert freeze.duplicate(row() | changed | {"x": 500007}, [row()], ref)
    assert not freeze.duplicate(row() | changed | {"x": 500008}, [row()], ref)
    assert freeze.duplicate(row() | {"x": 500016}, [row()], ref)
    ref["phash"] = np.array([63], dtype=np.uint64)
    assert freeze.duplicate(row(), [], ref) == "near duplicate"


def test_metric_window_and_rotation():
    rio = pytest.importorskip("rasterio")
    from training.india.geo import extract, grid, window
    from training.india.prepare import collect

    a = window(500000, 2400000)
    assert a * (32, 32) == (499996, 2400004)
    assert a * (96, 96) == (500004, 2399996)
    with (
        rio.MemoryFile() as f,
        f.open(
            driver="GTiff",
            width=256,
            height=256,
            transform=a * rio.Affine.scale(0.5),
            crs=32643,
            count=3,
            dtype="uint8",
        ) as d,
    ):
        data = np.zeros((3, 256, 256), dtype="uint8")
        data[0, 64:192, 64:192] = 255
        d.write(data)
        crs, bounds, gsd = grid(d)
        assert (
            crs == 32643
            and bounds == (499992, 2399992, 500008, 2400008)
            and gsd == [0.0625, 0.0625]
        )
        rgb = extract(d, crs, a)
        assert rgb[32:96, 32:96, 0].min() == 255 and rgb.sum() == 64 * 64 * 255
        d.transform = a * rio.Affine.rotation(5)
        with pytest.raises(ValueError, match="orientation"):
            grid(d)
        d.transform = a * rio.Affine.scale(2)
        with pytest.raises(ValueError, match="detail"):
            grid(d)
    with rio.MemoryFile() as f:
        with f.open(
            driver="GTiff",
            width=128,
            height=128,
            transform=a,
            crs=32643,
            count=3,
            dtype="uint8",
        ) as d:
            d.write(data[:, ::2, ::2])
        with pytest.raises(ValueError, match="Unaligned"):
            list(collect("tile", f.name, "A", [], a * rio.Affine.translation(1, 0)))


def test_missing_truth_and_frozen_policy():
    from cli.scene_metrics import summarize
    from training.india.score import metrics, verify

    z = np.array([[7, 0, 0, 0], [0, 7, 0, 0], [0, 0, 0, 7]], float)
    with pytest.raises(ValueError):
        summarize([0, 2, 3], z)
    result = metrics(
        [row() | {"label": k, "parent": "tile"} for k in (0, 2, 3)], z, 1, 0.6
    )
    assert result["scaled"]["balanced_accuracy"] == pytest.approx(2 / 3)
    assert result["scaled"]["per_class"][1]["recall"] is None
    assert result["scaled"]["confusion"][2][1] == 1
    assert result["policy"]["wrong_at_90"] == 1
    assert result["by_truth"][1]["coverage"] is None
    assert result["interval"]["accuracy_95"] is None
    lock = {"v3": freeze.contract()}
    info = lock["v3"] | {"footprint_m": 16}
    verify(lock, info)
    for change in [{"sha256": "other"}, {"temperature": 1}, {"threshold": 0.9}]:
        with pytest.raises(ValueError):
            verify(lock, info | change)


def test_unknown_scale_fails_closed(monkeypatch):
    from PIL import Image

    from training import registry

    class Session:
        def run(self, *args):
            return [np.array([[9.0, 0.0, 0.0, 0.0]])]

    monkeypatch.setattr(
        registry, "load", lambda _: (Session(), freeze.contract() | {"footprint_m": 16})
    )
    im = Image.fromarray(np.indices((128, 128))[0].astype(np.uint8)).convert("RGB")
    for sample, gsd in [
        (im, None),
        (im, float("nan")),
        (im, 0.25),
        (im.resize((256, 256)), 0.125),
        (im.convert("L"), 0.125),
        (Image.new("RGB", im.size), 0.125),
    ]:
        result = registry.predict(sample, "v3", orthophoto_gsd_m=gsd)
        assert (
            result["decision"] == "inconclusive"
            and "reason" in result
            and "scores" not in result
        )
    assert registry.predict(im, "v3", orthophoto_gsd_m=0.125)["decision"] == "Building"
