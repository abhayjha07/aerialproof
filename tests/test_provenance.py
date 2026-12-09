from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from engine.crypto.bundle import export_bundle, verify_bundle
from engine.crypto.hashing import hash_bytes
from engine.crypto.signing import (
    compute_key_id,
    format_key_fingerprint,
    generate_keypair,
    public_key_to_pem,
)
from engine.provenance.dag import (
    CycleError,
    DuplicateNodeError,
    MissingParentError,
    ProvenanceDAG,
    tamper_node_payload,
)
from engine.provenance.ledger import GENESIS_PREV_HASH, CustodyLedger
from engine.provenance.models import (
    FinalReport,
    ForensicAudit,
    HumanReview,
    InferenceRecord,
    ModelAudit,
    ModelRegistration,
    NodeType,
    PreprocessTransform,
    ProvenanceNode,
    RawArtifact,
    create_signed_node,
)


def _flip_hex_char(hex_str: str) -> str:
    first = "1" if hex_str[0] != "1" else "2"
    return first + hex_str[1:]


def _build_full_mission_dag() -> tuple[
    ProvenanceDAG,
    dict[str, ProvenanceNode],
    tuple,
]:
    priv, pub = generate_keypair()
    raw_bytes = b"RAW-UAV-TIFF-PAYLOAD-001"
    raw_digest = hash_bytes(raw_bytes)
    prep_bytes = b"TILED-NORMALIZED-FRAME-001"
    prep_digest = hash_bytes(prep_bytes)
    weights_digest = hash_bytes(b"ONNX-YOLOV8-WEIGHTS-V1")
    out_digest = hash_bytes(b'{"boxes":[[10,20,30,40]]}')

    dag = ProvenanceDAG()

    n_raw = create_signed_node(
        NodeType.RAW_ARTIFACT,
        RawArtifact(
            artifact_id="art-001",
            filename="mission_01_frame_0042.tif",
            byte_size=len(raw_bytes),
            digest=raw_digest,
            capture_platform="MQ-9-EO",
            sensor_metadata={"lat": 34.1234, "lon": -117.4321, "alt_m": 1200.0},
        ),
        priv,
        actor_id="drone-sensor-01",
        timestamp_utc="2026-12-01T10:00:00+00:00",
    )
    dag.add_node(n_raw)

    n_forensic = create_signed_node(
        NodeType.FORENSIC_AUDIT,
        ForensicAudit(
            artifact_hash=n_raw.node_hash,
            exif_valid=True,
            ela_score=0.04,
            prnu_consistent=True,
            kinematics_plausible=True,
            shadow_azimuth_error_deg=1.8,
            verdict="PASS",
            findings=["EXIF/KLV timestamps consistent", "No splicing residual detected"],
        ),
        priv,
        actor_id="forensics-worker",
        parent_hashes=[n_raw.node_hash],
        timestamp_utc="2026-12-01T10:00:05+00:00",
    )
    dag.add_node(n_forensic)

    n_prep = create_signed_node(
        NodeType.PREPROCESS_TRANSFORM,
        PreprocessTransform(
            operation="ortho_tile_normalize",
            parameters={"tile_size": 640, "normalization": "imagenet"},
            input_digest=raw_digest,
            output_digest=prep_digest,
            deterministic=True,
        ),
        priv,
        actor_id="preprocess-worker",
        parent_hashes=[n_forensic.node_hash],
        timestamp_utc="2026-12-01T10:00:10+00:00",
    )
    dag.add_node(n_prep)

    n_model_reg = create_signed_node(
        NodeType.MODEL_REGISTRATION,
        ModelRegistration(
            model_id="aerial-det-v2",
            model_version="2.1.0",
            weights_digest=weights_digest,
            architecture="yolov8m-onnx",
            training_corpus_hash="a" * 64,
            hyperparameters={"conf_thresh": 0.45, "iou_thresh": 0.5},
        ),
        priv,
        actor_id="model-registry",
        timestamp_utc="2026-12-01T09:00:00+00:00",
    )
    dag.add_node(n_model_reg)

    n_model_audit = create_signed_node(
        NodeType.MODEL_AUDIT,
        ModelAudit(
            model_id="aerial-det-v2",
            model_registration_hash=n_model_reg.node_hash,
            graph_verified=True,
            parity_max_abs_diff=1.2e-6,
            ood_score=0.08,
            adversarial_robustness_score=0.91,
            verdict="PASS",
        ),
        priv,
        actor_id="model-auditor",
        parent_hashes=[n_model_reg.node_hash],
        timestamp_utc="2026-12-01T09:30:00+00:00",
    )
    dag.add_node(n_model_audit)

    n_infer = create_signed_node(
        NodeType.INFERENCE_RECORD,
        InferenceRecord(
            inference_id="inf-0042",
            model_id="aerial-det-v2",
            model_registration_hash=n_model_reg.node_hash,
            input_artifact_hash=n_prep.node_hash,
            detections=[{"label": "vehicle", "score": 0.94, "bbox": [120, 210, 180, 260]}],
            confidence_summary=0.94,
            output_digest=out_digest,
        ),
        priv,
        actor_id="inference-engine",
        parent_hashes=[n_prep.node_hash, n_model_audit.node_hash],
        timestamp_utc="2026-12-01T10:00:15+00:00",
    )
    dag.add_node(n_infer)

    n_review = create_signed_node(
        NodeType.HUMAN_REVIEW,
        HumanReview(
            reviewer_id="analyst-alpha",
            decision="APPROVE",
            rationale="Target corroborated against multi-frame telemetry.",
            reviewed_node_hashes=[n_infer.node_hash],
        ),
        priv,
        actor_id="analyst-alpha",
        parent_hashes=[n_infer.node_hash],
        timestamp_utc="2026-12-01T10:02:00+00:00",
    )
    dag.add_node(n_review)

    n_report = create_signed_node(
        NodeType.FINAL_REPORT,
        FinalReport(
            report_id="rep-2026-001",
            mission_id="mission-01",
            overall_verdict="VERIFIED",
            summary="All cryptographic, forensic, model, and analyst checks passed.",
            confidence_axes={
                "crypto": 1.0,
                "forensics": 0.96,
                "kinematics": 0.98,
                "model": 0.93,
                "human": 1.0,
            },
            evidence_node_hashes=[n_raw.node_hash, n_infer.node_hash, n_review.node_hash],
        ),
        priv,
        actor_id="report-publisher",
        parent_hashes=[n_review.node_hash],
        timestamp_utc="2026-12-01T10:03:00+00:00",
    )
    dag.add_node(n_report)

    nodes_by_name = {
        "raw": n_raw,
        "forensic": n_forensic,
        "prep": n_prep,
        "model_reg": n_model_reg,
        "model_audit": n_model_audit,
        "infer": n_infer,
        "review": n_review,
        "report": n_report,
    }
    return dag, nodes_by_name, (priv, pub)


