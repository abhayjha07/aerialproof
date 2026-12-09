from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from engine.crypto.signing import compute_key_id, format_key_fingerprint, load_public_key_pem
from engine.provenance.checkpoint import (
    CheckpointVerificationReport,
    CustodyCheckpoint,
    export_custody_checkpoint,
    verify_ledger_against_checkpoint,
)
from engine.provenance.ledger import CustodyLedger, LedgerTamperIssue, LedgerVerificationResult


def configure_ledger_parser(parser: argparse.ArgumentParser) -> None:
    """Attach `checkpoint` and `verify` subcommands to an `aerialproof ledger` parser."""
    sub = parser.add_subparsers(dest="ledger_command", required=True)

    cp = sub.add_parser(
        "checkpoint",
        help="Export a signed custody checkpoint JSON from a SQLite custody ledger.",
    )
    cp.add_argument("ledger_db", type=Path, help="Path to the SQLite WAL custody ledger.")
    cp.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output path for the retained checkpoint JSON.",
    )
    cp.add_argument(
        "--signing-key",
        type=Path,
        default=None,
        help="Optional Ed25519 private key PEM to sign a new tree head at the current ledger tip.",
    )
    cp.add_argument(
        "--pubkey",
        type=Path,
        default=None,
        help="Optional trusted Ed25519 public key PEM to verify the ledger before export.",
    )
    cp.add_argument("--json", action="store_true", dest="json_output", help="Emit JSON output.")

    ver = sub.add_parser(
        "verify",
        help="Verify a SQLite custody ledger offline, optionally against a retained checkpoint.",
    )
    ver.add_argument("ledger_db", type=Path, help="Path to the SQLite WAL custody ledger.")
    ver.add_argument(
        "--pubkey",
        type=Path,
        required=True,
        help="Independently supplied trusted Ed25519 public key PEM.",
    )
    ver.add_argument(
        "--checkpoint",
        type=Path,
        default=None,
        help="Optional retained checkpoint JSON exported from an earlier state of the ledger.",
    )
    ver.add_argument(
        "--mission-id",
        default=None,
        help="Optional expected signed FinalReport mission_id within the checkpointed prefix.",
    )
    ver.add_argument("--json", action="store_true", dest="json_output", help="Emit JSON output.")


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for `aerialproof ledger`."""
    parser = argparse.ArgumentParser(
        prog="aerialproof ledger",
        description="Offline custody ledger checkpoint export and verification utilities.",
    )
    configure_ledger_parser(parser)
    return parser


def _format_checkpoint_export_text(cp: CustodyCheckpoint, out_path: Path) -> str:
    return "\n".join(
        [
            "AerialProof Custody Checkpoint Export",
            "=====================================",
            f"Output Path:      {out_path}",
            f"Tree Size:        {cp.sth.tree_size}",
            f"Checkpoint Seq:   {cp.checkpoint_seq}",
            f"Entry Hash:       {cp.checkpoint_entry_hash}",
            f"Merkle Root:      {cp.sth.root_hash}",
            f"Key ID:           {cp.sth.key_id}",
            f"Key Fingerprint:  {format_key_fingerprint(cp.sth.key_id)}",
            f"Signed Mission:   {cp.mission_id or 'None (unavailable in prefix)'}",
        ]
    )


def _format_ledger_text(res: LedgerVerificationResult) -> str:
    lines = [
        "AerialProof Custody Ledger Audit",
        "================================",
        f"Status:           {'VERIFIED' if res.verified else 'FAILED'}",
        f"Event Count:      {res.event_count}",
        f"Failed Seqs:      {', '.join(str(s) for s in res.failed_seqs) if res.failed_seqs else 'None'}",
    ]
    for idx, issue in enumerate(res.issues, start=1):
        lines.append(f"  [{idx}] (seq={issue.seq}, event={issue.event_id}) {issue.reason}")
    return "\n".join(lines)


def _format_checkpoint_verify_text(report: CheckpointVerificationReport) -> str:
    lines = [
        "AerialProof Custody Checkpoint Audit",
        "====================================",
        f"Status:           {report.status}",
        f"Verified:         {report.verified}",
        f"Ledger Path:      {report.ledger_path}",
        f"Checkpoint Path:  {report.checkpoint_path or 'N/A'}",
        f"Trusted Key:      {report.trusted_key_fingerprint or 'Unavailable'}",
        f"Checkpoint Key:   {format_key_fingerprint(report.checkpoint_key_id) if report.checkpoint_key_id else 'Unavailable'}",
        f"Checkpoint Seq:   {report.checkpoint_seq if report.checkpoint_seq is not None else 'N/A'}",
        f"Expected Hash:    {report.checkpoint_entry_hash or 'N/A'}",
        f"Ledger Events:    {report.ledger_event_count if report.ledger_event_count is not None else 'N/A'}",
        f"Matched Hash:     {report.matched_entry_hash or 'N/A'}",
        f"Identity Binding: {report.identity_binding}",
        f"Binding Detail:   {report.identity_binding_detail}",
        f"Scope Notice:     {report.post_checkpoint_scope_note}",
    ]
    if report.failures:
        lines.append(f"Failures:         {len(report.failures)}")
        for idx, reason in enumerate(report.failures, start=1):
            lines.append(f"  [{idx}] {reason}")
    return "\n".join(lines)


def _verify_plain_ledger(ledger_db: Path, pubkey_path: Path) -> LedgerVerificationResult:
    if not ledger_db.is_file():
        return LedgerVerificationResult(
            verified=False,
            event_count=0,
            failed_seqs=[0],
            issues=[
                LedgerTamperIssue(
                    seq=0,
                    event_id="ledger",
                    node_hash="0" * 64,
                    reason=f"Custody ledger does not exist: {ledger_db}",
                )
            ],
        )
    try:
        pub = load_public_key_pem(pubkey_path.read_bytes())
        compute_key_id(pub)
    except Exception as exc:
        return LedgerVerificationResult(
            verified=False,
            event_count=0,
            failed_seqs=[0],
            issues=[
                LedgerTamperIssue(
                    seq=0,
                    event_id="key",
                    node_hash="0" * 64,
                    reason=f"Failed to load trusted public key {pubkey_path}: {exc}",
                )
            ],
        )
    return CustodyLedger(ledger_db).verify_chain(pub)


def run_ledger_args(args: argparse.Namespace) -> int:
    """Execute parsed `aerialproof ledger` namespace."""
    if args.ledger_command == "checkpoint":
        try:
            cp = export_custody_checkpoint(
                args.ledger_db,
                args.out,
                signing_key_path=args.signing_key,
                trusted_pubkey_path=args.pubkey,
            )
        except Exception as exc:
            if args.json_output:
                print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
            else:
                print(f"Error: {exc}")
            return 1
        if args.json_output:
            print(cp.model_dump_json(indent=2))
        else:
            print(_format_checkpoint_export_text(cp, args.out))
        return 0

    if args.checkpoint is None:
        result = _verify_plain_ledger(args.ledger_db, args.pubkey)
        if args.json_output:
            print(result.model_dump_json(indent=2))
        else:
            print(_format_ledger_text(result))
        return 0 if result.verified else 1

    report = verify_ledger_against_checkpoint(
        args.ledger_db,
        args.checkpoint,
        args.pubkey,
        expected_mission_id=args.mission_id,
    )
    if args.json_output:
        print(report.model_dump_json(indent=2))
    else:
        print(_format_checkpoint_verify_text(report))
    return 0 if report.verified else 1


def main(argv: Sequence[str] | None = None) -> int:
    """Entrypoint for `aerialproof ledger` offline subcommands."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    return run_ledger_args(args)
