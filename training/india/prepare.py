"""Reconstruct local-only candidate patches for blinded image review."""

from pathlib import Path

import rasterio
from PIL import Image, ImageDraw

from training.data import phash, sha, write

from . import DOCS, ROOT, read
from .bhopal import download
from .geo import extract, grid, window
from .visual import nominations


def sheet(name, rows):
    im = Image.new("RGB", (900, 106 * ((len(rows) + 9) // 10)), "#17212b")
    draw = ImageDraw.Draw(im)
    for i, r in enumerate(rows):
        x, y = (i % 10) * 90, (i // 10) * 106
        im.paste(Image.open(ROOT / r["path"]).resize((88, 88)), (x, y))
        draw.rectangle((x + 21, y + 21, x + 66, y + 66), outline="#fca458")
        draw.text(
            (x + 2, y + 88),
            r["key"] + " " + ("BGRW"[r["label"]] if r["label"] is not None else "?"),
        )
    im.save(ROOT / f"{name}.jpg", quality=95)


def collect(tag, path, group, cells, expected=None):
    with rasterio.open(path) as src:
        crs, (left, _, _, top), gsd = grid(src)
        if expected is not None and (
            src.crs.to_epsg() != 32643
            or src.shape != (2048, 2048)
            or not src.transform.almost_equals(expected, precision=1e-6)
        ):
            raise ValueError(f"Unaligned tile {tag}")
        for j, (u, v, k, purity) in enumerate(cells):
            x, y = left + u, top - v
            arr = extract(src, crs, window(x, y))
            key = f"{tag}-{j:02d}"
            out = ROOT / "chips" / (key + ".png")
            Image.fromarray(arr).save(out)
            yield {
                "key": key,
                "parent": tag,
                "town": group,
                "split": "diagnostic",
                "epsg": crs,
                "x": round(x, 6),
                "y": round(y, 6),
                "gsd": [round(value, 9) for value in gsd],
                "label": k,
                "purity": purity,
                "path": str(out.relative_to(ROOT)),
                "sha": sha(out.read_bytes()),
                "phash": f"{phash(arr):016x}",
                "center_hash": f"{phash(arr[32:96, 32:96]):016x}",
                "black": float((arr.max(axis=2) < 4).mean()),
                "contrast": round(float(arr.std(axis=(0, 1)).max()), 6),
            }


def visual():
    for tag, sets in nominations().items():
        src = read(DOCS / "sources.json")[tag]
        path = ROOT / (tag + ".tif")
        if not path.exists():
            download(path, src["uuid"])
        if sha(path.read_bytes()) != src["sha256"]:
            raise ValueError("OAM digest mismatch")
        yield from collect(
            tag,
            path,
            src["group"],
            [(x, y, k, None) for k, points in sets.items() for x, y in points],
        )


def bhopal():
    from .bhopal import select

    safe = select(True)
    from xml.etree import ElementTree

    vrt = ElementTree.parse(ROOT / "121821")
    base = rasterio.Affine.from_gdal(
        *map(float, vrt.findtext("GeoTransform").split(","))
    )
    origins = {}
    for elem in vrt.findall("./VRTRasterBand")[0].findall("ComplexSource"):
        dst = elem.find("DstRect").attrib
        key = Path(elem.findtext("SourceFilename")).name
        origins[key] = base @ rasterio.Affine.translation(
            int(dst["xOff"]), int(dst["yOff"])
        )
    tiles = read(DOCS / "tiles.json")
    files = {
        r["dataFile"]["id"]: r["dataFile"]["checksum"]["value"]
        for r in read(ROOT / "uavpal")["data"]["latestVersion"]["files"]
    }
    import hashlib

    for name, r in read(ROOT / "bhopal.json").items():
        if r["id"] not in tiles:
            continue
        path = ROOT / str(r["id"])
        if hashlib.sha1(path.read_bytes()).hexdigest() != files[r["id"]]:
            raise ValueError("UAVPal digest mismatch")
        yield from collect(
            str(r["id"]),
            path,
            "Bhopal",
            [(0.5 + u / 8, 0.5 + v / 8, k, p) for u, v, k, p in safe.get(name, [])],
            origins[name],
        )


def review(name, rows):
    for i in range(0, len(rows), 100):
        sheet(name + str(i // 100), rows[i : i + 100])
    write(ROOT / (name + ".json"), rows)


if __name__ == "__main__":
    (ROOT / "chips").mkdir(exist_ok=True, parents=True)
    review("visual", list(visual()))
    review("survey", list(bhopal()))
