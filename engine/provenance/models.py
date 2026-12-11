from __future__ import annotations

import hashlib
import hmac
import re
from collections.abc import Sequence
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Literal

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from engine.forensics.c2pa_ingest import C2PAAssertion
from pydantic import BaseModel, ConfigDict, Field, field_validator

from engine.crypto.hashing import DualDigest
from engine.crypto.jcs import canonicalize
from engine.crypto.signing import compute_key_id, sign_bytes, verify_signature
from engine.provenance.tensor_binding import TensorBinding

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_SIG_HEX_RE = re.compile(r"^[0-9a-f]{128}$")


class NodeType(StrEnum):
    """Canonical node types in an AerialProof Provenance DAG."""

    RAW_ARTIFACT = "RawArtifact"
    FORENSIC_AUDIT = "ForensicAudit"
    PREPROCESS_TRANSFORM = "PreprocessTransform"
    MODEL_REGISTRATION = "ModelRegistration"
    MODEL_AUDIT = "ModelAudit"
    INFERENCE_RECORD = "InferenceRecord"
    HUMAN_REVIEW = "HumanReview"
    FINAL_REPORT = "FinalReport"


ROOT_NODE_TYPES: frozenset[NodeType] = frozenset(
    {NodeType.RAW_ARTIFACT, NodeType.MODEL_REGISTRATION}
)


class RawArtifact(BaseModel):
    """Stage 1 payload: raw UAV sensor capture and telemetry metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    artifact_id: str
    filename: str
    media_type: str = "image/tiff"
    byte_size: int = Field(ge=0)
    digest: DualDigest
    capture_platform: str = "UAV-EO"
    sensor_metadata: dict[str, Any] = Field(default_factory=dict)


class ForensicAudit(BaseModel):
    """Stage 2 payload: image forensics, metadata, and flight kinematics verification."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    c2pa: C2PAAssertion | None = None

    artifact_hash: str
    exif_valid: bool
    ela_score: float = Field(ge=0.0, le=1.0)
    prnu_consistent: bool
    kinematics_plausible: bool
    shadow_azimuth_error_deg: float | None = None
    verdict: Literal["PASS", "WARN", "FAIL"]
    findings: list[str] = Field(default_factory=list)
    advisory_findings: list[str] = Field(default_factory=list)


class PreprocessTransform(BaseModel):
    """Stage 2 payload: deterministic preprocessing transformation record."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    operation: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    input_digest: DualDigest
    output_digest: DualDigest
    deterministic: bool = True
    tensor_binding: TensorBinding | None = None


class ModelRegistration(BaseModel):
    """Stage 4 payload: cryptographic registration of ONNX weights and architecture."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    model_id: str
    model_version: str
    format: str = "onnx"
    weights_digest: DualDigest
    architecture: str
    training_corpus_hash: str
    hyperparameters: dict[str, Any] = Field(default_factory=dict)


class ModelAudit(BaseModel):
    """Stage 4 payload: static graph verification, OOD, and adversarial stress-test results."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    model_id: str
    model_registration_hash: str
    graph_verified: bool
    parity_max_abs_diff: float = Field(ge=0.0)
    ood_score: float = Field(ge=0.0, le=1.0)
    adversarial_robustness_score: float = Field(ge=0.0, le=1.0)
    verdict: Literal["PASS", "WARN", "FAIL"]
    notes: list[str] = Field(default_factory=list)


class InferenceRecord(BaseModel):
    """Stage 4 payload: AI inference predictions bound to input and model lineage."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    inference_id: str
    model_id: str
    model_registration_hash: str
    input_artifact_hash: str
    detections: list[dict[str, Any]] = Field(default_factory=list)
    confidence_summary: float = Field(ge=0.0, le=1.0)
    output_digest: DualDigest | None = None


class HumanReview(BaseModel):
    """Stage 5 payload: analyst corroboration and disposition record."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reviewer_id: str
    decision: Literal["APPROVE", "REJECT", "ESCALATE"]
    rationale: str
    reviewed_node_hashes: list[str] = Field(default_factory=list)
    annotations: dict[str, Any] = Field(default_factory=dict)


class FinalReport(BaseModel):
    """Stage 6 payload: mission-level intelligence verdict and confidence summary."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    mission_id: str
    overall_verdict: Literal["VERIFIED", "REVIEW_REQUIRED", "REJECTED"]
    summary: str
    policy_version: str | None = None
    policy_digest: str | None = None
    confidence_axes: dict[str, float] = Field(default_factory=dict)
    evidence_node_hashes: list[str] = Field(default_factory=list)


PayloadModel = (
    RawArtifact
    | ForensicAudit
    | PreprocessTransform
    | ModelRegistration
    | ModelAudit
    | InferenceRecord
    | HumanReview
    | FinalReport
)

PAYLOAD_MODEL_REGISTRY: dict[NodeType, type[BaseModel]] = {
    NodeType.RAW_ARTIFACT: RawArtifact,
    NodeType.FORENSIC_AUDIT: ForensicAudit,
    NodeType.PREPROCESS_TRANSFORM: PreprocessTransform,
    NodeType.MODEL_REGISTRATION: ModelRegistration,
    NodeType.MODEL_AUDIT: ModelAudit,
    NodeType.INFERENCE_RECORD: InferenceRecord,
    NodeType.HUMAN_REVIEW: HumanReview,
    NodeType.FINAL_REPORT: FinalReport,
}


