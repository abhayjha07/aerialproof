from __future__ import annotations

import json
from importlib.resources import files
from typing import Literal

from pydantic import BaseModel, ConfigDict


class NearestDQTMatch(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    nearest_table: str
    distance: float
    estimated_quality: int
    exact_match: bool
    severity: Literal["INFO"] = "INFO"


def _profiles() -> list[dict[str, object]]:
    return json.loads(files("engine.forensics").joinpath("device_qtables.json").read_text())["entries"]


def lookup_nearest_dqt(values: list[int] | tuple[int, ...], metric: Literal["l1", "l2"] = "l1") -> NearestDQTMatch:
    """Return the nearest informational luminance DQT reference; this is not device attribution."""
    if len(values) != 64 or any(value < 1 or value > 65535 for value in values):
        raise ValueError("A luminance DQT must contain 64 positive quantizers")
    best: tuple[float, dict[str, object]] | None = None
    for entry in _profiles():
        candidate = entry["luminance"]
        diffs = [float(a) - float(b) for a, b in zip(values, candidate, strict=True)]
        distance = sum(abs(value) for value in diffs) if metric == "l1" else sum(value * value for value in diffs) ** 0.5
        if best is None or distance < best[0]:
            best = (distance, entry)
    assert best is not None
    distance, entry = best
    return NearestDQTMatch(nearest_table=str(entry["family"]), distance=distance, estimated_quality=int(entry["quality"]), exact_match=distance == 0)
