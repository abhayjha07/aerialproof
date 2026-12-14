import numpy as np
import pytest

from training.data_v3 import check, store
from training.select_v3 import rank
from training.sites_v3 import audit, schedule


def test_geographic_lock():
    audit()
    tiles = list(schedule())
    assert len(tiles) == 324
    assert len({r[1] for r in tiles if r[0] == "test"}) == 10


def sample():
    s, t, key, _, _, year = next(schedule())
    return {
        "tile": key,
        "town": t,
        "year": year,
        "split": s,
        "label": 3,
        "x": 0,
        "y": 0,
        "path": key + "-0-0.png",
        "sha": "a",
        "context": "b",
        "purity": 1.0,
        "phash": "0",
        "wide_hash": "0",
    }


def test_v3_partitions_and_duplicates():
    row = sample()
    assert check([row]) == {"train": [0, 0, 0, 1]}
    with pytest.raises(ValueError, match="partition"):
        check([{**row, "split": "test"}])
    with pytest.raises(ValueError, match="partition"):
        check(
            [
                {
                    **row,
                    "tile": "breda-00",
                    "town": "breda",
                    "split": "test",
                    "year": 2024,
                }
            ]
        )
    other = {
        **row,
        "x": 96,
        "path": row["tile"] + "-96-0.png",
        "sha": "c",
        "context": "d",
        "phash": "ffff",
    }
    with pytest.raises(ValueError, match="Duplicate"):
        check([row, other])


def test_context_at_boundary_preserves_target(monkeypatch, tmp_path):
    from training import data_v3
    from training.data import phash

    monkeypatch.setattr(data_v3, "WORK", tmp_path)
    for key in ("sha", "context"):
        (tmp_path / key).mkdir()
    row = sample()
    del row["sha"], row["context"], row["wide_hash"]
    rgb = np.random.default_rng(0).integers(0, 255, (128, 128, 3), dtype=np.uint8)
    row["phash"] = f"{phash(rgb[:64, :64]):016x}"
    store(row, rgb)
    wide = np.asarray(data_v3.chip(row, True))
    np.testing.assert_array_equal(wide[32:96, 32:96], np.asarray(data_v3.chip(row)))
    assert (wide[0, 0] == rgb[0, 0]).all()
    row["context"] = "bad"
    with pytest.raises(ValueError):
        data_v3.chip(row, True)


def test_selection_uses_validation_only():
    v = {
        "macro_f1": 0.8,
        "balanced_accuracy": 0.85,
        "per_class": [{"recall": 0.7, "f1": 0.8}] * 4,
        "ece": 0.05,
    }
    a = {"regions": {"first": 0.6, "second": 0.7}, "validation": v}
    b = {**a, "validation": {**v, "macro_f1": 0.79}, "test": {"accuracy": 1}}
    assert rank(a) > rank(b)


def test_registry_rejects_unknown_and_changed_weights(monkeypatch, tmp_path):
    from training import registry

    with pytest.raises(ValueError, match="Unknown"):
        registry.resolve("v9")
    monkeypatch.setattr(registry, "BASE", tmp_path)
    (tmp_path / "baseline.onnx").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Unregistered"):
        registry.load("baseline")


def test_registry_tensor_and_underlying_app_preprocessing():
    from PIL import Image

    from training.registry import tensor

    im = Image.new("RGB", (64, 64), (255, 0, 127))
    x = tensor(im, "v3")
    assert x.shape == (1, 3, 224, 224)
    np.testing.assert_allclose(
        x[0, :, 0, 0],
        [(1 - 0.485) / 0.229, -0.456 / 0.224, (127 / 255 - 0.406) / 0.225],
        atol=1e-6,
    )
    assert tensor(im, "baseline").shape == (1, 3, 64, 64)


def test_retired_context_uses_same_target(tmp_path, monkeypatch):
    from PIL import Image

    from training import score_v3
    from training.data import sha

    rgb = np.random.default_rng(123).integers(0, 256, (200, 200, 3), dtype=np.uint8)
    path = tmp_path / "crop.png"
    Image.fromarray(rgb[54:118, 61:125]).save(path)
    row = {
        "path": str(path),
        "sha": sha(path.read_bytes()),
        "x": 61,
        "y": 54,
        "retired_parent": "fixture",
    }
    monkeypatch.setattr(score_v3, "historical_parent", lambda key: rgb)
    np.testing.assert_array_equal(
        np.asarray(next(score_v3.images([row], 16))), rgb[22:150, 29:157]
    )
    np.testing.assert_array_equal(
        np.asarray(next(score_v3.images([row], 8))), rgb[54:118, 61:125]
    )


def test_alternative_cannot_use_test():
    from training.score_v3 import alternative

    with pytest.raises(ValueError, match="Calibration"):
        alternative([{"split": "test"}], np.eye(4), 1.0)


def test_score_accepts_streaming_batches():
    from PIL import Image

    from training.score_v3 import predict

    class Session:
        def run(self, outputs, feed):
            assert feed["images"].shape == (2, 3, 224, 224)
            return [np.ones((2, 4))]

    stream = (Image.new("RGB", (128, 128)) for _ in range(2))
    assert predict(Session(), "v3", stream).shape == (2, 4)
