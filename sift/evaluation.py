"""Eval harness — a first-class deliverable, not an afterthought.

Three measurements for v0.1, plus two more for v0.2:
  * template coverage  — fraction of read lines that parsed to a template (adapter + miner working),
  * anomaly precision/recall/F1 — block-level predictions vs HDFS ``anomaly_label.csv`` ground truth,
  * groundedness — fraction of the AI layer's cited ids that exist in the store (deterministic),
  * drain3 baseline — template quality comparison vs drain3 on the same input (v0.2),
  * hypothesis quality — LLM-as-judge scoring against a rubric (v0.2).

Results are JSON, versioned under ``eval/results/`` so regressions are visible across commits. Thresholds
are first-principles defaults; they are never tuned against the labels.
"""

from __future__ import annotations

import csv
import json
import time
from pathlib import Path
from typing import Any

from . import anomaly
from .ai.summarize import check_groundedness
from .store import db


def load_labels(labels_path: str) -> dict[str, int]:
    """Read ``BlockId,Label`` into ``{block_id: 1 if Anomaly else 0}``."""
    labels: dict[str, int] = {}
    with open(labels_path, "r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            block = (row.get("BlockId") or row.get("blockid") or "").strip()
            label = (row.get("Label") or row.get("label") or "").strip().lower()
            if block:
                labels[block] = 1 if label == "anomaly" else 0
    return labels


def run_template_coverage(con) -> dict:
    """Fraction of log lines parsed to a template. Reads ingest stats recorded in ``ingest_meta``."""
    lines_read = int(db.get_meta(con, "lines_read", "0"))
    lines_parsed = int(db.get_meta(con, "lines_parsed", "0"))
    events = db.event_count(con)
    coverage = (lines_parsed / lines_read) if lines_read else 0.0
    return {
        "lines_read": lines_read,
        "lines_parsed": lines_parsed,
        "events": events,
        "templates": db.template_count(con),
        "coverage": round(coverage, 6),
    }


def run_anomaly_metrics(
    con,
    labels_path: str,
    rare_entity_share: float = anomaly.DEFAULT_RARE_ENTITY_SHARE,
    error_levels: tuple[str, ...] = (),
) -> dict:
    """Precision / recall / F1 of block-level anomaly predictions vs ground-truth labels."""
    labels = load_labels(labels_path)
    predicted = anomaly.predict_anomalous_entities(con, rare_entity_share, error_levels)
    store_blocks = set(db.distinct_entities(con))

    # Evaluate only blocks that are both in the store and labeled.
    eval_blocks = store_blocks & set(labels)
    tp = fp = fn = tn = 0
    for b in eval_blocks:
        pred = b in predicted
        actual = labels[b] == 1
        if pred and actual:
            tp += 1
        elif pred and not actual:
            fp += 1
        elif not pred and actual:
            fn += 1
        else:
            tn += 1

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0

    return {
        "rare_entity_share": rare_entity_share,
        "error_levels": list(error_levels),
        "blocks_in_store": len(store_blocks),
        "blocks_labeled": len(labels),
        "blocks_evaluated": len(eval_blocks),
        "blocks_unlabeled_in_store": len(store_blocks - set(labels)),
        "labeled_anomalous": sum(1 for b in eval_blocks if labels[b] == 1),
        "predicted_anomalous": sum(1 for b in eval_blocks if b in predicted),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "f1": round(f1, 6),
    }


def run_threshold_sweep(
    con, labels_path: str, shares: tuple[float, ...] = (0.005, 0.01, 0.02, 0.05)
) -> list[dict]:
    """Precision/recall/F1 of the rare-template signal across rarity thresholds.

    Reported for transparency: it shows the default (0.05) is not cherry-picked and that the metric is
    stable across a principled range, rather than hiding behind a single tuned number.
    """
    labels = load_labels(labels_path)
    store_blocks = set(db.distinct_entities(con))
    eval_blocks = store_blocks & set(labels)
    anom = {b for b in eval_blocks if labels[b] == 1}
    out = []
    for sh in shares:
        rare_ids = anomaly.rare_template_ids(con, sh)
        pred = anomaly.predict_anomalous_entities(con, sh) & eval_blocks
        tp = len(pred & anom)
        fp = len(pred - anom)
        fn = len(anom - pred)
        p = tp / (tp + fp) if (tp + fp) else 0.0
        r = tp / (tp + fn) if (tp + fn) else 0.0
        f = (2 * p * r / (p + r)) if (p + r) else 0.0
        out.append(
            {
                "rare_entity_share": sh,
                "rare_templates": len(rare_ids),
                "predicted": len(pred),
                "tp": tp,
                "fp": fp,
                "fn": fn,
                "precision": round(p, 6),
                "recall": round(r, 6),
                "f1": round(f, 6),
            }
        )
    return out


def run_groundedness(summary: dict, con) -> dict:
    """Fraction of cited event/template ids that actually exist in the store (deterministic)."""
    return check_groundedness(summary, con)


def save_results(
    results: dict[str, Any], out_dir: str = "eval/results", stamp: int | None = None
) -> str:
    """Write a JSON result file (timestamped) plus a stable ``latest.json``. Returns the file path."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = stamp if stamp is not None else int(time.time())
    results = {"stamp": stamp, **results}
    path = out / f"eval-{stamp}.json"
    # write_bytes keeps LF newlines on Windows too (the repo normalizes to LF via .gitattributes)
    blob = (json.dumps(results, indent=2) + "\n").encode("utf-8")
    path.write_bytes(blob)
    (out / "latest.json").write_bytes(blob)
    return str(path)


# --------------------------------------------------------------------------- drain3 baseline (v0.2)


def run_drain3_comparison(con, log_path: str) -> dict[str, Any]:
    """Compare the own Drain miner's templates against drain3 on the same input.

    drain3 is an optional dependency; returns a stub result if it is not installed.
    """
    try:
        from drain3 import TemplateMiner as Drain3Miner
        from drain3.template_miner_config import TemplateMinerConfig
    except ImportError:
        return {
            "available": False,
            "note": "drain3 not installed; install with: pip install drain3",
        }

    config = TemplateMinerConfig()
    config.drain_sim_th = 0.4
    config.drain_depth = 4
    d3 = Drain3Miner(config=config)

    lines_read = 0
    with open(log_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if line:
                d3.add_log_message(line)
                lines_read += 1

    d3_clusters = d3.drain.clusters
    d3_count = len(d3_clusters)

    # Own miner stats from the store.
    own_count = db.template_count(con)
    own_templates = con.execute("SELECT template FROM templates ORDER BY template_id").fetchall()
    own_set = {r[0] for r in own_templates}

    d3_set = set()
    for c in d3_clusters:
        d3_set.add(c.get_template())

    # Overlap: how many templates appear in both sets (fuzzy match by exact string).
    overlap = own_set & d3_set

    return {
        "available": True,
        "own_templates": own_count,
        "drain3_templates": d3_count,
        "exact_overlap": len(overlap),
        "own_only": own_count - len(overlap),
        "drain3_only": d3_count - len(overlap),
        "lines_read": lines_read,
    }


# --------------------------------------------------------------------------- LLM-as-judge (v0.2)


# Known HDFS failure modes for calibration (golden cases).
HDFS_GOLDEN_CASES: list[dict[str, Any]] = [
    {
        "cause_keywords": ["replication", "replicate", "replica"],
        "description": "Block replication failure",
        "min_relevance": 3,
    },
    {
        "cause_keywords": ["exception", "error", "serving"],
        "description": "DataNode serving exception",
        "min_relevance": 3,
    },
    {
        "cause_keywords": ["timeout", "timed out", "pending"],
        "description": "Pending replication timeout",
        "min_relevance": 3,
    },
]


def run_hypothesis_quality(
    summary: dict,
    evidence: dict,
    client,
    golden_cases: list[dict] | None = None,
) -> dict[str, Any]:
    """Score hypothesis quality using LLM-as-judge (or deterministic scoring for offline client).

    Returns per-hypothesis scores on relevance/groundedness/specificity (1-5 each) and an aggregate.
    """
    from .ai.llm import OfflineClient

    hypotheses = summary.get("hypotheses", []) or []
    if not hypotheses:
        return {"scores": [], "overall_quality": 0.0, "judge": "none"}

    if isinstance(client, OfflineClient):
        return _offline_judge(hypotheses, evidence, golden_cases or HDFS_GOLDEN_CASES)

    return _llm_judge(hypotheses, evidence, client)


def _offline_judge(
    hypotheses: list[dict],
    evidence: dict,
    golden_cases: list[dict],
) -> dict[str, Any]:
    """Deterministic judge: score hypotheses based on keyword matching against golden cases."""
    scores = []
    for i, h in enumerate(hypotheses):
        cause = (h.get("cause") or "").lower()
        ev_ids = h.get("evidence_event_ids", [])
        tpl_ids = h.get("evidence_template_ids", [])

        # Relevance: does the cause mention any known failure mode?
        relevance = 2
        for gc in golden_cases:
            if any(kw in cause for kw in gc["cause_keywords"]):
                relevance = 4
                break

        # Groundedness: does it cite any ids at all?
        groundedness = 4 if (ev_ids or tpl_ids) else 1

        # Specificity: does it mention a template id or block?
        specificity = 2
        if tpl_ids:
            specificity = 4
        if any(term in cause for term in ("E1", "E2", "blk_", "block")):
            specificity = max(specificity, 3)

        scores.append(
            {
                "hypothesis_index": i,
                "relevance": relevance,
                "groundedness": groundedness,
                "specificity": specificity,
                "rationale": "deterministic scoring (offline judge)",
            }
        )

    per_hyp_avg = [(s["relevance"] + s["groundedness"] + s["specificity"]) / 3 / 5 for s in scores]
    overall = sum(per_hyp_avg) / len(per_hyp_avg) if per_hyp_avg else 0.0

    return {"scores": scores, "overall_quality": round(overall, 6), "judge": "offline"}


def _llm_judge(
    hypotheses: list[dict],
    evidence: dict,
    client,
) -> dict[str, Any]:
    """Use the LLM as a judge to score hypothesis quality against the rubric."""
    from .ai.schemas import HYPOTHESIS_JUDGE_SCHEMA, JUDGE_SYSTEM_PROMPT

    user_msg = (
        "Score each hypothesis below.\n\n"
        "EVIDENCE (context the hypotheses were derived from):\n"
        f"```json\n{json.dumps(evidence, indent=2)}\n```\n\n"
        "HYPOTHESES:\n"
        f"```json\n{json.dumps(hypotheses, indent=2)}\n```"
    )
    messages = [
        {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
        {"role": "user", "content": user_msg},
    ]
    result = client.complete(messages, HYPOTHESIS_JUDGE_SCHEMA)
    result["judge"] = "llm"
    return result
