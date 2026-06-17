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
