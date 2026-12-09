"""Offline preflight for a proposed external aerial evaluation manifest."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from cli.evaluation_manifest import ROOT, Manifest, inspect_manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--image-root", type=Path, required=True)
    parser.add_argument("--reference-dir", type=Path, default=ROOT / "assets/demo_uav")
    args = parser.parse_args()
    try:
        manifest = Manifest.model_validate_json(args.manifest.read_bytes())
        report = inspect_manifest(manifest, args.image_root, args.reference_dir)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Evaluation preflight failed: {exc}\n")
    print(json.dumps(report, indent=2))
    return int(report["status"] == "blocked")


if __name__ == "__main__":
    raise SystemExit(main())
