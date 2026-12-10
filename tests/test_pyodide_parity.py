from __future__ import annotations

import hashlib
import importlib
import sys
import zipfile
from pathlib import Path

import numpy as np
import onnx
import pytest
from onnx import TensorProto, helper, numpy_helper
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.crypto.hashing import hash_bytes
from engine.forensics.analyzer import ForensicsEngine
from engine.model_audit.identity import inspect_onnx_model
from scripts.build_pyodide_assets import build_assets


def _make_model(path: Path) -> None:
    x = helper.make_tensor_value_info("x", TensorProto.FLOAT, [1, 2])
    y = helper.make_tensor_value_info("y", TensorProto.FLOAT, [1, 2])
    bias = numpy_helper.from_array(np.array([0.25, -0.5], dtype=np.float32), name="bias")
    graph = helper.make_graph([helper.make_node("Add", ["x", "bias"], ["y"])], "tiny", [x], [y], [bias])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    onnx.save(model, path)


def test_pyodide_asset_builder_writes_reproducible_manifest_and_portable_proto(tmp_path: Path) -> None:
    output = tmp_path / "public" / "pyodide"
    manifest = build_assets(output)
    bundle = output / str(manifest["bundle_filename"])
    assert manifest["pyodide_version"] == "0.27.7"
    assert manifest["bundle_sha256"] == hashlib.sha256(bundle.read_bytes()).hexdigest()
    with zipfile.ZipFile(bundle) as archive:
        assert "engine/forensics/analyzer.py" in archive.namelist()
        assert "engine/forensics/device_qtables.json" in archive.namelist()
        assert "onnx_ml_pb2.py" in archive.namelist()
        assert not any(name.startswith("api/") or name.startswith("cli/") for name in archive.namelist())
        proto = archive.read("onnx_ml_pb2.py").decode()
        assert "ValidateProtobufRuntimeVersion" not in proto
        assert "_runtime_version" not in proto
    manifest2 = build_assets(output)
    assert manifest2 == manifest


def test_native_and_pure_protobuf_model_identity_parity(tmp_path: Path, monkeypatch) -> None:
    model_path = tmp_path / "tiny.onnx"
    empty_path = tmp_path / "empty.onnx"
    empty_path.write_bytes(b"")
    _make_model(model_path)
    native = inspect_onnx_model(model_path)
    manifest = build_assets(tmp_path / "bundle")
    sys.path.insert(0, str(tmp_path / "bundle" / str(manifest["bundle_filename"])))
    try:
        sys.modules.pop("onnx_ml_pb2", None)
        importlib.invalidate_caches()
        portable = inspect_onnx_model(model_path, blake3_hex=native.file_blake3, force_portable=True)
        with pytest.raises(ValueError, match="Choose a valid .onnx model"):
            inspect_onnx_model(empty_path, blake3_hex=hash_bytes(b"").blake3, force_portable=True)
    finally:
        sys.path.pop(0)
        sys.modules.pop("onnx_ml_pb2", None)
    assert portable.file_sha256 == native.file_sha256
    assert portable.file_blake3 == native.file_blake3
    assert portable.graph_ast_digest == native.graph_ast_digest
    assert portable.weights_merkle_or_digest == native.weights_merkle_or_digest
    assert portable.op_histogram == native.op_histogram
    assert [item.model_dump() for item in portable.inputs] == [item.model_dump() for item in native.inputs]
    raw = model_path.read_bytes()
    monkeypatch.setattr("engine.crypto.hashing.blake3", None)
    assert hash_bytes(raw, blake3_hex=native.file_blake3).sha256 == hashlib.sha256(raw).hexdigest()


def test_forensics_falls_back_when_opencv_is_unavailable(tmp_path: Path, monkeypatch) -> None:
    from engine.forensics import container, perceptual, quality

    image_path = tmp_path / "synthetic.jpg"
    pixels = np.zeros((64, 64, 3), dtype=np.uint8)
    pixels[12:51, 8:47] = (80, 150, 220)
    Image.fromarray(pixels).save(image_path, format="JPEG", quality=87)
    raw = image_path.read_bytes()
    native = ForensicsEngine().analyze_image(raw, frame_id="parity-native", register_hash=False)
    monkeypatch.setattr(container, "cv2", None)
    monkeypatch.setattr(quality, "cv2", None)
    monkeypatch.setattr(perceptual, "cv2", None)
    fallback = ForensicsEngine().analyze_image(raw, frame_id="parity-fallback", register_hash=False)
    assert fallback.container.decode_ok
    assert fallback.container.eoi_offset == native.container.eoi_offset
    assert fallback.container.jpeg_markers_found == native.container.jpeg_markers_found
    assert fallback.spatial_tampering is not None and native.spatial_tampering is not None
    assert fallback.spatial_tampering.ela.max_error == native.spatial_tampering.ela.max_error
    assert fallback.spatial_tampering.srm.noise_inconsistency_ratio == native.spatial_tampering.srm.noise_inconsistency_ratio
    assert fallback.patch_quality is not None and native.patch_quality is not None
    # SciPy/Pillow finite-difference fallback differs at image/patch borders from OpenCV.
    assert fallback.patch_quality.p90_laplacian_var == pytest.approx(native.patch_quality.p90_laplacian_var, rel=0.08, abs=1.0)


