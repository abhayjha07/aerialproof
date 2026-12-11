"""Bounded verifier-owned policy for offline Ed25519 signer acceptance."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator

from engine.crypto.jcs import strict_json_loads
from engine.crypto.signing import KEY_FINGERPRINT_PREFIX

MAX_TRUST_POLICY_BYTES = 64 * 1024
MAX_FINGERPRINTS_PER_LIST = 256
Fingerprint = Annotated[str, StringConstraints(pattern=rf"^{KEY_FINGERPRINT_PREFIX}[0-9a-f]{{64}}$")]


class SignerTrustPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    schema_version: Literal[1]
    accepted_fingerprints: tuple[Fingerprint, ...] = Field(max_length=MAX_FINGERPRINTS_PER_LIST)
    revoked_fingerprints: tuple[Fingerprint, ...] = Field(max_length=MAX_FINGERPRINTS_PER_LIST)

    @field_validator("schema_version", mode="before")
    @classmethod
    def require_integer_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("schema_version must be an integer")
        return value

    @field_validator("accepted_fingerprints", "revoked_fingerprints")
    @classmethod
    def require_unique_fingerprints(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(values)) != len(values):
            raise ValueError("Duplicate fingerprints are not allowed within a list")
        return values


def load_signer_trust_policy(path: Path) -> SignerTrustPolicy:
    """Read strict JSON exclusively from a verifier-supplied file."""
    if not path.is_file():
        raise ValueError("Expected a readable trust policy file")
    with path.open("rb") as source:
        raw = source.read(MAX_TRUST_POLICY_BYTES + 1)
    if len(raw) > MAX_TRUST_POLICY_BYTES:
        raise ValueError(f"Trust policy exceeds {MAX_TRUST_POLICY_BYTES} bytes")
    try:
        return SignerTrustPolicy.model_validate(strict_json_loads(raw.decode("utf-8")))
    except ValidationError as exc:
        first_error = exc.errors(include_input=False, include_context=False, include_url=False)[0]
        field = ".".join(map(str, first_error["loc"])) or "policy"
        raise ValueError(f"{field}: {first_error['msg']}") from exc
