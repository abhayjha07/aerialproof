"""Describe newly added training patches from topographic source records and pixels."""

import gzip
import json
from collections import Counter, defaultdict

import cv2
import numpy as np
from shapely.geometry import Point, shape

from training.data import write
from training.data_v3 import chip, inventory
from training.prepare import eligible
from training.sites_v3 import CACHE, LAYERS3, REPORT


def main():
    rows, _ = inventory()
    info = json.loads((REPORT / "inventory.json").read_bytes())
    groups = defaultdict(list)
    for row in rows:
        if (
            row["split"] == "train"
            and row["tile"].startswith("v3-")
            and row["label"] in (2, 3)
        ):
            groups[row["tile"], row["label"]].append(row)
    result = {"2": Counter(), "3": Counter()}
    for (tile, k), group in groups.items():
        cnt = result[str(k)]
        source = info["parents"][tile]
        raw = (CACHE / tile / (LAYERS3[k] + ".gz")).read_bytes()
        features = [
            (shape(r["geometry"]), r["properties"])
            for r in json.loads(gzip.decompress(raw))
            if eligible(r["properties"], k, source["year"])
        ]
        for r in group:
            cnt["n"] += 1
            cnt[str(source["year"])] += 1
            im = np.array(chip(r))
            gray = cv2.cvtColor(im, cv2.COLOR_RGB2GRAY)
            cnt["dark"] += int(gray.mean() < 70)
            cnt["green_dominant"] += int(
                im[:, :, 1].mean() > max(im[:, :, 0].mean(), im[:, :, 2].mean())
            )
            cnt["low_texture"] += int(gray.std() < 10)
            point = Point(
                source["x"] + (r["x"] + 32.5) / 8,
                source["y"] + 256 - (r["y"] + 32.5) / 8,
            )
            matches = [p for g, p in features if g.is_valid and g.contains(point)]
            if len(matches) != 1:
                cnt["unresolved"] += 1
                continue
            p = matches[0]
            if k == 3:
                cnt[p["type"]] += 1
            else:
                cnt[p["functie"]] += 1
                cnt[p["fysiek_voorkomen"]] += 1
                cnt[p.get("plus_fysiek_voorkomen") or "unspecified paving subtype"] += 1
    write(REPORT / "additions.json", result)


if __name__ == "__main__":
    main()
