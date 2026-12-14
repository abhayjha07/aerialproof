"""Post-hoc diagnosis and training-only contact sheets. No label changes."""

import json
import random

import cv2
import numpy as np
from PIL import Image

from training.acquire import CACHE
from training.data import DOCS, SEED, write
from training.sites_v3 import REPORT, WORK


def historical():
    rows = {
        r["path"]: r
        for r in map(json.loads, (DOCS / "manifest.jsonl").read_text().splitlines())
    }
    calls = list(map(json.loads, (DOCS / "decisions.jsonl").read_text().splitlines()))
    summaries = {}
    canvas = Image.new("RGB", (960, 480))
    for line, (k, c) in enumerate([(3, 1), (3, 2), (2, 0), (2, 1)]):
        options = [
            rows[p["path"]] for p in calls if p["truth"] == k and p["mobile"] == c
        ]
        chosen = random.Random(SEED).sample(options, 8)
        for j, r in enumerate(chosen):
            u, v = r["x"], r["y"]
            with Image.open(CACHE / r["tile"] / "rgb.jpg") as im:
                canvas.paste(
                    im.crop((u - 48, v - 48, u + 112, v + 112)).resize((118, 118)),
                    (120 * j, 120 * line),
                )
        summaries[f"{k}_to_{c}"] = [r["path"] for r in chosen]
    canvas.save(WORK / "historical.png")
    for k in (2, 3):
        bins = {}
        for p in calls:
            if p["truth"] != k:
                continue
            r = rows[p["path"]]
            rgb = np.array(Image.open("dist/v2/crops/" + p["path"]).convert("RGB"))
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            subsets = [
                "all",
                "dark" if gray.mean() < 70 else "lighter",
                "flat" if gray.std() < 10 else "textured",
                "green"
                if rgb[:, :, 1].mean() > max(rgb[:, :, 0].mean(), rgb[:, :, 2].mean())
                else "other",
                "partial" if r["purity"] < 0.95 else "interior",
            ]
            for name in subsets:
                group = bins.setdefault(name, [0, 0])
                group[0] += int(p["mobile"] == k)
                group[1] += 1
        summaries[str(k)] = bins
    write(REPORT / "v2-diagnosis.json", summaries)


def sheets(rows):
    from training.data_v3 import chip

    for k in range(4):
        examples = [
            r
            for r in rows
            if r["label"] == k and r["split"] == "train" and r["tile"].startswith("v3-")
        ]
        rng = random.Random(SEED)
        rng.shuffle(examples)
        distinct = list({r["tile"]: r for r in examples}.values())
        canvas = Image.new("RGB", (800, 400))
        for i, r in enumerate(distinct[:32]):
            canvas.paste(
                chip(r, True).resize((98, 98)), (100 * (i % 8), 100 * (i // 8))
            )
        canvas.save(WORK / f"class{k}.png")


if __name__ == "__main__":
    historical()
    if (REPORT / "manifest.jsonl").exists():
        from training.data_v3 import inventory

        sheets(inventory()[0])
