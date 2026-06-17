"""Eval runners. Results are versioned under ``eval/results/`` so regressions are visible across commits.

The eval is a first-class deliverable, not an afterthought. Worker: implement and keep slices small so
LLM cost stays low; cache model responses where possible.
"""

from __future__ import annotations


def run_template_coverage(con) -> dict:
    """Fraction of log lines parsed to a template; optionally compare vs a drain3 baseline."""
    raise NotImplementedError


def run_anomaly_metrics(con, labels_path: str) -> dict:
    """Precision / recall / F1 of detected anomalies vs ground-truth labels."""
    raise NotImplementedError


def run_groundedness(summary: dict, con) -> dict:
    """Fraction of cited event/template ids that actually exist in the store (deterministic)."""
    raise NotImplementedError
