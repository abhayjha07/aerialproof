from __future__ import annotations

import asyncio
import io
import threading
import weakref
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from api.app import create_app
from api.store import MissionCapacityError, MissionStore


def test_health_bypasses_saturated_analysis_queue(tmp_path, monkeypatch) -> None:
    api = import_module("api.app")
    app = create_app(storage_dir=tmp_path, analysis_workers=1, analysis_waiting=1)
    entered = threading.Event()
    release = threading.Event()
    original = api.ForensicsEngine.analyze_image
    analyses = 0

    def blocked_analysis(self, *args, **kwargs):
        nonlocal analyses
        analyses += 1
        if analyses == 1:
            entered.set()
            assert release.wait(10), "test did not release the worker"
        return original(self, *args, **kwargs)

    monkeypatch.setattr(api.ForensicsEngine, "analyze_image", blocked_analysis)

    async def exercise() -> None:
        waiting = asyncio.Event()
        slots = app.state.work_capacity._slots
        acquire = slots.acquire

        async def observe_acquire():
            if slots.locked():
                waiting.set()
            return await acquire()

        monkeypatch.setattr(slots, "acquire", observe_acquire)
        image = io.BytesIO()
        Image.new("RGB", (32, 32)).save(image, format="JPEG")
        upload = {"file": ("test.jpg", image.getvalue(), "image/jpeg")}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            first = asyncio.create_task(client.post("/api/forensics/upload", files=upload))
            second = None
            try:
                assert await asyncio.to_thread(entered.wait, 5)
                second = asyncio.create_task(client.post("/api/forensics/upload", files=upload))
                await asyncio.wait_for(waiting.wait(), timeout=5)
                assert analyses == 1
                # No file was supplied. Admission must reject before upload parsing.
                over_capacity = await asyncio.wait_for(client.post("/api/bundles/verify-upload"), timeout=5)
                assert over_capacity.status_code == 503
                assert over_capacity.headers["Retry-After"] == "1"
                assert over_capacity.json()["detail"]["code"] == "API_CAPACITY_EXHAUSTED"

                for url in ("/api/health", "/api/policy", "/api/missions"):
                    response = await asyncio.wait_for(client.get(url), timeout=5)
                    assert response.status_code == 200
                assert not first.done()
                assert not second.done()
            finally:
                release.set()
                results = await asyncio.gather(first, *([second] if second else []))
            assert [response.status_code for response in results] == [200, 200]
            assert analyses == 2
            assert (await client.post("/api/forensics/upload", files=upload)).status_code == 200

    asyncio.run(exercise())


class StubMission(SimpleNamespace):
    pass


@pytest.fixture
def stub_runner(monkeypatch):
    """Keep retention tests deterministic while still exercising owned disk paths."""
    def install(store: MissionStore):
        def run(*, mission_id, mission_name, seed, enabled_attacks, **kwargs):
            directory = store.storage_dir / "missions" / mission_id
            bundle = directory / "mission.aproof"
            bundle.write_bytes(b"fixture")
            (directory / "custody.db").write_bytes(b"ledger")
            return StubMission(
                mission_id=mission_id, mission_name=mission_name, seed=seed, enabled_attacks=enabled_attacks,
                bundle_path=str(bundle),
                policy_report=SimpleNamespace(total_samples=0, decision_counts={}, quarantined_contributors=[]),
                bundle_verification=SimpleNamespace(status="VERIFIED"),
                ledger_verified=True, model_audit=SimpleNamespace(model_reliability_score=1.0),
            )

        monkeypatch.setattr(store._runner, "run_mission", run)
        return run

    return install


def test_evicts_oldest_idle_mission_and_releases_artifact(tmp_path, stub_runner) -> None:
    app = create_app(storage_dir=tmp_path, max_missions=2)
    store = app.state.store
    stub_runner(store)
    a = store.run_demo_mission().mission_id
    b = store.run_demo_mission().mission_id
    with store.lease_mission(a) as artifact:
        released = weakref.ref(artifact)
        old_dir = Path(artifact.bundle_path).parent
    del artifact

    # Reading A does not change eviction order.
    assert store.get_bundle_bytes(a) == b"fixture"
    c = store.run_demo_mission().mission_id
    assert [m.mission_id for m in store.list_missions()] == [b, c]
    assert released() is None
    assert not old_dir.exists()

    with TestClient(app) as client:
        for suffix in ("", "/bundle", "/dag"):
            result = client.get(f"/api/missions/{a}{suffix}")
            assert result.status_code == 404
            assert a in result.json()["detail"]


def test_active_missions_are_skipped_and_full_store_returns_503(tmp_path, stub_runner) -> None:
    app = create_app(storage_dir=tmp_path, max_missions=2)
    store = app.state.store
    stub_runner(store)
    a = store.run_demo_mission().mission_id
    b = store.run_demo_mission().mission_id

    with store.lease_mission(a) as active:
        c = store.run_demo_mission().mission_id
        assert [m.mission_id for m in store.list_missions()] == [a, c]
        assert Path(active.bundle_path).exists()
        assert not (tmp_path / "missions" / b).exists()
        with store.lease_mission(c), TestClient(app) as client:
            result = client.post("/api/missions/run-demo", json={})
            assert result.status_code == 503
            assert result.json()["detail"]["code"] == "MISSION_CAPACITY_EXHAUSTED"
            assert result.headers["Retry-After"] == "1"

    d = store.run_demo_mission().mission_id
    assert [m.mission_id for m in store.list_missions()] == [c, d]


def test_generation_reserves_capacity_and_cleans_up_on_failure(tmp_path, stub_runner, monkeypatch) -> None:
    store = MissionStore(tmp_path, max_missions=1)
    run = stub_runner(store)
    entered = threading.Event()
    release = threading.Event()

    def failing_run(**kwargs):
        run(**kwargs)
        entered.set()
        assert release.wait(10), "test did not release the worker"
        raise RuntimeError("fixture generation failed")

    monkeypatch.setattr(store._runner, "run_mission", failing_run)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(store.run_demo_mission)
        try:
            assert entered.wait(5)
            assert store.mission_count() == 0
            with pytest.raises(MissionCapacityError):
                store.run_demo_mission()
        finally:
            release.set()
        with pytest.raises(RuntimeError, match="fixture generation failed"):
            first.result(timeout=5)

    assert list((tmp_path / "missions").iterdir()) == []
    monkeypatch.setattr(store._runner, "run_mission", run)
    assert store.run_demo_mission().mission_id


def test_cold_benchmark_does_not_hold_mission_lock(tmp_path, monkeypatch) -> None:
    app = create_app(storage_dir=tmp_path, analysis_workers=1, analysis_waiting=0)
    store_module = import_module("api.store")
    entered = threading.Event()
    release = threading.Event()

    def blocked_benchmark(*args, **kwargs):
        entered.set()
        assert release.wait(10), "test did not release the benchmark"
        raise RuntimeError("stop after checking health")

    monkeypatch.setattr(store_module, "run_adversarial_benchmark", blocked_benchmark)
    with TestClient(app, raise_server_exceptions=False) as client, ThreadPoolExecutor(max_workers=2) as pool:
        benchmark = pool.submit(client.get, "/api/benchmark/latest")
        try:
            assert entered.wait(5)
            health = pool.submit(client.get, "/api/health")
            assert health.result(timeout=5).status_code == 200
            assert not benchmark.done()
        finally:
            release.set()
        assert benchmark.result(timeout=5).status_code == 500
