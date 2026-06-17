"""Tests for ingestion into the DuckDB store and coverage accounting."""

from __future__ import annotations

from sift.store import db
from sift.store.schema import connect


def test_ingest_populates_events_and_templates(make_store, clean_lines):
    db_path, stats = make_store(clean_lines)
    assert stats.events == len(clean_lines)
    assert stats.lines_read == len(clean_lines)
    assert stats.coverage == 1.0

    con = connect(db_path)
    try:
        assert db.event_count(con) == len(clean_lines)
        assert db.template_count(con) >= 3
        # Every event carries the block it belongs to.
        assert set(db.distinct_entities(con)) == {f"blk_{i}" for i in range(1, 6)}
    finally:
        con.close()


def test_params_align_with_final_templates(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        # The PacketResponder template wildcards the responder number and the block id.
        rows = con.execute(
            "SELECT params FROM events WHERE raw LIKE '%PacketResponder 1 for block blk_1%'"
        ).fetchall()
        assert rows and "blk_1" in rows[0][0]
    finally:
        con.close()


def test_coverage_below_one_with_malformed_line(make_store, clean_lines):
    lines = clean_lines + ["a malformed line with no hdfs structure"]
    db_path, stats = make_store(lines)
    assert stats.lines_read == len(lines)
    assert stats.lines_parsed == len(clean_lines)
    assert 0.0 < stats.coverage < 1.0


def test_reingest_is_deterministic(make_store, clean_lines):
    db1, _ = make_store(clean_lines, name="a")
    db2, _ = make_store(clean_lines, name="b")
    c1, c2 = connect(db1), connect(db2)
    try:
        t1 = c1.execute(
            "SELECT template_id, template FROM templates ORDER BY template_id"
        ).fetchall()
        t2 = c2.execute(
            "SELECT template_id, template FROM templates ORDER BY template_id"
        ).fetchall()
        assert t1 == t2
    finally:
        c1.close()
        c2.close()
