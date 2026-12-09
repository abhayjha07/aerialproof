from __future__ import annotations

import hmac
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from engine.crypto.jcs import strict_json_loads
from engine.crypto.merkle import MerkleTree, SignedTreeHead, verify_tree_head
from engine.crypto.signing import (
    compute_key_id,
    format_key_fingerprint,
    load_private_key_pem,
    load_public_key_pem,
)
from engine.provenance.ledger import (
    CustodyLedger,
    LedgerEntry,
    LedgerTamperIssue,
)
from engine.provenance.models import FinalReport, NodeType, ProvenanceNode

CheckpointStatus = Literal[
    "MATCH",
    "LEDGER_SHORTER_THAN_CHECKPOINT",
    "HISTORY_MISMATCH",
    "UNAUTHENTICATED_CHECKPOINT",
]
IdentityBindingStatus = Literal[
    "signed_mission_id",
    "prefix_root_and_genesis_only",
    "unavailable",
]


class CustodyCheckpoint(BaseModel):
    """Retained offline checkpoint wrapping a signed tree head and bound prefix metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    sth: SignedTreeHead
    checkpoint_seq: int = Field(ge=1)
    checkpoint_entry_hash: str
    genesis_event_id: str
    genesis_node_hash: str
    checkpoint_event_id: str
    checkpoint_node_hash: str
    mission_id: str | None = None


class CheckpointVerificationReport(BaseModel):
    """Structured result from checking a custody ledger against a retained checkpoint."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: CheckpointStatus
    verified: bool
    ledger_path: str
    checkpoint_path: str | None = None
    trusted_key_id: str | None = None
    trusted_key_fingerprint: str | None = None
    checkpoint_key_id: str | None = None
    checkpoint_tree_size: int | None = None
    checkpoint_seq: int | None = None
    checkpoint_entry_hash: str | None = None
    ledger_event_count: int | None = None
    ledger_verified: bool | None = None
    matched_entry_hash: str | None = None
    mission_id: str | None = None
    expected_mission_id: str | None = None
    identity_binding: IdentityBindingStatus = "unavailable"
    identity_binding_detail: str
    post_checkpoint_scope_note: str
    failures: list[str] = Field(default_factory=list)
    ledger_issues: list[LedgerTamperIssue] = Field(default_factory=list)


def _extract_signed_mission_ids(entries: list[LedgerEntry]) -> list[str]:
    mission_ids: list[str] = []
    for entry in entries:
        if entry.node_type != str(NodeType.FINAL_REPORT):
            continue
        node = ProvenanceNode.model_validate(strict_json_loads(entry.raw_node_json))
        report = FinalReport.model_validate(node.payload)
        if report.mission_id not in mission_ids:
            mission_ids.append(report.mission_id)
    return mission_ids


def _load_retained_checkpoint(
    checkpoint_path: Path,
) -> tuple[CustodyCheckpoint | None, SignedTreeHead, bool]:
    raw_bytes = Path(checkpoint_path).read_bytes()
    payload = strict_json_loads(raw_bytes)
    if not isinstance(payload, dict):
        raise ValueError("Checkpoint file must contain a JSON object")
    if "sth" in payload:
        checkpoint = CustodyCheckpoint.model_validate(payload)
        return checkpoint, checkpoint.sth, False
    sth = SignedTreeHead.model_validate(payload)
    return None, sth, True


