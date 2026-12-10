"""Check the checked-in demo and Pyodide artifacts without regenerating them."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from api.demo_release import (
    DEMO_ATTACKS,
    DEMO_MISSION_NAME,
    RELEASE_SEED,
    check_signed_source_inventory,
    release_source_digests,
)
from engine.crypto.bundle import verify_bundle
from engine.crypto.jcs import canonicalize
from scripts.build_pyodide_assets import (
    BUNDLE_NAME,
    PROTOBUF_VERSION,
    PYODIDE_VERSION,
    ROOT,
    engine_sources,
)


def check_demo(demo_dir: Path, source_dir: Path) -> str:
    source_digests = release_source_digests(source_dir)
    bundle = demo_dir / "demo_mission.aproof"
    key = demo_dir / "public_key.pem"
    result = verify_bundle(bundle, trusted_pubkey_path=key)
    if not result.verified:
        reasons = "; ".join(failure.reason for failure in result.failures)
        raise ValueError(f"Shipped bundle verification failed ({result.status}): {reasons}")

    snapshot = json.loads((demo_dir / "demo_snapshot.json").read_bytes())
    if snapshot["bundle_filename"] != bundle.name or snapshot["public_key_filename"] != key.name:
        raise ValueError("Snapshot references unexpected bundle or public key filenames")

    # Read only entries authenticated by the existing pinned-key verifier.
    with ZipFile(bundle) as archive:
        nodes = json.loads(archive.read("dag_nodes.json"))
        proofs = json.loads(archive.read("merkle_proofs.json"))
        keys = json.loads(archive.read("key_manifest.json"))
        heads = json.loads(archive.read("signed_tree_heads.json"))

    dag = snapshot["dag"]
    summary, detail = snapshot["mission_summary"], snapshot["mission_detail"]
    final_reports = [node["payload"] for node in nodes if node["node_type"] == "FinalReport"]
    mission_id = summary["mission_id"]
    if not mission_id or [report["mission_id"] for report in final_reports] != [mission_id] or any(
        record["mission_id"] != mission_id for record in (detail, dag)
    ):
        raise ValueError("Snapshot mission ID differs from the signed FinalReport")
    final_report = final_reports[0]
    signed_policy = (final_report.get("policy_version"), final_report.get("policy_digest"))
    if signed_policy != (None, None):
        policy = snapshot["policy"]
        digest = hashlib.sha256(canonicalize(policy)).hexdigest()
        if signed_policy != (policy["policy_version"], digest) or snapshot["policy_digest"] != digest:
            raise ValueError("Snapshot policy metadata differs from the signed FinalReport")
    for record in (summary, detail):
        if (record["mission_name"], record["seed"], record["enabled_attacks"]) != (
            DEMO_MISSION_NAME, RELEASE_SEED, list(DEMO_ATTACKS)
        ):
            raise ValueError("Snapshot mission configuration differs from the release settings")
    expected_verdict_ids = (result.bundle_id, result.merkle_root, result.signer_key_id)
    for record in (dag, detail):
        verification = record["bundle_verification"]
        if tuple(verification[field] for field in ("bundle_id", "merkle_root", "signer_key_id")) != expected_verdict_ids:
            raise ValueError("Snapshot bundle identity differs from the verified signed manifest")
    if dag["nodes"] != nodes or dag["merkle_proofs"] != proofs:
        raise ValueError("Snapshot DAG nodes or proofs differ from the verified bundle")
    if dag["public_key_pem"] != key.read_text(encoding="ascii"):
        raise ValueError("Snapshot DAG public key differs from the verified demo key")

    for name, expected in {
        "key_manifest": keys,
        "signed_tree_heads": heads["history"],
        "consistency_proofs": heads["consistency_proofs"],
        "custody_tree_heads": heads["custody_history"],
        "custody_leaf_hashes": heads["custody_leaf_hashes"],
    }.items():
        if dag[name] != expected or snapshot[name] != expected:
            raise ValueError(f"Snapshot {name} differs from the verified bundle")

    check_signed_source_inventory(nodes, source_digests)
    return f"{mission_id} verified with {result.node_count} nodes; anchor {result.anchor_status}"


def check_pyodide(pyodide_dir: Path, root: Path = ROOT) -> int:
    manifest = json.loads((pyodide_dir / "manifest.json").read_bytes())
    if tuple(manifest.get(field) for field in (
        "schema_version", "bundle_filename", "pyodide_version", "protobuf_version"
    )) != (1, BUNDLE_NAME, PYODIDE_VERSION, PROTOBUF_VERSION):
        raise ValueError("Unexpected Pyodide manifest configuration")
    path = pyodide_dir / BUNDLE_NAME
    if hashlib.sha256(path.read_bytes()).hexdigest() != manifest.get("bundle_sha256"):
        raise ValueError("Pyodide archive SHA-256 differs from the manifest")

    expected = engine_sources(root)
    with ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or set(names) != {*expected, "onnx_ml_pb2.py"}:
            raise ValueError("Pyodide archive entry inventory differs from the builder inputs")
        for name, source in expected.items():
            if archive.read(name) != source.read_bytes():
                raise ValueError(f"Stale Pyodide engine source: {name}")
        proto = archive.read("onnx_ml_pb2.py")
        if not proto or b"ValidateProtobufRuntimeVersion" in proto or b"import runtime_version" in proto:
            raise ValueError("Pyodide protobuf module is missing or retains its native runtime guard")
    return len(expected)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo-dir", type=Path, default=ROOT / "web/public/demo")
    parser.add_argument("--source-dir", type=Path, default=ROOT / "assets/demo_uav")
    parser.add_argument("--pyodide-dir", type=Path, default=ROOT / "web/public/pyodide")
    args = parser.parse_args()
    try:
        print(f"Demo: {check_demo(args.demo_dir, args.source_dir)}")
        print(f"Pyodide: manifest digest and {check_pyodide(args.pyodide_dir)} engine files match")
    except (ValueError, KeyError, TypeError, OSError, BadZipFile) as exc:
        parser.exit(1, f"Release consistency check failed: {exc}\n")


if __name__ == "__main__":
    main()
