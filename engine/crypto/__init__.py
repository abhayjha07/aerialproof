from __future__ import annotations

from typing import TYPE_CHECKING, Any

from engine.crypto.hashing import DualDigest, hash_bytes, hash_file
from engine.crypto.jcs import canonicalize
from engine.crypto.merkle import MerkleProof, MerkleTree, ProofStep, verify_proof
from engine.crypto.signing import (
    KEY_FINGERPRINT_FORMAT,
    KEY_FINGERPRINT_PREFIX,
    compute_key_id,
    format_key_fingerprint,
    generate_keypair,
    load_private_key_pem,
    load_public_key_pem,
    private_key_to_pem,
    public_key_to_pem,
    sign_bytes,
    verify_signature,
)

if TYPE_CHECKING:
    from engine.crypto.bundle import (
        BundleManifest,
        BundleVerificationFailure,
        BundleVerificationReport,
        export_bundle,
        verify_bundle,
    )

__all__ = [
    "BundleManifest",
    "BundleVerificationFailure",
    "BundleVerificationReport",
    "DualDigest",
    "KEY_FINGERPRINT_FORMAT",
    "KEY_FINGERPRINT_PREFIX",
    "MerkleProof",
    "MerkleTree",
    "ProofStep",
    "canonicalize",
    "compute_key_id",
    "export_bundle",
    "format_key_fingerprint",
    "generate_keypair",
    "hash_bytes",
    "hash_file",
    "load_private_key_pem",
    "load_public_key_pem",
    "private_key_to_pem",
    "public_key_to_pem",
    "sign_bytes",
    "verify_bundle",
    "verify_proof",
    "verify_signature",
]

_BUNDLE_EXPORTS = frozenset(
    {
        "BundleManifest",
        "BundleVerificationFailure",
        "BundleVerificationReport",
        "export_bundle",
        "verify_bundle",
    }
)


def __getattr__(name: str) -> Any:
    if name in _BUNDLE_EXPORTS:
        from engine.crypto import bundle

        return getattr(bundle, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
