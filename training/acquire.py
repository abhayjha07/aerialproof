"""PDOK RGB and BGT polygons. EPSG:28992, fixed towns and offsets before scoring."""

import gzip
import json
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path("dist/v2")
CACHE = ROOT / "sources"
CRS = "http://www.opengis.net/def/crs/EPSG/0/28992"
LAYERS = ("pand", "begroeidterreindeel", "wegdeel", "waterdeel")
WIDTH = 256
# RD New coordinates in km. Train central/west, validate east, calibrate north, test south.
SITES = {
    "train": {
        "amsterdam": (121, 487),
        "haarlem": (104, 488),
        "utrecht": (137, 456),
        "leiden": (94, 464),
        "rotterdam": (92, 437),
        "delft": (84, 447),
        "almere": (143, 487),
        "hilversum": (140, 471),
        "amersfoort": (155, 463),
        "alkmaar": (111, 516),
        "zaandam": (116, 495),
        "hoorn": (133, 518),
        "gouda": (109, 447),
        "woerden": (120, 455),
        "lelystad": (160, 503),
        "purmerend": (125, 503),
        "heerhugowaard": (119, 520),
        "alphen": (105, 461),
        "nieuwegein": (134, 448),
        "zoetermeer": (94, 453),
    },
    "validation": {
        "enschede": (258, 471),
        "deventer": (208, 475),
        "zwolle": (203, 503),
        "hengelo": (250, 476),
        "almelo": (242, 486),
    },
    "calibration": {
        "leeuwarden": (182, 579),
        "groningen": (234, 582),
        "assen": (234, 557),
        "sneek": (173, 560),
        "drachten": (201, 569),
    },
    "test": {
        "breda": (113, 400),
        "tilburg": (134, 397),
        "eindhoven": (161, 383),
        "denbosch": (149, 411),
        "helmond": (174, 387),
        "oss": (164, 420),
        "roosendaal": (91, 394),
        "venlo": (209, 376),
    },
}
LOCAL = threading.local()


def sources():
    for split, towns in SITES.items():
        for name, (east, north) in towns.items():
            for i, (dx, dy) in enumerate(
                [
                    (0, 0),
                    (700, 500),
                    (-950, 400),
                    (350, -1200),
                    (1650, 900),
                    (-1800, -650),
                    (800, 2300),
                    (-500, -2700),
                    (3400, -900),
                    (-3600, 1300),
                    (1100, -4100),
                    (-1200, 4800),
                ]
            ):
                yield (
                    split,
                    name,
                    f"{name}-{i:02d}",
                    east * 1000 + dx,
                    north * 1000 + dy,
                    2024 if split == "test" else 2025,
                )


def get(url, params=None):
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry

    if not hasattr(LOCAL, "session"):
        LOCAL.session = requests.Session()
        LOCAL.session.mount(
            "https://",
            HTTPAdapter(
                max_retries=Retry(
                    total=4,
                    backoff_factor=2,
                    status_forcelist=(429, 500, 502, 503, 504),
                )
            ),
        )
    time.sleep(0.12)
    r = LOCAL.session.get(url, params=params, timeout=(12, 65))
    r.raise_for_status()
    return r


def fetch(row, rgb_only=False, cache=CACHE, layers=LAYERS):
    _split, _town, tile, x, y, year = row
    folder = cache / tile
    folder.mkdir(parents=True, exist_ok=True)
    bbox = f"{x},{y},{x + WIDTH},{y + WIDTH}"
    try:
        for layer in () if rgb_only else layers:
            path = folder / (layer + ".gz")
            if path.exists():
                continue
            params = {
                "bbox-crs": CRS,
                "crs": CRS,
                "bbox": bbox,
                "limit": 1000,
                "f": "json",
                "filter": "eind_registratie IS NULL",
            }
            url = f"https://api.pdok.nl/kadaster/bgt/ogc/v1/collections/{layer}/items"
            features = []
            while url:
                page = get(url, params).json()
                features.extend(page["features"])
                url = next(
                    (l["href"] for l in page["links"] if l["rel"] == "next"), None
                )
                params = None
            tmp = folder / "pending"
            tmp.write_bytes(
                gzip.compress(
                    json.dumps(features, sort_keys=True).encode(), compresslevel=2
                )
            )
            tmp.replace(path)
        path = folder / "rgb.jpg"
        if not path.exists():
            params = {
                "service": "WMS",
                "version": "1.3.0",
                "request": "GetMap",
                "layers": f"{year}_orthoHR",
                "format": "image/jpeg",
                "styles": "",
                "crs": "EPSG:28992",
                "width": 2048,
                "height": 2048,
                "bbox": bbox,
            }
            data = get(
                "https://service.pdok.nl/hwh/luchtfotorgb/wms/v1_0", params
            ).content
            if not data.startswith(b"\xff\xd8"):
                raise ValueError(data[:100])
            tmp = folder / "pending"
            tmp.write_bytes(data)
            tmp.replace(path)
        print("ok", tile, flush=True)
    except (OSError, ValueError, KeyError) as exc:
        print("failed", tile, exc, flush=True)
        return False
    return True


if __name__ == "__main__":
    rows = list(sources())
    random.Random(42).shuffle(rows)
    with ThreadPoolExecutor(5) as pool:
        if not all(list(pool.map(fetch, rows))):
            raise SystemExit("Retry to complete cached acquisition")
