from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from engine.attacks.evaluation import (
    EVALUATION_PROTOCOL_VERSION,
    PREDEFINED_EVALUATION_SEEDS,
    evaluate_protocol,
)

DEFAULT_CURATED_CORPUS = Path("assets/demo_uav")


def configure_evaluate_parser(parser: argparse.ArgumentParser) -> None:
    """Attach AP-19 evaluation options to `aerialproof evaluate`."""
    parser.add_argument(
        "--fixture",
        choices=("auto", "curated", "synthetic"),
        default="auto",
        help=(
            "Fixture population source: 'auto' uses assets/demo_uav if present else synthetic; "
            "'curated' requires assets/demo_uav; 'synthetic' uses the built-in RNG generator."
        ),
    )
    parser.add_argument(
        "--corpus",
        type=Path,
        default=None,
        help="Optional explicit directory of attributed source JPEGs overriding --fixture.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional path to write the emitted JSON evaluation report.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit structured JSON (enabled by default on stdout).",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build standalone parser for `aerialproof evaluate`."""
    parser = argparse.ArgumentParser(
        prog="aerialproof evaluate",
        description=(
            f"Run offline AP-19 local fixture evaluation ({EVALUATION_PROTOCOL_VERSION}) "
            f"across predefined seeds {list(PREDEFINED_EVALUATION_SEEDS)}."
        ),
    )
    configure_evaluate_parser(parser)
    return parser


def _resolve_corpus_path(fixture: str, corpus: Path | None) -> Path | None:
    if corpus is not None:
        return corpus
    if fixture == "synthetic":
        return None
    if fixture == "curated":
        if not DEFAULT_CURATED_CORPUS.is_dir():
            raise FileNotFoundError(
                f"Curated fixture corpus not found at {DEFAULT_CURATED_CORPUS}"
            )
        return DEFAULT_CURATED_CORPUS
    return DEFAULT_CURATED_CORPUS if DEFAULT_CURATED_CORPUS.is_dir() else None


def run_evaluate_args(args: argparse.Namespace) -> int:
    """Execute parsed `aerialproof evaluate` arguments."""
    try:
        corpus_path = _resolve_corpus_path(args.fixture, args.corpus)
        report = evaluate_protocol(
            seeds=PREDEFINED_EVALUATION_SEEDS,
            real_images_dir=corpus_path,
        )
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 1

    rendered = report.model_dump_json(indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for `aerialproof evaluate`."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    return run_evaluate_args(args)
