"""Benign controls. No classifier, truth inference or signature trust policy."""
import io
import json
import os
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance

from engine.forensics.analyzer import ForensicsEngine
from engine.policy.evaluator import PolicyEngine
from scripts.benchmark_benign_jpeg import _baseline, _inspect, variants


def controls():
    for _, photo, raw in _baseline():
        for kind, payload in variants(raw):
            yield photo.path, kind, payload
        with Image.open(io.BytesIO(raw)) as im:
            data = io.BytesIO()
            ImageEnhance.Contrast(im.convert("RGB")).enhance(1.15).save(data, "JPEG", quality=90)
            yield photo.path, "contrast_115_q90", data.getvalue()
    yield "Ontario Chrome capture", "screenshot_png", Path("dist/scene-study/capture.png").read_bytes()


def main():
    if os.getenv("AERIALPROOF_C2PA_CA"):
        raise ValueError("Unset trust anchors for marker-only runs")
    engine, policy = ForensicsEngine(), PolicyEngine()
    groups = defaultdict(list)
    for name, kind, raw in controls():
        info = _inspect(raw, name, engine, policy)
        with Image.open(io.BytesIO(raw)) as im:
            lum = np.asarray(im.convert("RGB"), dtype=float) @ [.299, .587, .114]
        # Same central differences as the landing demo, excluding the one-pixel border.
        grad = np.hypot(lum[1:-1,2:]-lum[1:-1,:-2], lum[2:,1:-1]-lum[:-2,1:-1])/2
        groups[kind].append(dict(source=name, sha256=info["output_sha256"], exif=info["exif"],
            ela=any(f["code"] == "ELA_SPLICE_ANOMALY" for f in info["forensic_flags"])
                if info["checks"]["spatial_review"] is not None else None,
            srm=info["checks"]["srm_hint"], review=info["checks"]["policy_escalation"],
            edge_p95=float(np.percentile(grad,95)),
            luma_p10_p50_p90=np.percentile(lum,[10,50,90]).tolist()))
    for kind, rows in groups.items():
        print(kind,len(rows),*[sum(r[key] is True for r in rows) for key in ("ela","srm","review")],
              sum(r["exif"]=="absent" for r in rows))
    Path("dist/scene-study/controls.json").write_text(json.dumps(groups, indent=2)+"\n")


if __name__ == "__main__":
    main()
