from __future__ import annotations

import contextlib
import json
import hashlib
import re
import sqlite3
import uuid
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field

from engine.crypto.jcs import canonicalize, strict_json_loads
from engine.crypto.merkle import MerkleTree, SignedTreeHead, generate_consistency_proof, sign_tree_head, verify_consistency_proof, verify_tree_head
from engine.crypto.signing import compute_key_id, sign_bytes, verify_signature
from engine.provenance.models import ProvenanceNode

GENESIS_PREV_HASH: str = "0" * 64


class LedgerEntry(BaseModel):
    """Immutable representation of a single row in `custody_events`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seq: int
    event_id: str
    node_hash: str
    node_type: str
    prev_entry_hash: str
    entry_hash: str
    signature: str
    timestamp_utc: str
    raw_node_json: str


class LedgerTamperIssue(BaseModel):
    """Pinpoints a specific failing sequence row in the custody ledger."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seq: int
    event_id: str
    node_hash: str
    reason: str


class LedgerVerificationResult(BaseModel):
    """Structured result of walking and validating the hash-chained SQLite custody ledger."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    verified: bool
    event_count: int
    failed_seqs: list[int] = Field(default_factory=list)
    issues: list[LedgerTamperIssue] = Field(default_factory=list)


def _compute_entry_hash(
    *,
    seq: int,
    event_id: str,
    node_hash: str,
    node_type: str,
    prev_entry_hash: str,
    timestamp_utc: str,
    raw_node_json: str,
) -> str:
    if not 1 <= seq <= 2**63 - 1 or not re.fullmatch(r"[0-9a-f]{64}", prev_entry_hash):
        raise ValueError("Invalid ledger sequence or previous hash")
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z", timestamp_utc):
        raise ValueError("Expected canonical UTC timestamp with six fractional digits")
    datetime.fromisoformat(timestamp_utc.replace("Z", "+00:00"))
    payload = canonicalize({
        "version": 2, "event_id": event_id, "node_hash": node_hash,
        "node_type": node_type, "raw_node_json": raw_node_json,
    })

    def frame(value: bytes) -> bytes:
        return len(value).to_bytes(8, "big") + value

    return hashlib.sha256(frame(bytes.fromhex(prev_entry_hash)) + frame(payload)
                          + seq.to_bytes(8, "big") + frame(timestamp_utc.encode("ascii"))).hexdigest()


class CustodyLedger:
    """SQLite WAL-mode append-only hash-chained custody ledger."""

    def __init__(self, db_path: Path, *, sth_interval: int = 10) -> None:
        if sth_interval < 1:
            raise ValueError("sth_interval must be >= 1")
        self._db_path = Path(db_path)
        self.sth_interval = sth_interval
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @property
    def db_path(self) -> Path:
        return self._db_path

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self._db_path), isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.execute("PRAGMA synchronous=FULL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            if (conn.execute("PRAGMA foreign_keys").fetchone()[0] != 1
                    or conn.execute("PRAGMA synchronous").fetchone()[0] != 2):
                raise RuntimeError("Required SQLite durability settings unavailable")
            yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if version == 2 and {"custody_events", "signed_tree_heads"} <= tables:
                conn.commit()
                return
            if version or tables:
                raise ValueError("Unsupported or legacy custody database: start a new v2 ledger")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS custody_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT UNIQUE NOT NULL,
                    node_hash TEXT NOT NULL,
                    node_type TEXT NOT NULL,
                    prev_entry_hash TEXT NOT NULL,
                    entry_hash TEXT NOT NULL,
                    signature TEXT NOT NULL,
                    timestamp_utc TEXT NOT NULL,
                    raw_node_json TEXT NOT NULL
                );
                """
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS signed_tree_heads (
                    tree_size INTEGER PRIMARY KEY,
                    sth_json TEXT NOT NULL,
                    consistency_proof_json TEXT NOT NULL
                );"""
            )

            conn.execute("PRAGMA user_version=2")
            conn.commit()

    def get_pragmas(self) -> dict[str, str | int]:
        """Inspect active SQLite WAL and foreign_keys pragmas."""
        with self._connect() as conn:
            journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            foreign_keys = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
            synchronous = conn.execute("PRAGMA synchronous").fetchone()[0]
        return {"synchronous": synchronous, "journal_mode": str(journal_mode), "foreign_keys": int(foreign_keys)}

    def list_entries(self) -> list[LedgerEntry]:
        """Return all custody events ordered by ascending `seq`."""
        with self._connect() as conn:
            return self._entries(conn)

    @staticmethod
    def _entries(conn: sqlite3.Connection) -> list[LedgerEntry]:
        return [LedgerEntry(**dict(row)) for row in conn.execute(
            "SELECT * FROM custody_events ORDER BY seq")]

    def append_node(
        self,
        node: ProvenanceNode,
        signing_key: Ed25519PrivateKey,
        *,
        event_id: str | None = None,
        timestamp_utc: str | None = None,
    ) -> LedgerEntry:
        """Append a signed `ProvenanceNode` to the hash-chained SQLite custody ledger."""
        resolved_event_id = event_id or str(uuid.uuid4())
        stamp = datetime.now(timezone.utc) if timestamp_utc is None else datetime.fromisoformat(timestamp_utc.replace("Z", "+00:00"))
        if stamp.utcoffset() != timezone.utc.utcoffset(stamp):
            raise ValueError("Custody timestamp must be UTC")
        resolved_ts = stamp.isoformat(timespec="microseconds").replace("+00:00", "Z")
        raw_node_json = canonicalize(node.model_dump(mode="json")).decode("utf-8")

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                last_row = conn.execute(
                    "SELECT seq, entry_hash FROM custody_events ORDER BY seq DESC LIMIT 1;"
                ).fetchone()
                seq_row = conn.execute(
                    "SELECT seq FROM sqlite_sequence WHERE name = 'custody_events';"
                ).fetchone()
                max_sqlite_seq = int(seq_row["seq"]) if seq_row is not None else 0

                if max_sqlite_seq != (last_row["seq"] if last_row else 0):
                    raise ValueError("Ledger sequence high-water mark disagrees with last row")
                if last_row is None:
                    prev_entry_hash = GENESIS_PREV_HASH
                    next_seq = max_sqlite_seq + 1
                else:
                    prev_entry_hash = str(last_row["entry_hash"])
                    next_seq = max(int(last_row["seq"]), max_sqlite_seq) + 1

                entry_hash = _compute_entry_hash(
                    seq=next_seq,
                    event_id=resolved_event_id,
                    node_hash=node.node_hash,
                    node_type=str(node.node_type),
                    prev_entry_hash=prev_entry_hash,
                    timestamp_utc=resolved_ts,
                    raw_node_json=raw_node_json,
                )
                signature = sign_bytes(signing_key, entry_hash.encode("utf-8"), context="custody_event")

                conn.execute(
                    """
                    INSERT INTO custody_events (
                        seq, event_id, node_hash, node_type, prev_entry_hash,
                        entry_hash, signature, timestamp_utc, raw_node_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        next_seq,
                        resolved_event_id,
                        node.node_hash,
                        str(node.node_type),
                        prev_entry_hash,
                        entry_hash,
                        signature,
                        resolved_ts,
                        raw_node_json,
                    ),
                )
                if next_seq % self.sth_interval == 0:
                    self._checkpoint(conn, signing_key)
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise


        return LedgerEntry(
            seq=next_seq,
            event_id=resolved_event_id,
            node_hash=node.node_hash,
            node_type=str(node.node_type),
            prev_entry_hash=prev_entry_hash,
            entry_hash=entry_hash,
            signature=signature,
            timestamp_utc=resolved_ts,
            raw_node_json=raw_node_json,
        )

    def list_signed_tree_heads(self) -> list[dict[str, object]]:
        with self._connect() as conn:
            return self._heads(conn)

    @staticmethod
    def _heads(conn: sqlite3.Connection) -> list[dict]:
        records = []
        for size, raw, proof in conn.execute("SELECT tree_size, sth_json, consistency_proof_json FROM signed_tree_heads ORDER BY tree_size"):
            head = SignedTreeHead.model_validate(strict_json_loads(raw))
            transition = strict_json_loads(proof)
            if head.tree_size != size or not isinstance(transition, list):
                raise ValueError("Invalid stored checkpoint metadata")
            records.append({"sth": head.model_dump(mode="json"), "consistency_proof": transition})
        return records

    def create_signed_tree_head(self, signing_key: Ed25519PrivateKey) -> SignedTreeHead | None:
        """Sign the current ledger root and persist a consistency proof from the prior STH."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            head = self._checkpoint(conn, signing_key)
            conn.commit()
            return head

    @staticmethod
    def _checkpoint(conn: sqlite3.Connection, signing_key: Ed25519PrivateKey) -> SignedTreeHead | None:
        leaves = [row[0].encode("ascii") for row in conn.execute("SELECT entry_hash FROM custody_events ORDER BY seq")]
        if not leaves:
            return None
        tree = MerkleTree(leaves)
        prior = conn.execute("SELECT sth_json FROM signed_tree_heads ORDER BY tree_size DESC LIMIT 1").fetchone()
        prior_sth = SignedTreeHead.model_validate(strict_json_loads(prior[0])) if prior else None
        if prior_sth is not None and prior_sth.tree_size == tree.size:
            return prior_sth
        proof = generate_consistency_proof(leaves, prior_sth.tree_size, tree.size) if prior_sth else []
        timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        sth = sign_tree_head(tree.size, tree.root_hex, timestamp, signing_key)
        conn.execute(
            "INSERT INTO signed_tree_heads(tree_size, sth_json, consistency_proof_json) VALUES (?, ?, ?)",
            (tree.size, sth.model_dump_json(), json.dumps(proof, separators=(",", ":"))),
        )
        return sth

    def finalize(self, signing_key: Ed25519PrivateKey) -> SignedTreeHead | None:
        """Always emit the latest STH before a caller exports/finalizes the ledger."""
        return self.create_signed_tree_head(signing_key)

    def verify_chain(
        self,
        public_key: Ed25519PublicKey | dict[str, Ed25519PublicKey],
        *,
        node_public_keys: dict[str, Ed25519PublicKey] | None = None,
    ) -> LedgerVerificationResult:
        """Walk every row from genesis and pinpoint the exact `seq` on any tamper or gap."""
        try:
            with self._connect() as conn:
                conn.execute("BEGIN")
                entries = self._entries(conn)
                sth_records = self._heads(conn)
        except (TypeError, ValueError, sqlite3.DatabaseError) as exc:
            issue = LedgerTamperIssue(seq=0, event_id="ledger", node_hash=GENESIS_PREV_HASH, reason=str(exc))
            return LedgerVerificationResult(verified=False, event_count=0, issues=[issue])
        issues: list[LedgerTamperIssue] = []

        expected_seq = 1
        expected_prev_hash = GENESIS_PREV_HASH

        key_pool: list[Ed25519PublicKey] = (
            list(public_key.values()) if isinstance(public_key, dict) else [public_key]
        )
        node_keys_map: dict[str, Ed25519PublicKey] = {}
        if isinstance(public_key, dict):
            node_keys_map.update(public_key)
        else:
            node_keys_map[compute_key_id(public_key)] = public_key
        if node_public_keys is not None:
            node_keys_map.update(node_public_keys)

        for entry in entries:
            if entry.seq != expected_seq:
                issues.append(
                    LedgerTamperIssue(
                        seq=entry.seq,
                        event_id=entry.event_id,
                        node_hash=entry.node_hash,
                        reason=(
                            f"Sequence continuity break: expected seq={expected_seq}, "
                            f"found seq={entry.seq} (deleted or reordered row)"
                        ),
                    )
                )

            if entry.prev_entry_hash != expected_prev_hash:
                issues.append(
                    LedgerTamperIssue(
                        seq=entry.seq,
                        event_id=entry.event_id,
                        node_hash=entry.node_hash,
                        reason=(
                            f"prev_entry_hash mismatch at seq={entry.seq}: "
                            f"expected {expected_prev_hash}, got {entry.prev_entry_hash}"
                        ),
                    )
                )

            try:
                recomputed = _compute_entry_hash(
                    seq=entry.seq,
                    event_id=entry.event_id,
                    node_hash=entry.node_hash,
                    node_type=entry.node_type,
                    prev_entry_hash=entry.prev_entry_hash,
                    timestamp_utc=entry.timestamp_utc,
                    raw_node_json=entry.raw_node_json,
                )
            except Exception as exc:
                issues.append(
                    LedgerTamperIssue(
                        seq=entry.seq,
                        event_id=entry.event_id,
                        node_hash=entry.node_hash,
                        reason=f"Failed to recompute entry_hash: {exc}",
                    )
                )
            else:
                if recomputed != entry.entry_hash:
                    issues.append(
                        LedgerTamperIssue(
                            seq=entry.seq,
                            event_id=entry.event_id,
                            node_hash=entry.node_hash,
                            reason="entry_hash mismatch (row fields altered directly in SQLite)",
                        )
                    )

            sig_ok = any(
                verify_signature(k, entry.entry_hash.encode("utf-8"), entry.signature, context="custody_event")
                for k in key_pool
            )
            if not sig_ok:
                issues.append(
                    LedgerTamperIssue(
                        seq=entry.seq,
                        event_id=entry.event_id,
                        node_hash=entry.node_hash,
                        reason="Custody row Ed25519 signature verification failed",
                    )
                )

            # Verify embedded raw_node_json integrity.
            try:
                parsed_node = ProvenanceNode.model_validate(strict_json_loads(entry.raw_node_json))
            except Exception as exc:
                issues.append(
                    LedgerTamperIssue(
                        seq=entry.seq,
                        event_id=entry.event_id,
                        node_hash=entry.node_hash,
                        reason=f"Invalid raw_node_json schema: {exc}",
                    )
                )
            else:
                if parsed_node.node_hash != entry.node_hash:
                    issues.append(
                        LedgerTamperIssue(
                            seq=entry.seq,
                            event_id=entry.event_id,
                            node_hash=entry.node_hash,
                            reason="Row node_hash does not match embedded raw_node_json node_hash",
                        )
                    )
                if str(parsed_node.node_type) != entry.node_type:
                    issues.append(
                        LedgerTamperIssue(
                            seq=entry.seq,
                            event_id=entry.event_id,
                            node_hash=entry.node_hash,
                            reason="Row node_type does not match embedded raw_node_json node_type",
                        )
                    )
                if not parsed_node.verify_hash():
                    issues.append(
                        LedgerTamperIssue(
                            seq=entry.seq,
                            event_id=entry.event_id,
                            node_hash=entry.node_hash,
                            reason="Embedded node failed JCS content hash recomputation",
                        )
                    )
                elif parsed_node.key_id not in node_keys_map or not parsed_node.verify_signature(
                    node_keys_map[parsed_node.key_id]
                ):
                    issues.append(
                        LedgerTamperIssue(
                            seq=entry.seq,
                            event_id=entry.event_id,
                            node_hash=entry.node_hash,
                            reason="Embedded node failed Ed25519 signature check",
                        )
                    )

            expected_prev_hash = entry.entry_hash
            expected_seq = entry.seq + 1

        prior_sth: SignedTreeHead | None = None
        for record in sth_records:
            try:
                sth = SignedTreeHead.model_validate(record["sth"])
                prefix = entries[: sth.tree_size]
                root = MerkleTree([entry.entry_hash.encode("ascii") for entry in prefix]).root_hex
                sth_key = next((key for key in key_pool if compute_key_id(key) == sth.key_id), None)
                proof = record["consistency_proof"]
                if sth.tree_size != len(prefix) or sth_key is None or not verify_tree_head(sth, sth_key, root):
                    raise ValueError("STH signature, size, key or root verification failed")
                if prior_sth is None and proof:
                    raise ValueError("Unexpected first checkpoint proof")
                if prior_sth is not None and not verify_consistency_proof(prior_sth.root_hash, prior_sth.tree_size, sth.root_hash, sth.tree_size, proof):
                    raise ValueError("STH consistency proof verification failed")
                prior_sth = sth
            except Exception as exc:
                seq = int(record.get("sth", {}).get("tree_size", 0))
                issues.append(LedgerTamperIssue(seq=max(1, seq), event_id="signed-tree-head", node_hash="0" * 64, reason=str(exc)))

        failed_seqs = sorted({issue.seq for issue in issues})
        return LedgerVerificationResult(
            verified=(len(issues) == 0),
            event_count=len(entries),
            failed_seqs=failed_seqs,
            issues=issues,
        )
