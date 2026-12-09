from __future__ import annotations

import json
import hashlib
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from engine.crypto.jcs import canonicalize, strict_json_loads
from engine.crypto.hashing import verify_dual_digest
from engine.crypto.key_manifest import KeyManifest, verify_key_manifest
from engine.crypto.merkle import MerkleTree, MerkleProof, ProofStep, generate_consistency_proof, verify_consistency_proof, verify_proof, verify_tree_head
from engine.crypto.signing import verify_ed25519_raw, generate_keypair, sign_bytes, verify_signature
from engine.crypto.merkle import SignedTreeHead
from engine.provenance.models import NodeType

VECTORS = Path(__file__).parent / "vectors" / "jcs_vectors.json"


def test_shared_jcs_interoperability_vectors() -> None:
    vectors = json.loads(VECTORS.read_text(encoding="utf-8"))
    for vector in vectors["valid"]:
        actual = canonicalize(strict_json_loads(vector["input_json"]))
        assert actual == vector["canonical"].encode("utf-8"), vector["name"]
    for vector in vectors["invalid"]:
        with pytest.raises((ValueError, TypeError), match=".+"):
            strict_json_loads(vector["input_json"])


def test_shared_ed25519_vectors_and_cross_context_replay() -> None:
    vectors = json.loads((VECTORS.parent / "ed25519_vectors.json").read_text())
    for vector in vectors["vectors"]:
        try:
            key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(vector["public_key"]))
        except Exception:
            assert not vector["valid"], vector["name"]
            continue
        actual = verify_ed25519_raw(key, bytes.fromhex(vector["message"]), vector["signature"])
        assert actual is vector["valid"], vector["name"]

    private, public = generate_keypair()
    payload = b"node hash"
    signature = sign_bytes(private, payload, context="RawArtifact")
    assert verify_signature(public, payload, signature, context="RawArtifact")
    assert not verify_signature(public, payload, signature, context="FinalReport")


def test_shared_rfc6962_tree_and_consistency_vectors() -> None:
    vectors = json.loads((VECTORS.parent / "merkle_vectors.json").read_text())
    leaves = [f"leaf-{i}".encode() for i in range(33)]
    for record in vectors["trees"]:
        tree = MerkleTree(leaves[: record["tree_size"]])
        assert tree.root_hex == record["root"]
        for item in record["proofs"]:
            proof = MerkleProof(
                leaf_index=item["leaf_index"], tree_size=record["tree_size"], leaf_hash=item["leaf_hash"],
                steps=[ProofStep(**step) for step in item["steps"]],
            )
            assert verify_proof(item["leaf"].encode(), proof, record["root"])
            assert not verify_proof(item["leaf"].encode(), proof.model_copy(update={"steps": [*proof.steps, ProofStep(sibling_hash="0"*64, is_left_sibling=False)]}), record["root"])
    for item in vectors["consistency"]:
        proof = item["proof"]
        assert verify_consistency_proof(item["old_root"], item["old_size"], item["new_root"], item["new_size"], proof)
        assert not verify_consistency_proof(item["old_root"], item["old_size"], item["new_root"], item["new_size"], [*proof, "0"*64])
        if proof:
            mutated = [proof[0][:-1] + ("0" if proof[0][-1] != "0" else "1"), *proof[1:]]
            assert not verify_consistency_proof(item["old_root"], item["old_size"], item["new_root"], item["new_size"], mutated)


def test_shared_sth_key_manifest_validity_and_dual_hash_vectors() -> None:
    vector = json.loads((VECTORS.parent / "sth_key_manifest_vectors.json").read_text())
    public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(vector["authority_public_key"]))
    for case in vector["key_manifest_cases"]:
        manifest = KeyManifest.model_validate(case["manifest"])
        assert verify_key_manifest(manifest, public, key_id=case["key_id"], signed_at=case["timestamp"] ) is case["valid"], case["name"]
    sth = SignedTreeHead.model_validate(vector["sth"])
    assert verify_tree_head(sth, public, sth.root_hash)
    assert not verify_tree_head(sth, public, "0"*64)
    assert vector["dual_hash_required"] is True
    for digest in ({"sha256":"a"*64},{"blake3":"b"*64}):
        from engine.provenance.models import ProvenanceNode
        node = ProvenanceNode.model_construct(node_type=NodeType.RAW_ARTIFACT,parent_hashes=[],payload={"digest":digest},timestamp_utc="2026-01-01T00:00:00Z",actor_id="a",key_id="0"*64,node_hash="0"*64,signature="0"*128)
        assert not node.verify_dual_digests()
    digest_vector=vector["dual_hash_vector"]
    data=bytes.fromhex(digest_vector["data_hex"])
    assert verify_dual_digest(data,{"sha256":digest_vector["sha256"],"blake3":digest_vector["blake3"]})
    assert not verify_dual_digest(data,{"sha256":digest_vector["sha256"],"blake3":"0"*64})


def test_shared_canonical_spki_key_fingerprint() -> None:
    import hashlib
    from cryptography.hazmat.primitives import serialization
    from engine.crypto.signing import (
        KEY_FINGERPRINT_FORMAT,
        compute_key_id,
        format_key_fingerprint,
        load_public_key_pem,
    )

    vector = json.loads((VECTORS.parent / "sth_key_manifest_vectors.json").read_text())
    public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(vector["authority_public_key"]))
    spki_der = public.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    assert KEY_FINGERPRINT_FORMAT == "sha256-spki-der-hex"
    expected_fp = f"sha256:{hashlib.sha256(spki_der).hexdigest()}"
    assert format_key_fingerprint(public) == expected_fp
    assert format_key_fingerprint(compute_key_id(public)) == expected_fp

    demo_pub_path = VECTORS.parents[2] / "web/public/demo/public_key.pem"
    demo_pub = load_public_key_pem(demo_pub_path.read_bytes())
    demo_spki = demo_pub.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    assert format_key_fingerprint(demo_pub) == f"sha256:{hashlib.sha256(demo_spki).hexdigest()}"
