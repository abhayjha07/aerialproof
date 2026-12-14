"""Score fixed models on the complete locked split. Never use these results for selection."""

import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from training.data import SEED, manifest, read, sha, write
from training.export import RUN, benchmark, infer, session
from training.metrics import paired, report, selective
from training.train import preprocess

HISTORY = Path("docs/evaluation")


def features(im):
    a = np.asarray(im).astype(np.float32)
    return np.r_[
        a.mean((0, 1)),
        a.std((0, 1)),
        np.percentile(a, [10, 50, 90], axis=(0, 1)).ravel(),
        np.abs(np.diff(a, axis=0)).mean((0, 1)),
        np.abs(np.diff(a, axis=1)).mean((0, 1)),
    ]


def old_input(im):
    a = cv2.resize(np.asarray(im), (64, 64), interpolation=cv2.INTER_AREA)
    return a.transpose(2, 0, 1).astype(np.float32) * np.float32(1 / 255)


def diagnostic(name):
    path = Path(
        "dist/floodnet-v1"
        if name == "floodnet-challenge"
        else "dist/evaluation/naip-ap19-v1/prepared"
    )
    src = json.loads((HISTORY / f"{name}.v1.manifest.json").read_bytes())
    cfg = json.loads((HISTORY / "naip-ap19.v1.frozen.json").read_bytes())
    rows = []
    for r in src["samples"]:
        file = path / r["path"]
        if sha(file.read_bytes()) != r["sha256"]:
            raise ValueError("Diagnostic image changed")
        rows.append(
            {
                "label": cfg["classes"].index(r["label"]),
                "town": r["group"],
                "path": str(file),
            }
        )
    return rows


def main():
    rows, digest = manifest()
    sel = json.loads((RUN / "selection.json").read_bytes())
    browser = json.loads((RUN / "browser.json").read_bytes())
    graph = (RUN / "candidate.onnx").read_bytes()
    if (
        digest != sel["manifest"]
        or sel["sha256"] != sha(graph)
        or browser["sha256"] != sha(graph)
    ):
        raise ValueError("Selection mismatch")
    net = session(graph)
    old = Path("dist/evaluation/naip-ap19-v1/frozen.onnx").read_bytes()
    if (
        sha(old)
        != json.loads((HISTORY / "naip-ap19.v1.frozen.json").read_bytes())[
            "model_sha256"
        ]
    ):
        raise ValueError("Historical graph mismatch")
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = opt.inter_op_num_threads = 1
    start = perf_counter()
    incumbent = ort.InferenceSession(
        old, sess_options=opt, providers=["CPUExecutionProvider"]
    )
    runtime = {"old_init_ms": (perf_counter() - start) * 1000}
    train = [r for r in rows if r["split"] == "train"]
    stats = make_pipeline(
        StandardScaler(),
        LogisticRegression(
            C=1, class_weight="balanced", max_iter=1500, random_state=SEED
        ),
    )
    stats.fit(np.stack([features(read(r)) for r in train]), [r["label"] for r in train])
    rgb = read(train[0])
    x = old_input(rgb)[None]
    runtime["old"] = benchmark(lambda: incumbent.run(None, {"images": x}))
    runtime["stats_with_features"] = benchmark(
        lambda: stats.decision_function(features(rgb)[None])
    )
    runtime["stats_array_bytes"] = sum(
        v.nbytes
        for part in stats
        for v in vars(part).values()
        if isinstance(v, np.ndarray)
    )
    result = {"runtime": runtime, "sha256": sel["sha256"]}
    temp, cutoff = sel["temperature"], sel["threshold"]
    for split in ("validation", "test", "floodnet-challenge", "naip-ap19"):
        local = split in ("test", "validation")
        cohort = (
            [r for r in rows if r["split"] == split] if local else diagnostic(split)
        )
        out = {"historical": [], "statistical": [], "mobile": []}
        for i in range(0, len(cohort), 16):
            group = cohort[i : i + 16]
            images = [
                read(r) if local else Image.open(r["path"]).convert("RGB")
                for r in group
            ]
            out["historical"].append(
                incumbent.run(
                    None, {"images": np.stack([old_input(im) for im in images])}
                )[0]
            )
            out["statistical"].append(
                stats.decision_function(np.stack([features(im) for im in images]))
            )
            out["mobile"].append(
                infer(net, np.stack([preprocess(im).numpy() for im in images]))
            )
        z = {k: np.concatenate(v) for k, v in out.items()}
        scores = {k: report(cohort, v) for k, v in z.items()}
        scores["scaled"] = report(cohort, z["mobile"] / temp)
        scores["selective"] = selective(
            [r["label"] for r in cohort], z["mobile"] / temp, cutoff
        )
        if split == "test":
            scores["paired_vs_old"] = paired(cohort, z["mobile"], z["historical"])
            scores["paired_vs_stats"] = paired(cohort, z["mobile"], z["statistical"])
        if not local:
            prior = json.loads(
                (HISTORY / f"scene-study/{split}.scores.json").read_bytes()
            )
            if scores["historical"]["confusion"] != prior["scores"]["confusion"]:
                raise ValueError("Historical reproduction failed")
        result[split] = scores
        np.savez_compressed(RUN / f"{split}.npz", **z)
        print(
            split,
            [
                (k, round(scores[k]["accuracy"], 4), round(scores[k]["macro_f1"], 4))
                for k in z
            ],
        )
    write(RUN / "comparison.json", result)


if __name__ == "__main__":
    main()
