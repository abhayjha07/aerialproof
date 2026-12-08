from __future__ import annotations

import base64
import io
import json
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from api.app import create_app
from api.export_static_snapshot import export_demo_snapshot
from engine.crypto.bundle import verify_bundle


def _assert_valid_png_b64(b64_str: str) -> None:
    raw = base64.b64decode(b64_str)
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(raw)) as img:
        img.load()
        assert img.size[0] > 0 and img.size[1] > 0


def test_api_full_mission_lifecycle_and_tamper_simulation(tmp_path: Path) -> None:
    app = create_app(storage_dir=tmp_path / "api_store")
    client = TestClient(app)

    # 1. Health & Policy endpoints
    res_health = client.get("/api/health")
    assert res_health.status_code == 200
    h_data = res_health.json()
    assert h_data["status"] == "ok"
    assert h_data["engine_pure_python"] is True
    assert h_data["mission_count"] == 0

    res_policy = client.get("/api/policy")
    assert res_policy.status_code == 200
    assert res_policy.json()["policy_digest"] == h_data["policy_digest"]

    # 2. Run a demo mission with multiple attacks enabled
    res_run = client.post(
        "/api/missions/run-demo",
        json={
            "seed": 42,
            "enabled_attacks": ["splice", "trailing_bytes", "ood_injection"],
            "mission_name": "api-test-mission",
        },
    )
    assert res_run.status_code == 200
    summary = res_run.json()
    mission_id = summary["mission_id"]
    assert summary["bundle_status"] == "VERIFIED"
    assert summary["ledger_verified"] is True

    res_list = client.get("/api/missions")
    assert res_list.status_code == 200
    assert any(m["mission_id"] == mission_id for m in res_list.json())

    # 3. Mission detail & per-sample detail (valid RGB, ELA, SRM base64 PNGs)
    res_detail = client.get(f"/api/missions/{mission_id}")
    assert res_detail.status_code == 200
    detail = res_detail.json()
    first_sample_id = detail["samples_overview"][0]["sample_id"]

    res_sample = client.get(f"/api/missions/{mission_id}/samples/{first_sample_id}")
    assert res_sample.status_code == 200
    s_data = res_sample.json()
    _assert_valid_png_b64(s_data["visuals"]["rgb_b64"])
    _assert_valid_png_b64(s_data["visuals"]["ela_b64"])
    _assert_valid_png_b64(s_data["visuals"]["srm_b64"])
    assert len(s_data["lineage_nodes"]) >= 3

    # 4. DAG & Model Audit endpoints
    res_dag = client.get(f"/api/missions/{mission_id}/dag")
    assert res_dag.status_code == 200
    dag_data = res_dag.json()
    assert dag_data["bundle_verification"]["verified"] is True
    assert "BEGIN PUBLIC KEY" in dag_data["public_key_pem"]

    res_model = client.get(f"/api/missions/{mission_id}/model-audit")
    assert res_model.status_code == 200
    assert "composite_model_id" in res_model.json()["identity"]

    # 5. Download binary .aproof bundle & verify offline
    res_bundle = client.get(f"/api/missions/{mission_id}/bundle")
    assert res_bundle.status_code == 200
    dl_path = tmp_path / "downloaded.aproof"
    dl_path.write_bytes(res_bundle.content)
    pub_path = tmp_path / "pub.pem"
    pub_path.write_text(dag_data["public_key_pem"], encoding="utf-8")
    dl_report = verify_bundle(dl_path, trusted_pubkey_path=pub_path)
    assert dl_report.verified is True
    assert dl_report.status == "VERIFIED"

    # 6. Simulate all 4 tamper modes without corrupting the stored original bundle
    for tamper_type in (
        "flip_raw_byte",
        "mutate_confidence",
        "swap_model_hash",
        "alter_timestamp",
    ):
        res_tamper = client.post(
            f"/api/missions/{mission_id}/tamper-simulate",
            json={"tamper_type": tamper_type},
        )
        assert res_tamper.status_code == 200
        t_data = res_tamper.json()
        assert t_data["before_report"]["status"] == "VERIFIED"
        assert t_data["after_report"]["status"] == "TAMPERED"
        assert t_data["after_report"]["verified"] is False
        if tamper_type != "flip_raw_byte":
            target_h = t_data["target_node_hash"]
            assert target_h in t_data["after_report"]["failed_node_hashes"]

    # Verify original bundle on server remains untouched and VERIFIED!
    res_bundle_after = client.get(f"/api/missions/{mission_id}/bundle")
    dl_after_path = tmp_path / "downloaded_after.aproof"
    dl_after_path.write_bytes(res_bundle_after.content)
    assert verify_bundle(dl_after_path, trusted_pubkey_path=pub_path).status == "VERIFIED"

    # 7. Benchmark endpoints
    res_bench = client.post("/api/benchmark/run")
    assert res_bench.status_code == 200
    report = res_bench.json()["report"]
    assert len(report["scenarios"]) == 9
    assert {s["attack_name"] for s in report["deterministic_guarantees"]} == {
        "post_hoc_report_tamper", "silent_model_swap", "trailing_bytes", "telemetry_hash_tamper"
    }
    assert {s["attack_name"] for s in report["statistical_detection"]} == {
        "splice", "telemetry_spoof", "near_dup_flood", "ood_injection", "label_flip"
    }

    res_latest = client.get("/api/benchmark/latest")
    assert res_latest.status_code == 200
    assert len(res_latest.json()["report"]["scenarios"]) == 9


def test_static_snapshot_exporter(tmp_path: Path) -> None:
    snap_dir = tmp_path / "snapshot"
    snap_path = export_demo_snapshot(snap_dir, seed=42)
    assert snap_path.is_file()

    payload = json.loads(snap_path.read_text(encoding="utf-8"))
    for required_key in (
        "policy",
        "policy_digest",
        "mission_summary",
        "mission_detail",
        "samples",
        "dag",
        "model_audit",
        "benchmark",
    ):
        assert required_key in payload

    bundle_path = snap_dir / payload["bundle_filename"]
    pubkey_path = snap_dir / payload["public_key_filename"]
    assert bundle_path.is_file()
    assert pubkey_path.is_file()

    report = verify_bundle(bundle_path, trusted_pubkey_path=pubkey_path)
    assert report.verified is True
    assert report.status == "VERIFIED"
