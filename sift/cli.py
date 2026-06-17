"""Sift CLI: ingest, analyze, eval.

Worker: wire these subcommands to the real implementations. Keep the surface small and scriptable.
"""

from __future__ import annotations

import argparse


def cmd_ingest(args: argparse.Namespace) -> int:
    """Parse a log file into the DuckDB event store (mining templates as it goes)."""
    raise NotImplementedError


def cmd_analyze(args: argparse.Namespace) -> int:
    """Run the anomaly signals, correlate, and emit a grounded AI summary + report."""
    raise NotImplementedError


def cmd_eval(args: argparse.Namespace) -> int:
    """Score template coverage and anomaly precision/recall vs ground-truth labels."""
    raise NotImplementedError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sift", description="Incident Investigator")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="parse a log file into the event store")
    p_ingest.add_argument("path", help="path to a raw log file")
    p_ingest.add_argument("--db", default="sift.duckdb")
    p_ingest.set_defaults(func=cmd_ingest)

    p_analyze = sub.add_parser("analyze", help="detect anomalies and produce a grounded AI report")
    p_analyze.add_argument("--db", default="sift.duckdb")
    p_analyze.set_defaults(func=cmd_analyze)

    p_eval = sub.add_parser("eval", help="score template coverage + anomaly precision/recall")
    p_eval.add_argument("--db", default="sift.duckdb")
    p_eval.add_argument("--labels", help="path to ground-truth labels (e.g. anomaly_label.csv)")
    p_eval.set_defaults(func=cmd_eval)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
