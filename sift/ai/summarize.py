"""Grounded, structured incident summarization + the deterministic groundedness check.

The flow: turn the anomaly signals into an *evidence* object whose every id is real (pulled straight from
the store), hand it to the provider-agnostic LLM with a strict JSON schema, then verify mechanically that
the model only cited ids that exist. Groundedness is what keeps the AI honest, and it is measured, not
assumed — a model that invents an event id is caught here and the eval records it.

v0.2: evidence includes signal (c) baseline deviations and incident clusters; the AI may call read-only
tools over the store in a multi-turn loop before producing the final summary.
"""

from __future__ import annotations

import json
from typing import Any

from ..store import db
from .schemas import INCIDENT_SUMMARY_SCHEMA
from .tools import TOOL_SCHEMAS, execute_tool

_SYSTEM = (
    "You are a site-reliability engineer assistant. You are given structured EVIDENCE mined from a log "
    "incident: rare event templates, error-rate spikes, baseline-deviation signals, and incident "
    "clusters. You may call tools to query the event store for additional context before producing "
    "your final summary.\n\n"
    "Hard rules:\n"
    '- Cite ONLY event ids (integers) and template ids (like "E12") that appear in the EVIDENCE block '
    "or that you retrieved via tool calls. Never invent ids.\n"
    "- Order hypotheses most-likely first and set a calibrated confidence in [0,1].\n"
    "- Be concise and specific; tie each hypothesis to the ids that support it."
)

# Maximum tool-call round trips before forcing a final answer.
_MAX_TOOL_ROUNDS = 3


def build_evidence(
    con,
    rare_templates: list[dict],
    error_rate_spikes: list[dict],
    predicted_anomalous_blocks: int,
    baseline_deviations: list[dict] | None = None,
    clusters: list[dict] | None = None,
) -> dict[str, Any]:
    """Assemble the evidence object the model reasons over. All ids here exist in the store."""
    start, end = db.time_range(con)
    evidence: dict[str, Any] = {
        "stats": {
            "events": db.event_count(con),
            "templates": db.template_count(con),
            "blocks": len(db.distinct_entities(con)),
            "predicted_anomalous_blocks": predicted_anomalous_blocks,
            "time_start": str(start) if start else None,
            "time_end": str(end) if end else None,
        },
        "rare_templates": [
            {
                "template_id": r["template_id"],
                "template": r["template"],
                "count": r["count"],
                "entity_count": r["entity_count"],
                "entity_share": r["entity_share"],
                "event_ids": r["event_ids"],
            }
            for r in rare_templates
        ],
        "error_rate_spikes": [
            {
                "window_start": s["window_start"],
                "errors": s["errors"],
                "total": s["total"],
                "error_rate": s["error_rate"],
                "event_ids": s["event_ids"],
            }
            for s in error_rate_spikes
        ],
    }
    if baseline_deviations:
        evidence["baseline_deviations"] = [
            {
                "entity_id": d["entity_id"],
                "jsd": d["jsd"],
                "template_ids": d.get("template_ids", []),
                "event_ids": d.get("event_ids", []),
            }
            for d in baseline_deviations
        ]
    if clusters:
        evidence["incident_clusters"] = [
            {
                "cluster_id": c["cluster_id"],
                "entity_ids": c["entity_ids"],
                "template_ids": c["template_ids"],
                "time_start": c.get("time_start"),
                "time_end": c.get("time_end"),
                "score": c["score"],
                "signal_count": len(c.get("signals", [])),
            }
            for c in clusters
        ]
    return evidence


def build_messages(evidence: dict[str, Any]) -> list[dict[str, str]]:
    """Assemble the system + user prompt, embedding the evidence as a fenced JSON block."""
    user = (
        "Analyze this incident and return the structured summary.\n\n"
        "EVIDENCE:\n```json\n" + json.dumps(evidence, indent=2) + "\n```"
    )
    return [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": user}]


def summarize_incident(
    con,
    client,
    rare_templates: list[dict],
    error_rate_spikes: list[dict],
    predicted_anomalous_blocks: int,
    baseline_deviations: list[dict] | None = None,
    clusters: list[dict] | None = None,
) -> dict[str, Any]:
    """Run the AI layer end-to-end. Returns ``{summary, evidence, groundedness}``."""
    evidence = build_evidence(
        con,
        rare_templates,
        error_rate_spikes,
        predicted_anomalous_blocks,
        baseline_deviations,
        clusters,
    )
    messages = build_messages(evidence)

    # Multi-turn tool-use loop for adapters that support it.
    if hasattr(client, "complete_with_tools"):
        summary = _tool_use_loop(con, client, messages)
    else:
        summary = client.complete(messages, INCIDENT_SUMMARY_SCHEMA)

    grounded = check_groundedness(summary, con)
    return {"summary": summary, "evidence": evidence, "groundedness": grounded}


def _tool_use_loop(con, client, messages: list[dict]) -> dict:
    """Run a multi-turn tool-use conversation, executing tool calls against the store."""
    tools = TOOL_SCHEMAS
    for _ in range(_MAX_TOOL_ROUNDS):
        response = client.complete_with_tools(messages, INCIDENT_SUMMARY_SCHEMA, tools)
        if not isinstance(response, list):
            return response
        # response is a list of tool_use requests.
        tool_results = []
        for call in response:
            result = execute_tool(con, call["name"], call.get("input", {}))
            tool_results.append({"tool_use_id": call.get("id", ""), "result": result})
        messages = client.append_tool_results(messages, response, tool_results)
    # Force a final answer without tools.
    return client.complete(messages, INCIDENT_SUMMARY_SCHEMA)


def _cited_ids(summary: dict) -> tuple[list[int], list[str]]:
    """Pull every event id and template id the model cited out of the summary object."""
    event_ids: list[int] = []
    template_ids: list[str] = []
    for hyp in summary.get("hypotheses", []) or []:
        for eid in hyp.get("evidence_event_ids", []) or []:
            if isinstance(eid, int):
                event_ids.append(eid)
        for tid in hyp.get("evidence_template_ids", []) or []:
            if isinstance(tid, str):
                template_ids.append(tid)
    return event_ids, template_ids


def check_groundedness(summary: dict, con) -> dict[str, Any]:
    """Deterministic groundedness: fraction of cited ids that actually exist in the store.

    Returns counts, the grounded fraction, and the offending ids so a hallucination is visible, not just
    a lower score. ``grounded_fraction`` is 1.0 when nothing was cited (nothing to be wrong), but
    ``total_citations`` then exposes that there was nothing to check.
    """
    event_ids, template_ids = _cited_ids(summary)
    valid_events = db.existing_event_ids(con, event_ids)
    valid_templates = db.existing_template_ids(con, template_ids)

    invalid_event_ids = sorted({e for e in event_ids if e not in valid_events})
    invalid_template_ids = sorted({t for t in template_ids if t not in valid_templates})

    total = len(event_ids) + len(template_ids)
    valid = (len(event_ids) - len(invalid_event_ids)) + (
        len(template_ids) - len(invalid_template_ids)
    )
    fraction = (valid / total) if total else 1.0

    return {
        "total_citations": total,
        "event_ids_cited": len(event_ids),
        "event_ids_valid": len(event_ids) - len(invalid_event_ids),
        "template_ids_cited": len(template_ids),
        "template_ids_valid": len(template_ids) - len(invalid_template_ids),
        "grounded_fraction": round(fraction, 6),
        "invalid_event_ids": invalid_event_ids,
        "invalid_template_ids": invalid_template_ids,
    }
