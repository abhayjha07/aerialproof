from __future__ import annotations

import base64
import hashlib
import io
import json
import tempfile
import zipfile
from importlib import import_module
from pathlib import Path

import numpy as np
import onnx
import pytest
from onnx import TensorProto, helper, numpy_helper
from fastapi.testclient import TestClient
from PIL import Image

from api.app import (
    CORS_ORIGINS_ENV_VAR,
    DEFAULT_DEV_CORS_ORIGINS,
    create_app,
    resolve_cors_origins,
)
from api.export_static_snapshot import export_release_snapshot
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
    assert report["scoring_version"] == 2
    assert len(report["scenarios"]) == 9
    assert {s["attack_name"] for s in report["deterministic_checks"]} == {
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
    snap_path = export_release_snapshot(snap_dir)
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


def test_forensics_upload_valid_trailing_oversized_and_corrupt_files(tmp_path: Path, monkeypatch) -> None:
    api_module = import_module("api.app")

    app = create_app(storage_dir=tmp_path / "upload_store")
    client = TestClient(app)
    image_buf = io.BytesIO()
    Image.fromarray(np.full((64, 80, 3), 125, dtype=np.uint8), mode="RGB").save(image_buf, format="JPEG")
    jpeg = image_buf.getvalue()
    before = set(Path(tempfile.gettempdir()).glob("aerialproof-upload-*"))
    valid = client.post("/api/forensics/upload", files={"file": ("sample.jpg", jpeg, "image/jpeg")})
    assert valid.status_code == 200
    assert valid.json()["engine_source"] == "local_python_fastapi"
    assert valid.json()["sha256"] == hashlib.sha256(jpeg).hexdigest()
    assert valid.json()["rgb_data_url"].startswith("data:image/jpeg;base64,")

    tiny = io.BytesIO()
    Image.new("RGB", (7, 32)).save(tiny, "PNG")
    for payload, code in [(tiny.getvalue(), "INVALID_IMAGE_DIMENSIONS"), (jpeg[:-30], "INVALID_IMAGE")]:
        response = client.post("/api/forensics/upload", files={"file": ("broken", payload)})
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == code

    trailing = client.post("/api/forensics/upload", files={"file": ("trailing.jpg", jpeg + b"TAIL", "image/jpeg")})
    assert trailing.status_code == 200
    assert trailing.json()["container"]["trailing_bytes_count"] == 4
    assert trailing.json()["sha256"] == hashlib.sha256(jpeg + b"TAIL").hexdigest()
    assert not list((tmp_path / "upload_store").rglob("*.db"))
    assert not list((tmp_path / "upload_store").rglob("*.aproof"))

    monkeypatch.setattr(api_module, "MAX_UPLOAD_BYTES", 64)
    oversized = client.post("/api/forensics/upload", files={"file": ("large.jpg", b"x" * 65, "image/jpeg")})
    assert oversized.status_code == 413 and oversized.json()["detail"]["code"] == "FILE_TOO_LARGE"
    corrupt = client.post("/api/forensics/upload", files={"file": ("broken.jpg", b"not an image", "image/jpeg")})
    assert corrupt.status_code == 422 and corrupt.json()["detail"]["code"] == "INVALID_IMAGE"
    assert set(Path(tempfile.gettempdir()).glob("aerialproof-upload-*")) == before


def test_bundle_verify_upload_valid_and_tampered_and_cleans_temp_dir(tmp_path: Path) -> None:
    app = create_app(storage_dir=tmp_path / "bundle_store")
    client = TestClient(app)
    valid_path = Path(__file__).resolve().parents[1] / "web/public/demo/demo_mission.aproof"
    valid_bytes = valid_path.read_bytes()
    node_count = len(json.loads(valid_path.with_name("demo_snapshot.json").read_bytes())["dag"]["nodes"])
    before = set(Path(tempfile.gettempdir()).glob("aerialproof-upload-*"))
    valid = client.post("/api/bundles/verify-upload", files={"file": ("valid.aproof", valid_bytes, "application/zip")})
    assert valid.status_code == 200
    valid_report = valid.json()["report"]
    assert valid_report["status"] == "VERIFIED"
    assert valid_report["anchor_status"] == "absent"
    assert valid_report["hashes_verified"] == node_count
    assert valid_report["signatures_verified"] == node_count
    assert valid_report["merkle_proofs_verified"] == node_count
    assert valid_report["merkle_proofs_total"] == node_count
    assert valid_report["checks"]["timestamp_anchor"] == "unavailable"
    assert valid_report["signer_key_source"] == "embedded"
    assert valid_report["signer_trust_status"] == "signer_identity_unconfirmed"
    assert valid_report["signer_trust_label"] == "Signer identity unconfirmed"
    assert valid_report["signer_fingerprint"].startswith("sha256:")
    assert valid_report["trusted_key_fingerprint"] is None
    assert len(valid.json()["nodes"]) == node_count

    tampered_path = tmp_path / "tampered.aproof"
    with zipfile.ZipFile(io.BytesIO(valid_bytes), "r") as source, zipfile.ZipFile(tampered_path, "w") as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "dag_nodes.json":
                nodes = json.loads(data)
                nodes[0]["payload"]["tampered"] = True
                data = json.dumps(nodes).encode("utf-8")
            target.writestr(item, data)
    tampered = client.post("/api/bundles/verify-upload", files={"file": ("tampered.aproof", tampered_path.read_bytes(), "application/zip")})
    assert tampered.status_code == 200
    tampered_report = tampered.json()["report"]
    assert tampered_report["status"] == "TAMPERED"
    assert tampered_report["hashes_verified"] == node_count - 1
    assert tampered_report["signatures_verified"] == node_count
    assert tampered_report["merkle_proofs_verified"] == node_count - 1
    assert tampered_report["checks"]["node_hashes"] == "fail"
    assert tampered_report["checks"]["node_signatures"] == "pass"

    corrupt = client.post("/api/bundles/verify-upload", files={"file": ("corrupt.aproof", b"not a zip archive", "application/zip")})
    assert corrupt.status_code == 200
    corrupt_report = corrupt.json()["report"]
    assert corrupt_report["status"] == "INVALID"
    assert corrupt_report["anchor_status"] == "Not checked"
    assert corrupt_report["hashes_verified"] is None
    assert corrupt_report["signatures_verified"] is None
    assert corrupt_report["merkle_proofs_verified"] is None
    assert corrupt_report["checks"]["archive_safety"] == "fail"
    assert corrupt_report["checks"]["bundle_signature"] == "not_run"
    assert corrupt_report["checks"]["timestamp_anchor"] == "not_run"
    assert set(Path(tempfile.gettempdir()).glob("aerialproof-upload-*")) == before


def test_model_audit_upload_valid_external_malformed_and_cleans_temp_dir(tmp_path: Path, monkeypatch) -> None:
    api_module = import_module("api.app")
    app = create_app(storage_dir=tmp_path / "model_store")
    client = TestClient(app)
    input_info = helper.make_tensor_value_info("x", TensorProto.FLOAT, [1, 2])
    output_info = helper.make_tensor_value_info("y", TensorProto.FLOAT, [1, 2])
    bias = numpy_helper.from_array(np.array([1.0, -1.0], dtype=np.float32), name="bias")
    graph = helper.make_graph([helper.make_node("Add", ["x", "bias"], ["y"])], "tiny", [input_info], [output_info], [bias])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    valid_bytes = model.SerializeToString()
    before = set(Path(tempfile.gettempdir()).glob("aerialproof-upload-*"))

    for graphless in (b"", onnx.ModelProto(ir_version=8).SerializeToString()):
        empty = client.post("/api/model-audit/upload", files={"file": ("empty.onnx", graphless, "application/octet-stream")})
        assert empty.status_code == 422
        assert empty.json()["detail"] == {
            "code": "INVALID_ONNX",
            "reason": "The ONNX file is empty or has no model graph. Choose a valid .onnx model.",
        }

    valid = client.post("/api/model-audit/upload", files={"file": ("tiny.onnx", valid_bytes, "application/octet-stream")})
    assert valid.status_code == 200
    assert valid.json()["identity"]["op_histogram"] == {"Add": 1}

    external_model = onnx.ModelProto.FromString(valid_bytes)
    external_tensor = external_model.graph.initializer[0]
    external_tensor.ClearField("raw_data")
    external_tensor.data_location = TensorProto.EXTERNAL
    external = external_tensor.external_data.add()
    external.key = "location"
    external.value = "../outside.bin"
    rejected = client.post("/api/model-audit/upload", files={"file": ("external.onnx", external_model.SerializeToString(), "application/octet-stream")})
    assert rejected.status_code == 422
    assert rejected.json()["detail"]["code"] == "EXTERNAL_DATA_REJECTED"

    malformed = client.post("/api/model-audit/upload", files={"file": ("bad.onnx", b"not protobuf", "application/octet-stream")})
    assert malformed.status_code == 422 and malformed.json()["detail"]["code"] == "INVALID_ONNX"

    monkeypatch.setattr(api_module, "MAX_ONNX_UPLOAD_BYTES", 16)
    oversized = client.post("/api/model-audit/upload", files={"file": ("large.onnx", valid_bytes, "application/octet-stream")})
    assert oversized.status_code == 413 and oversized.json()["detail"]["code"] == "FILE_TOO_LARGE"
    assert set(Path(tempfile.gettempdir()).glob("aerialproof-upload-*")) == before


def test_cors_default_dev_origins_include_documented_5187_and_reject_unlisted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(CORS_ORIGINS_ENV_VAR, raising=False)
    app = create_app(storage_dir=tmp_path / "cors_default_store")
    client = TestClient(app)

    expected_dev = {
        "http://127.0.0.1:5187",
        "http://localhost:5187",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    }
    assert set(DEFAULT_DEV_CORS_ORIGINS) == expected_dev
    assert resolve_cors_origins() == list(DEFAULT_DEV_CORS_ORIGINS)

    for origin in DEFAULT_DEV_CORS_ORIGINS:
        res_get = client.get("/api/health", headers={"Origin": origin})
        assert res_get.status_code == 200
        assert res_get.headers.get("access-control-allow-origin") == origin

        res_opt = client.options(
            "/api/missions/run-demo",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert res_opt.status_code == 200
        assert res_opt.headers.get("access-control-allow-origin") == origin

    for unlisted in ("http://127.0.0.1:5999", "https://unlisted.example"):
        res_get = client.get("/api/health", headers={"Origin": unlisted})
        assert res_get.status_code == 200
        assert "access-control-allow-origin" not in res_get.headers

        res_opt = client.options(
            "/api/missions/run-demo",
            headers={
                "Origin": unlisted,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert res_opt.status_code == 400
        assert "access-control-allow-origin" not in res_opt.headers


def test_cors_explicit_deployment_allowlist_and_invalid_origin_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        CORS_ORIGINS_ENV_VAR,
        "https://aerialproof.netlify.app/, https://staging.aerialproof.example",
    )
    app = create_app(storage_dir=tmp_path / "cors_deploy_store")
    client = TestClient(app)

    for allowed in (
        "https://aerialproof.netlify.app",
        "https://staging.aerialproof.example",
    ):
        res_get = client.get("/api/health", headers={"Origin": allowed})
        assert res_get.status_code == 200
        assert res_get.headers.get("access-control-allow-origin") == allowed

        res_opt = client.options(
            "/api/missions/run-demo",
            headers={
                "Origin": allowed,
                "Access-Control-Request-Method": "POST",
            },
        )
        assert res_opt.status_code == 200
        assert res_opt.headers.get("access-control-allow-origin") == allowed

    for blocked in ("https://evil.example", "http://127.0.0.1:5187"):
        res_get = client.get("/api/health", headers={"Origin": blocked})
        assert res_get.status_code == 200
        assert "access-control-allow-origin" not in res_get.headers

    for bad_value in (
        "*",
        "https://*.netlify.app",
        "https://app.example.com/subpath",
        "ftp://app.example.com",
    ):
        monkeypatch.setenv(CORS_ORIGINS_ENV_VAR, bad_value)
        with pytest.raises(ValueError):
            create_app(storage_dir=tmp_path / "cors_bad_store")


def test_timestamp_capability_without_openssl(tmp_path, monkeypatch) -> None:
    from api.app import TSA_CA_ENV_VAR, timestamp_runtime_available

    api_module = import_module("api.app")
    monkeypatch.delenv(TSA_CA_ENV_VAR, raising=False)

    def missing_openssl(*args, **kwargs):
        raise FileNotFoundError("openssl")

    monkeypatch.setattr(api_module.subprocess, "run", missing_openssl)
    assert timestamp_runtime_available() is False
    with TestClient(create_app(storage_dir=tmp_path / "api")) as client:
        health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["timestamp_verification"] == {
        "runtime_available": False,
        "trusted_ca_configured": False,
    }


def test_upload_timestamp_with_and_without_operator_ca(tmp_path, monkeypatch) -> None:
    from api.app import TSA_CA_ENV_VAR
    from test_anchoring import make_local_timestamp_bundle

    fixture_dir = tmp_path / "tsa"
    fixture_dir.mkdir()
    bundle, test_ca, _, _ = make_local_timestamp_bundle(fixture_dir)
    monkeypatch.delenv(TSA_CA_ENV_VAR, raising=False)

    def inspect_upload(label: str, ca_path: Path | None):
        if ca_path is not None:
            monkeypatch.setenv(TSA_CA_ENV_VAR, str(ca_path))
        with TestClient(create_app(storage_dir=tmp_path / label)) as client:
            health = client.get("/api/health")
            assert health.status_code == 200
            assert health.json()["timestamp_verification"] == {
                "runtime_available": True,
                "trusted_ca_configured": ca_path is not None,
            }
            response = client.post(
                "/api/bundles/verify-upload",
                files={"file": ("anchored.aproof", bundle.read_bytes(), "application/zip")},
            )
        assert response.status_code == 200
        return response.json()["report"]

    untrusted = inspect_upload("no-ca", None)
    assert untrusted["verified"] is True
    assert untrusted["anchor_status"] == "anchor present, not verified offline"
    assert untrusted["checks"]["timestamp_anchor"] == "unavailable"
    trusted = inspect_upload("test-ca", test_ca)
    assert trusted["verified"] is True
    assert trusted["anchor_status"] == "VERIFIED_OFFLINE"
    assert trusted["checks"]["timestamp_anchor"] == "pass"
    wrong = inspect_upload("wrong-ca", fixture_dir / "other.pem")
    assert wrong["verified"] is False
    assert wrong["anchor_status"] == "invalid"
    assert wrong["checks"]["timestamp_anchor"] == "fail"


def test_configured_timestamp_ca_requires_readable_file(tmp_path, monkeypatch) -> None:
    from api.app import TSA_CA_ENV_VAR

    monkeypatch.setenv(TSA_CA_ENV_VAR, str(tmp_path / "missing.pem"))
    with pytest.raises(ValueError, match=TSA_CA_ENV_VAR):
        create_app(storage_dir=tmp_path / "api")
