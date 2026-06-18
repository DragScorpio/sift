"""Ingestion: one format adapter per dataset/format, yielding normalized records.

``ingest_file`` is the orchestration the CLI calls: stream a log file through an adapter, mine templates
with the own Drain miner, then write events + templates into the DuckDB store. Parameters are extracted
against the FINAL templates (after mining) so every event's params line up with the template stored for
it, which is why events are buffered for the slice before the write.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from ..mining.drain import DrainMiner
from ..store import db
from ..store.schema import connect, reset
from .base import FormatAdapter
from .hdfs import HDFSAdapter

ADAPTERS: dict[str, type] = {"hdfs": HDFSAdapter}


@dataclass
class IngestStats:
    lines_read: int
    lines_parsed: int
    events: int
    templates: int
    coverage: float


def get_adapter(name: str) -> FormatAdapter:
    """Look up a format adapter by name (e.g. ``"hdfs"``)."""
    try:
        return ADAPTERS[name.lower()]()
    except KeyError as exc:  # pragma: no cover - guarded by CLI choices
        raise ValueError(f"Unknown adapter {name!r}; known: {sorted(ADAPTERS)}") from exc


def ingest_file(
    path: str,
    db_path: str = "sift.duckdb",
    adapter: str = "hdfs",
    limit: int | None = None,
    sim_threshold: float = 0.4,
) -> IngestStats:
    """Parse ``path`` into the store at ``db_path``. Returns ingest statistics.

    Re-ingesting resets the store so template ids are deterministic for the same input.
    """
    fmt = get_adapter(adapter)
    miner = DrainMiner(sim_threshold=sim_threshold)

    # Pass A: parse + mine. Buffer the records (a v0.1 slice fits comfortably in memory).
    records: list[dict] = []
    template_id_per_record: list[str] = []
    first_seen: dict[str, object] = {}
    lines_read = 0
    lines_parsed = 0

    for rec in fmt.parse(path):
        lines_read += 1
        if rec.get("parsed", True):
            lines_parsed += 1
        tpl = miner.add_log_line(rec["content"])
        records.append(rec)
        template_id_per_record.append(tpl.template_id)
        if tpl.template_id not in first_seen:
            first_seen[tpl.template_id] = rec["ts"]
        if limit is not None and lines_read >= limit:
            break

    # Pass B: extract params against final templates, build rows.
    event_rows = []
    for event_id, (rec, tid) in enumerate(zip(records, template_id_per_record), start=1):
        tpl = miner.templates[tid]
        params = DrainMiner.extract_params(tpl, rec["content"])
        event_rows.append(
            (
                event_id,
                rec["ts"],
                tid,
                json.dumps(params),
                rec["raw"],
                rec["source"],
                rec["entity_id"],
                rec["level"],
            )
        )

    template_rows = [
        (tid, tpl.template_str, first_seen.get(tid), tpl.count)
        for tid, tpl in miner.templates.items()
    ]

    con = connect(db_path)
    try:
        reset(con)
        db.insert_templates(con, template_rows)
        db.insert_events(con, event_rows)
        coverage = (lines_parsed / lines_read) if lines_read else 0.0
        db.set_meta(con, "lines_read", lines_read)
        db.set_meta(con, "lines_parsed", lines_parsed)
        db.set_meta(con, "source", path)
        db.set_meta(con, "adapter", adapter)
    finally:
        con.close()

    return IngestStats(
        lines_read=lines_read,
        lines_parsed=lines_parsed,
        events=len(event_rows),
        templates=len(template_rows),
        coverage=coverage,
    )