def _rewrite_zip_member(bundle_path: Path, member_name: str, new_bytes: bytes) -> None:
    tmp_path = bundle_path.with_suffix(".aproof.tmp")
    with zipfile.ZipFile(bundle_path, "r") as zin, zipfile.ZipFile(tmp_path, "w") as zout:
        for item in zin.infolist():
            data = new_bytes if item.filename == member_name else zin.read(item.filename)
            zout.writestr(item, data)
    tmp_path.replace(bundle_path)


def test_full_six_stage_dag_lineage_bundle_and_ledger(tmp_path: Path) -> None:
    dag, nodes, (priv, pub) = _build_full_mission_dag()
    key_id = compute_key_id(pub)
    pub_keys = {key_id: pub}

    # Verify DAG integrity and trace lineage back to both roots.
    dag_res = dag.verify_all(pub_keys)
    assert dag_res.verified is True
    assert dag_res.node_count == 8
    assert dag_res.failed_nodes == []

    lineage = dag.trace_lineage(nodes["report"].node_hash)
    assert len(lineage) == 8
    roots = [n for n in lineage if not n.parent_hashes]
    assert {n.node_type for n in roots} == {
        NodeType.MODEL_REGISTRATION,
        NodeType.RAW_ARTIFACT,
    }
    assert lineage[0].parent_hashes == []
    assert lineage[-1].node_hash == nodes["report"].node_hash
    seen_hashes: set[str] = set()
    for node in lineage:
        for p_hash in node.parent_hashes:
            assert p_hash in seen_hashes
        seen_hashes.add(node.node_hash)

    # Export .aproof bundle and verify offline with and without external pubkey.
    bundle_path = tmp_path / "mission_01.aproof"
    pubkey_path = tmp_path / "trusted.pem"
    pubkey_path.write_bytes(public_key_to_pem(pub))

    export_bundle(dag, priv, bundle_path)
    report_self = verify_bundle(bundle_path)
    assert report_self.status == "VERIFIED"
    assert report_self.verified is True
    assert report_self.node_count == 8
    assert report_self.bundle_signature_valid is True
    assert report_self.dag_integrity_valid is True
    assert report_self.merkle_proofs_valid is True
    assert report_self.anchor_status == "absent"
    assert report_self.hashes_verified == 8
    assert report_self.hashes_total == 8
    assert report_self.signatures_verified == 8
    assert report_self.signatures_total == 8
    assert report_self.merkle_proofs_verified == 8
    assert report_self.merkle_proofs_total == 8
    assert report_self.checks["archive_safety"] == "pass"
    assert report_self.checks["bundle_signature"] == "pass"
    assert report_self.checks["dag_integrity"] == "pass"
    assert report_self.checks["merkle_proofs"] == "pass"
    assert report_self.checks["timestamp_anchor"] == "unavailable"

    report_trusted = verify_bundle(bundle_path, trusted_pubkey_path=pubkey_path)
    assert report_trusted.status == "VERIFIED"
    assert report_trusted.verified is True

    # Append to SQLite WAL CustodyLedger and verify hash chain from genesis.
    ledger_path = tmp_path / "custody.db"
    ledger = CustodyLedger(ledger_path)
    pragmas = ledger.get_pragmas()
    assert pragmas["journal_mode"].lower() == "wal"
    assert pragmas["foreign_keys"] == 1

    entries = [ledger.append_node(node, priv) for node in dag.topological_order()]
    assert entries[0].prev_entry_hash == GENESIS_PREV_HASH
    assert [e.seq for e in entries] == list(range(1, 9))

    chain_res = ledger.verify_chain(pub)
    assert chain_res.verified is True
    assert chain_res.event_count == 8
    assert chain_res.failed_seqs == []


