"""Anomaly signals. Each returns scored anomalies, each carrying the event ids that support it.

v0.1 ships (a) and (b); (c) lands in v0.2.
"""

from __future__ import annotations


def rare_templates(con, top_n: int = 20):
    """Signal (a): templates that are rare or never-before-seen."""
    raise NotImplementedError


def error_rate_spike(con, window: str = "1 minute"):
    """Signal (b): error-rate spike within a sliding time window."""
    raise NotImplementedError


def baseline_deviation(con):
    """Signal (c, v0.2): template-frequency deviation versus a learned baseline."""
    raise NotImplementedError
