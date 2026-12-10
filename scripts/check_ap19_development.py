"""Reproduce the AP-19 development inventory audit for the pinned demo."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from api.demo_release import DEMO_ATTACKS, DEMO_MISSION_NAME, RELEASE_SEED
from cli.evaluation_manifest import ROOT, Manifest, inspect_manifest
from engine.attacks.pipeline import MissionRunner
from engine.policy.loader import load_policy
from scripts.check_release_artifacts import check_demo


DEMO = ROOT / "web/public/demo"
SOURCES = ROOT / "assets/demo_uav"
EVALUATION = ROOT / "docs/evaluation"
PINNED_MODEL_SHA256 = "f2d04d6f2a6a1fc626a128325c90badd5b9538c2cbcec2d9c0f05536b5af4f69"


def _registration(nodes: list[dict]) -> dict:
    record, = (node for node in nodes if node["node_type"] == "ModelRegistration")
    return record


def _verify_replay(registration: dict, snapshot: dict) -> None:
    with TemporaryDirectory(prefix="ap19-model-replay-") as tmp:
        replay = MissionRunner(Path(tmp)).run_mission(
            mission_name=DEMO_MISSION_NAME,
            seed=RELEASE_SEED,
            enabled_attacks=DEMO_ATTACKS,
            real_images_dir=SOURCES,
        )
        expected = registration["payload"]
        observed = _registration(replay.dag_nodes)["payload"]
        for field in ("weights_digest", "hyperparameters", "training_corpus_hash"):
            if observed[field] != expected[field]:
                raise ValueError(f"Replay differed from the signed registration in {field}")
        audit = replay.model_audit.model_dump(mode="json")
        for field in ("identity", "calibration", "evaluation_population"):
            if audit[field] != snapshot["model_audit"][field]:
                raise ValueError(f"Replay differed from the shipped snapshot in {field}")
        if load_policy()[1] != snapshot["policy_digest"]:
            raise ValueError("Local policy differs from the shipped snapshot")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true", help="Compare a temporary local release replay to the signed record.")
    args = parser.parse_args()
    try:
        # This verifies the bundle against the checked-in key and establishes that
        # the snapshot DAG and its training source records match that bundle.
        release = check_demo(DEMO, SOURCES)
        snapshot = json.loads((DEMO / "demo_snapshot.json").read_bytes())
        record = _registration(snapshot["dag"]["nodes"])
        registration = record["payload"]
        if registration["weights_digest"]["sha256"] != PINNED_MODEL_SHA256:
            raise ValueError("This audit requires the pinned shipped demo model")

        raw = (EVALUATION / "shipped-demo.development.manifest.json").read_bytes()
        development = Manifest.model_validate_json(raw)
        provenance = registration["hyperparameters"]["training_provenance"]
        parents = {
            (item["source_id"], item["source_metadata"]["source_file_sha256"], item["label"])
            for item in provenance["items"]
        }
        if (
            development.version != PINNED_MODEL_SHA256
            or any(row.split != "train" for row in development.samples)
            or len(development.samples) != len(parents)
            or {(row.path, row.sha256, row.label) for row in development.samples} != parents
        ):
            raise ValueError("Development manifest differs from the signed parent inventory")
        views = Counter(item["label"] for item in provenance["items"])
        if views != provenance["class_counts"] or sum(views.values()) != provenance["sample_count"]:
            raise ValueError("Signed view counts disagree with the signed training inventory")

        audit = snapshot["model_audit"]
        calibration = audit["evaluation_population"]["splits"]["calibration"]
        if audit["calibration"] is not None or calibration["source_count"] or calibration["sample_count"]:
            raise ValueError("Calibration rows are required for a model with calibration inputs")
        if args.replay:
            _verify_replay(record, snapshot)

        candidate_path = EVALUATION / "floodnet-supervised-v1.0.manifest.json"
        candidate_raw = candidate_path.read_bytes()
        candidate = Manifest.model_validate_json(candidate_raw)
        screen = inspect_manifest(candidate, ROOT / "dist/evaluation/floodnet-v1.0", SOURCES, development_manifest=development)
        print(json.dumps({
            "release": release,
            "registration_hash": record["node_hash"],
            "model_digests": registration["weights_digest"],
            "preprocess_sha256": audit["identity"]["preprocess_digest"],
            "policy_digest": snapshot["policy_digest"],
            "training_corpus_hash": registration["training_corpus_hash"],
            "training_order_sha256": provenance["training_order"]["sequence_digest"],
            "development_manifest_sha256": hashlib.sha256(raw).hexdigest(),
            "fitted_views_by_class": dict(views),
            "matched_model_and_training_replay": True if args.replay else None,
            "candidate_manifest_sha256": hashlib.sha256(candidate_raw).hexdigest(),
            "candidate_preflight": screen,
        }, indent=2))
        return int(screen["status"] == "blocked")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"AP-19 development audit failed: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