def test_tamper_inference_and_model_registration_swap_in_dag_and_bundle(tmp_path: Path) -> None:
    dag, nodes, (priv, pub) = _build_full_mission_dag()
    pub_keys = {compute_key_id(pub): pub}

    # 1. Mutate 1 field in InferenceRecord via tamper_node_payload.
    tampered_infer = tamper_node_payload(nodes["infer"], "confidence_summary", 0.12)
    tampered_dag = ProvenanceDAG.from_nodes(
        [
            tampered_infer if n.node_hash == nodes["infer"].node_hash else n
            for n in dag.nodes
        ],
        strict=False,
    )
    res_infer = tampered_dag.verify_all(pub_keys)
    assert res_infer.verified is False
    assert any(
        f.node_hash == nodes["infer"].node_hash and "node_hash mismatch" in f.reason
        for f in res_infer.failed_nodes
    )

    # 2. Swap ModelRegistration hash reference inside InferenceRecord payload without re-hashing.
    swapped_infer = tamper_node_payload(
        nodes["infer"], "model_registration_hash", "b" * 64
    )
    swapped_dag = ProvenanceDAG.from_nodes(
        [
            swapped_infer if n.node_hash == nodes["infer"].node_hash else n
            for n in dag.nodes
        ],
        strict=False,
    )
    res_swap = swapped_dag.verify_all(pub_keys)
    assert res_swap.verified is False
    assert [f.node_hash for f in res_swap.failed_nodes] == [nodes["infer"].node_hash]

    # 3. Export clean bundle, then mutate InferenceRecord inside dag_nodes.json in .aproof.
    bundle_path = tmp_path / "tampered_bundle.aproof"
    export_bundle(dag, priv, bundle_path)

    with zipfile.ZipFile(bundle_path, "r") as zf:
        raw_nodes = json.loads(zf.read("dag_nodes.json").decode("utf-8"))

    target_idx = next(
        i for i, item in enumerate(raw_nodes) if item["node_hash"] == nodes["infer"].node_hash
    )
    raw_nodes[target_idx]["payload"]["confidence_summary"] = 0.01
    _rewrite_zip_member(
        bundle_path, "dag_nodes.json", json.dumps(raw_nodes, indent=2).encode("utf-8")
    )

    bundle_res = verify_bundle(bundle_path)
    assert bundle_res.verified is False
    assert bundle_res.status == "TAMPERED"
    assert nodes["infer"].node_hash in bundle_res.failed_node_hashes
    assert target_idx in bundle_res.failed_proof_indices
    assert bundle_res.dag_integrity_valid is False
    assert bundle_res.merkle_proofs_valid is False
    assert bundle_res.hashes_verified == 7
    assert bundle_res.hashes_total == 8
    assert bundle_res.signatures_verified == 8
    assert bundle_res.signatures_total == 8
    assert bundle_res.merkle_proofs_verified == 7
    assert bundle_res.merkle_proofs_total == 8
    assert bundle_res.checks["node_hashes"] == "fail"
    assert bundle_res.checks["node_signatures"] == "pass"
    assert bundle_res.checks["merkle_proofs"] == "fail"


def test_tamper_bundle_signature_and_merkle_proof_and_untrusted_pubkey(tmp_path: Path) -> None:
    dag, nodes, (priv, pub) = _build_full_mission_dag()
    bundle_path = tmp_path / "mission.aproof"
    export_bundle(dag, priv, bundle_path)

    # Untrusted pubkey path must fail verification.
    _, rogue_pub = generate_keypair()
    rogue_pem = tmp_path / "rogue.pem"
    rogue_pem.write_bytes(public_key_to_pem(rogue_pub))
    res_rogue = verify_bundle(bundle_path, trusted_pubkey_path=rogue_pem)
    assert res_rogue.verified is False
    assert res_rogue.bundle_signature_valid is False
    assert res_rogue.anchor_status == "Not checked"
    assert res_rogue.hashes_verified is None
    assert res_rogue.signatures_verified is None
    assert res_rogue.merkle_proofs_verified is None
    assert res_rogue.checks["bundle_signature"] == "fail"
    assert res_rogue.checks["dag_integrity"] == "not_run"
    assert res_rogue.checks["timestamp_anchor"] == "not_run"

    # Forge bundle.sig.
    sig_tamper_path = tmp_path / "sig_tamper.aproof"
    sig_tamper_path.write_bytes(bundle_path.read_bytes())
    with zipfile.ZipFile(sig_tamper_path, "r") as zf:
        orig_sig = zf.read("bundle.sig").decode("ascii")
    _rewrite_zip_member(sig_tamper_path, "bundle.sig", _flip_hex_char(orig_sig).encode("ascii"))
    res_sig = verify_bundle(sig_tamper_path)
    assert res_sig.verified is False
    assert res_sig.bundle_signature_valid is False
    assert res_sig.status == "TAMPERED"
    assert res_sig.anchor_status == "Not checked"
    assert res_sig.checks["bundle_signature"] == "fail"
    assert res_sig.checks["merkle_proofs"] == "not_run"
    assert res_sig.hashes_verified is None

    # Tamper a single Merkle proof at index 3.
    merkle_tamper_path = tmp_path / "merkle_tamper.aproof"
    merkle_tamper_path.write_bytes(bundle_path.read_bytes())
    with zipfile.ZipFile(merkle_tamper_path, "r") as zf:
        proofs = json.loads(zf.read("merkle_proofs.json").decode("utf-8"))
    proofs[3]["steps"][0]["sibling_hash"] = _flip_hex_char(proofs[3]["steps"][0]["sibling_hash"])
    _rewrite_zip_member(
        merkle_tamper_path, "merkle_proofs.json", json.dumps(proofs, indent=2).encode("utf-8")
    )
    res_merkle = verify_bundle(merkle_tamper_path)
    assert res_merkle.verified is False
    assert res_merkle.merkle_proofs_valid is False
    assert res_merkle.failed_proof_indices == [3]
    assert res_merkle.dag_integrity_valid is True
    assert res_merkle.hashes_verified == 8
    assert res_merkle.signatures_verified == 8
    assert res_merkle.merkle_proofs_verified == 7
    assert res_merkle.merkle_proofs_total == 8
    assert res_merkle.checks["node_hashes"] == "pass"
    assert res_merkle.checks["node_signatures"] == "pass"
    assert res_merkle.checks["merkle_proofs"] == "fail"


