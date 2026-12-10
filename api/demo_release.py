"""Source inventory for the shipped real-imagery demo and its synthetic injections."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

TRAINING_ORIGINALS = (
    "flood_01_nc_107.jpg",
    "flood_02_nc_1.jpg",
    "flood_03_nc_397.jpg",
    "flood_04_tennessee_43941.jpg",
    "urban_01_ontario_interchange.jpg",
    "urban_02_belleville_interchange.jpg",
    "urban_03_drone_skyscrapers.jpg",
    "urban_04_scotts_valley_park.jpg",
    "water_01_ocean_drone.jpg",
    "water_02_palm_coast.jpg",
    "water_03_taupo_waikato.jpg",
)
OOD_ORIGINALS = (
    "ood_01_tesco_bangor.jpg",
    "ood_02_publix_aisle.jpg",
    "ood_03_savealot_store.jpg",
)
RELEASE_SEED = 42
DEMO_MISSION_NAME = "floodnet-static-demo"
DEMO_ATTACKS = ("splice", "trailing_bytes", "telemetry_spoof", "near_dup_flood", "ood_injection", "label_flip")


def release_source_digests(source_dir: Path) -> dict[str, str]:
    expected = set(TRAINING_ORIGINALS + OOD_ORIGINALS)
    actual = {path.name for path in source_dir.glob("*.jpg") if path.is_file()}
    if missing := expected - actual:
        raise ValueError(f"Missing release aerial inputs in {source_dir}: {', '.join(sorted(missing))}")
    if extra := actual - expected:
        raise ValueError(f"Unexpected release JPEG inputs in {source_dir}: {', '.join(sorted(extra))}")
    return {
        filename: hashlib.sha256((source_dir / filename).read_bytes()).hexdigest()
        for filename in sorted(expected)
    }


def check_signed_source_inventory(nodes: list[dict[str, Any]], source_digests: dict[str, str]) -> None:
    registrations = [node["payload"] for node in nodes if node["node_type"] == "ModelRegistration"]
    if len(registrations) != 1:
        raise ValueError("Expected exactly one signed demo model registration")
    provenance = registrations[0]["hyperparameters"].get("training_provenance", {})
    settings = provenance.get("training_settings", {})
    generation = settings.get("dataset_generation", {})
    if (provenance.get("status") != "recorded" or generation.get("source_kind") != "real_images_dir"
            or settings.get("random_seed") != RELEASE_SEED):
        raise ValueError("Signed training provenance lacks the release source kind or seed")
    observed = {
        (item["source_metadata"]["source_asset"], item["source_metadata"]["source_file_sha256"])
        for item in provenance["items"]
    }
    expected = {(filename, source_digests[filename]) for filename in TRAINING_ORIGINALS}
    if observed != expected:
        raise ValueError("Signed training originals differ from the release aerial inputs")

    raw_nodes = [node for node in nodes if node["node_type"] == "RawArtifact"]
    source_nodes = [node for node in raw_nodes if node["actor_id"] == "mission-ingest"]
    sources = {node["payload"]["filename"]: node for node in source_nodes}
    if (len(source_nodes) != len(source_digests)
            or {name: node["payload"]["digest"]["sha256"] for name, node in sources.items()} != source_digests
            or any(node["parent_hashes"] for node in source_nodes)):
        raise ValueError("Signed mission originals differ from the release inputs")
    source_hashes = {node["node_hash"] for node in source_nodes}
    frames = {node["payload"]["artifact_id"]: node for node in raw_nodes if node["node_hash"] not in source_hashes}
    if any(not node["parent_hashes"] or set(node["parent_hashes"]) - source_hashes for node in frames.values()):
        raise ValueError("Signed mission frame is missing a link to an original")

    expected_ood = {f"smp-ood-{i:02d}": source_digests[name] for i, name in enumerate(OOD_ORIGINALS)}
    if {name: node["payload"]["digest"]["sha256"] for name, node in frames.items() if name.startswith("smp-ood-")} != expected_ood:
        raise ValueError("Signed OOD artifact digests differ from the release inputs")
    for i, name in enumerate(OOD_ORIGINALS):
        if frames[f"smp-ood-{i:02d}"]["parent_hashes"] != [sources[name]["node_hash"]]:
            raise ValueError("Signed OOD artifact points to a different original")
