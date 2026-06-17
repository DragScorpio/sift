"""DuckDB schema for Sift's event store.

The data model is a planner decision (it's what every engine queries), so it's defined here concretely.
Worker: build inserts/queries on top; evolve the schema if needed and note it in the blueprint.
"""

from __future__ import annotations

import duckdb

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS templates (
    template_id   VARCHAR PRIMARY KEY,
    template      VARCHAR NOT NULL,
    first_seen_ts TIMESTAMP
);

CREATE TABLE IF NOT EXISTS events (
    event_id    BIGINT PRIMARY KEY,
    ts          TIMESTAMP,
    template_id VARCHAR,
    params      VARCHAR,   -- JSON array of extracted parameters
    raw         VARCHAR,
    source      VARCHAR
);
"""


def connect(db_path: str = "sift.duckdb") -> "duckdb.DuckDBPyConnection":
    """Open (or create) the store and ensure the schema exists."""
    con = duckdb.connect(db_path)
    con.execute(SCHEMA_SQL)
    return con