def test_ledger_sqlite_tamper_detection_alter_delete_and_reorder(tmp_path: Path) -> None:
    dag, _, (priv, pub) = _build_full_mission_dag()
    ordered = dag.topological_order()

    # 1. Alter middle row directly in SQLite (seq = 3).
    db_alter = tmp_path / "alter.db"
    ledger_alter = CustodyLedger(db_alter)
    for node in ordered:
        ledger_alter.append_node(node, priv)

    with sqlite3.connect(db_alter) as conn:
        conn.execute("UPDATE custody_events SET node_type = 'TamperedType' WHERE seq = 3;")
        conn.commit()

    res_alter = ledger_alter.verify_chain(pub)
    assert res_alter.verified is False
    assert 3 in res_alter.failed_seqs
    assert any(issue.seq == 3 for issue in res_alter.issues)

    # 2. Delete middle row directly in SQLite (seq = 4).
    db_delete = tmp_path / "delete.db"
    ledger_delete = CustodyLedger(db_delete)
    for node in ordered:
        ledger_delete.append_node(node, priv)

    with sqlite3.connect(db_delete) as conn:
        conn.execute("DELETE FROM custody_events WHERE seq = 4;")
        conn.commit()

    res_delete = ledger_delete.verify_chain(pub)
    assert res_delete.verified is False
    assert 5 in res_delete.failed_seqs
    assert any(issue.seq == 5 for issue in res_delete.issues)

    # 3. Reorder two rows directly in SQLite (swap seq 2 and 3).
    db_reorder = tmp_path / "reorder.db"
    ledger_reorder = CustodyLedger(db_reorder)
    for node in ordered:
        ledger_reorder.append_node(node, priv)

    with sqlite3.connect(db_reorder) as conn:
        conn.execute("UPDATE custody_events SET seq = 999 WHERE seq = 2;")
        conn.execute("UPDATE custody_events SET seq = 2 WHERE seq = 3;")
        conn.execute("UPDATE custody_events SET seq = 3 WHERE seq = 999;")
        conn.commit()

    res_reorder = ledger_reorder.verify_chain(pub)
    assert res_reorder.verified is False
    assert 2 in res_reorder.failed_seqs
    assert 3 in res_reorder.failed_seqs


def test_ledger_signed_tree_head_interval_finalization_and_consistency(tmp_path: Path) -> None:
    dag, _, (priv, pub) = _build_full_mission_dag()
    ordered = dag.topological_order()[:3]
    ledger = CustodyLedger(tmp_path / "sth.db", sth_interval=2)
    for node in ordered:
        ledger.append_node(node, priv)
    assert [record["sth"]["tree_size"] for record in ledger.list_signed_tree_heads()] == [2]
    final = ledger.finalize(priv)
    assert final is not None and final.tree_size == 3
    records = ledger.list_signed_tree_heads()
    assert [record["sth"]["tree_size"] for record in records] == [2, 3]
    assert records[1]["consistency_proof"]
    assert ledger.verify_chain(pub).verified


