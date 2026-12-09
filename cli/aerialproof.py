from __future__ import annotations

import argparse
from collections.abc import Sequence


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aerialproof", description="AerialProof local assurance CLI")
    commands = parser.add_subparsers(dest="command", required=True)
    verify = commands.add_parser("verify", help="Verify an .aproof bundle offline")
    verify.add_argument("bundle")
    verify.add_argument("--pubkey")
    verify.add_argument("--tsa-ca")
    verify.add_argument("--json", action="store_true", dest="json_output")
    serve = commands.add_parser("serve", help="Run the local FastAPI assurance engine")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--reload", action="store_true")
    from cli.evaluate import configure_evaluate_parser
    from cli.ledger import configure_ledger_parser

    ledger = commands.add_parser(
        "ledger",
        help="Export and verify offline SQLite custody ledger checkpoints",
    )
    configure_ledger_parser(ledger)
    evaluate = commands.add_parser(
        "evaluate",
        help="Run offline fixture evaluation or score a frozen model on an external holdout",
    )
    configure_evaluate_parser(evaluate)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "verify":
        from cli.verify import main as verify_main

        forwarded = [args.bundle]
        if args.pubkey:
            forwarded.extend(["--pubkey", args.pubkey])
        if args.tsa_ca:
            forwarded.extend(["--tsa-ca", args.tsa_ca])
        if args.json_output:
            forwarded.append("--json")
        return verify_main(forwarded)
    if args.command == "ledger":
        from cli.ledger import run_ledger_args

        return run_ledger_args(args)
    if args.command == "evaluate":
        from cli.evaluate import run_evaluate_args

        return run_evaluate_args(args)
    import uvicorn

    uvicorn.run("api.app:create_app", host=args.host, port=args.port, reload=args.reload, factory=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
