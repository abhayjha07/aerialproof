from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYODIDE_VERSION = "0.27.7"
PROTOBUF_VERSION = "5.29.2"
BUNDLE_NAME = "aerialproof_pyodide.zip"


def _protobuf_module(source: Path) -> bytes:
    text = source.read_text(encoding="utf-8")
    text = re.sub(r"^from google\.protobuf import runtime_version as _runtime_version\n", "", text, flags=re.MULTILINE)
    text, count = re.subn(
        r"_runtime_version\.ValidateProtobufRuntimeVersion\(.*?\n\)",
        "# Runtime compatibility is checked by the pinned Pyodide package lock.",
        text,
        count=1,
        flags=re.DOTALL,
    )
    if count != 1:
        raise ValueError("Could not safely remove generated protobuf's local runtime-version guard")
    return text.encode("utf-8")


def build_assets(output_dir: Path, *, pyodide_version: str = PYODIDE_VERSION) -> dict[str, object]:
    """Create a reproducible source zip and manifest for the pinned Pyodide worker."""
    if pyodide_version != PYODIDE_VERSION:
        raise ValueError(f"This builder is pinned to Pyodide {PYODIDE_VERSION}")
    onnx_spec = importlib.util.find_spec("onnx")
    if onnx_spec is None or onnx_spec.origin is None:
        raise RuntimeError("The project's installed onnx package is required to vendor its protobuf schema")
    pb2_path = Path(onnx_spec.origin).parent / "onnx_ml_pb2.py"
    if not pb2_path.is_file():
        raise FileNotFoundError(f"ONNX protobuf module not found: {pb2_path}")

    output_dir.mkdir(parents=True, exist_ok=True)
    bundle_path = output_dir / BUNDLE_NAME
    with zipfile.ZipFile(bundle_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for source in sorted((ROOT / "engine").rglob("*.py")):
            if "__pycache__" in source.parts:
                continue
            relative = source.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(relative, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        for source in sorted((ROOT / "engine").rglob("*.json")):
            relative = source.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(relative, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        info = zipfile.ZipInfo("onnx_ml_pb2.py", date_time=(2020, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o100644 << 16
        archive.writestr(info, _protobuf_module(pb2_path), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)

    payload = bundle_path.read_bytes()
    manifest: dict[str, object] = {
        "schema_version": 1,
        "pyodide_version": PYODIDE_VERSION,
        "protobuf_version": PROTOBUF_VERSION,
        "bundle_filename": BUNDLE_NAME,
        "bundle_sha256": hashlib.sha256(payload).hexdigest(),
        "contains": ["engine/ Python source and JSON data", "pure-Python onnx_ml_pb2.py"],
        "notes": [
            "FastAPI/Uvicorn are excluded because this archive contains engine/ only.",
            "The generated ONNX protobuf runtime-version guard is removed for the pinned Pyodide protobuf runtime.",
        ],
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Build reproducible AerialProof Pyodide assets")
    parser.add_argument("--output", type=Path, default=ROOT / "web/public/pyodide")
    args = parser.parse_args()
    print(json.dumps(build_assets(args.output), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
