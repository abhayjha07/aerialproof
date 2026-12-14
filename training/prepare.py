"""Rasterize source polygons onto each WMS grid and select non-overlapping patches."""

import argparse
import gzip
import json
import random
from collections import Counter

import cv2
import numpy as np
from PIL import Image
from shapely.geometry import box, shape

from training.acquire import CACHE, LAYERS, WIDTH, sources
from training.data import DOCS, PURITY, ROOT, SEED, SIZE, phash, sha, validate, write


def eligible(p, k, year):
    if k == 4:  # Conservative exclusion of mapped crossings, including elevated decks.
        return p.get("status") == "bestaand" and not p.get("eind_registratie")
    if (
        p.get("status") != "bestaand"
        or p.get("eind_registratie")
        or p.get("termination_date")
        or p.get("in_onderzoek")
        or p.get("relatieve_hoogteligging") != 0
        or (p.get("creation_date") or "9999")[:4] >= str(year)
    ):
        return False
    land = p.get("fysiek_voorkomen")
    return (
        k == 0
        or (k == 1 and land in ("grasland agrarisch", "grasland overig"))
        or (
            k == 2
            and land in ("open verharding", "gesloten verharding")
            and p.get("functie")
            in ("rijbaan lokale weg", "rijbaan regionale weg", "rijbaan autosnelweg")
        )
        or (k == 3 and p.get("type") in ("waterloop", "watervlakte"))
    )


def raster(raw, x, y, k, year, excluded):
    mask = np.zeros((2048, 2048), np.uint8)
    bounds = box(x, y, x + WIDTH, y + WIDTH)
    for f in json.loads(gzip.decompress(raw)):
        if not eligible(f["properties"], k, year):
            excluded["ineligible_feature"] += 1
            continue
        g = shape(f["geometry"])
        if not g.is_valid or g.geom_type not in ("Polygon", "MultiPolygon"):
            excluded["invalid_geometry"] += 1
            continue
        g = g.intersection(bounds)
        for part in getattr(g, "geoms", [g]):
            if part.geom_type != "Polygon" or part.is_empty:
                continue
            rings = [
                np.rint(
                    (np.array(r.coords)[:, :2] - [x, y + WIDTH]) * [8, -8] - 0.5
                ).astype("int32")
                for r in [part.exterior, *part.interiors]
            ]
            cv2.fillPoly(mask, rings, 1)
    return mask


def candidates(mask, k, rng):
    # Sliding search with 1 m step. Reserve the highest purity windows first.
    integral = cv2.integral(mask)
    n = SIZE
    a = (
        integral[n::8, n::8]
        - integral[n::8, :-n:8]
        - integral[:-n:8, n::8]
        + integral[:-n:8, :-n:8]
    )
    center = mask[n // 2 : -n // 2 + 1 : 8, n // 2 : -n // 2 + 1 : 8]
    yy, xx = np.where((a >= n * n * PURITY[k]) & (center == 1))
    ranked = np.argsort(-a[yy, xx] + rng.random(len(xx)))
    for i in ranked:
        yield int(xx[i] * 8), int(yy[i] * 8), float(a[yy[i], xx[i]] / (n * n))


def prepare(partial=False):
    (ROOT / "crops").mkdir(exist_ok=True)
    rows, parents, excluded = [], {}, Counter()
    all_sources = list(sources())
    inventory = DOCS / "inventory.json"
    frozen = (
        json.loads(inventory.read_bytes())["parents"] if inventory.exists() else None
    )
    hashes = np.empty(len(all_sources) * 4 * 12, dtype=np.uint64)
    for split, town, tile, x, y, year in all_sources:
        folder = CACHE / tile
        path = folder / "rgb.jpg"
        if partial and (split != "train" or not path.exists()):
            continue
        rgb = cv2.imread(str(path), cv2.IMREAD_COLOR_RGB)
        if rgb is None or rgb.shape != (2048, 2048, 3):
            raise ValueError(f"Bad source {tile}")
        raw = [(folder / (name + ".gz")).read_bytes() for name in LAYERS]
        parents[tile] = {
            "x": x,
            "y": y,
            "year": year,
            "rgb": sha(path.read_bytes()),
            "masks": [sha(gzip.decompress(r)) for r in raw],
        }
        if frozen and frozen[tile] != parents[tile]:
            raise ValueError(
                f"Changed source {tile}. Replay the frozen manifest instead."
            )
        masks = np.stack(
            [raster(r, x, y, k, year, excluded) for k, r in enumerate(raw)]
        )
        masks[:, masks.sum(0) > 1] = 0
        taken = np.zeros(rgb.shape[:2], bool)
        for k, mask in enumerate(masks):
            if k == 3:  # Inset 1 m from mapped banks and intersecting objects.
                mask = cv2.erode(mask, np.ones((17, 17), np.uint8), borderValue=0)
            rng = np.random.default_rng(SEED + x + y + k)
            count = 0
            for u, v, purity in candidates(mask, k, rng):
                area = np.s_[v : v + SIZE, u : u + SIZE]
                if taken[area].any():
                    continue
                taken[area] = True
                patch = rgb[area]
                h = phash(patch)
                if patch.std(axis=(0, 1)).max() < 2:
                    excluded["low_detail"] += 1
                    continue
                if np.any(np.bitwise_count(hashes[: len(rows)] ^ np.uint64(h)) <= 6):
                    excluded["duplicate"] += 1
                    continue
                hashes[len(rows)] = h
                filename = f"{tile}-{u}-{v}.png"
                data = cv2.imencode(".png", cv2.cvtColor(patch, cv2.COLOR_RGB2BGR))[
                    1
                ].tobytes()
                (ROOT / "crops" / filename).write_bytes(data)
                rows.append(
                    {
                        "split": split,
                        "town": town,
                        "tile": tile,
                        "year": year,
                        "x": u,
                        "y": v,
                        "label": k,
                        "purity": purity,
                        "path": filename,
                        "sha": sha(data),
                        "phash": f"{h:016x}",
                    }
                )
                count += 1
                if count == 12:
                    break
            if not count:
                excluded[f"no_accepted_{k}_in_tile"] += 1
    counts = validate(rows)
    print(counts, excluded, flush=True)
    for k in range(4):
        choices = [r for r in rows if r["label"] == k and r["split"] == "train"]
        canvas = Image.new("RGB", (800, 500))
        random.Random(SEED).shuffle(choices)
        for i, r in enumerate(choices[:40]):
            with Image.open(ROOT / "crops" / r["path"]) as im:
                canvas.paste(im.resize((98, 98)), (100 * (i % 8), 100 * (i // 8)))
        canvas.save(ROOT / f"class{k}.jpg", quality=95)
    if partial:
        write(ROOT / "pilot.json", rows)
        return
    payload = "".join(
        json.dumps(r, separators=(",", ":")) + "\n" for r in rows
    ).encode()
    dest = DOCS / "manifest.jsonl"
    if dest.exists() and dest.read_bytes() != payload:
        raise ValueError(
            "Different source material or rules. Do not overwrite the frozen release."
        )
    dest.write_bytes(payload)
    write(
        DOCS / "inventory.json",
        {
            "manifest": sha(payload),
            "counts": counts,
            "excluded": excluded,
            "parents": parents,
        },
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--preview", action="store_true")
    prepare(p.parse_args().preview)
