"""Rebuild the frozen chips using published positions even after BGT changes."""

import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import cv2

from training.acquire import CACHE, fetch, sources
from training.data import DOCS, ROOT, SIZE, manifest, phash, sha


def main():
    rows, _ = manifest()
    inventory = json.loads((DOCS / "inventory.json").read_bytes())["parents"]
    groups = defaultdict(list)
    for r in rows:
        groups[r["tile"]].append(r)
    (ROOT / "crops").mkdir(parents=True, exist_ok=True)

    def reconstruct(site):
        key = site[2]
        if key not in groups:
            return
        path = CACHE / key / "rgb.jpg"
        if (
            not fetch(site, rgb_only=True)
            or sha(path.read_bytes()) != inventory[key]["rgb"]
        ):
            raise ValueError(f"Missing or changed tile {key}")
        bgr = cv2.imread(str(path))
        for r in groups[key]:
            x, y = r["x"], r["y"]
            patch = bgr[y : y + SIZE, x : x + SIZE]
            data = cv2.imencode(".png", patch)[1].tobytes()
            if sha(data) != r["sha"] or phash(
                cv2.cvtColor(patch, cv2.COLOR_BGR2RGB)
            ) != int(r["phash"], 16):
                raise ValueError(f"Failed to reconstruct {r['path']}")
            dest = ROOT / "crops" / r["path"]
            if not dest.exists() or sha(dest.read_bytes()) != r["sha"]:
                dest.write_bytes(data)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(reconstruct, sources()))
    print("Matched", len(rows), "crops")


if __name__ == "__main__":
    main()
