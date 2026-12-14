"""Select Bhopal tiles using only publisher annotations and the tile index."""

import concurrent.futures
import hashlib
import json
import random
import sqlite3
import subprocess
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import rasterio
from rasterio.features import rasterize

from training.data import PURITY, SEED, write

from . import DOCS, ROOT, read

API = "https://phys-techsciences.datastations.nl/api/access/datafile/"
IDS = {"Building": 0, "Road": 2, "Water": 3, "Tree": 4, "Car": 5}


def download(path, url):
    tmp = path.with_suffix(".part")
    subprocess.run(
        [
            "curl",
            "-fsSL",
            "--retry",
            "2",
            "--connect-timeout",
            "20",
            "--max-time",
            "900",
            "-o",
            str(tmp),
            url,
        ],
        check=True,
    )
    tmp.replace(path)


def annotations():
    from shapely import from_wkb
    from shapely.geometry import mapping

    # GeoPackage standard binary header, little/big endian WKB follows the envelope.
    db = sqlite3.connect(f"file:{ROOT}/121811?mode=ro", uri=True)
    crs = dict(db.execute("SELECT table_name,srs_id FROM gpkg_geometry_columns"))
    geoms = []
    for layer, k in IDS.items():
        if crs[layer] != 32643:
            raise ValueError("Unexpected Bhopal annotation CRS")
        for (buf,) in db.execute(f'SELECT geom FROM "{layer}"'):
            if buf[:2] != b"GP":
                raise ValueError("Bad GeoPackage geometry")
            offset = 8 + [0, 32, 48, 48, 64][(buf[3] >> 1) & 7]
            shape = from_wkb(buf[offset:])
            if shape.is_valid and not shape.is_empty:
                geoms.append((mapping(shape), k + 1))
    db.close()
    return geoms


def select(refine=False):
    vrt = ElementTree.parse(ROOT / "121821")
    transform = rasterio.Affine.from_gdal(
        *map(float, vrt.findtext("GeoTransform").split(","))
    )
    if not (
        0.02 < transform.a < 0.022
        and abs(transform.a + transform.e) < 1e-8
        and not (transform.b or transform.d)
    ):
        raise ValueError("Unexpected grid")
    # Sample 8 m targets at the center of a 16 m view, 9 m between centers.
    cells = {}
    polygons = annotations()
    from shapely.geometry import box, shape
    from shapely.strtree import STRtree

    tree = STRtree([shape(g) for g, k in polygons])
    for elem in vrt.findall("./VRTRasterBand")[0].findall("ComplexSource"):
        dst = elem.find("DstRect").attrib
        if min(int(dst["xSize"]), int(dst["ySize"])) < 2048:
            continue
        key = Path(elem.findtext("SourceFilename")).name
        x, y = transform * (int(dst["xOff"]), int(dst["yOff"]))
        # Source bounds enclose 44.47 m. Sample a 43 m interior.
        idx = tree.query(box(x, y - 45, x + 45, y))
        if not len(idx):
            continue
        mask = rasterize(
            [polygons[i] for i in sorted(idx)],
            out_shape=(344, 344),
            transform=rasterio.Affine(0.125, 0, x + 0.5, 0, -0.125, y - 0.5),
            dtype="uint8",
        )
        if refine:
            import cv2

            # Recheck nominations using conflict-free masks and a 1 m bank inset.
            layers = []
            for code in IDS.values():
                shapes = [
                    (polygons[i][0], 1) for i in idx if polygons[i][1] == code + 1
                ]
                layers.append(
                    rasterize(
                        shapes,
                        out_shape=mask.shape,
                        transform=rasterio.Affine(
                            0.125, 0, x + 0.5, 0, -0.125, y - 0.5
                        ),
                        dtype="uint8",
                    )
                    if shapes
                    else np.zeros_like(mask)
                )
            mask[np.sum(layers, axis=0) > 1] = 0
            safe = cv2.erode(
                (mask == 4).astype("uint8"), np.ones((17, 17), np.uint8), borderValue=0
            )
            mask[(mask == 4) & (safe == 0)] = 0
        for u in (64, 136, 208, 280):
            for v in (64, 136, 208, 280):
                k = int(mask[v, u]) - 1
                if k not in (0, 2, 3):
                    continue
                purity = float((mask[v - 32 : v + 32, u - 32 : u + 32] == k + 1).mean())
                if purity >= PURITY[k]:
                    cells.setdefault(key, []).append([u, v, k, purity])
    if refine:
        return cells
    rng = random.Random(SEED)
    chosen = {}
    for k in (3, 2, 0) * 20:
        options = [
            key
            for key in sorted(cells)
            if key not in chosen and any(a[2] == k for a in cells[key])
        ]
        if options:
            key = rng.choice(options)
            chosen[key] = cells[key]
    return chosen


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    if not (ROOT / "uavpal").exists():
        download(
            ROOT / "uavpal",
            API.split("access/")[0]
            + "datasets/:persistentId/?persistentId=doi:10.17026/DANS-Z55-6GT4",
        )
    meta = json.loads((ROOT / "uavpal").read_bytes())["data"]["latestVersion"]
    files = {r["dataFile"]["id"]: r for r in meta["files"]}

    def obtain(i):
        record = files[i]
        if record["restricted"]:
            raise ValueError("Restricted source")
        data = record["dataFile"]
        path = ROOT / str(i)
        if not path.exists():
            download(path, API + str(i))
        if data["checksum"] != {
            "type": "SHA-1",
            "value": hashlib.sha1(path.read_bytes()).hexdigest(),
        }:
            raise ValueError(f"Source checksum mismatch {i}")

    for i in [121811, 121821, 121828, 121832]:
        obtain(i)
    ids = {
        r["label"]: i
        for i, r in files.items()
        if r.get("directoryLabel") == "Image/Tiles"
    }
    plan = {name: {"id": ids[name], "cells": rows} for name, rows in select().items()}
    if (ROOT / "bhopal.json").exists() and plan != json.loads(
        (ROOT / "bhopal.json").read_bytes()
    ):
        raise ValueError("Changed tile selection")
    write(ROOT / "bhopal.json", plan)
    if (DOCS / "tiles.json").exists():
        plan = {k: r for k, r in plan.items() if r["id"] in read(DOCS / "tiles.json")}
    print(
        len(plan),
        np.bincount([a[2] for r in plan.values() for a in r["cells"]]),
        flush=True,
    )
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(obtain, [r["id"] for r in plan.values()]))


if __name__ == "__main__":
    main()