def export_custody_checkpoint(
    ledger_path: Path,
    output_path: Path,
    *,
    signing_key_path: Path | None = None,
    trusted_pubkey_path: Path | None = None,
) -> CustodyCheckpoint:
    """Export a retained checkpoint JSON from an existing SQLite custody ledger."""
    db_path = Path(ledger_path)
    if not db_path.is_file():
        raise FileNotFoundError(f"Custody ledger does not exist: {db_path}")

    signing_key = (
        load_private_key_pem(Path(signing_key_path).read_bytes())
        if signing_key_path is not None
        else None
    )
    trusted_key = (
        load_public_key_pem(Path(trusted_pubkey_path).read_bytes())
        if trusted_pubkey_path is not None
        else (signing_key.public_key() if signing_key is not None else None)
    )
    if (
        signing_key is not None
        and trusted_key is not None
        and compute_key_id(signing_key.public_key()) != compute_key_id(trusted_key)
    ):
        raise ValueError("Supplied trusted public key does not match --signing-key")

    ledger = CustodyLedger(db_path)
    entries = ledger.list_entries()
    if not entries:
        raise ValueError("Cannot export checkpoint from an empty custody ledger")

    if signing_key is not None:
        sth = ledger.create_signed_tree_head(signing_key)
        if sth is None:
            raise ValueError("Failed to create SignedTreeHead for custody ledger")
    else:
        heads = ledger.list_signed_tree_heads()
        if not heads:
            raise ValueError(
                "Custody ledger has no stored SignedTreeHead checkpoint; supply --signing-key to create one"
            )
        sth = SignedTreeHead.model_validate(heads[-1]["sth"])

    if sth.tree_size > len(entries):
        raise ValueError(
            f"Latest SignedTreeHead tree_size={sth.tree_size} exceeds ledger event count={len(entries)}"
        )

    prefix = entries[: sth.tree_size]
    prefix_root = MerkleTree([entry.entry_hash.encode("ascii") for entry in prefix]).root_hex
    if trusted_key is not None:
        ledger_check = ledger.verify_chain(trusted_key)
        if not ledger_check.verified:
            raise ValueError(
                f"Cannot export checkpoint from unverified ledger: {ledger_check.issues[0].reason}"
            )
        if not verify_tree_head(sth, trusted_key, prefix_root):
            raise ValueError("Checkpoint SignedTreeHead failed verification against public key")
    elif not hmac.compare_digest(prefix_root, sth.root_hash):
        raise ValueError("Stored SignedTreeHead root_hash does not match custody_events prefix")

    mission_ids = _extract_signed_mission_ids(prefix)
    if len(mission_ids) > 1:
        raise ValueError(
            f"Multiple distinct FinalReport mission_id values in prefix: {', '.join(mission_ids)}"
        )

    genesis = prefix[0]
    tip = prefix[-1]
    checkpoint = CustodyCheckpoint(
        sth=sth,
        checkpoint_seq=tip.seq,
        checkpoint_entry_hash=tip.entry_hash,
        genesis_event_id=genesis.event_id,
        genesis_node_hash=genesis.node_hash,
        checkpoint_event_id=tip.event_id,
        checkpoint_node_hash=tip.node_hash,
        mission_id=mission_ids[0] if mission_ids else None,
    )
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(checkpoint.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8")
    return checkpoint


def verify_ledger_against_checkpoint(
    ledger_path: Path,
    checkpoint_path: Path,
    trusted_pubkey_path: Path,
    *,
    expected_mission_id: str | None = None,
) -> CheckpointVerificationReport:
    """Verify a custody ledger against an independently retained signed checkpoint."""
    db_path = Path(ledger_path)
    cp_path = Path(checkpoint_path)
    pk_path = Path(trusted_pubkey_path)
    default_scope = "Verification did not establish ledger continuity through the retained checkpoint."

    try:
        trusted_key = load_public_key_pem(pk_path.read_bytes())
        trusted_key_id = compute_key_id(trusted_key)
        trusted_fingerprint = format_key_fingerprint(trusted_key_id)
    except Exception as exc:
        return CheckpointVerificationReport(
            status="UNAUTHENTICATED_CHECKPOINT",
            verified=False,
            ledger_path=str(db_path),
            checkpoint_path=str(cp_path),
            expected_mission_id=expected_mission_id,
            identity_binding="unavailable",
            identity_binding_detail="Trusted public key could not be loaded before identity binding.",
            post_checkpoint_scope_note=default_scope,
            failures=[f"Failed to load trusted public key {pk_path}: {exc}"],
        )

    try:
        retained, sth, bare_sth = _load_retained_checkpoint(cp_path)
    except Exception as exc:
        return CheckpointVerificationReport(
            status="UNAUTHENTICATED_CHECKPOINT",
            verified=False,
            ledger_path=str(db_path),
            checkpoint_path=str(cp_path),
            trusted_key_id=trusted_key_id,
            trusted_key_fingerprint=trusted_fingerprint,
            expected_mission_id=expected_mission_id,
            identity_binding="unavailable",
            identity_binding_detail="Retained checkpoint could not be parsed or validated.",
            post_checkpoint_scope_note=default_scope,
            failures=[f"Malformed or unreadable checkpoint {cp_path}: {exc}"],
        )

    if not hmac.compare_digest(sth.key_id, trusted_key_id):
        return CheckpointVerificationReport(
            status="UNAUTHENTICATED_CHECKPOINT",
            verified=False,
            ledger_path=str(db_path),
            checkpoint_path=str(cp_path),
            trusted_key_id=trusted_key_id,
            trusted_key_fingerprint=trusted_fingerprint,
            checkpoint_key_id=sth.key_id,
            checkpoint_tree_size=sth.tree_size,
            checkpoint_seq=retained.checkpoint_seq if retained else sth.tree_size,
            checkpoint_entry_hash=retained.checkpoint_entry_hash if retained else None,
            mission_id=retained.mission_id if retained else None,
            expected_mission_id=expected_mission_id,
            identity_binding="unavailable",
            identity_binding_detail="Checkpoint signer key_id does not match the supplied trusted public key.",
            post_checkpoint_scope_note=default_scope,
            failures=[
                f"Checkpoint key_id {sth.key_id} does not match supplied trusted key {trusted_key_id}"
            ],
        )

    if not verify_tree_head(sth, trusted_key):
        return CheckpointVerificationReport(
            status="UNAUTHENTICATED_CHECKPOINT",
            verified=False,
            ledger_path=str(db_path),
            checkpoint_path=str(cp_path),
            trusted_key_id=trusted_key_id,
            trusted_key_fingerprint=trusted_fingerprint,
            checkpoint_key_id=sth.key_id,
            checkpoint_tree_size=sth.tree_size,
            checkpoint_seq=retained.checkpoint_seq if retained else sth.tree_size,
            checkpoint_entry_hash=retained.checkpoint_entry_hash if retained else None,
            mission_id=retained.mission_id if retained else None,
            expected_mission_id=expected_mission_id,
            identity_binding="unavailable",
            identity_binding_detail="Checkpoint SignedTreeHead Ed25519 signature verification failed.",
            post_checkpoint_scope_note=default_scope,
            failures=["Checkpoint SignedTreeHead Ed25519 signature check failed under trusted public key"],
        )

    base_meta: dict[str, object] = {
        "ledger_path": str(db_path),
        "checkpoint_path": str(cp_path),
        "trusted_key_id": trusted_key_id,
        "trusted_key_fingerprint": trusted_fingerprint,
        "checkpoint_key_id": sth.key_id,
        "checkpoint_tree_size": sth.tree_size,
        "checkpoint_seq": retained.checkpoint_seq if retained else sth.tree_size,
        "checkpoint_entry_hash": retained.checkpoint_entry_hash if retained else None,
        "mission_id": retained.mission_id if retained else None,
        "expected_mission_id": expected_mission_id,
    }

    if retained is not None and retained.checkpoint_seq != sth.tree_size:
        return CheckpointVerificationReport(
            **base_meta,
            status="HISTORY_MISMATCH",
            verified=False,
            identity_binding="unavailable",
            identity_binding_detail="Checkpoint wrapper checkpoint_seq disagrees with signed tree_size.",
            post_checkpoint_scope_note=default_scope,
            failures=[
                f"Checkpoint metadata mismatch: checkpoint_seq={retained.checkpoint_seq} != sth.tree_size={sth.tree_size}"
            ],
        )

    if not db_path.is_file():
        return CheckpointVerificationReport(
            **base_meta,
            status="HISTORY_MISMATCH",
            verified=False,
            ledger_verified=False,
            identity_binding="unavailable",
            identity_binding_detail="Custody ledger file was not found.",
            post_checkpoint_scope_note=default_scope,
            failures=[f"Custody ledger does not exist: {db_path}"],
        )

    try:
        ledger = CustodyLedger(db_path)
        entries = ledger.list_entries()
        ledger_result = ledger.verify_chain(trusted_key)
    except Exception as exc:
        return CheckpointVerificationReport(
            **base_meta,
            status="HISTORY_MISMATCH",
            verified=False,
            ledger_verified=False,
            identity_binding="unavailable",
            identity_binding_detail="Custody ledger could not be opened or parsed.",
            post_checkpoint_scope_note=default_scope,
            failures=[f"Failed to verify custody ledger: {exc}"],
        )

    if len(entries) < sth.tree_size:
        row_issues = [
            issue
            for issue in ledger_result.issues
            if issue.event_id != "signed-tree-head" or issue.seq <= len(entries)
        ]
        if not row_issues:
            return CheckpointVerificationReport(
                **base_meta,
                status="LEDGER_SHORTER_THAN_CHECKPOINT",
                verified=False,
                ledger_event_count=len(entries),
                ledger_verified=ledger_result.verified,
                identity_binding="unavailable",
                identity_binding_detail=(
                    f"Ledger ends at seq {len(entries)} before checkpoint seq {sth.tree_size}, "
                    "so prefix and checkpointed identity could not be confirmed."
                ),
                post_checkpoint_scope_note=(
                    f"Ledger ended at seq {len(entries)} before retained checkpoint seq {sth.tree_size}; "
                    "possible rollback, stale copy, or tail truncation."
                ),
                failures=[
                    f"Ledger ends at event_count={len(entries)}, before retained checkpoint tree_size={sth.tree_size}"
                ],
                ledger_issues=ledger_result.issues,
            )
        return CheckpointVerificationReport(
            **base_meta,
            status="HISTORY_MISMATCH",
            verified=False,
            ledger_event_count=len(entries),
            ledger_verified=False,
            identity_binding="unavailable",
            identity_binding_detail="Ledger integrity failed before reaching the retained checkpoint.",
            post_checkpoint_scope_note=default_scope,
            failures=[f"Ledger verification failed: {issue.reason}" for issue in row_issues],
            ledger_issues=ledger_result.issues,
        )

    if not ledger_result.verified:
        return CheckpointVerificationReport(
            **base_meta,
            status="HISTORY_MISMATCH",
            verified=False,
            ledger_event_count=len(entries),
            ledger_verified=False,
            identity_binding="unavailable",
            identity_binding_detail="Ledger integrity verification failed.",
            post_checkpoint_scope_note=default_scope,
            failures=[f"Ledger verification failed: {issue.reason}" for issue in ledger_result.issues],
            ledger_issues=ledger_result.issues,
        )

    prefix = entries[: sth.tree_size]
    prefix_root = MerkleTree([entry.entry_hash.encode("ascii") for entry in prefix]).root_hex
    genesis = prefix[0]
    tip = prefix[-1]
    mismatch_reasons: list[str] = []

    if not hmac.compare_digest(prefix_root, sth.root_hash):
        mismatch_reasons.append(
            f"Prefix Merkle root mismatch at tree_size={sth.tree_size}: "
            f"expected {sth.root_hash}, recomputed {prefix_root}"
        )
    if tip.seq != sth.tree_size:
        mismatch_reasons.append(f"Expected seq={sth.tree_size} at checkpoint position, found seq={tip.seq}")
    if retained is not None:
        if not hmac.compare_digest(tip.entry_hash, retained.checkpoint_entry_hash):
            mismatch_reasons.append(
                f"Checkpointed entry_hash mismatch at seq={sth.tree_size}: "
                f"expected {retained.checkpoint_entry_hash}, found {tip.entry_hash}"
            )
        if genesis.event_id != retained.genesis_event_id or genesis.node_hash != retained.genesis_node_hash:
            mismatch_reasons.append(
                "Genesis event identity does not match retained checkpoint "
                f"(expected event_id={retained.genesis_event_id}, node_hash={retained.genesis_node_hash}; "
                f"found event_id={genesis.event_id}, node_hash={genesis.node_hash})"
            )
        if tip.event_id != retained.checkpoint_event_id or tip.node_hash != retained.checkpoint_node_hash:
            mismatch_reasons.append(
                "Checkpoint event identity does not match retained checkpoint "
                f"(expected event_id={retained.checkpoint_event_id}, node_hash={retained.checkpoint_node_hash}; "
                f"found event_id={tip.event_id}, node_hash={tip.node_hash})"
            )

    signed_mission_ids = _extract_signed_mission_ids(prefix)
    if len(signed_mission_ids) > 1:
        mismatch_reasons.append(
            f"Conflicting FinalReport mission_id values inside verified prefix: {', '.join(signed_mission_ids)}"
        )
    signed_mission_id = signed_mission_ids[0] if len(signed_mission_ids) == 1 else None

    if retained is not None and retained.mission_id is not None and signed_mission_id != retained.mission_id:
        mismatch_reasons.append(
            f"Signed mission_id mismatch: checkpoint bound mission_id={retained.mission_id}, "
            f"verified ledger prefix has {signed_mission_id!r}"
        )
    if expected_mission_id is not None and signed_mission_id != expected_mission_id:
        mismatch_reasons.append(
            f"Expected mission_id={expected_mission_id}, but verified ledger prefix has signed mission_id={signed_mission_id!r}"
        )

    if mismatch_reasons:
        return CheckpointVerificationReport(
            **{
                **base_meta,
                "mission_id": signed_mission_id if signed_mission_id is not None else base_meta["mission_id"],
            },
            status="HISTORY_MISMATCH",
            verified=False,
            ledger_event_count=len(entries),
            ledger_verified=True,
            matched_entry_hash=tip.entry_hash,
            identity_binding="unavailable",
            identity_binding_detail="Ledger history or identity did not match the retained checkpoint.",
            post_checkpoint_scope_note=default_scope,
            failures=mismatch_reasons,
        )

    if signed_mission_id is not None:
        binding_status: IdentityBindingStatus = "signed_mission_id"
        binding_detail = (
            f"Confirmed signed FinalReport mission_id={signed_mission_id}, key_id={sth.key_id}, "
            f"genesis_node_hash={genesis.node_hash}, and seq={tip.seq} entry_hash={tip.entry_hash} "
            "(note: SignedTreeHead itself does not contain a separate signed ledger_id field)."
        )
    else:
        binding_status = "prefix_root_and_genesis_only"
        suffix = (
            "Bare SignedTreeHead input omitted genesis/entry wrapper fields; "
            if bare_sth
            else ""
        )
        binding_detail = (
            f"{suffix}Confirmed prefix Merkle root, key_id={sth.key_id}, genesis_node_hash={genesis.node_hash}, "
            f"and seq={tip.seq} entry_hash={tip.entry_hash}. Limitation: SignedTreeHead has no separate signed "
            "ledger_id and no signed FinalReport mission_id exists in seq 1..N, so independent mission/ledger ID "
            "binding was unavailable."
        )

    return CheckpointVerificationReport(
        **{
            **base_meta,
            "checkpoint_entry_hash": tip.entry_hash,
            "mission_id": signed_mission_id,
        },
        status="MATCH",
        verified=True,
        ledger_event_count=len(entries),
        ledger_verified=True,
        matched_entry_hash=tip.entry_hash,
        identity_binding=binding_status,
        identity_binding_detail=binding_detail,
        post_checkpoint_scope_note=(
            f"Confirmed verified ledger history through retained checkpoint seq={sth.tree_size} "
            f"(entry_hash={tip.entry_hash}, ledger_event_count={len(entries)}). "
            f"Limitation: this check cannot detect omission or truncation of events appended after seq={sth.tree_size}."
        ),
        failures=[],
    )
