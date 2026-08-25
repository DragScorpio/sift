"""Write and read helpers over the DuckDB event store.

Everything the anomaly, AI, and eval layers need to touch the store goes through here, so the SQL lives
in one place and the rest of the system speaks in plain Python dicts/rows.
"""

from __future__ import annotations

import csv
import json
import os
import tempfile
from typing import Any, Iterable

import duckdb

Connection = "duckdb.DuckDBPyConnection"
_TS_FORMAT = "%Y-%m-%d %H:%M:%S"


# --------------------------------------------------------------------------- writes


def _bulk_load_csv(
    con: duckdb.DuckDBPyConnection, table: str, columns: list[str], rows: list[tuple]
) -> int:
    """Bulk-load rows via a temp CSV + DuckDB ``COPY``.

    Row-at-a-time binding (``executemany`` / chunked multi-row ``VALUES``) crawls in DuckDB — measured
    well over a minute for ~250k rows, and ~175s with a PRIMARY KEY. DuckDB's parallel CSV reader does the
    same load in about a second, so ingestion stages the rows to a temporary CSV and ``COPY``s them in.
    ``None`` becomes the CSV null token; timestamps round-trip through ``str(datetime)``.
    """
    if not rows:
        return 0
    fd, path = tempfile.mkstemp(suffix=".csv", prefix=f"sift_{table}_")
    os.close(fd)
    try:
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            for row in rows:
                writer.writerow(["" if v is None else v for v in row])
        collist = ", ".join(columns)
        con.execute(
            f"COPY {table} ({collist}) FROM '{path.replace(os.sep, '/')}' "
            f"(FORMAT csv, HEADER false, NULLSTR '', TIMESTAMPFORMAT '{_TS_FORMAT}')"
        )
    finally:
        os.remove(path)
    return len(rows)


def insert_templates(con: duckdb.DuckDBPyConnection, rows: Iterable[tuple]) -> int:
    """Insert template rows: ``(template_id, template, first_seen_ts, count)``."""
    return _bulk_load_csv(
        con, "templates", ["template_id", "template", "first_seen_ts", "count"], list(rows)
    )


def insert_events(con: duckdb.DuckDBPyConnection, rows: Iterable[tuple]) -> int:
    """Insert event rows: ``(event_id, ts, template_id, params, raw, source, entity_id, level)``."""
    return _bulk_load_csv(
        con,
        "events",
        ["event_id", "ts", "template_id", "params", "raw", "source", "entity_id", "level"],
        list(rows),
    )


def set_meta(con: duckdb.DuckDBPyConnection, key: str, value: Any) -> None:
    con.execute(
        "INSERT INTO ingest_meta (key, value) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        [key, str(value)],
    )


def get_meta(con: duckdb.DuckDBPyConnection, key: str, default: str | None = None) -> str | None:
    row = con.execute("SELECT value FROM ingest_meta WHERE key = ?", [key]).fetchone()
    return row[0] if row else default


# --------------------------------------------------------------------------- reads


def event_count(con: duckdb.DuckDBPyConnection) -> int:
    return con.execute("SELECT COUNT(*) FROM events").fetchone()[0]


def template_count(con: duckdb.DuckDBPyConnection) -> int:
    return con.execute("SELECT COUNT(*) FROM templates").fetchone()[0]


def time_range(con: duckdb.DuckDBPyConnection) -> tuple:
    return con.execute("SELECT MIN(ts), MAX(ts) FROM events").fetchone()


def template_frequencies(con: duckdb.DuckDBPyConnection) -> list[dict]:
    """Every template with its event count and the number of distinct entities it touches."""
    rows = con.execute("""
        SELECT e.template_id,
               t.template,
               COUNT(*)                       AS count,
               COUNT(DISTINCT e.entity_id)    AS entity_count
        FROM events e
        JOIN templates t USING (template_id)
        GROUP BY e.template_id, t.template
        ORDER BY count ASC
        """).fetchall()
    return [
        {"template_id": r[0], "template": r[1], "count": r[2], "entity_count": r[3]} for r in rows
    ]


