"""Site lock. No v2 test site is eligible for development."""

import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from training.acquire import LAYERS, fetch, sources

WORK = Path("dist/v3")
CACHE = WORK / "sources"
REPORT = Path("docs/evaluation/model-v3")
LAYERS3 = (*LAYERS, "overbruggingsdeel")
# RD New metres. Anchor neighborhoods on waterways, then sample a fixed ring.
ANCHORS = {
    "train": {
        "nijmegen": (187500, 429400),
        "arnhem": (190000, 443000),
        "wageningen": (174000, 441000),
        "buren": (151500, 436500),
        "gorinchem": (126000, 426500),
        "dordrecht": (105500, 425500),
        "schiedam": (85700, 436000),
        "maassluis": (74700, 436600),
        "denhelder": (113000, 552000),
        "enkhuizen": (148400, 524000),
        "harderwijk": (170500, 485000),
        "huizen": (145000, 482000),
        "weesp": (131000, 480000),
        "vlaardingen": (81100, 435200),
        "culemborg": (144000, 441500),
        "gorkumwest": (121000, 427000),
        "katwijk": (88400, 468800),
        "ijmuiden": (102500, 498000),
        "zaandijk": (116400, 498300),
        "wijkbijduurstede": (152500, 442400),
    },
    "validation": {
        "kampen": (191000, 507700),
        "zutphen": (210000, 461500),
        "rijssen": (232500, 480500),
    },
    "calibration": {
        "haren": (235000, 577000),
        "harlingen": (157000, 576500),
        "heerenveen": (190500, 552500),
    },
    "test": {
        "middelburg": (31900, 391300),
        "vlissingen": (30400, 385500),
        "goes": (51000, 392000),
        "terneuzen": (46100, 373000),
        "zierikzee": (52000, 407500),
        "hulst": (62000, 367000),
        "maastricht": (176800, 318000),
        "roermond": (196000, 356500),
        "sittard": (189000, 334000),
        "heerlen": (196500, 322000),
    },
}
OFFSETS = [
    (0, 0),
    (300, 200),
    (-450, 100),
    (150, -540),
    (-750, -600),
    (800, 600),
    (-300, 1100),
    (1100, -1000),
    (-1600, 900),
]


def schedule():
    for split, towns in ANCHORS.items():
        for i, (name, (x, y)) in enumerate(towns.items()):
            for j, (dx, dy) in enumerate(OFFSETS):
                yield (
                    split,
                    name,
                    f"v3-{name}-{j:02}",
                    x + dx,
                    y + dy,
                    2024 if split == "test" or i % 2 == 0 else 2025,
                )


def audit():
    old = list(sources())
    new = list(schedule())
    for i, (split, _, tile, x, y, _) in enumerate(new):
        for s, _, key, a, b, _ in old + new[:i]:
            if max(abs(x - a), abs(y - b)) < 256 or (
                (s != split or (s == "test" and not key.startswith("v3-")))
                and math.hypot(x - a, y - b) < 10000
            ):
                raise ValueError((key, tile, math.hypot(x - a, y - b)))


if __name__ == "__main__":
    audit()
    with ThreadPoolExecutor(7) as pool:
        if not all(
            list(
                pool.map(
                    lambda row: fetch(row, cache=CACHE, layers=LAYERS3), schedule()
                )
            )
        ):
            raise SystemExit("Retry incomplete acquisition")

MODELS = Path(".local-models/v3")
ARMS = ("A", "B", "D", "C")
EFFICIENT_SHA = "7f5810bc96def8f7552d5b7e68d53c4786f81167d28291b21c0d90e1fca14934"
