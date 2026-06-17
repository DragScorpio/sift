"""Eval harness — a first-class deliverable, not an afterthought.

Three measurements for v0.1:
  * template coverage  — fraction of read lines that parsed to a template (adapter + miner working),
  * anomaly precision/recall/F1 — block-level predictions vs HDFS ``anomaly_label.csv`` ground truth,
  * groundedness — fraction of the AI layer's cited ids that exist in the store (deterministic).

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
