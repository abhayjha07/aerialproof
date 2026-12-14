"""Run with the application environment. Audit preprocessing and calibration before testing."""

import argparse
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.special import softmax

from training.data import DOCS, sha, write
from training.data_v3 import chip, inventory
from training.metrics import paired, report
from training.registry import load, tensor
from training.sites_v3 import MODELS, REPORT


def predict(session, version, images):
    x = np.concatenate([tensor(im, version) for im in images])
    (z,) = session.run(["logits"], {"images": x})
    if z.shape != (len(images), 4) or not np.isfinite(z).all():
        raise ValueError("Invalid logits")
    return z


def detail(rows, z, temp, cutoff):
    y = np.array([r["label"] for r in rows])
    scores = softmax(z.astype(float) / temp, axis=1)
    call = scores.argmax(1)
    correct = call == y
    conf = scores.max(1)
    keep = conf >= cutoff if cutoff is not None else np.zeros(len(y), bool)

    def group(mask):
        idx = mask & keep
        return {
            "n": int(mask.sum()),
            "accepted": int(idx.sum()),
            "coverage": float(idx.sum() / mask.sum()),
            "accepted_accuracy": float(correct[idx].mean()) if idx.any() else None,
            "wrong_at_90": int((mask & ~correct & (conf >= 0.9)).sum()),
        }

    return {
        "raw": report(rows, z),
        "scaled": report(rows, z / temp),
        "policy": group(np.ones(len(y), bool)),
        "by_truth": [group(y == k) for k in range(4)],
    }


def alternative(rows, z, temp):
    # Diagnostic only. Never apply these class-dependent thresholds to the test data.
    if any(r["split"] != "calibration" for r in rows):
        raise ValueError("Calibration only")
    y = np.array([r["label"] for r in rows])
    prob = softmax(z.astype(float) / temp, axis=1)
    call = prob.argmax(1)
    limits = []
    for k in range(4):
        limit = 1.01
        for t in (0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99):
            passed = (call == k) & (prob.max(1) >= t)
            if passed.sum() >= 30 and (y[passed] == k).mean() >= 0.95:
                limit = t
                break
        limits.append(limit)
    return {
        "by_prediction": limits,
        "calibration": detail(rows, z, temp, np.array(limits)[call])["by_truth"],
    }


def external(name):
    base = Path(
        "dist/floodnet-v1"
        if name == "floodnet-challenge"
        else "dist/evaluation/naip-ap19-v1/prepared"
    )
    src = json.loads((DOCS.parent / f"{name}.v1.manifest.json").read_bytes())
    classes = json.loads((DOCS.parent / "naip-ap19.v1.frozen.json").read_bytes())[
        "classes"
    ]
    return [
        {
            "path": str(base / r["path"]),
            "town": r["group"],
            "sha": r["sha256"],
            "label": classes.index(r["label"]),
        }
        for r in src["samples"]
    ]


@lru_cache(maxsize=1)
def historical_parent(tile):
    from training.acquire import CACHE
    from training.data_v3 import tile_rgb

    path = CACHE / tile / "rgb.jpg"
    expected = json.loads((DOCS / "inventory.json").read_bytes())["parents"][tile][
        "rgb"
    ]
    if sha(path.read_bytes()) != expected:
        raise ValueError("Retired parent mismatch")
    return tile_rgb(path)


def images(rows, field):
    for r in rows:
        if "tile" in r:
            yield chip(r, field == 16)
        else:
            path = Path(r["path"])
            if sha(path.read_bytes()) != r["sha"]:
                raise ValueError("Diagnostic digest mismatch")
            with Image.open(path) as im:
                center = im.convert("RGB")
            if field == 16 and "retired_parent" in r:
                rgb = historical_parent(r["retired_parent"])
                x, y = r["x"], r["y"]
                ix = np.clip(np.arange(x - 32, x + 96), 0, 2047)
                iy = np.clip(np.arange(y - 32, y + 96), 0, 2047)
                wide = rgb[iy[:, None], ix]
                np.testing.assert_array_equal(wide[32:96, 32:96], np.asarray(center))
                yield Image.fromarray(wide)
            else:
                yield center


def main(final):
    rows, digest = inventory()
    record = json.loads((REPORT / "selection.json").read_bytes())
    folder = MODELS / record["arm"]
    if record["manifest"] != digest:
        raise ValueError("Wrong data")
    if final:
        locked = json.loads((REPORT / "development.json").read_bytes())
        if locked["identity"] != sha((REPORT / "selection.json").read_bytes()):
            raise ValueError("Selection changed")
        for key in ("browser", "startup"):
            if (
                json.loads((REPORT / f"{key}.json").read_bytes())["sha256"]
                != record["sha256"]
            ):
                raise ValueError("Missing runtime checks")
    output = {"identity": sha((REPORT / "selection.json").read_bytes())}
    groups = (
        ["test", "retired", "floodnet-challenge", "naip-ap19"]
        if final
        else ["validation", "calibration"]
    )
    sessions = {v: load(v) for v in ("v2", "v3")}
    for split in groups:
        if split == "retired":
            cohort = [
                r
                for r in map(
                    json.loads, (DOCS / "manifest.jsonl").read_text().splitlines()
                )
                if r["split"] == "test"
            ]
            for r in cohort:
                r["retired_parent"] = r.pop("tile")
                r["path"] = str(Path("dist/v2/crops") / r["path"])
        elif split in ("floodnet-challenge", "naip-ap19"):
            cohort = external(split)
        else:
            cohort = [r for r in rows if r["split"] == split]
        outputs = {}
        output[split] = {}
        for version, (sess, spec) in sessions.items():
            z = np.concatenate(
                [
                    predict(
                        sess, version, images(cohort[i : i + 16], spec["footprint_m"])
                    )
                    for i in range(0, len(cohort), 16)
                ]
            )
            outputs[version] = z
            scored = detail(cohort, z, spec["temperature"], spec["threshold"])
            if not final and version == "v3":
                ref = np.load(folder / f"{split}.npy")
                scored["application_delta"] = float(np.max(np.abs(z - ref)))
                scored["application_disagreements"] = int(
                    (z.argmax(1) != ref.argmax(1)).sum()
                )
                if (
                    scored["application_delta"] > 0.001
                    or scored["application_disagreements"]
                ):
                    raise ValueError("Application preprocessing mismatch")
            if split == "calibration":
                scored["alternative"] = alternative(cohort, z, spec["temperature"])
            if version == "v2" and final and split != "test":
                prior = json.loads((DOCS / "comparison.json").read_bytes())[
                    "test" if split == "retired" else split
                ]
                if scored["raw"]["confusion"] != prior["mobile"]["confusion"]:
                    raise ValueError("V2 reproduction failed")
            output[split][version] = scored
            print(
                split,
                version,
                scored["raw"]["accuracy"],
                scored["raw"]["macro_f1"],
                flush=True,
            )
        if split == "test":
            output[split]["paired"] = paired(cohort, outputs["v3"], outputs["v2"])
            with (REPORT / "decisions.jsonl").open("w") as fp:
                for j, r in enumerate(cohort):
                    line = {
                        "path": r["path"],
                        "label": r["label"],
                        "town": r["town"],
                        **{v: z[j].tolist() for v, z in outputs.items()},
                    }
                    print(json.dumps(line, separators=(",", ":")), file=fp)
    write(REPORT / ("results.json" if final else "development.json"), output)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--final", action="store_true")
    main(p.parse_args().final)
