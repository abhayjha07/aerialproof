from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine.crypto.bundle import export_bundle, verify_bundle
from engine.crypto.hashing import hash_bytes
from engine.crypto.signing import compute_key_id, format_key_fingerprint, generate_keypair
from engine.crypto.trust_policy import MAX_FINGERPRINTS_PER_LIST, MAX_TRUST_POLICY_BYTES, load_signer_trust_policy
from engine.provenance.dag import ProvenanceDAG
from engine.provenance.models import RawArtifact, create_signed_node


@pytest.mark.parametrize("raw", [
    b"not JSON",
    b'{"schema_version":1,"schema_version":1,"accepted_fingerprints":[],"revoked_fingerprints":[]}',
    b'{"schema_version":true,"accepted_fingerprints":[],"revoked_fingerprints":[]}',
    b'{"schema_version":1.0,"accepted_fingerprints":[],"revoked_fingerprints":[]}',
    b'{"schema_version":1,"accepted_fingerprints":[]}',
    b'{"schema_version":1,"accepted_fingerprints":[],"revoked_fingerprints":[],"unsupported":[]}',
    b'{"schema_version":1,"accepted_fingerprints":"sha256:abcd","revoked_fingerprints":[]}',
    b'{"schema_version":1,"accepted_fingerprints":[],"revoked_fingerprints":["sha256:abcd"]}',
    b" " * (MAX_TRUST_POLICY_BYTES + 1),
])
def test_malformed_or_oversized_trust_policies_fail_closed(tmp_path: Path, raw: bytes) -> None:
    policy = tmp_path / "trust.json"
    policy.write_bytes(raw)
    with pytest.raises(ValueError):
        load_signer_trust_policy(policy)


def test_trust_policy_requires_unique_and_bounded_lists(tmp_path: Path) -> None:
    path = tmp_path / "trust.json"
    fp = "sha256:" + "a" * 64
    for accepted, message in (
        ([fp, fp], "Duplicate fingerprints"),
        ([f"sha256:{i:064x}" for i in range(MAX_FINGERPRINTS_PER_LIST + 1)], "at most"),
    ):
        path.write_text(json.dumps({
            "schema_version": 1, "accepted_fingerprints": accepted, "revoked_fingerprints": [],
        }), encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            load_signer_trust_policy(path)


def test_policy_checks_used_delegated_signers_and_ignores_unused_keys(tmp_path: Path) -> None:
    root, root_pub = generate_keypair()
    actor, actor_pub = generate_keypair()
    _, unused_pub = generate_keypair()
    dag = ProvenanceDAG()
    dag.add_node(create_signed_node(
        "RawArtifact", RawArtifact(artifact_id="sample", filename="sample", byte_size=1, digest=hash_bytes(b"x")),
        actor, actor_id="delegated",
    ))
    bundle = export_bundle(
        dag, root, tmp_path / "delegated.aproof",
        actor_public_keys={compute_key_id(key): key for key in (actor_pub, unused_pub)},
    )
    path = tmp_path / "trust.json"
    for key, expected in ((unused_pub, "policy_accepted"), (actor_pub, "policy_key_revoked")):
        fingerprint = format_key_fingerprint(key)
        path.write_text(json.dumps({
            "schema_version": 1, "accepted_fingerprints": [format_key_fingerprint(root_pub)],
            "revoked_fingerprints": [fingerprint],
        }), encoding="utf-8")
        report = verify_bundle(bundle, trust_policy_path=path)
        assert report.bundle_signature_valid and report.signatures_verified == 1
        assert report.signer_trust_status == expected
        assert report.verified == (expected == "policy_accepted")
        if not report.verified:
            assert fingerprint in report.failures[0].reason
