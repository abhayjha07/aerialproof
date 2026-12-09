from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from engine.crypto.hashing import DualDigest, hash_bytes
from engine.crypto.jcs import canonicalize

TRAINING_CORPUS_INVENTORY_SCHEMA = "aerialproof.training_corpus_inventory/v1"
UNKNOWN_TRAINING_PROVENANCE = "unknown"
LEGACY_PLACEHOLDER_INPUT = "synthetic-floodnet-ref"
LEGACY_PLACEHOLDER_CORPUS_HASH = hashlib.sha256(
    LEGACY_PLACEHOLDER_INPUT.encode("utf-8")
).hexdigest()

_ALLOWED_SOURCE_META_KEYS: frozenset[str] = frozenset(
    {
        "source_asset",
        "source_file_sha256",
        "derivation",
        "derivation_crop",
        "burst_view_index",
        "burst_policy",
        "interpolation",
        "synthetic_generator",
        "seed",
        "variant",
    }
)


def _sanitize_value(value: Any) -> Any:
    """Convert nested metadata values into deterministic JCS-safe primitives without paths."""
    if isinstance(value, Path):
        return value.name
    if isinstance(value, dict):
        return {
            str(k): _sanitize_value(v)
            for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_sanitize_value(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def sanitize_source_metadata(
    raw_metadata: dict[str, Any] | None,
    image_path: Path | None = None,
) -> dict[str, Any]:
    """Retain only stable source/generation metadata while excluding host paths and volatile keys."""
    cleaned: dict[str, Any] = {}
    if raw_metadata:
        for key in sorted(raw_metadata.keys()):
            if key in _ALLOWED_SOURCE_META_KEYS:
                cleaned[key] = _sanitize_value(raw_metadata[key])
    if "source_asset" not in cleaned and image_path is not None:
        cleaned["source_asset"] = Path(image_path).name
    return cleaned


class TrainingInputSampleRecord(BaseModel):
    """Normalized training example captured directly from the active training path."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sample_id: str
    contributor_id: str
    uav_id: str
    split: str = "train"
    label: str
    class_index: int = Field(ge=0)
    raw_shape: list[int]
    raw_rgb_bytes: bytes = Field(exclude=True, repr=False)
    preprocessed_shape: list[int]
    preprocessed_tensor_bytes: bytes = Field(exclude=True, repr=False)
    image_path: Path | None = Field(default=None, exclude=True, repr=False)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TrainingCorpusItem(BaseModel):
    """Canonical content-addressed entry inside a signed training corpus inventory."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: str
    sample_id: str
    contributor_id: str
    uav_id: str
    split: Literal["train"] = "train"
    label: str
    class_index: int = Field(ge=0)
    raw_shape: list[int]
    raw_digest: DualDigest
    preprocessed_shape: list[int]
    preprocessed_sha256: str
    source_metadata: dict[str, Any] = Field(default_factory=dict)


class TrainingOrderRecord(BaseModel):
    """Separate record of the sample order actually presented to the training optimizer."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy: str
    determinism_note: str
    sample_count: int = Field(ge=0)
    sequence_digest: str


class TrainingCorpusInventory(BaseModel):
    """Versioned, order-invariant multiset inventory of inputs used to train a model."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str = TRAINING_CORPUS_INVENTORY_SCHEMA
    model_id: str
    model_architecture: str
    class_names: list[str]
    preprocessing: dict[str, Any]
    training_settings: dict[str, Any]
    filter_policy: str
    sample_count: int = Field(ge=0)
    class_counts: dict[str, int]
    items: list[TrainingCorpusItem]

    def canonical_payload(self) -> dict[str, Any]:
        """Return the canonical RFC 8785 payload dictionary hashed for `training_corpus_hash`."""
        return self.model_dump(mode="json")

    def compute_digest(self) -> str:
        """Compute deterministic SHA-256 over the RFC 8785 canonical training inventory."""
        return hashlib.sha256(canonicalize(self.canonical_payload())).hexdigest()


class TrainingProvenanceRecord(BaseModel):
    """Structured provenance summary embedded alongside `ModelRegistration`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["recorded", "unknown"]
    training_corpus_hash: str
    inventory_schema_version: str | None = None
    inventory: TrainingCorpusInventory | None = None
    training_order: TrainingOrderRecord | None = None
    skipped_count: int = Field(default=0, ge=0)
    reason: str | None = None

    def to_registration_metadata(self) -> dict[str, Any]:
        """Serialize compact, verifiable provenance metadata for `ModelRegistration.hyperparameters`."""
        if self.status == "unknown" or self.inventory is None:
            return {
                "status": "unknown",
                "training_corpus_hash": self.training_corpus_hash,
                "reason": self.reason or "Training inputs are unknown or unavailable.",
            }
        return {
            "status": "recorded",
            "inventory_schema_version": self.inventory.schema_version,
            "training_corpus_hash": self.training_corpus_hash,
            "inventory_order_policy": "canonical_multiset_sort_preserving_duplicates",
            "filter_policy": self.inventory.filter_policy,
            "sample_count": self.inventory.sample_count,
            "skipped_count": self.skipped_count,
            "class_counts": self.inventory.class_counts,
            "preprocessing": self.inventory.preprocessing,
            "training_settings": self.inventory.training_settings,
            "training_order": (
                self.training_order.model_dump(mode="json")
                if self.training_order is not None
                else None
            ),
            "items": [
                {
                    "sample_id": item.sample_id,
                    "source_id": item.source_id,
                    "label": item.label,
                    "raw_sha256": item.raw_digest.sha256,
                    "raw_blake3": item.raw_digest.blake3,
                    "preprocessed_sha256": item.preprocessed_sha256,
                    "source_metadata": item.source_metadata,
                }
                for item in self.inventory.items
            ],
        }


def _inventory_item_sort_key(item: TrainingCorpusItem) -> tuple[str, ...]:
    return (
        item.raw_digest.sha256,
        item.preprocessed_sha256,
        item.label,
        str(item.class_index),
        item.source_id,
        item.sample_id,
        item.contributor_id,
        item.uav_id,
        canonicalize(item.source_metadata).decode("utf-8"),
    )


def build_training_corpus_inventory(
    *,
    model_id: str,
    model_architecture: str,
    class_names: Sequence[str],
    records: Sequence[TrainingInputSampleRecord],
    preprocessing: dict[str, Any],
    training_settings: dict[str, Any],
    filter_policy: str = "split == 'train' and label in class_names",
    training_order_policy: str = "caller_enumeration_order",
    training_order_note: str = (
        "Samples are fit in caller enumeration order; the inventory digest is invariant to "
        "corpus permutation, whereas L-BFGS floating-point gradient summation follows fit order."
    ),
    skipped_count: int = 0,
) -> TrainingProvenanceRecord:
    """Build an order-invariant canonical training inventory and separate fit-order record."""
    if not records:
        raise ValueError("Cannot build a recorded training corpus inventory from zero training samples")

    class_counts_counter: Counter[str] = Counter()
    unsorted_items: list[TrainingCorpusItem] = []
    observed_sequence: list[dict[str, str]] = []

    for rec in records:
        safe_meta = sanitize_source_metadata(rec.metadata, rec.image_path)
        source_id = str(
            safe_meta.get("source_asset")
            or (Path(rec.image_path).name if rec.image_path is not None else rec.sample_id)
        )
        raw_digest = hash_bytes(rec.raw_rgb_bytes)
        prep_sha256 = hashlib.sha256(rec.preprocessed_tensor_bytes).hexdigest()

        item = TrainingCorpusItem(
            source_id=source_id,
            sample_id=rec.sample_id,
            contributor_id=rec.contributor_id,
            uav_id=rec.uav_id,
            split="train",
            label=rec.label,
            class_index=rec.class_index,
            raw_shape=list(rec.raw_shape),
            raw_digest=raw_digest,
            preprocessed_shape=list(rec.preprocessed_shape),
            preprocessed_sha256=prep_sha256,
            source_metadata=safe_meta,
        )
        unsorted_items.append(item)
        class_counts_counter[rec.label] += 1
        observed_sequence.append(
            {
                "sample_id": rec.sample_id,
                "source_id": source_id,
                "label": rec.label,
                "raw_sha256": raw_digest.sha256,
            }
        )

    sorted_items = sorted(unsorted_items, key=_inventory_item_sort_key)
    inventory = TrainingCorpusInventory(
        model_id=model_id,
        model_architecture=model_architecture,
        class_names=list(class_names),
        preprocessing=dict(preprocessing),
        training_settings=dict(training_settings),
        filter_policy=filter_policy,
        sample_count=len(sorted_items),
        class_counts={cls: int(class_counts_counter[cls]) for cls in sorted(class_counts_counter)},
        items=sorted_items,
    )
    corpus_digest = inventory.compute_digest()
    training_order = TrainingOrderRecord(
        policy=training_order_policy,
        determinism_note=training_order_note,
        sample_count=len(observed_sequence),
        sequence_digest=hashlib.sha256(canonicalize(observed_sequence)).hexdigest(),
    )
    return TrainingProvenanceRecord(
        status="recorded",
        training_corpus_hash=corpus_digest,
        inventory_schema_version=inventory.schema_version,
        inventory=inventory,
        training_order=training_order,
        skipped_count=skipped_count,
    )


def unknown_training_provenance(
    *,
    reason: str,
) -> TrainingProvenanceRecord:
    """Represent a model whose training corpus/inputs are unknown or non-empirical."""
    return TrainingProvenanceRecord(
        status="unknown",
        training_corpus_hash=UNKNOWN_TRAINING_PROVENANCE,
        inventory_schema_version=None,
        inventory=None,
        training_order=None,
        skipped_count=0,
        reason=reason,
    )


def interpret_training_corpus_hash(
    training_corpus_hash: str,
    hyperparameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify a `ModelRegistration.training_corpus_hash` cleanly including legacy placeholders."""
    if training_corpus_hash == UNKNOWN_TRAINING_PROVENANCE:
        prov = (hyperparameters or {}).get("training_provenance")
        reason = (
            prov.get("reason")
            if isinstance(prov, dict) and isinstance(prov.get("reason"), str)
            else "Training corpus inputs are unknown or unavailable."
        )
        return {
            "provenance_status": "unknown",
            "known_inputs": False,
            "reason": reason,
        }
    if training_corpus_hash == LEGACY_PLACEHOLDER_CORPUS_HASH:
        return {
            "provenance_status": "legacy_placeholder",
            "known_inputs": False,
            "placeholder_string": LEGACY_PLACEHOLDER_INPUT,
            "reason": (
                "Historical pre-AP-04 placeholder digest over literal 'synthetic-floodnet-ref'. "
                "Does not attest to any training corpus; treat effective provenance as unknown."
            ),
        }
    prov = (hyperparameters or {}).get("training_provenance")
    if isinstance(prov, dict) and prov.get("status") == "recorded":
        return {
            "provenance_status": "recorded_inventory",
            "known_inputs": True,
            "schema_version": prov.get("inventory_schema_version"),
            "training_corpus_hash": training_corpus_hash,
        }
    return {
        "provenance_status": "opaque_digest",
        "known_inputs": False,
        "training_corpus_hash": training_corpus_hash,
        "reason": "64-char digest without embedded training inventory metadata.",
    }
