"""Correlate anomalies into incident clusters: group by shared entities and temporal proximity."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone

from ..store import db


@dataclass
class IncidentCluster:
    cluster_id: str
    signals: list[dict] = field(default_factory=list)
    entity_ids: set[str] = field(default_factory=set)
    template_ids: set[str] = field(default_factory=set)
    time_start: float | None = None
    time_end: float | None = None
    score: float = 0.0

    def to_dict(self) -> dict:
        ts = (
            datetime.fromtimestamp(self.time_start, tz=timezone.utc).isoformat()
            if self.time_start
            else None
        )
        te = (
            datetime.fromtimestamp(self.time_end, tz=timezone.utc).isoformat()
            if self.time_end
            else None
        )
        return {
            "cluster_id": self.cluster_id,
            "signals": self.signals,
            "entity_ids": sorted(self.entity_ids),
            "template_ids": sorted(self.template_ids),
            "time_start": ts,
            "time_end": te,
            "score": round(self.score, 6),
        }


def correlate(
    rare: list[dict],
    spikes: list[dict],
    deviations: list[dict],
    con,
    window_seconds: int = 300,
) -> list[dict]:
    """Group anomalies into incident clusters by entity overlap and temporal proximity.

    The algorithm:
    1. Collect all anomaly signals into a normalized list with entity_ids and event_ids.
    2. Build an entity-to-signal index (anomalies sharing an entity merge into one cluster).
    3. Merge clusters whose event timestamps fall within ``window_seconds`` of each other.
    4. Return clusters sorted by aggregate score.
    """
    # Normalize each signal into a common record with entity_ids.
    records = []
    for r in rare:
        eids = db.entities_touching_templates(con, [r["template_id"]])
        records.append(
            {
                **r,
                "_entity_ids": eids,
                "_event_ids": r.get("event_ids", []),
                "_template_ids": {r["template_id"]},
            }
        )
    for s in spikes:
        records.append(
            {
                **s,
                "_entity_ids": set(),
                "_event_ids": s.get("event_ids", []),
                "_template_ids": set(),
            }
        )
    for d in deviations:
        records.append(
            {
                **d,
                "_entity_ids": {d["entity_id"]},
                "_event_ids": d.get("event_ids", []),
                "_template_ids": set(d.get("template_ids", [])),
            }
        )

    if not records:
        return []

    # Union-find over records.
    parent = list(range(len(records)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # Merge by shared entity.
    entity_to_idx: dict[str, list[int]] = defaultdict(list)
    for i, r in enumerate(records):
        for eid in r["_entity_ids"]:
            entity_to_idx[eid].append(i)
    for indices in entity_to_idx.values():
        for j in range(1, len(indices)):
            union(indices[0], indices[j])

    # Merge by temporal proximity: look up event timestamps and merge overlapping windows.
    all_event_ids = []
    idx_for_event: dict[int, int] = {}
    for i, r in enumerate(records):
        for ev_id in r["_event_ids"]:
            if isinstance(ev_id, int):
                all_event_ids.append(ev_id)
                idx_for_event[ev_id] = i

    timestamps = db.event_timestamps_for_ids(con, all_event_ids)
    ts_by_record: dict[int, list[float]] = defaultdict(list)
    for ev_id, ts_epoch in timestamps:
        if ev_id in idx_for_event and ts_epoch is not None:
            ts_by_record[idx_for_event[ev_id]].append(float(ts_epoch))

    record_ranges: list[tuple[float, float, int]] = []
    for i, tss in ts_by_record.items():
        if tss:
            record_ranges.append((min(tss), max(tss), i))
    record_ranges.sort()

    for j in range(1, len(record_ranges)):
        prev_end = record_ranges[j - 1][1]
        curr_start = record_ranges[j][0]
        if curr_start - prev_end <= window_seconds:
            union(record_ranges[j - 1][2], record_ranges[j][2])

    # Build clusters from connected components.
    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(records)):
        groups[find(i)].append(i)

    clusters = []
    for cid, (_, members) in enumerate(sorted(groups.items()), start=1):
        c = IncidentCluster(cluster_id=f"C{cid}")
        for i in members:
            r = records[i]
            c.signals.append({k: v for k, v in r.items() if not k.startswith("_")})
            c.entity_ids |= r["_entity_ids"]
            c.template_ids |= r["_template_ids"]
            c.score = max(c.score, r.get("score", 0.0))
        # Time range from event timestamps.
        all_ts = []
        for i in members:
            all_ts.extend(ts_by_record.get(i, []))
        if all_ts:
            c.time_start = min(all_ts)
            c.time_end = max(all_ts)
        clusters.append(c)

    clusters.sort(key=lambda c: c.score, reverse=True)
    return [c.to_dict() for c in clusters]
