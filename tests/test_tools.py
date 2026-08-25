"""Tests for the AI store-query tools."""

from __future__ import annotations

from sift.ai.tools import TOOL_SCHEMAS, execute_tool
from sift.store.schema import connect


def test_tool_schemas_have_required_fields():
    for t in TOOL_SCHEMAS:
        assert "name" in t
        assert "description" in t
        assert "input_schema" in t


def test_count_template_returns_count(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        result = execute_tool(con, "count_template", {"template_id": "E1"})
        assert "count" in result
        assert result["count"] >= 0
    finally:
        con.close()


def test_get_events_returns_events(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        result = execute_tool(con, "get_events", {"entity_id": "blk_1", "limit": 3})
        assert "events" in result
        assert len(result["events"]) <= 3
    finally:
        con.close()


def test_sample_template_events(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        result = execute_tool(con, "sample_template_events", {"template_id": "E1", "limit": 2})
        assert "event_ids" in result
        assert len(result["event_ids"]) <= 2
    finally:
        con.close()


def test_unknown_tool_returns_error(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        result = execute_tool(con, "nonexistent_tool", {})
        assert "error" in result
    finally:
        con.close()
