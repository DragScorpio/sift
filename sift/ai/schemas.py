"""JSON schemas for the AI layer's structured output.

Groundedness is enforced downstream: every cited id must exist in the event store. Keeping the schema
strict is what lets us check that mechanically.
"""

from __future__ import annotations

from typing import Any

INCIDENT_SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "Two or three sentences, plain language."},
        "hypotheses": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "cause": {"type": "string"},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "evidence_event_ids": {"type": "array", "items": {"type": "integer"}},
                    "evidence_template_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["cause", "confidence", "evidence_event_ids"],
            },
        },
    },
    "required": ["summary", "hypotheses"],
}

# LLM-as-judge rubric for hypothesis quality scoring (v0.2).
HYPOTHESIS_JUDGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "scores": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "hypothesis_index": {"type": "integer"},
                    "relevance": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 5,
                        "description": "1-5: does the hypothesis address a real failure mode?",
                    },
                    "groundedness": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 5,
                        "description": "1-5: does it cite real, relevant evidence?",
                    },
                    "specificity": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 5,
                        "description": "1-5: is it specific enough to act on?",
                    },
                    "rationale": {"type": "string"},
                },
                "required": [
                    "hypothesis_index",
                    "relevance",
                    "groundedness",
                    "specificity",
                    "rationale",
                ],
            },
        },
        "overall_quality": {
            "type": "number",
            "minimum": 0,
            "maximum": 1,
            "description": "Aggregate quality score (mean of per-hypothesis averages).",
        },
    },
    "required": ["scores", "overall_quality"],
}

JUDGE_SYSTEM_PROMPT = (
    "You are an expert SRE reviewing AI-generated root-cause hypotheses for a log incident. "
    "Score each hypothesis on three axes (1-5 each):\n"
    "- Relevance: does this hypothesis address a plausible failure mode given the evidence?\n"
    "- Groundedness: does it cite real, relevant event/template ids from the evidence?\n"
    "- Specificity: is it specific enough for an engineer to investigate or act on?\n\n"
    "Be critical. A vague or generic hypothesis (e.g. 'something went wrong') scores 1 on specificity. "
    "A hypothesis that cites ids not present in the evidence scores 1 on groundedness."
)
