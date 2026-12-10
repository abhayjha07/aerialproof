from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

from engine.crypto.bundle import export_bundle
from engine.crypto.hashing import hash_bytes
from engine.crypto.signing import generate_keypair, public_key_to_pem
from engine.provenance.dag import ProvenanceDAG
from engine.provenance.models import (
    ForensicAudit,
    NodeType,
    RawArtifact,
    create_signed_node,
)


def _create_sample_bundle(tmp_path: Path) -> tuple[Path, Path, str]:
    priv, pub = generate_keypair()
    raw_bytes = b"UAV-FRAME-SAMPLE"
    digest = hash_bytes(raw_bytes)

    dag = ProvenanceDAG()
    n_raw = create_signed_node(
        NodeType.RAW_ARTIFACT,
        RawArtifact(
            artifact_id="art-cli-1",
            filename="cli_test.tif",
            byte_size=len(raw_bytes),
            digest=digest,
        ),
        priv,
        actor_id="uav-01",
    )
    dag.add_node(n_raw)

    n_audit = create_signed_node(
        NodeType.FORENSIC_AUDIT,
        ForensicAudit(
            artifact_hash=n_raw.node_hash,
            exif_valid=True,
            ela_score=0.02,
            prnu_consistent=True,
            kinematics_plausible=True,
            verdict="PASS",
        ),
        priv,
        actor_id="forensics-01",
        parent_hashes=[n_raw.node_hash],
    )
    dag.add_node(n_audit)

    bundle_path = tmp_path / "sample.aproof"
    pubkey_path = tmp_path / "trusted.pem"
    pubkey_path.write_bytes(public_key_to_pem(pub))
    export_bundle(dag, priv, bundle_path)
    return bundle_path, pubkey_path, n_audit.node_hash


def _installed_cli_executable() -> str:
    candidate = Path(sys.executable).parent / "aerialproof-verify"
    return str(candidate) if candidate.exists() else "aerialproof-verify"


