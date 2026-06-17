"""Tests for the HDFS format adapter: field parsing, timestamps, block ids, unparseable lines."""

from __future__ import annotations

from sift.ingest.hdfs import HDFSAdapter


def test_parses_all_fields():
    line = (
        "081109 203518 143 INFO dfs.DataNode$DataXceiver: "
        "Receiving block blk_-1608999687919862906 src: /10.250.19.102:54106 dest: /10.250.19.102:50010"
    )
    rec = HDFSAdapter().parse_line(line)
    assert rec["parsed"] is True
    assert rec["level"] == "INFO"
    assert rec["entity_id"] == "blk_-1608999687919862906"
    assert rec["content"].startswith("Receiving block")
    assert rec["raw"] == line
    assert (rec["ts"].year, rec["ts"].month, rec["ts"].day) == (2008, 11, 9)
    assert (rec["ts"].hour, rec["ts"].minute, rec["ts"].second) == (20, 35, 18)


def test_error_level_and_block_extracted():
    rec = HDFSAdapter().parse_line(
        "081109 203527 145 ERROR dfs.DataNode: Got exception while serving block blk_4 to x"
    )
    assert rec["level"] == "ERROR"
    assert rec["entity_id"] == "blk_4"


def test_unparseable_line_is_flagged_not_dropped():
    rec = HDFSAdapter().parse_line("this is not an hdfs log line")
    assert rec["parsed"] is False
    assert rec["ts"] is None
    assert rec["content"] == "this is not an hdfs log line"
    assert rec["entity_id"] is None