class ProvenanceNode(BaseModel):
    """Immutable content-addressed and Ed25519-signed node in a Provenance DAG."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    node_type: NodeType
    parent_hashes: list[str] = Field(default_factory=list)
    payload: dict[str, Any]
    timestamp_utc: str
    actor_id: str
    key_id: str
    node_hash: str
    signature: str

    @field_validator("parent_hashes")
    @classmethod
    def _validate_parent_hashes(cls, values: list[str]) -> list[str]:
        for item in values:
            if not _HEX64_RE.fullmatch(item):
                raise ValueError(f"Invalid parent_hash {item!r}: expected 64-char lowercase hex")
        return values

    @field_validator("key_id", "node_hash")
    @classmethod
    def _validate_hex64_field(cls, value: str) -> str:
        if not _HEX64_RE.fullmatch(value):
            raise ValueError(f"Expected 64-char lowercase hex digest, got {value!r}")
        return value

    @field_validator("signature")
    @classmethod
    def _validate_signature_hex(cls, value: str) -> str:
        if not _SIG_HEX_RE.fullmatch(value):
            raise ValueError("Expected 128-char lowercase hex Ed25519 signature")
        return value

    def canonical_body(self) -> dict[str, Any]:
        """Return the canonical signable dictionary excluding `node_hash` and `signature`."""
        return {
            "node_type": str(self.node_type),
            "parent_hashes": list(self.parent_hashes),
            "payload": self.payload,
            "timestamp_utc": self.timestamp_utc,
            "actor_id": self.actor_id,
            "key_id": self.key_id,
        }

    def compute_node_hash(self) -> str:
        """Compute the SHA-256 hex digest of the RFC 8785 canonical node body."""
        return hashlib.sha256(canonicalize(self.canonical_body())).hexdigest()

    def verify_hash(self) -> bool:
        """Return True iff `node_hash` matches the recomputed JCS SHA-256 digest."""
        try:
            return hmac.compare_digest(self.compute_node_hash(), self.node_hash)
        except Exception:
            return False

    def verify_dual_digests(self) -> bool:
        """Reject nested digest objects that omit or malform either required algorithm."""
        def walk(value: Any) -> bool:
            if isinstance(value, dict):
                if "sha256" in value or "blake3" in value:
                    if not all(isinstance(value.get(name), str) and _HEX64_RE.fullmatch(value[name]) for name in ("sha256", "blake3")):
                        return False
                return all(walk(item) for item in value.values())
            if isinstance(value, list):
                return all(walk(item) for item in value)
            return True
        return walk(self.payload)

    def verify_signature(self, public_key: Ed25519PublicKey) -> bool:
        """Verify Ed25519 signature over `node_hash` and bind key_id to `public_key`."""
        try:
            if not hmac.compare_digest(compute_key_id(public_key), self.key_id):
                return False
            return verify_signature(public_key, self.node_hash.encode("utf-8"), self.signature, context=str(self.node_type))
        except Exception:
            return False


def create_signed_node(
    node_type: NodeType | str,
    payload: PayloadModel | dict[str, Any],
    private_key: Ed25519PrivateKey,
    actor_id: str,
    parent_hashes: Sequence[str] = (),
    timestamp_utc: str | None = None,
    validate_payload: bool = True,
) -> ProvenanceNode:
    """Construct, canonicalize, hash, and Ed25519-sign a `ProvenanceNode`."""
    resolved_type = NodeType(node_type)
    expected_model_cls = PAYLOAD_MODEL_REGISTRY[resolved_type]

    if isinstance(payload, BaseModel):
        if not isinstance(payload, expected_model_cls):
            raise TypeError(
                f"Payload model {type(payload).__name__} does not match node_type "
                f"{resolved_type.value} (expected {expected_model_cls.__name__})"
            )
        payload_dict = payload.model_dump(mode="json")
    elif isinstance(payload, dict):
        if validate_payload:
            validated = expected_model_cls.model_validate(payload)
            payload_dict = validated.model_dump(mode="json")
        else:
            canonicalize(payload)
            payload_dict = dict(payload)
    else:
        raise TypeError(f"Unsupported payload type: {type(payload).__name__}")

    ts = timestamp_utc if timestamp_utc is not None else datetime.now(timezone.utc).isoformat()
    key_id = compute_key_id(private_key.public_key())
    parents = list(parent_hashes)

    body = {
        "node_type": str(resolved_type),
        "parent_hashes": parents,
        "payload": payload_dict,
        "timestamp_utc": ts,
        "actor_id": actor_id,
        "key_id": key_id,
    }
    node_hash = hashlib.sha256(canonicalize(body)).hexdigest()
    signature = sign_bytes(private_key, node_hash.encode("utf-8"), context=str(resolved_type))

    return ProvenanceNode(
        node_type=resolved_type,
        parent_hashes=parents,
        payload=payload_dict,
        timestamp_utc=ts,
        actor_id=actor_id,
        key_id=key_id,
        node_hash=node_hash,
        signature=signature,
    )
