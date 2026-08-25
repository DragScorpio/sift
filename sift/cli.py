"""Sift CLI: ingest, analyze, eval.

A small, scriptable surface over the engine:
  * ``sift ingest <log>``  — parse a log file into the DuckDB store (mining templates as it goes).
  * ``sift analyze``       — run the anomaly signals and emit a grounded AI report.
  * ``sift eval --labels`` — score template coverage + anomaly precision/recall against ground truth.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import anomaly, evaluation
from .ai.llm import get_llm_client
from .ai.summarize import summarize_incident
from .correlate import correlate
from .ingest import ingest_file
from .report import render_report
from .store import db
from .store.schema import connect

_PROVIDER_NAMES = {
    "AnthropicAdapter": "anthropic",
    "OpenAIAdapter": "openai",
    "OfflineClient": "offline",
}


def _client_meta(client) -> dict:
    """Name + model of whichever LLM provider is active, for the report byline."""
    return {
        "provider": _PROVIDER_NAMES.get(type(client).__name__, "unknown"),
        "model": getattr(client, "model", None),
    }


def cmd_ingest(args: argparse.Namespace) -> int:
    """Parse a log file into the DuckDB event store (mining templates as it goes)."""
    stats = ingest_file(
        args.path, db_path=args.db, adapter=args.adapter, limit=args.limit, sim_threshold=args.sim
    )
    print(f"ingested {args.path}")
    print(f"  lines read:     {stats.lines_read:,}")
    print(f"  lines parsed:   {stats.lines_parsed:,}  (coverage {stats.coverage * 100:.2f}%)")
    print(f"  events stored:  {stats.events:,}")
    print(f"  templates:      {stats.templates:,}")
    return 0


def _run_signals(con, args):
    """Run all anomaly signals plus the block-level prediction; shared by analyze and eval."""
    rare = anomaly.rare_templates(con, top_n=args.top_n, rare_entity_share=args.rare_share)
    spikes = anomaly.error_rate_spike(con, window_seconds=args.window_seconds, k=args.k)
    deviations = anomaly.baseline_deviation(con, k=args.deviation_k, min_events=args.min_events)
    predicted = anomaly.predict_anomalous_entities(con, rare_entity_share=args.rare_share)
    clusters = correlate(rare, spikes, deviations, con)
    return rare, spikes, deviations, predicted, clusters


def cmd_analyze(args: argparse.Namespace) -> int:
    """Run the anomaly signals, then emit a grounded AI summary + report."""
    con = connect(args.db)
    try:
        rare, spikes, deviations, predicted, clusters = _run_signals(con, args)
        print(f"top {len(rare)} rare templates (signal a):")
        for r in rare:
            ids = ", ".join(map(str, r["event_ids"]))
            print(
                f"  {r['template_id']:>5}  share={r['entity_share'] * 100:5.2f}%  "
                f"count={r['count']:<6}  ev=[{ids}]  {r['template'][:70]}"
            )
        print(f"error-rate spikes (signal b): {len(spikes)}")
        for s in spikes[:10]:
            ids = ", ".join(map(str, s["event_ids"]))
            print(
                f"  {s['window_start']}  errors={s['errors']}/{s['total']}  "
                f"rate={s['error_rate'] * 100:.2f}%  ev=[{ids}]"
            )
        print(f"baseline deviations (signal c): {len(deviations)}")
        for d in deviations[:10]:
            ids = ", ".join(map(str, d["event_ids"]))
            print(
                f"  {d['entity_id']:>20}  jsd={d['jsd']:.4f}  "
                f"templates={d['template_ids']}  ev=[{ids}]"
            )
        print(f"incident clusters: {len(clusters)}")
        for c in clusters[:5]:
            print(
                f"  {c['cluster_id']}  entities={len(c['entity_ids'])}  "
                f"templates={len(c['template_ids'])}  score={c['score']:.4f}"
            )
        print(f"blocks predicted anomalous: {len(predicted):,}\n")

        if args.no_ai:
            return 0

        client = get_llm_client()
        result = summarize_incident(
            con,
            client,
            rare,
            spikes,
            len(predicted),
            deviations,
            clusters,
        )
        context = {
            "evidence": result["evidence"],
            "groundedness": result["groundedness"],
            "meta": {"source": db.get_meta(con, "source"), **_client_meta(client)},
        }
        report = render_report(result["summary"], context)
        print(report)
        if args.out:
            with open(args.out, "w", encoding="utf-8") as fh:
                fh.write(report)
            print(f"report saved -> {args.out}")
    finally:
        con.close()
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    """Score template coverage and anomaly precision/recall vs ground-truth labels."""
    if not args.labels:
        raise SystemExit("error: --labels is required (path to anomaly_label.csv)")
    con = connect(args.db)
    try:
        results = {
            "template_coverage": evaluation.run_template_coverage(con),
            "anomaly_metrics": evaluation.run_anomaly_metrics(
                con, args.labels, rare_entity_share=args.rare_share
            ),
            "anomaly_threshold_sweep": evaluation.run_threshold_sweep(con, args.labels),
        }
        if not args.no_ai:
            rare, spikes, deviations, predicted, clusters = _run_signals(con, args)
            client = get_llm_client()
            ai = summarize_incident(
                con,
                client,
                rare,
                spikes,
                len(predicted),
                deviations,
                clusters,
            )
            results["groundedness"] = ai["groundedness"]
            results["ai_provider"] = _client_meta(client)
            results["hypothesis_quality"] = evaluation.run_hypothesis_quality(
                ai["summary"],
                ai["evidence"],
                client,
            )
        if args.log_path and not args.no_drain3:
            results["drain3_comparison"] = evaluation.run_drain3_comparison(con, args.log_path)
        path = evaluation.save_results(results, out_dir=args.out_dir)
    finally:
        con.close()
    print(json.dumps(results, indent=2))
    print(f"\nsaved -> {path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Define the ingest / analyze / eval subcommands and their flags."""
    parser = argparse.ArgumentParser(prog="sift", description="Incident Investigator")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="parse a log file into the event store")
    p_ingest.add_argument("path", help="path to a raw log file")
    p_ingest.add_argument("--db", default="sift.duckdb")
    p_ingest.add_argument("--adapter", default="hdfs", choices=["hdfs"])
    p_ingest.add_argument("--limit", type=int, default=None, help="cap lines read (for quick runs)")
    p_ingest.add_argument("--sim", type=float, default=0.4, help="Drain similarity threshold")
    p_ingest.set_defaults(func=cmd_ingest)

    p_analyze = sub.add_parser("analyze", help="detect anomalies and produce a grounded AI report")
    p_analyze.add_argument("--db", default="sift.duckdb")
    p_analyze.add_argument("--top-n", type=int, default=20)
    p_analyze.add_argument("--rare-share", type=float, default=anomaly.DEFAULT_RARE_ENTITY_SHARE)
    p_analyze.add_argument("--window-seconds", type=int, default=anomaly.DEFAULT_WINDOW_SECONDS)
    p_analyze.add_argument("--k", type=float, default=anomaly.DEFAULT_SPIKE_K)
    p_analyze.add_argument("--deviation-k", type=float, default=anomaly.DEFAULT_DEVIATION_K)
    p_analyze.add_argument("--min-events", type=int, default=anomaly.DEFAULT_MIN_EVENTS)
    p_analyze.add_argument("--out", help="write the markdown report to this path")
    p_analyze.add_argument("--no-ai", action="store_true", help="skip the LLM step (signals only)")
    p_analyze.set_defaults(func=cmd_analyze)

    p_eval = sub.add_parser("eval", help="score template coverage + anomaly precision/recall")
    p_eval.add_argument("--db", default="sift.duckdb")
    p_eval.add_argument("--labels", help="path to ground-truth labels (e.g. anomaly_label.csv)")
    p_eval.add_argument("--rare-share", type=float, default=anomaly.DEFAULT_RARE_ENTITY_SHARE)
    p_eval.add_argument("--top-n", type=int, default=20)
    p_eval.add_argument("--window-seconds", type=int, default=anomaly.DEFAULT_WINDOW_SECONDS)
    p_eval.add_argument("--k", type=float, default=anomaly.DEFAULT_SPIKE_K)
    p_eval.add_argument("--deviation-k", type=float, default=anomaly.DEFAULT_DEVIATION_K)
    p_eval.add_argument("--min-events", type=int, default=anomaly.DEFAULT_MIN_EVENTS)
    p_eval.add_argument("--out-dir", default="eval/results")
    p_eval.add_argument("--no-ai", action="store_true", help="skip groundedness (no LLM call)")
    p_eval.add_argument("--log-path", help="path to the raw log file (for drain3 comparison)")
    p_eval.add_argument("--no-drain3", action="store_true", help="skip drain3 baseline comparison")
    p_eval.set_defaults(func=cmd_eval)

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: parse args and dispatch to the chosen subcommand."""
    # The report uses a few non-ASCII glyphs; Windows consoles default to cp1252 and would crash.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):  # pragma: no cover - stream without reconfigure
            pass
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
