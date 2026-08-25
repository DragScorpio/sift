"""Tests for the LLM-as-judge hypothesis scoring and drain3 comparison."""

from __future__ import annotations

from sift import anomaly
from sift.ai.llm import OfflineClient
from sift.ai.summarize import summarize_incident
from sift.evaluation import run_drain3_comparison, run_hypothesis_quality
from sift.store.schema import connect


def test_offline_judge_scores_hypotheses(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        rare = anomaly.rare_templates(con, rare_entity_share=0.3)
        devs = anomaly.baseline_deviation(con, k=1.0, min_events=2)
        predicted = anomaly.predict_anomalous_entities(con, rare_entity_share=0.3)
        result = summarize_incident(con, OfflineClient(), rare, [], len(predicted), devs)
        quality = run_hypothesis_quality(result["summary"], result["evidence"], OfflineClient())
        assert "scores" in quality
        assert "overall_quality" in quality
        assert quality["judge"] == "offline"
        assert len(quality["scores"]) == len(result["summary"]["hypotheses"])
        for s in quality["scores"]:
            assert 1 <= s["relevance"] <= 5
            assert 1 <= s["groundedness"] <= 5
            assert 1 <= s["specificity"] <= 5
    finally:
        con.close()


def test_hypothesis_quality_empty_hypotheses(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        quality = run_hypothesis_quality({"hypotheses": []}, {}, OfflineClient())
        assert quality["overall_quality"] == 0.0
    finally:
        con.close()


def test_drain3_comparison_graceful_without_drain3(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        result = run_drain3_comparison(con, "nonexistent.log")
        # If drain3 is not installed, should return a stub.
        if not result.get("available"):
            assert "note" in result
        else:
            assert "own_templates" in result
    finally:
        con.close()
