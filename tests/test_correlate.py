"""Tests for the correlation engine."""

from __future__ import annotations

from sift import anomaly
from sift.correlate import correlate
from sift.store.schema import connect


def test_correlate_groups_related_anomalies(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        rare = anomaly.rare_templates(con, rare_entity_share=0.3)
        spikes = anomaly.error_rate_spike(con, window_seconds=60, k=1.0)
        devs = anomaly.baseline_deviation(con, k=1.0, min_events=2)
        clusters = correlate(rare, spikes, devs, con)
        assert isinstance(clusters, list)
        # With the test data there should be at least one cluster.
        assert len(clusters) >= 1
        for c in clusters:
            assert "cluster_id" in c
            assert "entity_ids" in c
            assert "score" in c
            assert isinstance(c["entity_ids"], list)
    finally:
        con.close()


def test_correlate_empty_input(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        clusters = correlate([], [], [], con)
        assert clusters == []
    finally:
        con.close()


def test_correlate_rare_only(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        rare = anomaly.rare_templates(con, rare_entity_share=0.3)
        clusters = correlate(rare, [], [], con)
        # All rare templates touching the same blocks should merge.
        total_entities = set()
        for c in clusters:
            total_entities.update(c["entity_ids"])
        # At least the blocks with rare templates should appear.
        assert len(total_entities) > 0
    finally:
        con.close()
