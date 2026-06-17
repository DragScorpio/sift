"""Tests for the AI layer: the offline client is grounded, and the groundedness check has teeth."""

from __future__ import annotations

from sift import anomaly
from sift.ai.llm import OfflineClient, get_llm_client
from sift.ai.summarize import check_groundedness, summarize_incident
from sift.store.schema import connect


def test_offline_client_produces_grounded_summary(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        rare = anomaly.rare_templates(con, rare_entity_share=0.3)
        predicted = anomaly.predict_anomalous_entities(con, rare_entity_share=0.3)
        result = summarize_incident(con, OfflineClient(), rare, [], len(predicted))

        assert result["summary"]["hypotheses"], "offline client should emit hypotheses"
        g = result["groundedness"]
        assert g["total_citations"] > 0
        assert g["grounded_fraction"] == 1.0
        assert g["invalid_event_ids"] == []
        assert g["invalid_template_ids"] == []
    finally:
        con.close()


def test_groundedness_detects_hallucinated_ids(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        summary = {
            "summary": "fabricated",
            "hypotheses": [
                {
                    "cause": "made up",
                    "confidence": 0.9,
                    "evidence_event_ids": [1, 999999],  # 1 exists, 999999 does not
                    "evidence_template_ids": ["E1", "E999"],  # E1 exists, E999 does not
                }
            ],
        }
        g = check_groundedness(summary, con)
        assert 999999 in g["invalid_event_ids"]
        assert "E999" in g["invalid_template_ids"]
        assert g["grounded_fraction"] == 0.5
        assert g["event_ids_valid"] == 1
        assert g["template_ids_valid"] == 1
    finally:
        con.close()


def test_factory_falls_back_to_offline_without_keys(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("SIFT_LLM_PROVIDER", raising=False)
    client = get_llm_client()
    assert isinstance(client, OfflineClient)
