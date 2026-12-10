from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine.crypto.hashing import hash_bytes
from engine.forensics.analyzer import ForensicsEngine
from engine.model_audit.identity import inspect_onnx_model
from scripts.build_pyodide_assets import build_assets


def _make_fixture_model(
    path: Path,
    shape: tuple[int, ...] = (1, 2),
    bias_values: tuple[float, ...] = (0.25, -0.5),
) -> None:
    x = helper.make_tensor_value_info("x", TensorProto.FLOAT, shape)
    y = helper.make_tensor_value_info("y", TensorProto.FLOAT, shape)
    bias = numpy_helper.from_array(np.array(bias_values, dtype=np.float32), name="bias")
    graph = helper.make_graph([helper.make_node("Add", ["x", "bias"], ["y"])], "tiny-parity", [x], [y], [bias])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    onnx.save(model, path)


def _write_browser_fixtures(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    reports = {}
    for filename, bias in (("baseline.onnx", 0.25), ("changed.onnx", 0.5)):
        path = output / filename
        _make_fixture_model(path, shape=(1, 3, 4, 5), bias_values=(bias,))
        onnx.checker.check_model(str(path))
        identity = inspect_onnx_model(path)
        reports[filename] = {
            "sha256": identity.file_sha256,
            "blake3": identity.file_blake3,
            "graph_ast_digest": identity.graph_ast_digest,
            "weights_merkle_or_digest": identity.weights_merkle_or_digest,
        }
    (output / "empty.onnx").write_bytes(b"")
    print(json.dumps(reports, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run native and real Node/Pyodide parity vectors")
    parser.add_argument("--runtime-dir", type=Path, default=Path("/tmp/aerialproof-node-pyodide/node_modules/pyodide"))
    parser.add_argument("--write-browser-fixtures", type=Path, metavar="DIR",
                        help="Generate small image-input ONNX fixtures and print their expected digests, without running parity.")
    args = parser.parse_args()
    if args.write_browser_fixtures is not None:
        _write_browser_fixtures(args.write_browser_fixtures)
        return
    if not (args.runtime_dir / "pyodide.mjs").is_file():
        raise SystemExit(f"Pyodide npm runtime not found at {args.runtime_dir}; install pyodide@0.27.7 there first")
    output = ROOT / "web/public/pyodide"
    manifest = build_assets(output)
    with tempfile.TemporaryDirectory(prefix="aerialproof-parity-") as raw_dir:
        temp = Path(raw_dir)
        yy, xx = np.indices((80, 96))
        pixels = np.stack(((xx * 7 + yy * 3) % 256, (xx * 5 + yy * 11) % 256, (xx * 13 + yy * 17) % 256), axis=2).astype(np.uint8)
        image_path = temp / "parity.jpg"
        Image.fromarray(pixels).save(image_path, format="JPEG", quality=89)
        model_path = temp / "parity.onnx"
        _make_fixture_model(model_path)
        image_bytes = image_path.read_bytes()
        image_report = ForensicsEngine().analyze_image(image_bytes, frame_id="native-parity", register_hash=False)
        model_report = inspect_onnx_model(model_path)

        attributed_names = (
            "flood_01_nc_107.jpg",
            "urban_01_ontario_interchange.jpg",
            "water_01_ocean_drone.jpg",
        )
        attributed_jpegs = []
        for fname in attributed_names:
            fpath = ROOT / "assets/demo_uav" / fname
            if fpath.is_file():
                fbytes = fpath.read_bytes()
                fdig = hash_bytes(fbytes)
                frep = ForensicsEngine().analyze_image(fbytes, frame_id=fname, register_hash=False)
                attributed_jpegs.append(
                    {
                        "name": fname,
                        "path": str(fpath),
                        "sha256": fdig.sha256,
                        "blake3": fdig.blake3,
                        "eoi_offset": frep.container.eoi_offset,
                        "trailing_bytes_count": frep.container.trailing_bytes_count,
                        "markers": frep.container.jpeg_markers_found,
                        "dqt_table_ids": [t.table_id for t in frep.container.dqt_tables],
                        "c2pa_status": frep.c2pa.status,
                        "ela_ratio": frep.spatial_tampering.ela.ela_block_max_to_median_ratio if frep.spatial_tampering else 1.0,
                        "srm_ratio": frep.spatial_tampering.srm.noise_inconsistency_ratio if frep.spatial_tampering else 1.0,
                        "sharpness_p90": frep.patch_quality.p90_laplacian_var if frep.patch_quality else 0.0,
                    }
                )

        expected = {
            "image": {
                "sha256": hash_bytes(image_bytes).sha256,
                "blake3": hash_bytes(image_bytes).blake3,
                "eoi_offset": image_report.container.eoi_offset,
                "markers": image_report.container.jpeg_markers_found,
                "ela_ratio": image_report.spatial_tampering.ela.ela_block_max_to_median_ratio if image_report.spatial_tampering else 1.0,
                "srm_ratio": image_report.spatial_tampering.srm.noise_inconsistency_ratio if image_report.spatial_tampering else 1.0,
                "sharpness_p90": image_report.patch_quality.p90_laplacian_var if image_report.patch_quality else 0.0,
            },
            "attributed_jpegs": attributed_jpegs,
            "model": {
                "sha256": model_report.file_sha256,
                "blake3": model_report.file_blake3,
                "graph_ast_digest": model_report.graph_ast_digest,
                "weights_merkle_or_digest": model_report.weights_merkle_or_digest,
            },
        }
        expected_path = temp / "native.json"
        expected_path.write_text(json.dumps(expected), encoding="utf-8")
        script = ROOT / "scripts/check_pyodide_parity.mjs"
        subprocess.run(
            ["node", str(script), str(args.runtime_dir), str(output / str(manifest["bundle_filename"])), str(image_path), str(model_path), str(expected_path)],
            check=True,
        )


if __name__ == "__main__":
    main()
