"""Lock the reviewed candidates and exact inference contract before scoring."""

import math
from collections import Counter

import numpy as np

from training.data import CLASSES, PURITY, sha, write
from training.sites_v3 import REPORT

from . import DOCS, ROOT, read
from .visual import EXCLUDE


def check(row, group):
    if not group or row["town"] != group or row["split"] != "diagnostic":
        raise ValueError("Group mismatch or partition leakage")
    if (
        not 32642 <= row["epsg"] <= 32647
        or not all(math.isfinite(row[k]) for k in ("x", "y"))
        or not all(0 < s <= 0.125 for s in row["gsd"])
        or len(row["gsd"]) != 2
    ):
        raise ValueError("Invalid coordinates or scale")
    k = row["label"]
    if (
        type(k) != int
        or not 0 <= k < 4
        or (row["purity"] is not None and not PURITY[k] <= row["purity"] <= 1)
    ):
        raise ValueError("Invalid label or purity")
    if (
        row["path"] != "chips/" + row["key"] + ".png"
        or sha((ROOT / row["path"]).read_bytes()) != row["sha"]
    ):
        raise ValueError("Chip integrity failure")


def duplicate(row, accepted, reference):
    if any(
        row["sha"] == r["sha"]
        or (
            r["epsg"] == row["epsg"]
            and abs(r["x"] - row["x"]) < 8
            and abs(r["y"] - row["y"]) < 8
        )
        for r in accepted
    ):
        return "duplicate or overlapping target"
    for key in ("phash", "center_hash"):
        h = int(row[key], 16)
        if np.any(np.bitwise_count(reference[key] ^ np.uint64(h)) <= 6) or any(
            (int(r[key], 16) ^ h).bit_count() <= 6 for r in accepted
        ):
            return "near duplicate"
    return None


def contract():
    return {
        "classes": list(CLASSES),
        "purity_minimum": list(PURITY),
        "native_pixel_limit_m": 0.125,
        "input_px": 128,
        "context_m": 16,
        "target_m": 8,
        "preprocess": "RGB Pillow bilinear 224, /255, ImageNet mean/std, float32 NCHW",
        "selection": sha((REPORT / "selection.json").read_bytes()),
        "sha256": "8dbd86d7d5948887f3e66c1e7ee840b4fca5159b88ad0558a773e3a9ff87187a",
        "temperature": 1.6096420657975181,
        "threshold": 0.6,
    }


def main():
    import json

    selection = read(REPORT / "selection.json")
    if (
        any(
            selection[k] != contract()[k]
            for k in ("sha256", "temperature", "threshold")
        )
        or selection["arm"] != "D"
    ):
        raise ValueError("Unexpected Dutch selection")
    prior = (REPORT / "manifest.jsonl").read_bytes()
    if sha(prior) != selection["manifest"]:
        raise ValueError("Changed Dutch reference")
    dutch = [json.loads(r) for r in prior.splitlines()]
    reference = {
        k: np.array([int(r[field], 16) for r in dutch], dtype=np.uint64)
        for k, field in [("phash", "wide_hash"), ("center_hash", "phash")]
    }
    sources = read(DOCS / "sources.json")
    accepted = []
    lock = {
        "v3": contract(),
        "sources": sha((DOCS / "sources.json").read_bytes()),
        "tiles": read(DOCS / "tiles.json"),
    }
    for cohort in ("visual", "survey"):
        rows = read(ROOT / (cohort + ".json"))
        keep = []
        excluded = {}
        for r in rows:
            key = r["key"]
            tag = r["parent"]
            group = sources[tag]["group"] if cohort == "visual" else "Bhopal"
            check(r, group)
            if cohort == "survey" and (
                int(tag) not in lock["tiles"] or r["purity"] is None or r["label"] == 1
            ):
                raise ValueError("Unknown survey tile or unsupported target")
            reason = next(
                (
                    why
                    for why, nums in EXCLUDE.get(tag, {}).items()
                    if int(key.split("-")[1]) in nums
                ),
                None,
            )
            if not reason and (r["black"] > 0.01 or r["contrast"] < 2):
                reason = "invalid border or low detail"
            reason = reason or duplicate(r, accepted, reference)
            if reason:
                excluded[key] = reason
            else:
                accepted.append(r)
                keep.append(r)
        write(ROOT / (cohort + "-exclusions.json"), excluded)
        out = ROOT / (cohort + "-locked.json")
        write(out, keep)
        lock[cohort] = {
            "nominated": len(rows),
            "excluded": Counter(excluded.values()),
            "manifest": sha(out.read_bytes()),
            "counts": np.bincount([r["label"] for r in keep], minlength=4).tolist(),
            "groups": Counter(r["town"] for r in keep),
        }
    target = DOCS / "lock.json"
    if target.exists() and read(target) != lock:
        raise ValueError("Study already locked with different inputs")
    write(target, lock)


if __name__ == "__main__":
    main()