def sample_event_ids(con: duckdb.DuckDBPyConnection, template_id: str, limit: int = 5) -> list[int]:
    """A few example event ids for a template, used as supporting evidence in the report."""
    rows = con.execute(
        "SELECT event_id FROM events WHERE template_id = ? ORDER BY event_id LIMIT ?",
        [template_id, limit],
    ).fetchall()
    return [r[0] for r in rows]


def events_by_ids(con: duckdb.DuckDBPyConnection, ids: list[int]) -> list[dict]:
    if not ids:
        return []
    placeholders = ", ".join("?" for _ in ids)
    rows = con.execute(
        f"SELECT event_id, ts, template_id, params, raw, source, entity_id, level "
        f"FROM events WHERE event_id IN ({placeholders}) ORDER BY event_id",
        ids,
    ).fetchall()
    return [_event_row_to_dict(r) for r in rows]


def existing_event_ids(con: duckdb.DuckDBPyConnection, ids: list[int]) -> set[int]:
    """Return the subset of ``ids`` that actually exist (used by the groundedness check)."""
    if not ids:
        return set()
    placeholders = ", ".join("?" for _ in ids)
    rows = con.execute(
        f"SELECT event_id FROM events WHERE event_id IN ({placeholders})", ids
    ).fetchall()
    return {r[0] for r in rows}


def existing_template_ids(con: duckdb.DuckDBPyConnection, ids: list[str]) -> set[str]:
    """Subset of ``ids`` that actually exist — the template side of the groundedness check."""
    if not ids:
        return set()
    placeholders = ", ".join("?" for _ in ids)
    rows = con.execute(
        f"SELECT template_id FROM templates WHERE template_id IN ({placeholders})", ids
    ).fetchall()
    return {r[0] for r in rows}


def error_events(
    con: duckdb.DuckDBPyConnection, levels: tuple[str, ...] = ("ERROR", "WARN", "FATAL")
) -> list[dict]:
    """All events at error-ish severity (ERROR/WARN/FATAL by default), oldest first."""
    placeholders = ", ".join("?" for _ in levels)
    rows = con.execute(
        f"SELECT event_id, ts, template_id, params, raw, source, entity_id, level "
        f"FROM events WHERE level IN ({placeholders}) ORDER BY ts, event_id",
        list(levels),
    ).fetchall()
    return [_event_row_to_dict(r) for r in rows]


def windowed_counts(
    con: duckdb.DuckDBPyConnection,
    window_seconds: int,
    error_levels: tuple[str, ...] = ("ERROR", "WARN", "FATAL"),
) -> list[dict]:
    """Bucket events into fixed time windows and count total + error events per window."""
    placeholders = ", ".join("?" for _ in error_levels)
    rows = con.execute(
        f"""
        SELECT
            CAST(FLOOR(epoch(ts) / ?) AS BIGINT)          AS bucket,
            COUNT(*)                                      AS total,
            SUM(CASE WHEN level IN ({placeholders}) THEN 1 ELSE 0 END) AS errors
        FROM events
        WHERE ts IS NOT NULL
        GROUP BY bucket
        ORDER BY bucket
        """,
        [window_seconds, *error_levels],
    ).fetchall()
    return [
        {"bucket": r[0], "window_start_epoch": r[0] * window_seconds, "total": r[1], "errors": r[2]}
        for r in rows
    ]


def error_events_with_bucket(
    con: duckdb.DuckDBPyConnection,
    window_seconds: int,
    levels: tuple[str, ...] = ("ERROR", "WARN", "FATAL"),
) -> list[tuple[int, int]]:
    """``(event_id, bucket)`` for every error-level event, bucketed with the same ``epoch()//window``
    arithmetic as :func:`windowed_counts` so the two agree on window membership."""
    placeholders = ", ".join("?" for _ in levels)
    rows = con.execute(
        f"""
        SELECT event_id, CAST(FLOOR(epoch(ts) / ?) AS BIGINT) AS bucket
        FROM events
        WHERE ts IS NOT NULL AND level IN ({placeholders})
        ORDER BY event_id
        """,
        [window_seconds, *levels],
    ).fetchall()
    return [(r[0], r[1]) for r in rows]


def distinct_entities(con: duckdb.DuckDBPyConnection) -> list[str]:
    rows = con.execute(
        "SELECT DISTINCT entity_id FROM events WHERE entity_id IS NOT NULL"
    ).fetchall()
    return [r[0] for r in rows]


