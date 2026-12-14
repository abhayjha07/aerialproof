"""Run the unmodified Dutch ONNX classifier against both locked diagnostics."""

import io

import cv2
import numpy as np
from PIL import Image
from scipy.special import softmax

from cli.scene_metrics import cluster_interval, summarize
from training.data import CLASSES, SEED, sha, write
from training.registry import load
from training.score_v3 import predict

from . import DOCS, ROOT, read
from .freeze import contract


def chip(row):
    data = (ROOT / row["path"]).read_bytes()
    if sha(data) != row["sha"]:
        raise ValueError("Changed chip")
    im = Image.open(io.BytesIO(data))
    if im.mode != "RGB" or im.size != (128, 128):
        raise ValueError("Invalid crop")
    return im


def metrics(rows, z, temp, cutoff):
    y = np.array([r["label"] for r in rows])
    groups = np.array([r["town"] for r in rows])
    parents = np.array([r["parent"] for r in rows])
    scaled = z.astype(float) / temp
    conf = softmax(scaled, axis=1).max(1)
    correct = scaled.argmax(1) == y
    keep = conf >= cutoff

    def subset(mask):
        accepted = mask & keep
        return {
            "n": int(mask.sum()),
            "support": np.bincount(y[mask], minlength=4).tolist(),
            "correct": int(correct[mask].sum()),
            "accuracy": float(correct[mask].mean()) if mask.any() else None,
            "accepted": int(accepted.sum()),
            "coverage": float(keep[mask].mean()) if mask.any() else None,
            "accepted_accuracy": float(correct[accepted].mean())
            if accepted.any()
            else None,
            "above_90": int((mask & (conf >= 0.90)).sum()),
            "wrong_at_90": int((mask & ~correct & (conf >= 0.90)).sum()),
        }

    return {
        "raw": summarize(y, z, allow_missing=True),
        "scaled": summarize(y, scaled, allow_missing=True),
        "interval": cluster_interval(correct, groups, SEED),
        "policy": subset(np.ones(len(y), bool)),
        "by_truth": [subset(y == i) for i in range(4)],
        "regions": {str(g): subset(groups == g) for g in np.unique(groups)},
        "acquisitions": {
            str(p): subset(parents == p)
            | {"gsd": rows[np.flatnonzero(parents == p)[0]]["gsd"]}
            for p in np.unique(parents)
        }
        if len(set(groups)) > 1
        else {},
    }


def breakdown(rows, z):
    y = np.array([r["label"] for r in rows])
    correct = y == z.argmax(1)
    rgb = np.stack([np.array(chip(r))[32:96, 32:96] for r in rows])
    gray = np.stack([cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) for img in rgb])
    red, green, blue = rgb.mean((1, 2)).T

    def counts(mask):
        return [int(correct[mask].sum()), int(mask.sum())]

    out = {}
    for key, flag in {
        "dark": gray.mean((1, 2)) < 70,
        "low_texture": gray.std((1, 2)) < 10,
        "green_dominant": green > np.maximum(red, blue),
    }.items():
        out[key] = {
            name: {"yes": counts((y == k) & flag), "no": counts((y == k) & ~flag)}
            for k, name in enumerate(CLASSES)
        }
    # Survey polygons that looked like courtyards, unpaved alleys or broad plazas.
    flagged = np.array(
        [
            r["parent"] in {"121664", "121483", "121274", "121423"} and r["label"] == 2
            for r in rows
        ]
    )
    if flagged.any():
        out["uncertain_roads"] = counts(flagged)
        out["other_roads"] = counts((y == 2) & ~flagged)
        out["without_uncertain_roads"] = counts(~flagged)
    return out


def verify(lock, info):
    if (
        lock["v3"] != contract()
        or any(lock["v3"][k] != info[k] for k in ("sha256", "temperature", "threshold"))
        or info["footprint_m"] != 16
        or list(CLASSES) != ["Building", "Grass", "Road", "Water"]
    ):
        raise ValueError("Wrong classifier or calibration")


def main():
    lock = read(DOCS / "lock.json")
    session, info = load("v3")
    verify(lock, info)
    out = {}
    for name in ("visual", "survey"):
        path = ROOT / (name + "-locked.json")
        if sha(path.read_bytes()) != lock[name]["manifest"]:
            raise ValueError("Unfrozen labels")
        rows = read(path)
        z = np.concatenate(
            [
                predict(session, "v3", map(chip, rows[i : i + 16]))
                for i in range(0, len(rows), 16)
            ]
        )
        # One-at-a-time parity also exercises the registry's normal batch size.
        single = np.concatenate([predict(session, "v3", [chip(r)]) for r in rows])
        if not np.array_equal(single.argmax(1), z.argmax(1)):
            raise ValueError("Batch disagreement")
        out[name] = metrics(rows, z, info["temperature"], info["threshold"])
        out[name]["appearance"] = breakdown(rows, z)
        out[name]["max_batch_difference"] = float(abs(single - z).max())
        write(ROOT / (name + "-logits.json"), z.tolist())
        print(name, out[name]["policy"], out[name]["scaled"]["confusion"])
    write(DOCS / "results.json", out)


if __name__ == "__main__":
    main()
