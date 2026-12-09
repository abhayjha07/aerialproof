from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from api.demo_release import (
    DEMO_ATTACKS,
    DEMO_MISSION_NAME,
    RELEASE_SEED,
    check_signed_source_inventory,
    release_source_digests,
)
from api.store import MissionStore


DEFAULT_REAL_IMAGES_DIR = Path(__file__).resolve().parent.parent / "assets" / "demo_uav"


def export_demo_snapshot(
    output_dir: Path,
    seed: int = 42,
    real_images_dir: Path | None = DEFAULT_REAL_IMAGES_DIR,
) -> Path:
    """Export a self-contained static demo snapshot (`demo_snapshot.json` + `.aproof` + `.pem`)."""
    if real_images_dir is not None and not Path(real_images_dir).is_dir():
        raise ValueError(f"Demo image directory does not exist: {real_images_dir}")
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="aerialproof_snapshot_") as tmp:
        store = MissionStore(storage_dir=Path(tmp))
        summary = store.run_demo_mission(
            seed=seed,
            enabled_attacks=list(DEMO_ATTACKS),
            mission_name=DEMO_MISSION_NAME,
            real_images_dir=real_images_dir,
        )
        m_id = summary.mission_id
        detail = store.get_mission_detail(m_id)
        dag = store.get_dag(m_id)
        model_audit = store.get_model_audit(m_id)
        benchmark = store.run_benchmark(seed=seed)

        samples_detail: dict[str, Any] = {
            row.sample_id: store.get_sample_detail(m_id, row.sample_id).model_dump(mode="json")
            for row in detail.samples_overview
        }

        bundle_dst = out / "demo_mission.aproof"
        pubkey_dst = out / "public_key.pem"
        with store.lease_mission(m_id) as art:
            shutil.copy2(art.bundle_path, bundle_dst)
            pubkey_dst.write_text(art.public_key_pem, encoding="utf-8")

        snapshot: dict[str, Any] = {
            "schema_version": "1.0",
            "policy": store.policy.model_dump(mode="json"),
            "policy_digest": store.policy_digest,
            "mission_summary": summary.model_dump(mode="json"),
            "mission_detail": detail.model_dump(mode="json"),
            "samples": samples_detail,
            "dag": dag.model_dump(mode="json"),
            "key_manifest": dag.key_manifest,
            "signed_tree_heads": dag.signed_tree_heads,
            "consistency_proofs": dag.consistency_proofs,
            "custody_tree_heads": dag.custody_tree_heads,
            "custody_leaf_hashes": dag.custody_leaf_hashes,
            "model_audit": model_audit.model_dump(mode="json"),
            "benchmark": benchmark.model_dump(mode="json"),
            "bundle_filename": bundle_dst.name,
            "public_key_filename": pubkey_dst.name,
        }

        snapshot_path = out / "demo_snapshot.json"
        snapshot_path.write_text(json.dumps(snapshot, separators=(",", ":")), encoding="utf-8")
        return snapshot_path


def export_release_snapshot(output_dir: Path, source_dir: Path = DEFAULT_REAL_IMAGES_DIR) -> Path:
    """Generate a release from the curated sources, then check its source provenance."""
    digests = release_source_digests(source_dir)
    # Validate generated output before publishing any of the trio.
    with tempfile.TemporaryDirectory(prefix="aerialproof_release_") as tmp:
        snapshot_path = export_demo_snapshot(Path(tmp), seed=RELEASE_SEED, real_images_dir=source_dir)
        snapshot = json.loads(snapshot_path.read_bytes())
        check_signed_source_inventory(snapshot["dag"]["nodes"], digests)
        output_dir.mkdir(parents=True, exist_ok=True)
        for name in (snapshot_path.name, snapshot["bundle_filename"], snapshot["public_key_filename"]):
            shutil.copy2(Path(tmp) / name, output_dir / name)
    return output_dir / snapshot_path.name


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Export the curated AerialProof demo")
    parser.add_argument("--output", type=Path, default=Path("dist/demo_snapshot"))
    args = parser.parse_args()
    try:
        written = export_release_snapshot(args.output)
    except ValueError as exc:
        parser.exit(1, f"Demo export failed: {exc}\n")
    print(f"Exported static demo snapshot to {written}")
