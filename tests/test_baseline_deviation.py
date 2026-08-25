"""Tests for signal (c): baseline deviation."""

from __future__ import annotations

from sift import anomaly
from sift.store.schema import connect


def test_baseline_deviation_flags_unusual_blocks(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        # Small fixture: all JSD values are close. Use k=0 so any above-mean block is flagged.
        devs = anomaly.baseline_deviation(con, k=0.0, min_events=2)
        dev_entities = {d["entity_id"] for d in devs}
        # Blocks with 3 events (extra unique templates) deviate more than blocks with 2.
        assert len(devs) > 0
        for d in devs:
            assert d["jsd"] > d["threshold"]
            assert d["event_ids"], "each deviation must carry supporting event ids"
            assert d["template_ids"], "each deviation must list its templates"
    finally:
        con.close()


def test_baseline_deviation_empty_store(tmp_path):
    db_path = str(tmp_path / "empty.duckdb")
    con = connect(db_path)
    try:
        devs = anomaly.baseline_deviation(con)
        assert devs == []
    finally:
        con.close()


def test_deviant_entity_ids_returns_set(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        ids = anomaly.deviant_entity_ids(con, k=0.0, min_events=2)
        assert isinstance(ids, set)
        devs = anomaly.baseline_deviation(con, k=0.0, min_events=2)
        assert ids == {d["entity_id"] for d in devs}
    finally:
        con.close()


def test_jsd_is_bounded():
    """JSD should be in [0, ln(2)] for any two distributions."""
    import math

    # Identical distributions -> JSD = 0.
    assert anomaly._jsd([0.5, 0.5], [0.5, 0.5]) == 0.0
    # Maximally different -> JSD = ln(2).
    jsd = anomaly._jsd([1.0, 0.0], [0.0, 1.0])
    assert abs(jsd - math.log(2)) < 1e-10
