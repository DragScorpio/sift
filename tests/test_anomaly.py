"""Tests for the anomaly signals and block-level prediction."""

from __future__ import annotations

from sift import anomaly
from sift.store.schema import connect


def test_rare_templates_surface_unusual_events_with_event_ids(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        rare = anomaly.rare_templates(con, rare_entity_share=0.3)
        templates = " ".join(r["template"] for r in rare)
        assert "Reopen" in templates
        assert "timed out" in templates
        assert "Got exception" in templates
        # The common lifecycle templates must NOT be flagged rare.
        assert "Receiving block" not in templates
        for r in rare:
            assert r["event_ids"], "each rare template must carry supporting event ids"
    finally:
        con.close()


def test_error_rate_spike_flags_the_error_window(make_store, spike_lines):
    db_path, _ = make_store(spike_lines)
    con = connect(db_path)
    try:
        spikes = anomaly.error_rate_spike(con, window_seconds=60, k=1.0)
        assert len(spikes) == 1
        assert spikes[0]["errors"] == 1
        assert spikes[0]["event_ids"], "spike must carry the supporting error event id"
    finally:
        con.close()


def test_predicted_blocks_are_rare_template_blocks(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        # Default prediction is rare-template-only: blk_3 (Reopen), blk_4 (exception), blk_5 (timed out).
        predicted = anomaly.predict_anomalous_entities(con, rare_entity_share=0.3)
        assert predicted == {"blk_3", "blk_4", "blk_5"}
    finally:
        con.close()


def test_error_levels_can_be_opted_in_for_prediction(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        # Opting WARN/ERROR back in must never shrink the rare-only prediction (it only adds blocks).
        rare_only = anomaly.predict_anomalous_entities(con, rare_entity_share=0.3)
        with_errors = anomaly.predict_anomalous_entities(
            con, rare_entity_share=0.3, error_levels=("ERROR", "WARN", "FATAL")
        )
        assert rare_only <= with_errors
    finally:
        con.close()


def test_baseline_deviation_is_v0_2():
    import pytest

    with pytest.raises(NotImplementedError):
        anomaly.baseline_deviation(None)
