from __future__ import annotations

import hashlib
import re
from pathlib import Path

import blake3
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


def hash_bytes(data: bytes) -> DualDigest:
    """Compute dual SHA-256 and BLAKE3 digests over an in-memory byte buffer."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError(f"Expected bytes-like object, got {type(data).__name__}")
    raw = bytes(data)
    return DualDigest(
        sha256=hashlib.sha256(raw).hexdigest(),
        blake3=blake3.blake3(raw).hexdigest(),
    )


def hash_file(path: Path, chunk_size: int = 65536) -> DualDigest:
    """Stream a file in fixed-size chunks to compute dual SHA-256 and BLAKE3 digests."""
    if chunk_size <= 0:
        raise ValueError(f"chunk_size must be positive, got {chunk_size}")
    file_path = Path(path)
    sha256_hasher = hashlib.sha256()
    blake3_hasher = blake3.blake3()
    with file_path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            sha256_hasher.update(chunk)
            blake3_hasher.update(chunk)
    return DualDigest(
        sha256=sha256_hasher.hexdigest(),
        blake3=blake3_hasher.hexdigest(),
    )