def entities_touching_templates(
    con: duckdb.DuckDBPyConnection, template_ids: list[str]
) -> set[str]:
    """Entities (blocks) that have at least one event in any of ``template_ids``."""
    if not template_ids:
        return set()
    placeholders = ", ".join("?" for _ in template_ids)
    rows = con.execute(
        f"SELECT DISTINCT entity_id FROM events "
        f"WHERE entity_id IS NOT NULL AND template_id IN ({placeholders})",
        template_ids,
    ).fetchall()
    return {r[0] for r in rows}


def entities_with_levels(
    con: duckdb.DuckDBPyConnection, levels: tuple[str, ...] = ("ERROR", "WARN", "FATAL")
) -> set[str]:
    """Blocks that carry at least one event at any of the given severities."""
    placeholders = ", ".join("?" for _ in levels)
    rows = con.execute(
        f"SELECT DISTINCT entity_id FROM events "
        f"WHERE entity_id IS NOT NULL AND level IN ({placeholders})",
        list(levels),
    ).fetchall()
    return {r[0] for r in rows}


def template_counts_per_entity(con: duckdb.DuckDBPyConnection) -> list[tuple]:
    """``(entity_id, template_id, count)`` for every entity/template pair."""
    rows = con.execute(
        "SELECT entity_id, template_id, COUNT(*) AS cnt "
        "FROM events WHERE entity_id IS NOT NULL "
        "GROUP BY entity_id, template_id ORDER BY entity_id, template_id"
    ).fetchall()
    return [(r[0], r[1], r[2]) for r in rows]


def event_count_per_entity(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Total event count per entity."""
    rows = con.execute(
        "SELECT entity_id, COUNT(*) FROM events " "WHERE entity_id IS NOT NULL GROUP BY entity_id"
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def event_timestamps_for_ids(con: duckdb.DuckDBPyConnection, ids: list[int]) -> list[tuple]:
    """``(event_id, ts_epoch)`` for the given event ids."""
    if not ids:
        return []
    placeholders = ", ".join("?" for _ in ids)
    rows = con.execute(
        f"SELECT event_id, epoch(ts) FROM events WHERE event_id IN ({placeholders}) ORDER BY ts",
        ids,
    ).fetchall()
    return [(r[0], r[1]) for r in rows]


def count_template_in_range(
    con: duckdb.DuckDBPyConnection, template_id: str, start_epoch: float, end_epoch: float
) -> int:
    """Count events of ``template_id`` in a time range (inclusive)."""
    row = con.execute(
        "SELECT COUNT(*) FROM events "
        "WHERE template_id = ? AND epoch(ts) >= ? AND epoch(ts) <= ?",
        [template_id, start_epoch, end_epoch],
    ).fetchone()
    return row[0] if row else 0


def compare_template_rate(
    con: duckdb.DuckDBPyConnection, template_id: str, pivot_epoch: float, window_seconds: int = 300
) -> dict:
    """Count events of ``template_id`` before vs after ``pivot_epoch`` (within ``window_seconds``)."""
    before = count_template_in_range(con, template_id, pivot_epoch - window_seconds, pivot_epoch)
    after = count_template_in_range(con, template_id, pivot_epoch, pivot_epoch + window_seconds)
    return {
        "template_id": template_id,
        "before": before,
        "after": after,
        "window_seconds": window_seconds,
    }


def sample_events_for_entity(
    con: duckdb.DuckDBPyConnection, entity_id: str, limit: int = 10
) -> list[dict]:
    """Sample events for a given entity, ordered by time."""
    rows = con.execute(
        "SELECT event_id, ts, template_id, params, raw, source, entity_id, level "
        "FROM events WHERE entity_id = ? ORDER BY ts LIMIT ?",
        [entity_id, limit],
    ).fetchall()
    return [_event_row_to_dict(r) for r in rows]


def _event_row_to_dict(r: tuple) -> dict:
    return {
        "event_id": r[0],
        "ts": r[1],
        "template_id": r[2],
        "params": json.loads(r[3]) if r[3] else [],
        "raw": r[4],
        "source": r[5],
        "entity_id": r[6],
        "level": r[7],
    }
