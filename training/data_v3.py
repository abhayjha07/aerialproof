"""V3 inventory, geometry checks and exact center/context replay."""

import json
from collections import Counter, defaultdict

import cv2
import numpy as np
from PIL import Image

from training.acquire import CACHE as OLD
from training.acquire import sources
from training.data import DOCS, PURITY, SEED, manifest, phash, sha, write
from training.sites_v3 import CACHE, REPORT, WORK, audit, schedule


def chip(row, context=False):
    key = "context" if context else "sha"
    raw = (WORK / key / row["path"]).read_bytes()
    if sha(raw) != row[key]:
        raise ValueError("V3 crop mismatch")
    rgb = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR_RGB)
    n = 128 if context else 64
    if rgb is None or rgb.shape != (n, n, 3):
        raise ValueError("Invalid V3 image")
    return Image.fromarray(rgb)


def store(row, rgb):
    x, y = row["x"], row["y"]
    for key, pad in (("sha", 0), ("context", 32)):
        ix = np.clip(np.arange(x - pad, x + 64 + pad), 0, 2047)
        iy = np.clip(np.arange(y - pad, y + 64 + pad), 0, 2047)
        patch = rgb[iy[:, None], ix]
        data = cv2.imencode(".png", cv2.cvtColor(patch, cv2.COLOR_RGB2BGR))[1].tobytes()
        digest = sha(data)
        if row.get(key, digest) != digest or (
            not pad and phash(patch) != int(row["phash"], 16)
        ):
            raise ValueError(f"Failed replay {row['path']}")
        if pad:
            fingerprint = f"{phash(patch):016x}"
            if row.get("wide_hash", fingerprint) != fingerprint:
                raise ValueError("Wider crop mismatch")
            row["wide_hash"] = fingerprint
        row[key] = digest
        (WORK / key / row["path"]).write_bytes(data)


def check(rows):
    audit()
    sites = {r[2]: r for r in [*sources(), *schedule()]}
    counts, boxes = {}, defaultdict(list)
    seen = set()
    hashes = np.empty(len(rows), dtype=np.uint64)
    wide = np.empty(len(rows), dtype=np.uint64)
    for i, r in enumerate(rows):
        s, t, key, _, _, year = sites[r["tile"]]
        if (s, t, year) != (r["split"], r["town"], r["year"]) or (
            s == "test" and not key.startswith("v3-")
        ):
            raise ValueError("Incorrect partition")
        k, x, y = r["label"], r["x"], r["y"]
        if type(k) is not int or not 0 <= k < 4 or not PURITY[k] <= r["purity"] <= 1:
            raise ValueError("Invalid class")
        if not 0 <= min(x, y) <= max(x, y) <= 1984 or r["path"] != f"{key}-{x}-{y}.png":
            raise ValueError("Invalid bounds")
        if any(abs(x - a) < 64 and abs(y - b) < 64 for a, b in boxes[key]):
            raise ValueError("Overlap")
        boxes[key].append((x, y))
        hashes[i] = int(r["phash"], 16)
        wide[i] = int(r["wide_hash"], 16)
        if (
            r["sha"] in seen
            or r["context"] in seen
            or np.any(np.bitwise_count(wide[:i] ^ wide[i]) <= 6)
            or np.any(np.bitwise_count(hashes[:i] ^ hashes[i]) <= 6)
        ):
            raise ValueError("Duplicate")
        seen.update([r["sha"], r["context"]])
        counts.setdefault(s, [0] * 4)[k] += 1
    return counts


def inventory():
    payload = (REPORT / "manifest.jsonl").read_bytes()
    info = json.loads((REPORT / "inventory.json").read_bytes())
    if sha(payload) != info["manifest"]:
        raise ValueError("Manifest digest mismatch")
    rows = [json.loads(line) for line in payload.splitlines()]
    if check(rows) != info["counts"]:
        raise ValueError("Unexpected cohort sizes")
    return rows, sha(payload)


def tile_rgb(path):
    rgb = cv2.imread(str(path), cv2.IMREAD_COLOR_RGB)
    if rgb is None or rgb.shape != (2048, 2048, 3):
        raise ValueError(f"Decode failed {path}")
    return rgb