def test_dag_forged_signature_missing_parent_duplicate_conflict_and_cycle() -> None:
    dag, nodes, (_, pub) = _build_full_mission_dag()
    pub_keys = {compute_key_id(pub): pub}

    # Forged signature on a node.
    forged = nodes["review"].model_copy(
        update={"signature": _flip_hex_char(nodes["review"].signature)}
    )
    forged_dag = ProvenanceDAG.from_nodes(
        [forged if n.node_hash == nodes["review"].node_hash else n for n in dag.nodes],
        strict=False,
    )
    res_forged = forged_dag.verify_all(pub_keys)
    assert res_forged.verified is False
    assert any(
        f.node_hash == nodes["review"].node_hash and "signature" in f.reason.lower()
        for f in res_forged.failed_nodes
    )

    # Missing parent rejected by add_node.
    fresh_dag = ProvenanceDAG()
    with pytest.raises(MissingParentError):
        fresh_dag.add_node(nodes["forensic"])

    # Duplicate conflicting hash rejected by add_node.
    fresh_dag.add_node(nodes["raw"])
    conflicting = tamper_node_payload(nodes["raw"], "filename", "evil.tif")
    with pytest.raises(DuplicateNodeError):
        fresh_dag.add_node(conflicting)

    # Self-loop cycle rejected by add_node.
    self_loop = nodes["raw"].model_copy(update={"parent_hashes": [nodes["raw"].node_hash]})
    with pytest.raises(CycleError):
        ProvenanceDAG().add_node(self_loop)

    # Two-node cycle rejected by ProvenanceDAG.from_nodes and verify_all.
    node_a = nodes["raw"].model_copy(update={"parent_hashes": [nodes["forensic"].node_hash]})
    node_b = nodes["forensic"].model_copy(update={"parent_hashes": [nodes["raw"].node_hash]})
    with pytest.raises(CycleError):
        ProvenanceDAG.from_nodes([node_a, node_b], strict=True)

    cyclic_dag = ProvenanceDAG.from_nodes([node_a, node_b], strict=False)
    res_cycle = cyclic_dag.verify_all(pub_keys)
    assert res_cycle.verified is False
    assert res_cycle.has_cycle is True
    assert set(res_cycle.cycle_nodes) == {node_a.node_hash, node_b.node_hash}



def test_deterministic_bundle_multi_actor_and_immutability(tmp_path: Path) -> None:
    from pydantic import ValidationError

    priv_sensor, pub_sensor = generate_keypair()
    priv_analyst, pub_analyst = generate_keypair()
    priv_bundle, pub_bundle = generate_keypair()

    raw_bytes = b"MULTI-ACTOR-RAW-PAYLOAD"
    digest = hash_bytes(raw_bytes)
    n_raw = create_signed_node(
        NodeType.RAW_ARTIFACT,
        RawArtifact(
            artifact_id="art-ma-1",
            filename="frame.tif",
            byte_size=len(raw_bytes),
            digest=digest,
        ),
        priv_sensor,
        actor_id="sensor-1",
        timestamp_utc="2026-12-01T10:00:00+00:00",
    )

    # ProvenanceNode must be immutable (frozen).
    with pytest.raises(ValidationError):
        n_raw.actor_id = "mutated"  # type: ignore[misc]

    # Payload model / node_type mismatch must fail.
    with pytest.raises(TypeError):
        create_signed_node(
            NodeType.FORENSIC_AUDIT,
            RawArtifact(
                artifact_id="x",
                filename="x.tif",
                byte_size=1,
                digest=digest,
            ),
            priv_sensor,
            actor_id="sensor-1",
        )

    n_review = create_signed_node(
        NodeType.HUMAN_REVIEW,
        HumanReview(
            reviewer_id="analyst-2",
            decision="APPROVE",
            rationale="Verified multi-actor signature binding.",
            reviewed_node_hashes=[n_raw.node_hash],
        ),
        priv_analyst,
        actor_id="analyst-2",
        parent_hashes=[n_raw.node_hash],
        timestamp_utc="2026-12-01T10:01:00+00:00",
    )

    dag = ProvenanceDAG()
    dag.add_node(n_raw)
    dag.add_node(n_review)

    actor_keys = {
        compute_key_id(pub_sensor): pub_sensor,
        compute_key_id(pub_analyst): pub_analyst,
    }

    b1 = tmp_path / "b1.aproof"
    b2 = tmp_path / "b2.aproof"
    export_bundle(
        dag,
        priv_bundle,
        b1,
        actor_public_keys=actor_keys,
        bundle_id="fixed-bundle-id",
        created_at_utc="2026-12-01T10:05:00+00:00",
    )
    export_bundle(
        dag,
        priv_bundle,
        b2,
        actor_public_keys=actor_keys,
        bundle_id="fixed-bundle-id",
        created_at_utc="2026-12-01T10:05:00+00:00",
    )
    assert b1.read_bytes() == b2.read_bytes()

    trusted_pem = tmp_path / "bundle_signer.pem"
    trusted_pem.write_bytes(public_key_to_pem(pub_bundle))
    report = verify_bundle(b1, trusted_pubkey_path=trusted_pem)
    assert report.status == "VERIFIED"
    assert report.verified is True
    assert report.node_count == 2

    # Missing archive member must fail with INVALID.
    incomplete = tmp_path / "incomplete.aproof"
    with zipfile.ZipFile(incomplete, "w") as zout:
        zout.writestr("manifest.json", b"{}")
    res_inc = verify_bundle(incomplete)
    assert res_inc.verified is False
    assert res_inc.status == "INVALID"


