from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from api.export_static_snapshot import DEFAULT_REAL_IMAGES_DIR, export_release_snapshot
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
