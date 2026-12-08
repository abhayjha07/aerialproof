from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from api.store import MissionStore


DEFAULT_REAL_IMAGES_DIR = Path(__file__).resolve().parent.parent / "assets" / "demo_uav"


def export_demo_snapshot(
    output_dir: Path,
    seed: int = 42,
    real_images_dir: Path | None = DEFAULT_REAL_IMAGES_DIR,
) -> Path:
    """Export a self-contained static demo snapshot (`demo_snapshot.json` + `.aproof` + `.pem`)."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    resolved_real_dir = (
        Path(real_images_dir)
        if real_images_dir is not None and Path(real_images_dir).is_dir()
        else None
    )

    with tempfile.TemporaryDirectory(prefix="aerialproof_snapshot_") as tmp:
        store = MissionStore(storage_dir=Path(tmp))
        summary = store.run_demo_mission(
            seed=seed,
            enabled_attacks=[
                "splice",
                "trailing_bytes",
                "telemetry_spoof",
                "near_dup_flood",
                "ood_injection",
                "label_flip",
            ],
            mission_name="floodnet-static-demo",
            real_images_dir=resolved_real_dir,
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

        art = store.get_artifact(m_id)
        bundle_dst = out / "demo_mission.aproof"
        shutil.copy2(art.bundle_path, bundle_dst)
        pubkey_dst = out / "public_key.pem"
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


if __name__ == "__main__":
    default_out = Path("dist/demo_snapshot")
    written = export_demo_snapshot(default_out, seed=42)
    print(f"Exported static demo snapshot to {written}")
