from __future__ import annotations

import json
import shutil
from pathlib import Path
from zipfile import ZipFile

import pytest

from api.demo_release import check_signed_source_inventory, release_source_digests
from api.export_static_snapshot import DEFAULT_REAL_IMAGES_DIR, export_release_snapshot
from engine.forensics.models import SRM_ADVISORY_CODES
from scripts.build_pyodide_assets import ROOT, engine_sources
from scripts.check_release_artifacts import check_demo, check_pyodide

PUBLIC = ROOT / "web/public"


def test_release_export_rejects_missing_sources_before_writing(tmp_path: Path) -> None:
    sources = tmp_path / "incomplete"
    shutil.copytree(DEFAULT_REAL_IMAGES_DIR, sources)
    missing = sources / "flood_01_nc_107.jpg"
    missing.unlink()
    output = tmp_path / "release"
    with pytest.raises(ValueError, match=missing.name):
        export_release_snapshot(output, sources)
    assert not output.exists()


def test_shipped_snapshot_matches_bundle_and_rejects_stale_mission(tmp_path: Path) -> None:
    demo = tmp_path / "demo"
    shutil.copytree(PUBLIC / "demo", demo)
    assert "verified" in check_demo(demo, DEFAULT_REAL_IMAGES_DIR)
    snapshot = demo / "demo_snapshot.json"
    stale = json.loads(snapshot.read_bytes())
    stale["mission_summary"]["mission_id"] = "different-mission"
    snapshot.write_text(json.dumps(stale), encoding="utf-8")
    with pytest.raises(ValueError, match="signed FinalReport"):
        check_demo(demo, DEFAULT_REAL_IMAGES_DIR)


def test_demo_detects_a_changed_aerial_source(tmp_path: Path) -> None:
    sources = tmp_path / "sources"
    shutil.copytree(DEFAULT_REAL_IMAGES_DIR, sources)
    original = sources / "water_01_ocean_drone.jpg"
    shutil.copyfile(sources / "water_02_palm_coast.jpg", original)
    with pytest.raises(ValueError, match="training originals"):
        check_demo(PUBLIC / "demo", sources)


def test_release_source_inventory_rejects_missing_frame_parent() -> None:
    with ZipFile(PUBLIC / "demo/demo_mission.aproof") as archive:
        nodes = json.loads(archive.read("dag_nodes.json"))
    digests = release_source_digests(DEFAULT_REAL_IMAGES_DIR)
    check_signed_source_inventory(nodes, digests)
    crop = next(node for node in nodes if node["payload"].get("artifact_id") == "smp-008")
    crop["parent_hashes"] = []
    with pytest.raises(ValueError, match="missing a link to an original"):
        check_signed_source_inventory(nodes, digests)


def test_shipped_inferences_each_bind_a_row_of_the_signed_runtime_feed() -> None:
    with ZipFile(PUBLIC / "demo/demo_mission.aproof") as archive:
        nodes = json.loads(archive.read("dag_nodes.json"))
    nodes_by_hash = {node["node_hash"]: node for node in nodes}
    preprocess = [
        nodes_by_hash[node["payload"]["input_artifact_hash"]]
        for node in nodes if node["node_type"] == "InferenceRecord"
    ]
    assert preprocess
    assert all(node["node_type"] == "PreprocessTransform" for node in preprocess)
    bindings = [node["payload"]["tensor_binding"] for node in preprocess]
    assert sorted(binding["batch_index"] for binding in bindings) == list(range(len(preprocess)))
    expected = {
        "version": "aerialproof.onnx-feed/v1",
        "memory_order": "C",
        "inputs": [{
            "name": "images", "dtype": "float32", "shape": [len(preprocess), 3, 64, 64],
            "byte_order": "little", "layout": "NCHW",
        }],
    }
    assert all(binding["encoding"] == expected for binding in bindings)
    assert all(node["payload"]["output_digest"] == preprocess[0]["payload"]["output_digest"] for node in preprocess)


def test_shipped_bundle_signs_advisories_separately_and_binds_policy_metadata(tmp_path: Path) -> None:
    demo = tmp_path / "demo"
    shutil.copytree(PUBLIC / "demo", demo)
    assert "verified" in check_demo(demo, DEFAULT_REAL_IMAGES_DIR)
    with ZipFile(demo / "demo_mission.aproof") as archive:
        nodes = json.loads(archive.read("dag_nodes.json"))
    audits = [node["payload"] for node in nodes if node["node_type"] == "ForensicAudit"]
    assert any(audit["advisory_findings"] for audit in audits)
    assert all(set(audit["advisory_findings"]) <= SRM_ADVISORY_CODES for audit in audits)
    assert all(SRM_ADVISORY_CODES.isdisjoint(audit["findings"]) for audit in audits)

    snapshot_path = demo / "demo_snapshot.json"
    snapshot = json.loads(snapshot_path.read_bytes())
    final_report = next(node["payload"] for node in nodes if node["node_type"] == "FinalReport")
    assert final_report["policy_version"] == snapshot["policy"]["policy_version"]
    assert final_report["policy_digest"] == snapshot["policy_digest"]
    snapshot["policy"]["review_gates"].append("RG_SRM_NOISE_RESIDUAL")
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
    with pytest.raises(ValueError, match="policy metadata differs"):
        check_demo(demo, DEFAULT_REAL_IMAGES_DIR)


def test_shipped_pyodide_detects_stale_engine_source(tmp_path: Path) -> None:
    expected = engine_sources()
    assert check_pyodide(PUBLIC / "pyodide") == len(expected)
    for name, source in expected.items():
        local = tmp_path / name
        local.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, local)
    fixture = tmp_path / "engine/forensics/analyzer.py"
    fixture.write_bytes(fixture.read_bytes() + b"\n# Fixture-only source change.\n")
    with pytest.raises(ValueError, match="Stale Pyodide engine source: engine/forensics/analyzer.py"):
        check_pyodide(PUBLIC / "pyodide", tmp_path)
