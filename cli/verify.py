from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from engine.crypto.bundle import BundleVerificationReport, verify_bundle


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for `aerialproof-verify`."""
    parser = argparse.ArgumentParser(
        prog="aerialproof-verify",
        description="Offline tamper-evident evidence integrity forensic verifier for AerialProof (.aproof) evidence bundles.",
    )
    configure_verify_parser(parser)
    return parser


def configure_verify_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "bundle",
        type=Path,
        help="Path to the .aproof ZIP evidence bundle to verify.",
    )
    parser.add_argument(
        "--pubkey",
        type=Path,
        default=None,
        help="Optional path to a trusted Ed25519 public key PEM file.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Output the structured verification report as JSON.",
    )
    parser.add_argument("--tsa-ca", type=Path, help="Trusted timestamp CA PEM for offline verification")
    parser.add_argument(
        "--trust-policy",
        type=Path,
        help="Verifier-supplied JSON allowlist and revocation policy; runs offline.",
    )


def _format_check_state(report: BundleVerificationReport, key: str, legacy_valid: bool) -> str:
    """Format an engine check state for human-readable CLI output."""
    state = report.checks.get(key)
    if state == "pass":
        return "PASS"
    if state == "fail":
        return "FAIL"
    if state == "not_run":
        return "Not run"
    if state == "unavailable":
        return "Unavailable"
    return "PASS" if legacy_valid else "Unavailable"


def _format_count_check(
    report: BundleVerificationReport,
    key: str,
    verified_count: int | None,
    total_count: int | None,
    legacy_valid: bool,
) -> str:
    """Format check state alongside exact verified/total counts when measured."""
    status_label = _format_check_state(report, key, legacy_valid)
    if verified_count is not None:
        total = total_count if total_count is not None else report.node_count
        return f"{status_label} ({verified_count}/{total})"
    return status_label


def _format_key_source(source: str | None) -> str:
    return {
        "embedded": "Embedded public_key.pem (self-asserted)",
        "trusted_file": "Supplied trusted key (--pubkey)",
        "not_checked": "Not checked",
        "unavailable": "Unavailable",
    }.get(source or "", "Unavailable")


def format_report_text(report: BundleVerificationReport) -> str:
    """Render a `BundleVerificationReport` into a human-readable forensic summary."""
    lines: list[str] = [
        "AerialProof Offline Forensic Audit",
        "==================================",
        f"Status:           {report.status}",
        f"Bundle Path:      {report.bundle_path}",
        f"Bundle ID:        {report.bundle_id or 'N/A'}",
        f"Signer Key ID:    {report.signer_key_id or 'N/A'}",
        f"Signer Print:     {report.signer_fingerprint or 'N/A'}",
        f"Key Source:       {_format_key_source(report.signer_key_source)}",
        f"Trust Outcome:    {report.signer_trust_label or 'Unavailable'}",
    ]
    if report.trusted_key_fingerprint is not None:
        lines.append(f"Supplied Key:     {report.trusted_key_fingerprint}")
    if "signer_trust_policy" in report.checks:
        lines.append(f"Signer Policy:    {_format_check_state(report, 'signer_trust_policy', False)}")
    lines.extend([
        f"Merkle Root:      {report.merkle_root or 'N/A'}",
        f"Archive Safety:   {_format_check_state(report, 'archive_safety', report.status != 'INVALID')}",
        f"Bundle Signature: {_format_check_state(report, 'bundle_signature', report.bundle_signature_valid)}",
        f"DAG Integrity:    {_format_check_state(report, 'dag_integrity', report.dag_integrity_valid)}",
        f"Node Hashes:      {_format_count_check(report, 'node_hashes', report.hashes_verified, report.hashes_total, report.dag_integrity_valid)}",
        f"Node Signatures:  {_format_count_check(report, 'node_signatures', report.signatures_verified, report.signatures_total, report.dag_integrity_valid)}",
        f"Merkle Proofs:    {_format_count_check(report, 'merkle_proofs', report.merkle_proofs_verified, report.merkle_proofs_total, report.merkle_proofs_valid)}",
        f"Timestamp anchor: {report.anchor_status}",
        f"Node Count:       {report.node_count}",
    ])

    if not report.failures:
        lines.append("Failed Items:     None")
    else:
        lines.append(f"Failed Items:     {len(report.failures)}")
        for idx, failure in enumerate(report.failures, start=1):
            details: list[str] = [f"layer={failure.layer}"]
            if failure.node_hash is not None:
                details.append(f"node_hash={failure.node_hash}")
            if failure.proof_index is not None:
                details.append(f"proof_index={failure.proof_index}")
            meta = ", ".join(details)
            lines.append(f"  [{idx}] ({meta}) {failure.reason}")

    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning exit code 0 only when verification succeeds."""
    parser = build_parser()
    return run_verify_args(parser.parse_args(list(argv) if argv is not None else None))


def run_verify_args(args: argparse.Namespace) -> int:
    report = verify_bundle(
        args.bundle, trusted_pubkey_path=args.pubkey, tsa_ca=args.tsa_ca, trust_policy_path=args.trust_policy,
    )
    if args.json_output:
        print(report.model_dump_json(indent=2))
    else:
        print(format_report_text(report))

    return 0 if report.verified else 1


if __name__ == "__main__":
    raise SystemExit(main())