def rebuild():
    from training.acquire import fetch

    rows, _ = inventory()
    parents = json.loads((REPORT / "inventory.json").read_bytes())["parents"]
    parents.update(json.loads((DOCS / "inventory.json").read_bytes())["parents"])
    grouped = defaultdict(list)
    for r in rows:
        grouped[r["tile"]].append(r)
    for site in [*sources(), *schedule()]:
        key = site[2]
        if key not in grouped:
            continue
        folder = CACHE if key.startswith("v3-") else OLD
        path = folder / key / "rgb.jpg"
        if not path.exists():
            fetch(site, rgb_only=True, cache=folder)
        if sha(path.read_bytes()) != parents[key]["rgb"]:
            raise ValueError("Parent changed")
        rgb = tile_rgb(path)
        for r in grouped[key]:
            store(r, rgb)


def prepare():
    import gzip

    from training.prepare import candidates, raster
    from training.sites_v3 import LAYERS3

    audit()
    prior, _ = manifest()
    records = json.loads((DOCS / "inventory.json").read_bytes())["parents"]
    rows = []
    last = None
    for row in prior:
        if row["split"] == "test":
            continue
        if last != row["tile"]:
            last = row["tile"]
            path = OLD / last / "rgb.jpg"
            if sha(path.read_bytes()) != records[last]["rgb"]:
                raise ValueError("V2 source changed")
            rgb = tile_rgb(path)
        store(row, rgb)
        rows.append(row)
    excluded = Counter()
    parents = {}
    # Screen new examples against the whole prior inventory, including retired test chips.
    hashes = np.empty(len(prior) + len(list(schedule())) * 60, dtype=np.uint64)
    n = len(prior)
    hashes[:n] = [int(r["phash"], 16) for r in prior]
    for split, town, tile, x, y, year in schedule():
        folder = CACHE / tile
        rgb = tile_rgb(folder / "rgb.jpg")
        raw = [(folder / (k + ".gz")).read_bytes() for k in LAYERS3]
        parents[tile] = {
            "x": x,
            "y": y,
            "year": year,
            "rgb": sha((folder / "rgb.jpg").read_bytes()),
            "masks": [sha(gzip.decompress(r)) for r in raw],
        }
        masks = np.stack(
            [raster(r, x, y, k, year, excluded) for k, r in enumerate(raw)]
        )
        masks[:, masks.sum(0) > 1] = 0
        bridge = cv2.dilate(masks[4], np.ones((17, 17), np.uint8))
        taken = np.zeros((2048, 2048), bool)
        caps = (8, 8, 16, 18) if split == "train" else (12,) * 4
        for k, mask in enumerate(masks[:4]):
            if k == 3:
                mask = cv2.erode(mask, np.ones((17, 17), np.uint8), borderValue=0)
            rng = np.random.default_rng(SEED + x + y + k)
            count = 0
            for u, v, purity in candidates(mask, k, rng):
                area = np.s_[v : v + 64, u : u + 64]
                if taken[area].any() or bridge[area].any():
                    continue
                taken[area] = True
                patch = rgb[area]
                if patch.std(axis=(0, 1)).max() < 2:
                    excluded["low_detail"] += 1
                    continue
                h = phash(patch)
                if np.any(np.bitwise_count(hashes[:n] ^ np.uint64(h)) <= 6):
                    excluded["duplicate"] += 1
                    continue
                hashes[n] = h
                n += 1
                r = {
                    "split": split,
                    "town": town,
                    "tile": tile,
                    "year": year,
                    "x": u,
                    "y": v,
                    "label": k,
                    "purity": purity,
                    "path": f"{tile}-{u}-{v}.png",
                    "phash": f"{h:016x}",
                }
                store(r, rgb)
                rows.append(r)
                count += 1
                if count == caps[k]:
                    break
    # Use identical retained examples for both fields of view.
    wide = np.empty(len(rows), dtype=np.uint64)
    keep = []
    for row in rows:
        h = np.uint64(int(row["wide_hash"], 16))
        if np.any(np.bitwise_count(wide[: len(keep)] ^ h) <= 6):
            excluded["wide_duplicate"] += 1
            continue
        wide[len(keep)] = h
        keep.append(row)
    rows = keep
    counts = check(rows)
    payload = "".join(
        json.dumps(r, separators=(",", ":")) + "\n" for r in rows
    ).encode()
    dest = REPORT / "manifest.jsonl"
    if dest.exists():
        raise ValueError("Use --replay for frozen cohort")
    dest.write_bytes(payload)
    write(
        REPORT / "inventory.json",
        {
            "manifest": sha(payload),
            "counts": counts,
            "excluded": excluded,
            "parents": parents,
        },
    )
    print(counts, excluded)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", action="store_true")
    for key in ("sha", "context"):
        (WORK / key).mkdir(exist_ok=True, parents=True)
    if parser.parse_args().replay:
        rebuild()
    else:
        prepare()
