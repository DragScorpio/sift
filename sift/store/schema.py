"""DuckDB schema for Sift's event store.

The data model is a planner decision (it's what every engine queries), so it's defined here concretely.
Worker: build inserts/queries on top; evolve the schema if needed and note it in the blueprint.

Schema evolution (v0.1, noted in ../../blueprints/01-sift.md Decisions log):
  * ``events.entity_id`` — the adapter-extracted correlation key (HDFS: the ``blk_*`` block id). Generic
    on purpose so other format adapters can set it to a request id, trace id, etc. The anomaly eval
    groups by this key, so it earns a column rather than living inside ``params``.
  * ``events.level`` — log severity (INFO/WARN/ERROR/...). Anomaly signal (b) needs it, and nearly every
    log format carries a severity, so it is generic.
  * ``templates.count`` — final global frequency, a convenience so the rare-template signal does not
    re-aggregate on every call.
  * ``ingest_meta`` — small key/value table recording ingest stats (lines read vs parsed) so template
    coverage is measured over what was actually read, not assumed to be 100%.
"""

from __future__ import annotations

import duckdb

# NOTE: no PRIMARY KEY constraints on the big tables. DuckDB enforces a PK with a per-row ART index that
# makes bulk loads pathologically slow (measured ~175s to load 50k rows WITH a PK vs well under a second
# WITHOUT). Uniqueness is guaranteed by construction here — event_id is a running counter and template_id
# is unique by mining — and DuckDB's columnar scans serve our group-by/filter queries without an index.
# ingest_meta keeps its PK: it is tiny (a handful of rows) and relies on ON CONFLICT for upserts.
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS templates (
    template_id   VARCHAR NOT NULL,
    template      VARCHAR NOT NULL,
    first_seen_ts TIMESTAMP,
    count         BIGINT DEFAULT 0
);

CREATE TABLE IF NOT EXISTS events (
    event_id    BIGINT,
    ts          TIMESTAMP,
    template_id VARCHAR,
    params      VARCHAR,   -- JSON array of extracted parameters
    raw         VARCHAR,
    source      VARCHAR,
    entity_id   VARCHAR,   -- adapter correlation key (HDFS: block id); NULL if none
    level       VARCHAR    -- log severity, upper-cased (INFO/WARN/ERROR/...)
);

CREATE TABLE IF NOT EXISTS ingest_meta (
    key   VARCHAR PRIMARY KEY,
    value VARCHAR
);
"""


def connect(db_path: str = "sift.duckdb") -> "duckdb.DuckDBPyConnection":
    """Open (or create) the store and ensure the schema exists."""
    con = duckdb.connect(db_path)
    con.execute(SCHEMA_SQL)
    return con


def reset(con: "duckdb.DuckDBPyConnection") -> None:
    """Drop and recreate all tables so a re-ingest is deterministic (stable template ids)."""
    con.execute("DROP TABLE IF EXISTS events;")
    con.execute("DROP TABLE IF EXISTS templates;")
    con.execute("DROP TABLE IF EXISTS ingest_meta;")
    con.execute(SCHEMA_SQL)
