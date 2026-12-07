from __future__ import annotations

import hashlib
import re

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

_SIG_HEX_RE = re.compile(r"^[0-9a-fA-F]{128}$")


def generate_keypair() -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    """Generate a fresh Ed25519 private/public keypair."""
    private_key = Ed25519PrivateKey.generate()
    return private_key, private_key.public_key()


def private_key_to_pem(private_key: Ed25519PrivateKey) -> bytes:
    """Serialize an Ed25519 private key to unencrypted PKCS#8 PEM bytes."""
    return private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


def public_key_to_pem(public_key: Ed25519PublicKey) -> bytes:
    """Serialize an Ed25519 public key to SubjectPublicKeyInfo PEM bytes."""
    return public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def load_private_key_pem(pem_data: bytes | str) -> Ed25519PrivateKey:
    """Deserialize an Ed25519 private key from PKCS#8 PEM bytes or string."""
    raw = pem_data.encode("utf-8") if isinstance(pem_data, str) else pem_data
    loaded = serialization.load_pem_private_key(raw, password=None)
    if not isinstance(loaded, Ed25519PrivateKey):
        raise TypeError(f"Expected Ed25519PrivateKey, got {type(loaded).__name__}")
    return loaded


def load_public_key_pem(pem_data: bytes | str) -> Ed25519PublicKey:
    """Deserialize an Ed25519 public key from SubjectPublicKeyInfo PEM bytes or string."""
    raw = pem_data.encode("utf-8") if isinstance(pem_data, str) else pem_data
    loaded = serialization.load_pem_public_key(raw)
    if not isinstance(loaded, Ed25519PublicKey):
        raise TypeError(f"Expected Ed25519PublicKey, got {type(loaded).__name__}")
    return loaded


def compute_key_id(public_key: Ed25519PublicKey) -> str:
    """Compute the deterministic SHA-256 fingerprint of an Ed25519 public key (SPKI DER)."""
    spki_der = public_key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return hashlib.sha256(spki_der).hexdigest()


def sign_bytes(private_key: Ed25519PrivateKey, data: bytes) -> str:
    """Sign raw bytes with Ed25519 and return a lowercase 128-char hex signature."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError(f"Expected bytes-like object, got {type(data).__name__}")
    return private_key.sign(bytes(data)).hex()


def verify_signature(public_key: Ed25519PublicKey, data: bytes, signature: str) -> bool:
    """Verify an Ed25519 hex signature exception-safely; never raises on forged/malformed input."""
    if not isinstance(signature, str) or not _SIG_HEX_RE.fullmatch(signature):
        return False
    if not isinstance(data, (bytes, bytearray, memoryview)):
        return False
    try:
        sig_bytes = bytes.fromhex(signature)
        if len(sig_bytes) != 64:
            return False
        public_key.verify(sig_bytes, bytes(data))
        return True
    except Exception:
        return False
