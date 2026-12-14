"""Positive and negative controls for the frozen demo graph, without fitting."""
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from engine.attacks.pipeline import MISSION_CLASSES, _load_rgb_640x480, _make_aerial_burst_views
from scripts.scene_study import DOCS, NAIP, FrozenClassifier, session_for, sha, tensor


def main():
    config = FrozenClassifier.model_validate_json((DOCS/"naip-ap19.v1.frozen.json").read_bytes())
    manifest = (DOCS/"shipped-demo.development.manifest.json").read_bytes()
    if sha(manifest) != config.development_manifest_sha256 or list(MISSION_CLASSES) != list(config.classes):
        raise ValueError("Unexpected training inventory or class order")
    sess = session_for((NAIP/"frozen.onnx").read_bytes(), config.model_sha256)
    parents, views = [], []
    for row in json.loads(manifest)["samples"]:
        raw = (Path("assets/demo_uav")/row["path"]).read_bytes()
        if sha(raw) != row["sha256"]:
            raise ValueError(row["path"])
        rgb = _load_rgb_640x480(raw)
        label = config.classes.index(row["label"])
        parents.append((rgb, label))
        sources = [rgb]
        if row["path"] == "urban_01_ontario_interchange.jpg":
            sources.append(cv2.resize(rgb[90:390, 120:520], (640, 480), interpolation=cv2.INTER_LANCZOS4))
        for source in sources:
            views.extend((view, label) for view in _make_aerial_burst_views(source))

    report = dict(sha256=config.model_sha256, classes=config.classes)
    for name, samples in (("parents", parents), ("fit_views", views)):
        y = np.array([label for _, label in samples])
        images = [Image.fromarray(rgb) for rgb, _ in samples]
        x = np.concatenate([tensor(im, config.preprocess) for im in images])
        # Independent reconstruction of training's area resize and RGB scale.
        batch = np.stack([cv2.resize(rgb, (64, 64), interpolation=cv2.INTER_AREA) for rgb, _ in samples])
        expected = batch.transpose(0, 3, 1, 2).astype(np.float32) * np.float32(1/255)
        np.testing.assert_array_equal(x, expected)
        report[name] = dict(labels=y.tolist(), predictions={})
        for variant, inputs in {
            "mission": x, "bgr_control": x[:, ::-1].copy(), "double_scale_control": x/255,
            "direct_bilinear": np.concatenate([tensor(im, config.preprocess, True) for im in images])
        }.items():
            logits, = sess.run(["logits"], {"images": inputs})
            calls = logits.argmax(1)
            report[name]["predictions"][variant] = dict(correct=int(sum(calls == y)), calls=calls.tolist())
            print(name, variant, sum(calls == y), len(y))
    out = Path("dist/scene-study/reference.json")
    out.parent.mkdir(exist_ok=True, parents=True)
    out.write_text(json.dumps(report, indent=2)+"\n")


if __name__ == "__main__":
    main()