def test_independent_custody_writers(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    dag, _, (private, public) = _build_full_mission_dag()
    node = dag.topological_order()[0]
    path = tmp_path / "concurrent.db"
    ledger = CustodyLedger(path, sth_interval=100)
    barrier = Barrier(8)

    def write(worker: int) -> None:
        writer = CustodyLedger(path, sth_interval=100)
        barrier.wait(timeout=15)
        for i in range(200):
            writer.append_node(node, private, event_id=f"{worker}-{i}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(8)))
    entries = ledger.list_entries()
    assert [entry.seq for entry in entries] == list(range(1, 1601))
    assert [entry.prev_entry_hash for entry in entries] == [GENESIS_PREV_HASH] + [e.entry_hash for e in entries[:-1]]
    assert [r["sth"]["tree_size"] for r in ledger.list_signed_tree_heads()] == list(range(100, 1601, 100))
    assert ledger.get_pragmas()["synchronous"] == 2
    assert ledger.verify_chain(public).verified


def test_custody_legacy_and_rollback(tmp_path: Path, monkeypatch) -> None:
    existing = tmp_path / "legacy.db"
    with sqlite3.connect(existing) as conn:
        conn.execute("CREATE TABLE custody_events(seq INTEGER PRIMARY KEY)")
    with pytest.raises(ValueError, match="legacy"):
        CustodyLedger(existing)
    dag, _, (private, public) = _build_full_mission_dag()
    node = dag.topological_order()[0]
    ledger = CustodyLedger(tmp_path / "new.db", sth_interval=1)
    def fail(*args):
        raise ValueError("checkpoint failure")
    with monkeypatch.context() as ctx:
        ctx.setattr(ledger, "_checkpoint", fail)
        with pytest.raises(ValueError, match="checkpoint"):
            ledger.append_node(node, private)
    assert ledger.list_entries() == []
    assert ledger.append_node(node, private).seq == 1
    assert ledger.verify_chain(public).verified


def test_strict_dag_deserialization():
    dag, nodes, _ = _build_full_mission_dag()
    assert len(ProvenanceDAG.from_nodes(dag.nodes)) == len(dag)
    with pytest.raises(DuplicateNodeError):
        ProvenanceDAG.from_nodes([nodes["raw"], nodes["raw"]])
    with pytest.raises(MissingParentError):
        ProvenanceDAG.from_nodes([nodes["forensic"]])
    with pytest.raises(ValueError, match="node_hash"):
        ProvenanceDAG.from_nodes([tamper_node_payload(nodes["raw"],"filename","other")])


def test_v2_event_framing(tmp_path):
    import hashlib
    import struct
    from engine.crypto.jcs import canonicalize

    dag, _, (private, _) = _build_full_mission_dag()
    node = dag.topological_order()[0]
    entry = CustodyLedger(tmp_path/"ledger").append_node(node, private, event_id="observer-α",
                                                        timestamp_utc="2026-01-01T10:00:00+00:00")
    stamp = b"2026-01-01T10:00:00.000000Z"
    payload = canonicalize({"event_id":"observer-α", "version":2, "node_type":str(node.node_type),
                            "node_hash":node.node_hash, "raw_node_json":entry.raw_node_json})
    encoded = (struct.pack(">Q32sQ",32,bytes(32),len(payload)) + payload
               + struct.pack(">QQ",1,len(stamp)) + stamp)
    assert entry.entry_hash == hashlib.sha256(encoded).hexdigest()


def test_signer_key_fingerprint_and_trust_outcomes(tmp_path: Path) -> None:
    dag, _, (priv_bundle, pub_bundle) = _build_full_mission_dag()
    bundle_path = tmp_path / "trust_check.aproof"
    export_bundle(dag, priv_bundle, bundle_path, created_at_utc="2026-12-01T10:05:00+00:00")

    expected_fp = format_key_fingerprint(pub_bundle)
    assert expected_fp == format_key_fingerprint(compute_key_id(pub_bundle))
    assert expected_fp.startswith("sha256:") and len(expected_fp) == 71

    with pytest.raises(ValueError):
        format_key_fingerprint("not-a-key-id")

    embedded_report = verify_bundle(bundle_path)
    assert embedded_report.verified is True
    assert embedded_report.signer_fingerprint == expected_fp
    assert embedded_report.trusted_key_fingerprint is None
    assert embedded_report.signer_key_source == "embedded"
    assert embedded_report.signer_trust_status == "signer_identity_unconfirmed"
    assert embedded_report.signer_trust_label == "Signer identity unconfirmed"

    trusted_pem = tmp_path / "trusted.pem"
    trusted_pem.write_bytes(public_key_to_pem(pub_bundle))
    matched_report = verify_bundle(bundle_path, trusted_pubkey_path=trusted_pem)
    assert matched_report.verified is True
    assert matched_report.signer_fingerprint == expected_fp
    assert matched_report.trusted_key_fingerprint == expected_fp
    assert matched_report.signer_key_source == "trusted_file"
    assert matched_report.signer_trust_status == "trusted_key_matched"
    assert matched_report.signer_trust_label == "Matched supplied trusted key"

    _, other_pub = generate_keypair()
    other_pem = tmp_path / "other.pem"
    other_pem.write_bytes(public_key_to_pem(other_pub))
    mismatch_report = verify_bundle(bundle_path, trusted_pubkey_path=other_pem)
    assert mismatch_report.verified is False
    assert mismatch_report.status == "TAMPERED"
    assert mismatch_report.signer_fingerprint == expected_fp
    assert mismatch_report.trusted_key_fingerprint == format_key_fingerprint(other_pub)
    assert mismatch_report.signer_key_source == "trusted_file"
    assert mismatch_report.signer_trust_status == "trusted_key_mismatch"
    assert mismatch_report.signer_trust_label == "Trusted key mismatch"

    corrupt_path = tmp_path / "corrupt.aproof"
    corrupt_path.write_bytes(b"not-a-zip")
    corrupt_report = verify_bundle(corrupt_path, trusted_pubkey_path=trusted_pem)
    assert corrupt_report.verified is False
    assert corrupt_report.signer_key_source == "not_checked"
    assert corrupt_report.signer_trust_status == "not_checked"
    assert corrupt_report.signer_trust_label == "Not checked"
    assert corrupt_report.trusted_key_fingerprint is None


def test_training_corpus_hash_interpretation_and_legacy_bundle_compatibility(
    tmp_path: Path,
) -> None:
    from engine.provenance.training_provenance import (
        LEGACY_PLACEHOLDER_CORPUS_HASH,
        UNKNOWN_TRAINING_PROVENANCE,
        interpret_training_corpus_hash,
        sanitize_source_metadata,
    )

    assert LEGACY_PLACEHOLDER_CORPUS_HASH == hash_bytes(b"synthetic-floodnet-ref").sha256

    legacy_info = interpret_training_corpus_hash(LEGACY_PLACEHOLDER_CORPUS_HASH, {})
    assert legacy_info["provenance_status"] == "legacy_placeholder"
    assert legacy_info["known_inputs"] is False

    unknown_info = interpret_training_corpus_hash(
        UNKNOWN_TRAINING_PROVENANCE,
        {"training_provenance": {"status": "unknown", "reason": "Analytical model"}},
    )
    assert unknown_info["provenance_status"] == "unknown"
    assert unknown_info["known_inputs"] is False
    assert unknown_info["reason"] == "Analytical model"

    sanitized = sanitize_source_metadata(
        {
            "source_asset": "tile_01.jpg",
            "source_file_sha256": "b" * 64,
            "host_path": "/Users/secret/tmp/dir/tile_01.jpg",
            "seed": 42,
        },
        image_path=Path("/private/var/folders/xx/tile_01.jpg"),
    )
    assert "host_path" not in sanitized
    assert sanitized["source_asset"] == "tile_01.jpg"
    assert sanitized["seed"] == 42

    # Historical bundles signed with the old placeholder hash remain cryptographically verifiable.
    priv, pub = generate_keypair()
    dag = ProvenanceDAG()
    legacy_node = create_signed_node(
        NodeType.MODEL_REGISTRATION,
        ModelRegistration(
            model_id="legacy-model",
            model_version="0.9.0",
            weights_digest=hash_bytes(b"weights"),
            architecture="conv-gap-gemm",
            training_corpus_hash=LEGACY_PLACEHOLDER_CORPUS_HASH,
            hyperparameters={"input_name": "images"},
        ),
        priv,
        actor_id="model-registry",
        timestamp_utc="2026-12-01T09:00:00+00:00",
    )
    dag.add_node(legacy_node)
    bundle_path = tmp_path / "legacy_placeholder.aproof"
    trusted_pem = tmp_path / "pub.pem"
    trusted_pem.write_bytes(public_key_to_pem(pub))
    export_bundle(dag, priv, bundle_path)
    report = verify_bundle(bundle_path, trusted_pubkey_path=trusted_pem)
    assert report.verified is True


def test_custody_checkpoint_export_and_offline_verification_outcomes(tmp_path: Path) -> None:
    from engine.crypto.signing import private_key_to_pem
    from engine.provenance import (
        CustodyLedger,
        FinalReport,
        export_custody_checkpoint,
        verify_ledger_against_checkpoint,
    )

    dag, nodes, (priv, pub) = _build_full_mission_dag()
    _, wrong_pub = generate_keypair()
    priv_pem = tmp_path / "custody.priv.pem"
    pub_pem = tmp_path / "custody.pub.pem"
    wrong_pub_pem = tmp_path / "wrong.pub.pem"
    priv_pem.write_bytes(private_key_to_pem(priv))
    pub_pem.write_bytes(public_key_to_pem(pub))
    wrong_pub_pem.write_bytes(public_key_to_pem(wrong_pub))

    ordered = dag.topological_order()

    # Build disposable ledger with 2 initial events (no FinalReport yet).
    ledger_db = tmp_path / "custody.db"
    ledger = CustodyLedger(ledger_db, sth_interval=10)
    for node in ordered[:2]:
        ledger.append_node(node, priv)

    # Save an older copy at seq=2 before appending more records.
    older_copy = tmp_path / "older_copy.db"
    with sqlite3.connect(ledger_db) as src_conn, sqlite3.connect(older_copy) as dst_conn:
        src_conn.backup(dst_conn)

    cp_early_path = tmp_path / "checkpoint_early.json"
    cp_early = export_custody_checkpoint(
        ledger_db,
        cp_early_path,
        signing_key_path=priv_pem,
        trusted_pubkey_path=pub_pem,
    )
    assert cp_early.checkpoint_seq == 2
    assert cp_early.mission_id is None

    # Append a signed FinalReport node + export second checkpoint binding mission_id.
    final_report = create_signed_node(
        NodeType.FINAL_REPORT,
        FinalReport(
            report_id="rep-cp-1",
            mission_id="msn-checkpoint-bind",
            overall_verdict="VERIFIED",
            summary="Signed checkpoint binding report",
        ),
        priv,
        actor_id="pipeline",
        parent_hashes=[nodes["review"].node_hash],
    )
    ledger.append_node(final_report, priv)
    cp_bound_path = tmp_path / "checkpoint_bound.json"
    cp_bound = export_custody_checkpoint(
        ledger_db,
        cp_bound_path,
        signing_key_path=priv_pem,
        trusted_pubkey_path=pub_pem,
    )
    assert cp_bound.checkpoint_seq == 3
    assert cp_bound.mission_id == "msn-checkpoint-bind"

    # Append one more event after the retained checkpoint (valid extension).
    ledger.append_node(ordered[2], priv)
    assert ledger.verify_chain(pub).verified is True

    # 1a. Early checkpoint (no FinalReport in seq 1..2): MATCH, honest prefix_root limitation.
    res_early = verify_ledger_against_checkpoint(ledger_db, cp_early_path, pub_pem)
    assert res_early.status == "MATCH"
    assert res_early.verified is True
    assert res_early.identity_binding == "prefix_root_and_genesis_only"
    assert "ledger_id" in res_early.identity_binding_detail
    assert "after seq=2" in res_early.post_checkpoint_scope_note

    # Bare SignedTreeHead JSON also verifies cleanly via existing helpers.
    bare_sth_path = tmp_path / "bare_sth.json"
    bare_sth_path.write_text(cp_early.sth.model_dump_json(indent=2), encoding="utf-8")
    res_bare = verify_ledger_against_checkpoint(ledger_db, bare_sth_path, pub_pem)
    assert res_bare.status == "MATCH"
    assert res_bare.verified is True
    assert res_bare.identity_binding == "prefix_root_and_genesis_only"

    # 1b. Bound checkpoint (with signed FinalReport): MATCH with signed_mission_id binding.
    res_bound = verify_ledger_against_checkpoint(
        ledger_db,
        cp_bound_path,
        pub_pem,
        expected_mission_id="msn-checkpoint-bind",
    )
    assert res_bound.status == "MATCH"
    assert res_bound.verified is True
    assert res_bound.identity_binding == "signed_mission_id"
    assert res_bound.mission_id == "msn-checkpoint-bind"
    assert res_bound.checkpoint_seq == 3
    assert res_bound.ledger_event_count == 4
    assert "cannot detect omission or truncation of events appended after seq=3" in res_bound.post_checkpoint_scope_note

    # Wrong expected_mission_id fails cleanly as HISTORY_MISMATCH.
    res_wrong_mission = verify_ledger_against_checkpoint(
        ledger_db, cp_bound_path, pub_pem, expected_mission_id="msn-other"
    )
    assert res_wrong_mission.status == "HISTORY_MISMATCH"
    assert res_wrong_mission.verified is False

    # 2. Ledger shorter than retained checkpoint (older copy).
    res_shorter = verify_ledger_against_checkpoint(older_copy, cp_bound_path, pub_pem)
    assert res_shorter.status == "LEDGER_SHORTER_THAN_CHECKPOINT"
    assert res_shorter.verified is False
    assert res_shorter.ledger_event_count == 2
    assert res_shorter.checkpoint_tree_size == 3

    # 3. Divergent ledger signed by the same private key.
    div_db = tmp_path / "divergent.db"
    div_ledger = CustodyLedger(div_db, sth_interval=10)
    alt_raw = create_signed_node(
        NodeType.RAW_ARTIFACT,
        RawArtifact(
            artifact_id="art-alt",
            filename="alt.jpg",
            byte_size=5,
            digest=hash_bytes(b"ALT-BYTES"),
        ),
        priv,
        actor_id="uav-alt",
    )
    div_ledger.append_node(alt_raw, priv)
    div_ledger.append_node(ordered[1], priv)
    div_ledger.append_node(final_report, priv)
    res_div = verify_ledger_against_checkpoint(div_db, cp_bound_path, pub_pem)
    assert res_div.status == "HISTORY_MISMATCH"
    assert res_div.verified is False
    assert res_div.ledger_verified is True

    # 4a. Wrong trusted public key -> UNAUTHENTICATED_CHECKPOINT.
    res_wrong_key = verify_ledger_against_checkpoint(ledger_db, cp_bound_path, wrong_pub_pem)
    assert res_wrong_key.status == "UNAUTHENTICATED_CHECKPOINT"
    assert res_wrong_key.verified is False

    # 4b. Invalid/forged checkpoint signature -> UNAUTHENTICATED_CHECKPOINT.
    tampered_cp = json.loads(cp_bound_path.read_text(encoding="utf-8"))
    sig = tampered_cp["sth"]["signature"]
    tampered_cp["sth"]["signature"] = ("f" if sig[0] != "f" else "0") + sig[1:]
    tampered_cp_path = tmp_path / "tampered_cp.json"
    tampered_cp_path.write_text(json.dumps(tampered_cp), encoding="utf-8")
    res_bad_sig = verify_ledger_against_checkpoint(ledger_db, tampered_cp_path, pub_pem)
    assert res_bad_sig.status == "UNAUTHENTICATED_CHECKPOINT"
    assert res_bad_sig.verified is False
