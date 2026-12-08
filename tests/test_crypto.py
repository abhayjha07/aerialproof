from __future__ import annotations

import hashlib
import math
from pathlib import Path

import blake3
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from engine.crypto.hashing import DualDigest, hash_bytes, hash_file
from engine.crypto.jcs import _fallback_canonicalize_str, canonicalize
from engine.crypto.merkle import MerkleProof, MerkleTree, ProofStep, verify_proof
from engine.crypto.signing import (
    compute_key_id,
    generate_keypair,
    load_private_key_pem,
    load_public_key_pem,
    private_key_to_pem,
    public_key_to_pem,
    sign_bytes,
    verify_signature,
)


def _flip_first_bit_bytes(data: bytes) -> bytes:
    if not data:
        return b"\x01"
    mutated = bytearray(data)
    mutated[0] ^= 0x01
    return bytes(mutated)


def _flip_first_bit_hex(hex_str: str) -> str:
    raw = bytearray.fromhex(hex_str)
    raw[0] ^= 0x01
    return raw.hex()


def test_dual_hashing_determinism_and_chunking(tmp_path: Path) -> None:
    payload = b"AerialProof-EO-Frame-" * 5000 + b"\x00\xff\x13\x37"
    digest_a = hash_bytes(payload)
    digest_b = hash_bytes(payload)

    assert digest_a == digest_b
    assert digest_a.sha256 == hashlib.sha256(payload).hexdigest()
    assert digest_a.blake3 == blake3.blake3(payload).hexdigest()
    assert len(digest_a.sha256) == 64
    assert len(digest_a.blake3) == 64

    bin_path = tmp_path / "frame.bin"
    bin_path.write_bytes(payload)

    for chunk_size in (1, 17, 1024, 65536, 1024 * 1024):
        assert hash_file(bin_path, chunk_size=chunk_size) == digest_a

    empty_path = tmp_path / "empty.bin"
    empty_path.write_bytes(b"")
    assert hash_file(empty_path) == hash_bytes(b"")

    with pytest.raises(ValueError):
        hash_file(bin_path, chunk_size=0)

    with pytest.raises(ValueError):
        DualDigest(sha256="not-hex", blake3=digest_a.blake3)


def test_jcs_key_order_unicode_and_non_finite_rejection() -> None:
    obj1 = {
        "z": 1.0,
        "a": [True, False, None, -0.0, 1e-7],
        "nested": {"second": "two", "first": "one"},
    }
    obj2 = {
        "nested": {"first": "one", "second": "two"},
        "a": [True, False, None, 0.0, 0.0000001],
        "z": 1,
    }
    canon1 = canonicalize(obj1)
    canon2 = canonicalize(obj2)
    assert canon1 == canon2
    assert b" " not in canon1
    assert b"\n" not in canon1
    assert b'"a":[true,false,null,0,1e-7]' in canon1

    # RFC 8785 Section 3.2.3: U+10000 (UTF-16: D800 DC00) sorts BEFORE U+FFFF (FFFF).
    unicode_obj = {"\uffff": "bmp", "\U00010000": "astral"}
    unicode_canon = canonicalize(unicode_obj)
    assert unicode_canon.index(b"\xf0\x90\x80\x80") < unicode_canon.index(b"\xef\xbf\xbf")
    assert _fallback_canonicalize_str(unicode_obj).encode("utf-8") == unicode_canon

    # Fallback matches primary canonicalizer on tricky floats/nested structures.
    assert _fallback_canonicalize_str(obj1).encode("utf-8") == canon1

    # Strict rejection of NaN, Infinity, -Infinity, and non-string keys.
    for bad in (
        math.nan,
        math.inf,
        -math.inf,
        {"ok": [1, {"bad": float("nan")}]},
        {"ok": float("inf")},
        {"ok": float("-inf")},
        {1: "non-string-key"},
    ):
        with pytest.raises(ValueError):
            canonicalize(bad)