def test_external_data_is_rejected_by_native_and_portable_identity(tmp_path: Path) -> None:
    model_path = tmp_path / "external.onnx"
    _make_model(model_path)
    model = onnx.load(model_path)
    tensor = model.graph.initializer[0]
    tensor.ClearField("raw_data")
    tensor.data_location = TensorProto.EXTERNAL
    item = tensor.external_data.add()
    item.key = "location"
    item.value = "../weights.bin"
    model_path.write_bytes(model.SerializeToString())
    with pytest.raises(ValueError, match="external tensor data"):
        inspect_onnx_model(model_path)


def test_attributed_uav_jpegs_native_api_and_cv_fallback_parity(
    tmp_path: Path, monkeypatch
) -> None:
    from fastapi.testclient import TestClient

    from api.app import create_app
    from engine.forensics import container, perceptual, quality

    root = Path(__file__).resolve().parents[1]
    fixtures = [
        root / "assets/demo_uav/flood_01_nc_107.jpg",
        root / "assets/demo_uav/urban_01_ontario_interchange.jpg",
        root / "assets/demo_uav/water_01_ocean_drone.jpg",
    ]
    client = TestClient(create_app(storage_dir=tmp_path / "parity_api_store"))

    for fixture in fixtures:
        raw = fixture.read_bytes()
        expected_digests = hash_bytes(raw)
        native_report = ForensicsEngine().analyze_image(
            raw, frame_id=f"native-{fixture.name}", register_hash=False
        )

        # Native FastAPI inspection over identical raw bytes.
        response = client.post(
            "/api/forensics/upload",
            files={"file": (fixture.name, raw, "image/jpeg")},
        )
        assert response.status_code == 200
        api_body = response.json()
        assert api_body["engine_source"] == "local_python_fastapi"
        assert api_body["sha256"] == expected_digests.sha256
        # FastAPI response omits BLAKE3; compare BLAKE3 only between paths that report it.
        assert "blake3" not in api_body or api_body["blake3"] is None
        assert api_body["format"] == "JPEG"
        assert api_body["width"] == native_report.container.width
        assert api_body["height"] == native_report.container.height
        assert api_body["container"]["eoi_offset"] == native_report.container.eoi_offset
        assert (
            api_body["container"]["jpeg_markers_found"]
            == native_report.container.jpeg_markers_found
        )
        assert api_body["ela_block_max_to_median_ratio"] == pytest.approx(
            native_report.spatial_tampering.ela.ela_block_max_to_median_ratio
        )
        assert api_body["srm_noise_inconsistency_ratio"] == pytest.approx(
            native_report.spatial_tampering.srm.noise_inconsistency_ratio
        )
        assert api_body["forensics"]["patch_quality"]["p90_laplacian_var"] == pytest.approx(
            native_report.patch_quality.p90_laplacian_var
        )
        sorted_laps = sorted(p.laplacian_var for p in native_report.patch_quality.patches)
        expected_discrete_p90 = sorted_laps[int((len(sorted_laps) - 1) * 0.9)]
        assert api_body["patch_sharpness"]["p90"] == pytest.approx(expected_discrete_p90)
        assert api_body["forensics"]["c2pa"]["status"] == native_report.c2pa.status
        assert any("does not authenticate" in line.lower() for line in api_body["limitations"])

        # Pure-Python SciPy/Pillow path (Pyodide without optional opencv-python wheel).
        with monkeypatch.context() as mp:
            mp.setattr(container, "cv2", None)
            mp.setattr(quality, "cv2", None)
            mp.setattr(perceptual, "cv2", None)
            fallback_report = ForensicsEngine().analyze_image(
                raw, frame_id=f"fallback-{fixture.name}", register_hash=False
            )
            fallback_digests = hash_bytes(raw, blake3_hex=expected_digests.blake3)

        assert fallback_digests.sha256 == expected_digests.sha256
        assert fallback_digests.blake3 == expected_digests.blake3
        assert fallback_report.container.eoi_offset == native_report.container.eoi_offset
        assert (
            fallback_report.container.jpeg_markers_found
            == native_report.container.jpeg_markers_found
        )
        assert fallback_report.c2pa.status == native_report.c2pa.status
        assert fallback_report.spatial_tampering is not None
        assert native_report.spatial_tampering is not None
        assert fallback_report.spatial_tampering.ela.ela_block_max_to_median_ratio == pytest.approx(
            native_report.spatial_tampering.ela.ela_block_max_to_median_ratio
        )
        assert fallback_report.spatial_tampering.srm.noise_inconsistency_ratio == pytest.approx(
            native_report.spatial_tampering.srm.noise_inconsistency_ratio
        )
        assert fallback_report.patch_quality is not None
        assert native_report.patch_quality is not None
        assert fallback_report.patch_quality.p90_laplacian_var == pytest.approx(
            native_report.patch_quality.p90_laplacian_var, rel=0.08, abs=1.0
        )
