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
    return parser


def format_report_text(report: BundleVerificationReport) -> str:
    """Render a `BundleVerificationReport` into a human-readable forensic summary."""
    lines: list[str] = [
        "AerialProof Offline Forensic Audit",
        "==================================",
        f"Status:           {report.status}",
        f"Bundle Path:      {report.bundle_path}",
        f"Bundle ID:        {report.bundle_id or 'N/A'}",
        f"Signer Key ID:    {report.signer_key_id or 'N/A'}",
        f"Merkle Root:      {report.merkle_root or 'N/A'}",
        f"Bundle Signature: {'PASS' if report.bundle_signature_valid else 'FAIL'}",
        f"DAG Integrity:    {'PASS' if report.dag_integrity_valid else 'FAIL'}",
        f"Merkle Proofs:    {'PASS' if report.merkle_proofs_valid else 'FAIL'}",
        f"Timestamp anchor: {report.anchor_status}",
        f"Node Count:       {report.node_count}",
    ]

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
    """CLI entrypoint returning exit code 0 on VERIFIED, 1 on TAMPERED or INVALID."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    report = verify_bundle(args.bundle, trusted_pubkey_path=args.pubkey, tsa_ca=args.tsa_ca)
    if args.json_output:
        print(report.model_dump_json(indent=2))
    else:
        print(format_report_text(report))

    return 0 if report.verified else 1


if __name__ == "__main__":
    raise SystemExit(main())
