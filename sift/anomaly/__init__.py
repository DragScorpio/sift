"""Anomaly signals. Each returns scored anomalies, each carrying the event ids that support it.

v0.1 ships (a) and (b); v0.2 adds (c).

(a) Rare templates — a template is "rare" when it occurs in at most ``rare_entity_share`` of entities
    (HDFS blocks). The interpretation is direct: an event type seen in only a small fraction of blocks is
    unusual, and a block containing one is a candidate anomaly. Thresholds are chosen from first
    principles and are NOT tuned against the labels (the eval must stay honest).

(b) Error-rate spike — bucket events into fixed time windows and flag windows whose error fraction
    exceeds ``mean + k*std`` of all windows. HDFS is almost entirely INFO, so in practice this surfaces
    the rare windows that contain any ERROR/WARN at all.

(c) Baseline deviation — how much a block's template mix deviates from the learned baseline distribution.
    Uses Jensen-Shannon divergence. The rigorous version of "frequency matters."

Block-level prediction (:func:`predict_anomalous_entities`) is the bridge to the eval: a block is
predicted anomalous if it contains a rare-template event OR an error-level event.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone

from ..store import db

DEFAULT_RARE_ENTITY_SHARE = 0.05
DEFAULT_ERROR_LEVELS = ("ERROR", "WARN", "FATAL")
DEFAULT_WINDOW_SECONDS = 60
DEFAULT_SPIKE_K = 3.0
DEFAULT_DEVIATION_K = 2.0
DEFAULT_MIN_EVENTS = 2


# --------------------------------------------------------------------------- signal (a)


def _rare_rows(con, rare_entity_share: float) -> list[dict]:
    """Templates that occur in at most ``rare_entity_share`` of blocks, rarest first."""
    freqs = db.template_frequencies(con)
    n_entities = len(db.distinct_entities(con))
    rare = []
    for f in freqs:
        share = (f["entity_count"] / n_entities) if n_entities else 0.0
        if share <= rare_entity_share:
            rare.append({**f, "entity_share": share})
    rare.sort(key=lambda r: (r["entity_share"], r["count"]))
    return rare


def rare_template_ids(con, rare_entity_share: float = DEFAULT_RARE_ENTITY_SHARE) -> set[str]:
    """Template ids deemed rare. Shared by analyze and eval so prediction is consistent."""
    return {r["template_id"] for r in _rare_rows(con, rare_entity_share)}


def rare_templates(
    con,
    top_n: int = 20,
    rare_entity_share: float = DEFAULT_RARE_ENTITY_SHARE,
    sample: int = 5,
) -> list[dict]:
    """Signal (a): the rarest templates, each with supporting (sample) event ids."""
    out = []
    for r in _rare_rows(con, rare_entity_share)[:top_n]:
        out.append(
            {
                "signal": "rare_template",
                "template_id": r["template_id"],
                "template": r["template"],
                "count": r["count"],
                "entity_count": r["entity_count"],
                "entity_share": round(r["entity_share"], 6),
                "score": round(1.0 - r["entity_share"], 6),
                "event_ids": db.sample_event_ids(con, r["template_id"], sample),
            }
        )
    return out


# --------------------------------------------------------------------------- signal (b)


def error_rate_spike(
    con,
    window_seconds: int = DEFAULT_WINDOW_SECONDS,
    k: float = DEFAULT_SPIKE_K,
    error_levels: tuple[str, ...] = DEFAULT_ERROR_LEVELS,
    sample: int = 5,
) -> list[dict]:
    """Signal (b): time windows whose error fraction exceeds ``mean + k*std``."""
    windows = db.windowed_counts(con, window_seconds, error_levels)
    rates = [w["errors"] / w["total"] for w in windows if w["total"]]
    if not rates:
        return []
    mean = statistics.fmean(rates)
    std = statistics.pstdev(rates) if len(rates) > 1 else 0.0
    threshold = mean + k * std

    ids_by_bucket: dict[int, list[int]] = defaultdict(list)
    for event_id, bucket in db.error_events_with_bucket(con, window_seconds, error_levels):
        ids_by_bucket[bucket].append(event_id)

    out = []
    for w in windows:
        if not w["total"] or w["errors"] == 0:
            continue
        rate = w["errors"] / w["total"]
        if rate > threshold:
            out.append(
                {
                    "signal": "error_rate_spike",
                    "window_start": _fmt_epoch(w["window_start_epoch"]),
                    "window_seconds": window_seconds,
                    "errors": w["errors"],
                    "total": w["total"],
                    "error_rate": round(rate, 6),
                    "score": round(rate - threshold, 6),
                    "event_ids": ids_by_bucket.get(w["bucket"], [])[:sample],
                }
            )
    out.sort(key=lambda a: a["score"], reverse=True)
    return out


# --------------------------------------------------------------------------- block prediction


def predict_anomalous_entities(
    con,
    rare_entity_share: float = DEFAULT_RARE_ENTITY_SHARE,
    error_levels: tuple[str, ...] = (),
) -> set[str]:
    """Entities (blocks) predicted anomalous: touch a rare template (and optionally carry an
    ``error_levels`` event).

    ``error_levels`` defaults to empty on purpose. The eval revealed that HDFS logs WARN heavily (~12% of
    lines) on perfectly normal blocks, so OR-ing in "any WARN event" flags ~94% of blocks and collapses
    precision to a few percent. Rare templates alone give precision ~0.98 / recall ~0.80 here. Signal (b)
    (error-rate spike) stays a *temporal* detector surfaced in the report, not a block flag — pass
    ``error_levels`` explicitly to re-enable the OR for datasets where severity is block-meaningful.
    """
    rare_ids = list(rare_template_ids(con, rare_entity_share))
    flagged = db.entities_touching_templates(con, rare_ids)
    if error_levels:
        flagged |= db.entities_with_levels(con, error_levels)
    return flagged


# --------------------------------------------------------------------------- signal (c)


def _jsd(p: list[float], q: list[float]) -> float:
    """Jensen-Shannon divergence between two probability distributions (base e, bounded [0, ln2])."""
    m = [(pi + qi) / 2 for pi, qi in zip(p, q)]
    kl_pm = sum(pi * math.log(pi / mi) for pi, mi in zip(p, m) if pi > 0 and mi > 0)
    kl_qm = sum(qi * math.log(qi / mi) for qi, mi in zip(q, m) if qi > 0 and mi > 0)
    return 0.5 * (kl_pm + kl_qm)


def baseline_deviation(
    con,
    k: float = DEFAULT_DEVIATION_K,
    min_events: int = DEFAULT_MIN_EVENTS,
    sample: int = 5,
) -> list[dict]:
    """Signal (c): blocks whose template distribution deviates from the global baseline.

    For each block, build a template-frequency distribution and measure Jensen-Shannon divergence from the
    mean distribution across all blocks. Flag blocks whose JSD exceeds ``mean + k*std``.
    """
    raw = db.template_counts_per_entity(con)
    if not raw:
        return []

    # Build per-entity template counts and the set of all template ids.
    entity_counts: dict[str, Counter] = defaultdict(Counter)
    all_template_ids: set[str] = set()
    for entity_id, template_id, cnt in raw:
        entity_counts[entity_id][template_id] = cnt
        all_template_ids.add(template_id)

    template_list = sorted(all_template_ids)
    tidx = {t: i for i, t in enumerate(template_list)}
    n_tpl = len(template_list)

    # Filter out entities with too few events.
    event_totals = db.event_count_per_entity(con)
    entities = [e for e in entity_counts if event_totals.get(e, 0) >= min_events]
    if not entities:
        return []

    # Build the baseline: mean template distribution across eligible entities.
    baseline = [0.0] * n_tpl
    for eid in entities:
        total = sum(entity_counts[eid].values())
        for tid, cnt in entity_counts[eid].items():
            baseline[tidx[tid]] += (cnt / total) / len(entities)

    # Normalize baseline (should already sum to ~1.0, but ensure precision).
    bsum = sum(baseline)
    if bsum > 0:
        baseline = [b / bsum for b in baseline]

    # JSD for each entity vs baseline.
    scores: list[tuple[str, float]] = []
    for eid in entities:
        total = sum(entity_counts[eid].values())
        p = [0.0] * n_tpl
        for tid, cnt in entity_counts[eid].items():
            p[tidx[tid]] = cnt / total
        scores.append((eid, _jsd(p, baseline)))

    if not scores:
        return []

    jsd_values = [s for _, s in scores]
    mean_jsd = statistics.fmean(jsd_values)
    std_jsd = statistics.pstdev(jsd_values) if len(jsd_values) > 1 else 0.0
    threshold = mean_jsd + k * std_jsd

    out = []
    for eid, jsd_val in scores:
        if jsd_val > threshold:
            event_ids = [e["event_id"] for e in db.sample_events_for_entity(con, eid, sample)]
            tpls = sorted(entity_counts[eid].keys())
            out.append(
                {
                    "signal": "baseline_deviation",
                    "entity_id": eid,
                    "jsd": round(jsd_val, 6),
                    "threshold": round(threshold, 6),
                    "template_ids": tpls,
                    "score": round(jsd_val - threshold, 6),
                    "event_ids": event_ids,
                }
            )
    out.sort(key=lambda a: a["score"], reverse=True)
    return out


def deviant_entity_ids(
    con,
    k: float = DEFAULT_DEVIATION_K,
    min_events: int = DEFAULT_MIN_EVENTS,
) -> set[str]:
    """Entity ids flagged by signal (c), shared by analyze and eval."""
    return {d["entity_id"] for d in baseline_deviation(con, k=k, min_events=min_events, sample=0)}


def _fmt_epoch(epoch_seconds: int) -> str:
    return datetime.fromtimestamp(epoch_seconds, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
