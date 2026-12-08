from __future__ import annotations

import hmac
from datetime import datetime, timezone

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field, field_validator

from engine.crypto.jcs import canonicalize
from engine.crypto.signing import compute_key_id, load_public_key_pem, public_key_to_pem, sign_bytes, verify_signature


class KeyManifestEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    key_id: str
    public_key_pem: str
    not_before: str
    not_after: str
    status: str = Field(pattern="^(active|rotated|revoked)$")
    revoked_at: str | None = None
    successor_key_id: str | None = None
    signature: str

    @field_validator("not_before", "not_after", "revoked_at")
    @classmethod
    def utc_datetime(cls, value: str | None) -> str | None:
        if value is None:
            return value
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
            raise ValueError("Key manifest timestamps must be UTC ISO-8601")
        return value

    def unsigned(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"signature"})


class KeyManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: int = 1
    authority_key_id: str
    entries: list[KeyManifestEntry]


def _utc_text(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def create_key_manifest(
    authority: Ed25519PrivateKey,
    public_keys: dict[str, Ed25519PublicKey],
    *,
    not_before: str = "2000-01-01T00:00:00Z",
    not_after: str = "9999-12-31T23:59:59Z",
) -> KeyManifest:
    authority_id = compute_key_id(authority.public_key())
    entries: list[KeyManifestEntry] = []
    for key_id in sorted(public_keys):
        public_key = public_keys[key_id]
        if compute_key_id(public_key) != key_id:
            raise ValueError(f"Key manifest key_id mismatch for {key_id}")
        unsigned = {
            "key_id": key_id,
            "public_key_pem": public_key_to_pem(public_key).decode("ascii"),
            "not_before": not_before,
            "not_after": not_after,
            "status": "active",
            "revoked_at": None,
            "successor_key_id": None,
        }
        signature = sign_bytes(authority, canonicalize(unsigned), context="key_manifest")
        entries.append(KeyManifestEntry(**unsigned, signature=signature))
    return KeyManifest(authority_key_id=authority_id, entries=entries)


def verify_key_manifest(
    manifest: KeyManifest | dict[str, object],
    authority_public_key: Ed25519PublicKey,
    *,
    key_id: str,
    signed_at: str,
) -> bool:
    try:
        parsed = manifest if isinstance(manifest, KeyManifest) else KeyManifest.model_validate(manifest)
        authority_id = compute_key_id(authority_public_key)
        if not hmac.compare_digest(parsed.authority_key_id, authority_id):
            return False
        timestamp = datetime.fromisoformat(signed_at.replace("Z", "+00:00"))
        if timestamp.tzinfo is None or timestamp.utcoffset() != timezone.utc.utcoffset(timestamp):
            return False
        entry = next((item for item in parsed.entries if item.key_id == key_id), None)
        if entry is None:
            return False
        pem_key = load_public_key_pem(entry.public_key_pem)
        if not hmac.compare_digest(compute_key_id(pem_key), entry.key_id):
            return False
        if not verify_signature(authority_public_key, canonicalize(entry.unsigned()), entry.signature, context="key_manifest"):
            return False
        lower = datetime.fromisoformat(entry.not_before.replace("Z", "+00:00"))
        upper = datetime.fromisoformat(entry.not_after.replace("Z", "+00:00"))
        if timestamp < lower or timestamp > upper:
            return False
        if entry.revoked_at is not None and timestamp >= datetime.fromisoformat(entry.revoked_at.replace("Z", "+00:00")):
            return False
        if entry.status == "revoked" and entry.revoked_at is None:
            return False
        return True
    except Exception:
        return False


def manifest_json_bytes(manifest: KeyManifest) -> bytes:
    import json
    return json.dumps(manifest.model_dump(mode="json"), separators=(",", ":"), sort_keys=True).encode("utf-8")
