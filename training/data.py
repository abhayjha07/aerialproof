"""Shared experiment contract, checks and streaming image reads."""

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from training.acquire import ROOT, WIDTH, sources

DOCS = Path("docs/evaluation/model-v2")
CLASSES = ("Building", "Grass", "Road", "Water")
SIZE = 64
PURITY = (0.99, 0.97, 0.80, 0.97)
SEED = 20261214


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    temp.replace(path)


def phash(rgb):
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    low = cv2.dct(
        cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype("float32")
    )[:8, :8]
    return int.from_bytes(np.packbits(low > np.median(low)).tobytes(), "big")


def read(row):
    raw = (ROOT / "crops" / row["path"]).read_bytes()
    if sha(raw) != row["sha"]:
        raise ValueError("Crop digest mismatch")
    rgb = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR_RGB)
    if rgb is None or rgb.shape != (SIZE, SIZE, 3):
        raise ValueError("Invalid RGB dimensions")
    return Image.fromarray(rgb)


def validate(rows):
    lookup = {s[2]: s for s in sources()}
    tiles, groups, counts = {}, {}, {}
    hashes = np.empty(len(rows), dtype=np.uint64)
    digests = set()
    for i, r in enumerate(rows):
        split, town, tile, east, north, year = lookup[r["tile"]]
        if (split, town, year) != (r["split"], r["town"], r["year"]):
            raise ValueError("Source split mismatch")
        if groups.setdefault(town, split) != split:
            raise ValueError("Town leakage")
        label, x, y = r["label"], r["x"], r["y"]
        if (
            type(label) is not int
            or not 0 <= label < 4
            or not PURITY[label] <= r["purity"] <= 1
        ):
            raise ValueError("Unapproved label")
        if (
            r["path"] != f"{tile}-{x}-{y}.png"
            or not 0 <= min(x, y) <= max(x, y) <= 2048 - SIZE
        ):
            raise ValueError("Outside parent")
        if tile not in tiles:
            for xx, yy, _ in tiles.values():
                if abs(xx - east) < WIDTH and abs(yy - north) < WIDTH:
                    raise ValueError("Intersecting parents")
            tiles[tile] = east, north, []
        boxes = tiles[tile][2]
        if any(abs(xx - x) < SIZE and abs(yy - y) < SIZE for xx, yy in boxes):
            raise ValueError("Overlapping crops")
        boxes.append((x, y))
        hashes[i] = int(r["phash"], 16)
        if r["sha"] in digests or np.any(np.bitwise_count(hashes[:i] ^ hashes[i]) <= 6):
            raise ValueError("Duplicate")
        digests.add(r["sha"])
        counts.setdefault(split, [0] * 4)[label] += 1
    return counts


def manifest():
    data = (DOCS / "manifest.jsonl").read_bytes()
    digest = sha(data)
    if digest != json.loads((DOCS / "inventory.json").read_bytes())["manifest"]:
        raise ValueError("Manifest digest mismatch")
    rows = [json.loads(line) for line in data.splitlines()]
    counts = validate(rows)
    if len(counts) != 4 or not all(all(c) for c in counts.values()):
        raise ValueError("Missing partition or class")
    return rows, digest