def test_ed25519_signing_pem_roundtrip_and_rejection() -> None:
    priv, pub = generate_keypair()
    other_priv, other_pub = generate_keypair()

    priv_pem = private_key_to_pem(priv)
    pub_pem = public_key_to_pem(pub)
    loaded_priv = load_private_key_pem(priv_pem)
    loaded_pub = load_public_key_pem(pub_pem.decode("ascii"))

    assert compute_key_id(pub) == compute_key_id(loaded_pub)
    assert len(compute_key_id(pub)) == 64
    assert compute_key_id(pub) != compute_key_id(other_pub)

    message = b"aerialproof-custody-digest-payload"
    sig = sign_bytes(loaded_priv, message, context="test")
    assert len(sig) == 128
    assert verify_signature(loaded_pub, message, sig, context="test") is True

    # Forged / corrupted / wrong-key signatures must cleanly return False without raising.
    assert verify_signature(other_pub, message, sig, context="test") is False
    assert verify_signature(loaded_pub, message + b"!", sig, context="test") is False
    assert verify_signature(loaded_pub, message, _flip_first_bit_hex(sig), context="test") is False
    for malformed in ("", "not-hex", "ab" * 63, "ab " * 42, "zz" * 64, sig[:-2]):
        assert verify_signature(loaded_pub, message, malformed, context="test") is False

    # Suppress unused variable warning for other_priv while verifying independence.
    other_sig = sign_bytes(other_priv, message, context="test")
    assert verify_signature(loaded_pub, message, other_sig, context="test") is False


def test_merkle_tree_edge_cases_and_domain_separation() -> None:
    with pytest.raises(ValueError):
        MerkleTree([])

    # Single leaf
    single_leaf = b"only-leaf"
    t1 = MerkleTree([single_leaf])
    p1 = t1.get_proof(0)
    assert p1.steps == []
    assert t1.root_hex == hashlib.sha256(b"\x00" + single_leaf).hexdigest()
    assert verify_proof(single_leaf, p1, t1.root_hex) is True
    assert verify_proof(b"other", p1, t1.root_hex) is False

    # Odd and power-of-2 leaf counts
    for count in (2, 3, 4, 5, 7, 8, 13, 16):
        leaves = [f"node-{i}".encode("utf-8") for i in range(count)]
        tree = MerkleTree(leaves)
        for i, leaf in enumerate(leaves):
            proof = tree.get_proof(i)
            assert verify_proof(leaf, proof, tree.root_hex) is True

    # Second-preimage domain separation check: internal node hash (0x01) cannot match a leaf hash (0x00)
    left = b"left-data"
    right = b"right-data"
    tree2 = MerkleTree([left, right])
    left_digest = hashlib.sha256(b"\x00" + left).digest()
    right_digest = hashlib.sha256(b"\x00" + right).digest()
    crafted_leaf = b"\x01" + left_digest + right_digest
    crafted_tree = MerkleTree([crafted_leaf])
    assert crafted_tree.root_hex != tree2.root_hex


@given(leaves=st.lists(st.binary(min_size=0, max_size=256), min_size=1, max_size=64))
@settings(max_examples=75, deadline=None)
def test_merkle_tree_property_based(leaves: list[bytes]) -> None:
    tree = MerkleTree(leaves)
    root = tree.root_hex

    for idx, leaf in enumerate(leaves):
        proof = tree.get_proof(idx)
        assert verify_proof(leaf, proof, root) is True

        # Flipping any bit in leaf must fail verification.
        assert verify_proof(_flip_first_bit_bytes(leaf), proof, root) is False

        # Flipping any bit in root must fail verification.
        assert verify_proof(leaf, proof, _flip_first_bit_hex(root)) is False

        # Flipping any bit in any sibling hash must fail verification.
        for step_idx, step in enumerate(proof.steps):
            tampered_steps = list(proof.steps)
            tampered_steps[step_idx] = ProofStep(
                sibling_hash=_flip_first_bit_hex(step.sibling_hash),
                is_left_sibling=step.is_left_sibling,
            )
            tampered_proof = MerkleProof(
                leaf_index=proof.leaf_index,
                tree_size=proof.tree_size,
                leaf_hash=proof.leaf_hash,
                steps=tampered_steps,
            )
            assert verify_proof(leaf, tampered_proof, root) is False
