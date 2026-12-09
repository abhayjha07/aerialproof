from __future__ import annotations

import hashlib
import re

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

_SIG_HEX_RE = re.compile(r"^[0-9a-fA-F]{128}$")
_HEX64_LOWER_RE = re.compile(r"^[0-9a-f]{64}$")
KEY_FINGERPRINT_FORMAT = "sha256-spki-der-hex"
KEY_FINGERPRINT_PREFIX = "sha256:"
_ED25519_L = 2**252 + 27742317777372353535851937790883648493
_ED25519_P = 2**255 - 19
_SMALL_ORDER_PUBLIC_KEYS = frozenset(bytes.fromhex(value) for value in (
    "01" + "00" * 31,
    "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a",
    "00" * 31 + "80",
    "26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc05",
    "ec" + "ff" * 30 + "7f",
    "26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc85",
    "00" * 32,
    "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac03fa",
))


def domain_message(context: str, data: bytes) -> bytes:
    """Prefix signed bytes with the protocol version and explicit signature context."""
    if not context or not re.fullmatch(r"[A-Za-z0-9_]+", context):
        raise ValueError("Signature context must be a non-empty ASCII token")
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("Signature payload must be bytes-like")
    return f"aerialproof/v1/{context}\0".encode("ascii") + bytes(data)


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


def format_key_fingerprint(key_or_id: Ed25519PublicKey | str) -> str:
    """Format an Ed25519 SPKI SHA-256 key digest using the canonical `sha256:<hex>` representation."""
    if isinstance(key_or_id, Ed25519PublicKey):
        digest = compute_key_id(key_or_id)
    elif isinstance(key_or_id, str):
        digest = key_or_id.strip().lower()
        if not _HEX64_LOWER_RE.fullmatch(digest):
            raise ValueError(f"Expected 64-char hex SHA-256 key_id, got {key_or_id!r}")
    else:
        raise TypeError(f"Expected Ed25519PublicKey or str, got {type(key_or_id).__name__}")
    return f"{KEY_FINGERPRINT_PREFIX}{digest}"


def sign_bytes(private_key: Ed25519PrivateKey, data: bytes, *, context: str) -> str:
    """Sign domain-separated bytes with strict Ed25519 and return lowercase signature hex."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError(f"Expected bytes-like object, got {type(data).__name__}")
    return private_key.sign(domain_message(context, bytes(data))).hex()


def verify_signature(public_key: Ed25519PublicKey, data: bytes, signature: str, *, context: str) -> bool:
    """Verify an Ed25519 hex signature exception-safely; never raises on forged/malformed input."""
    if not isinstance(signature, str) or not _SIG_HEX_RE.fullmatch(signature):
        return False
    if not isinstance(data, (bytes, bytearray, memoryview)):
        return False
    try:
        return verify_ed25519_raw(public_key, domain_message(context, bytes(data)), signature)
    except Exception:
        return False


def verify_ed25519_raw(public_key: Ed25519PublicKey, data: bytes, signature: str) -> bool:
    """Strict RFC 8032 Ed25519 verifier for raw test vectors and domain-wrapped messages."""
    if not isinstance(signature, str) or not _SIG_HEX_RE.fullmatch(signature):
        return False
    if not isinstance(data, (bytes, bytearray, memoryview)):
        return False
    try:
        sig = bytes.fromhex(signature)
        if len(sig) != 64 or int.from_bytes(sig[32:], "little") >= _ED25519_L:
            return False
        r_y = int.from_bytes(sig[:32], "little") & ((1 << 255) - 1)
        if r_y >= _ED25519_P:
            return False
        if r_y in (1, _ED25519_P - 1) and (sig[31] & 0x80):
            return False
        raw_key = public_key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        if raw_key in _SMALL_ORDER_PUBLIC_KEYS:
            return False
        public_key.verify(sig, bytes(data))
        return True
    except Exception:
        return False