def test_cli_help() -> None:
    proc = subprocess.run(
        [_installed_cli_executable(), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "aerialproof-verify" in proc.stdout
    assert "--pubkey" in proc.stdout
    assert "--json" in proc.stdout


def test_aerialproof_subcommand_help() -> None:
    executable = str(Path(sys.executable).parent / "aerialproof")
    proc = subprocess.run([executable, "--help"], capture_output=True, text=True, check=False)
    assert proc.returncode == 0 and "serve" in proc.stdout and "verify" in proc.stdout
    serve = subprocess.run([executable, "serve", "--help"], capture_output=True, text=True, check=False)
    assert serve.returncode == 0
    assert "--host" in serve.stdout and "--port" in serve.stdout and "--reload" in serve.stdout


def test_cli_verifies_valid_bundle_and_json_output(tmp_path: Path) -> None:
    bundle_path, pubkey_path, _ = _create_sample_bundle(tmp_path)

    proc_text = subprocess.run(
        [_installed_cli_executable(), str(bundle_path), "--pubkey", str(pubkey_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_text.returncode == 0
    assert "VERIFIED" in proc_text.stdout
    assert "Bundle Signature: PASS" in proc_text.stdout
    assert "DAG Integrity:    PASS" in proc_text.stdout
    assert "Merkle Proofs:    PASS" in proc_text.stdout

    proc_json = subprocess.run(
        [
            _installed_cli_executable(),
            str(bundle_path),
            "--pubkey",
            str(pubkey_path),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_json.returncode == 0
    payload = json.loads(proc_json.stdout)
    assert payload["status"] == "VERIFIED"
    assert payload["verified"] is True
    assert payload["node_count"] == 2
    assert payload["failures"] == []


def test_cli_detects_tampered_node_and_corrupted_bytes(tmp_path: Path) -> None:
    bundle_path, pubkey_path, audit_hash = _create_sample_bundle(tmp_path)

    # 1. Tamper a node payload inside dag_nodes.json in the .aproof archive.
    tampered_bundle = tmp_path / "tampered_node.aproof"
    with (
        zipfile.ZipFile(bundle_path, "r") as zin,
        zipfile.ZipFile(tampered_bundle, "w") as zout,
    ):
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "dag_nodes.json":
                nodes = json.loads(data.decode("utf-8"))
                for node in nodes:
                    if node["node_hash"] == audit_hash:
                        node["payload"]["ela_score"] = 0.99
                data = json.dumps(nodes, indent=2).encode("utf-8")
            zout.writestr(item, data)

    proc_tampered = subprocess.run(
        [
            _installed_cli_executable(),
            str(tampered_bundle),
            "--pubkey",
            str(pubkey_path),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_tampered.returncode == 1
    payload = json.loads(proc_tampered.stdout)
    assert payload["status"] == "TAMPERED"
    assert payload["verified"] is False
    assert audit_hash in payload["failed_node_hashes"]
    assert len(payload["failures"]) >= 1

    # 2. Byte-tamper the raw .aproof ZIP archive bytes directly.
    byte_tampered = tmp_path / "byte_tampered.aproof"
    raw = bytearray(bundle_path.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    byte_tampered.write_bytes(bytes(raw))

    proc_corrupt = subprocess.run(
        [_installed_cli_executable(), str(byte_tampered)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_corrupt.returncode == 1
    assert ("TAMPERED" in proc_corrupt.stdout) or ("INVALID" in proc_corrupt.stdout)
    assert "Timestamp anchor: Not checked" in proc_corrupt.stdout
    assert "Merkle Proofs:    Not run" in proc_corrupt.stdout

    # 3. Checked-in sample bundle must pass with confirmed absent anchor and exact counts.
    demo_bundle = Path(__file__).resolve().parents[1] / "web/public/demo/demo_mission.aproof"
    demo_pub = Path(__file__).resolve().parents[1] / "web/public/demo/public_key.pem"
    node_count = len(json.loads(demo_bundle.with_name("demo_snapshot.json").read_bytes())["dag"]["nodes"])
    proc_demo = subprocess.run(
        [_installed_cli_executable(), str(demo_bundle), "--pubkey", str(demo_pub), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_demo.returncode == 0
    demo_payload = json.loads(proc_demo.stdout)
    assert demo_payload["status"] == "VERIFIED"
    assert demo_payload["anchor_status"] == "absent"
    assert demo_payload["hashes_verified"] == node_count
    assert demo_payload["signatures_verified"] == node_count
    assert demo_payload["merkle_proofs_verified"] == node_count
    assert demo_payload["merkle_proofs_total"] == node_count


def test_cli_reports_signer_fingerprint_key_source_and_trust_outcomes(tmp_path: Path) -> None:
    bundle_path, pubkey_path, _ = _create_sample_bundle(tmp_path)

    proc_embedded = subprocess.run(
        [_installed_cli_executable(), str(bundle_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_embedded.returncode == 0
    assert "Signer Print:     sha256:" in proc_embedded.stdout
    assert "Key Source:       Embedded public_key.pem (self-asserted)" in proc_embedded.stdout
    assert "Trust Outcome:    Signer identity unconfirmed" in proc_embedded.stdout

    proc_matched = subprocess.run(
        [_installed_cli_executable(), str(bundle_path), "--pubkey", str(pubkey_path), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_matched.returncode == 0
    matched_json = json.loads(proc_matched.stdout)
    assert matched_json["signer_key_source"] == "trusted_file"
    assert matched_json["signer_trust_status"] == "trusted_key_matched"
    assert matched_json["signer_trust_label"] == "Matched supplied trusted key"
    assert matched_json["signer_fingerprint"] == matched_json["trusted_key_fingerprint"]

    _, wrong_pub = generate_keypair()
    wrong_pem = tmp_path / "wrong.pem"
    wrong_pem.write_bytes(public_key_to_pem(wrong_pub))
    proc_mismatch = subprocess.run(
        [_installed_cli_executable(), str(bundle_path), "--pubkey", str(wrong_pem)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_mismatch.returncode == 1
    assert "Key Source:       Supplied trusted key (--pubkey)" in proc_mismatch.stdout
    assert "Trust Outcome:    Trusted key mismatch" in proc_mismatch.stdout
    assert "Supplied Key:     sha256:" in proc_mismatch.stdout


def test_cli_ledger_checkpoint_and_verify_workflows(tmp_path: Path) -> None:
    from engine.crypto.signing import private_key_to_pem
    from engine.provenance.ledger import CustodyLedger

    aerialproof_cli = str(Path(sys.executable).parent / "aerialproof")
    priv, pub = generate_keypair()
    _, wrong_pub = generate_keypair()

    priv_pem = tmp_path / "signer.priv.pem"
    pub_pem = tmp_path / "signer.pub.pem"
    wrong_pem = tmp_path / "wrong.pub.pem"
    priv_pem.write_bytes(private_key_to_pem(priv))
    pub_pem.write_bytes(public_key_to_pem(pub))
    wrong_pem.write_bytes(public_key_to_pem(wrong_pub))

    n1 = create_signed_node(
        NodeType.RAW_ARTIFACT,
        RawArtifact(
            artifact_id="art-ledger-1",
            filename="frame1.jpg",
            byte_size=6,
            digest=hash_bytes(b"FRAME1"),
        ),
        priv,
        actor_id="uav-01",
    )
    n2 = create_signed_node(
        NodeType.FORENSIC_AUDIT,
        ForensicAudit(
            artifact_hash=n1.node_hash,
            exif_valid=True,
            ela_score=0.04,
            prnu_consistent=True,
            kinematics_plausible=True,
            verdict="PASS",
        ),
        priv,
        actor_id="forensics-01",
        parent_hashes=[n1.node_hash],
    )
    n3 = create_signed_node(
        NodeType.RAW_ARTIFACT,
        RawArtifact(
            artifact_id="art-ledger-2",
            filename="frame2.jpg",
            byte_size=6,
            digest=hash_bytes(b"FRAME2"),
        ),
        priv,
        actor_id="uav-01",
    )

    ledger_db = tmp_path / "mission_custody.db"
    ledger = CustodyLedger(ledger_db, sth_interval=10)
    ledger.append_node(n1, priv)

    # Save an older copy at seq=1 before appending seq=2.
    older_db = tmp_path / "older_custody.db"
    older_db.write_bytes(ledger_db.read_bytes())

    ledger.append_node(n2, priv)

    # Plain `aerialproof ledger verify` without `--checkpoint` preserves plain verification.
    plain_proc = subprocess.run(
        [aerialproof_cli, "ledger", "verify", str(ledger_db), "--pubkey", str(pub_pem), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert plain_proc.returncode == 0
    plain_json = json.loads(plain_proc.stdout)
    assert plain_json["verified"] is True
    assert plain_json["event_count"] == 2

    # Export checkpoint at seq=2 via normal CLI entrypoint.
    checkpoint_json = tmp_path / "retained_checkpoint.json"
    export_proc = subprocess.run(
        [
            aerialproof_cli,
            "ledger",
            "checkpoint",
            str(ledger_db),
            "--out",
            str(checkpoint_json),
            "--signing-key",
            str(priv_pem),
            "--pubkey",
            str(pub_pem),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert export_proc.returncode == 0
    assert json.loads(export_proc.stdout)["checkpoint_seq"] == 2

    # Append post-checkpoint event and verify valid extension -> exit 0, MATCH.
    ledger.append_node(n3, priv)
    match_proc = subprocess.run(
        [
            aerialproof_cli,
            "ledger",
            "verify",
            str(ledger_db),
            "--pubkey",
            str(pub_pem),
            "--checkpoint",
            str(checkpoint_json),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert match_proc.returncode == 0
    match_json = json.loads(match_proc.stdout)
    assert match_json["status"] == "MATCH"
    assert match_json["verified"] is True
    assert match_json["checkpoint_seq"] == 2
    assert match_json["ledger_event_count"] == 3

    # Older copy ends before retained checkpoint -> exit 1, LEDGER_SHORTER_THAN_CHECKPOINT.
    short_proc = subprocess.run(
        [
            aerialproof_cli,
            "ledger",
            "verify",
            str(older_db),
            "--pubkey",
            str(pub_pem),
            "--checkpoint",
            str(checkpoint_json),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert short_proc.returncode == 1
    assert json.loads(short_proc.stdout)["status"] == "LEDGER_SHORTER_THAN_CHECKPOINT"

    # Divergent history signed with same key -> exit 1, HISTORY_MISMATCH.
    div_db = tmp_path / "divergent_custody.db"
    div_ledger = CustodyLedger(div_db, sth_interval=10)
    div_ledger.append_node(n3, priv)
    div_ledger.append_node(n2, priv)
    div_proc = subprocess.run(
        [
            aerialproof_cli,
            "ledger",
            "verify",
            str(div_db),
            "--pubkey",
            str(pub_pem),
            "--checkpoint",
            str(checkpoint_json),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert div_proc.returncode == 1
    assert json.loads(div_proc.stdout)["status"] == "HISTORY_MISMATCH"

    # Wrong trusted key -> exit 1, UNAUTHENTICATED_CHECKPOINT.
    wrong_key_proc = subprocess.run(
        [
            aerialproof_cli,
            "ledger",
            "verify",
            str(ledger_db),
            "--pubkey",
            str(wrong_pem),
            "--checkpoint",
            str(checkpoint_json),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert wrong_key_proc.returncode == 1
    assert json.loads(wrong_key_proc.stdout)["status"] == "UNAUTHENTICATED_CHECKPOINT"
