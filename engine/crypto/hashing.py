from __future__ import annotations

import hashlib
import re
from pathlib import Path

try:
    import blake3
except ImportError:  # Pyodide can supply a browser-computed BLAKE3 digest.
    blake3 = None  # type: ignore[assignment]
from pydantic import BaseModel, ConfigDict, field_validator

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


class DualDigest(BaseModel):
    """Immutable dual-algorithm cryptographic digest (SHA-256 + BLAKE3)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sha256: str
    blake3: str

    @field_validator("sha256", "blake3")
    @classmethod
    def _validate_hex64(cls, value: str) -> str:
        if not _HEX64_RE.fullmatch(value):
            raise ValueError("Digest must be a 64-character lowercase hexadecimal string")
        return value


def _validated_precomputed_blake3(value: str) -> str:
    if not _HEX64_RE.fullmatch(value):
        raise ValueError("Precomputed BLAKE3 digest must be 64 lowercase hexadecimal characters")
    return value


def hash_bytes(data: bytes, *, blake3_hex: str | None = None) -> DualDigest:
    """Compute dual SHA-256 and BLAKE3 digests over an in-memory byte buffer."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError(f"Expected bytes-like object, got {type(data).__name__}")
    raw = bytes(data)
    hasher = blake3.blake3(raw).hexdigest() if blake3 is not None else None
    if blake3_hex is None and hasher is None:
        raise RuntimeError("BLAKE3 is unavailable; provide a trusted precomputed blake3_hex digest")
    if blake3_hex is not None:
        _validated_precomputed_blake3(blake3_hex)
        if hasher is not None and hasher != blake3_hex:
            raise ValueError("Precomputed BLAKE3 digest does not match the supplied bytes")
    return DualDigest(sha256=hashlib.sha256(raw).hexdigest(), blake3=blake3_hex or hasher or "")


def hash_file(
    path: Path, chunk_size: int = 65536, *, blake3_hex: str | None = None
) -> DualDigest:
    """Stream a file in fixed-size chunks to compute dual SHA-256 and BLAKE3 digests."""
    if chunk_size <= 0:
        raise ValueError(f"chunk_size must be positive, got {chunk_size}")
    file_path = Path(path)
    if blake3 is None and blake3_hex is None:
        raise RuntimeError("BLAKE3 is unavailable; provide a trusted precomputed blake3_hex digest")
    sha256_hasher = hashlib.sha256()
    blake3_hasher = blake3.blake3() if blake3 is not None else None
    with file_path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            sha256_hasher.update(chunk)
            if blake3_hasher is not None:
                blake3_hasher.update(chunk)
    if blake3_hex is not None:
        _validated_precomputed_blake3(blake3_hex)
        if blake3_hasher is not None and blake3_hasher.hexdigest() != blake3_hex:
            raise ValueError("Precomputed BLAKE3 digest does not match the supplied file")
    elif blake3_hasher is not None:
        blake3_hex = blake3_hasher.hexdigest()
    return DualDigest(
        sha256=sha256_hasher.hexdigest(),
        blake3=blake3_hex or "",
    )


def verify_dual_digest(data: bytes, digest: DualDigest | dict[str, str]) -> bool:
    """Verify both required digest algorithms against the same original byte sequence."""
    try:
        expected = digest if isinstance(digest, DualDigest) else DualDigest.model_validate(digest)
        actual = hash_bytes(data)
        return actual.sha256 == expected.sha256 and actual.blake3 == expected.blake3
    except Exception:
        return False
