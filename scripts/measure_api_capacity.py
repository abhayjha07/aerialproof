"""Measure local API health latency and mission retention using only repository fixtures."""

from __future__ import annotations

import gc
import json
import platform
import resource
import statistics
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.app import create_app
from engine.forensics.analyzer import ForensicsEngine

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    if sys.platform not in {"darwin", "linux"}:
        raise SystemExit("This measurement supports macOS and Linux RSS reporting.")
    image = ROOT / "assets/demo_uav/urban_01_ontario_interchange.jpg"
    jpeg = image.read_bytes()
    during = []
    mission_series = []
    entered = threading.Event()
    analyze = ForensicsEngine.analyze_image

    def mark_start(engine, *args, **kwargs):
        entered.set()
        return analyze(engine, *args, **kwargs)

    with tempfile.TemporaryDirectory(prefix="aerialproof-measure-") as directory:
        app = create_app(storage_dir=Path(directory), analysis_workers=2, analysis_waiting=2, max_missions=4)
        with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
            def health_ms():
                start = perf_counter()
                client.get("/api/health").raise_for_status()
                return (perf_counter() - start) * 1000

            health_ms()  # Warm up routing and client setup.
            baseline = [health_ms() for _ in range(15)]
            with patch.object(ForensicsEngine, "analyze_image", mark_start):
                for _ in range(3):
                    entered.clear()
                    analysis = pool.submit(
                        client.post, "/api/forensics/upload",
                        files={"file": (image.name, jpeg, "image/jpeg")},
                    )
                    if not entered.wait(10):
                        analysis.result(timeout=10).raise_for_status()
                        raise RuntimeError("Image analysis never started")
                    for _ in range(5):
                        if analysis.done():
                            break
                        elapsed = health_ms()
                        if not analysis.done():
                            during.append(elapsed)
                    analysis.result(timeout=30).raise_for_status()

            for run in range(1, 9):
                response = client.post("/api/missions/run-demo", json={"seed": 42, "enabled_attacks": []})
                response.raise_for_status()
                store = app.state.store
                payload_bytes = 0
                for summary in store.list_missions():
                    with store.lease_mission(summary.mission_id) as mission:
                        payload_bytes += sum(
                            sum(len(visual) for visual in (
                                sample.visuals.rgb_b64, sample.visuals.ela_b64,
                                sample.visuals.srm_b64, sample.visuals.thumbnail_b64 or "",
                            ))
                            for sample in mission.samples
                        )
                gc.collect()
                peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                if sys.platform == "linux":
                    peak_rss *= 1024
                mission_series.append({
                    "run": run,
                    "retained": store.mission_count(),
                    "mission_directories": len(list((store.storage_dir / "missions").iterdir())),
                    "retained_visual_mib": round(payload_bytes / 2**20, 2),
                    "peak_process_rss_mib": round(peak_rss / 2**20, 2),
                })

    def latency_summary(times):
        return {"n": len(times), "median_ms": round(statistics.median(times), 2), "max_ms": round(max(times), 2)}

    if not during:
        raise RuntimeError("No health request completed while an image upload was still running")
    print(json.dumps({
        "environment": platform.platform(), "python": platform.python_version(),
        "health_baseline": latency_summary(baseline), "health_during_analysis": latency_summary(during),
        "mission_series": mission_series,
    }, indent=2))


if __name__ == "__main__":
    main()
