"""Read-only tools the AI layer can call over the event store.

Each tool is a thin wrapper over a DB query. The LLM sees the tool schemas, requests calls, and receives
results in a multi-turn loop. Tools are read-only by design (no writes, no side effects).
"""

from __future__ import annotations

from typing import Any

from ..store import db

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "count_template",
        "description": (
            "Count events of a given template, optionally within a time range "
            "(start/end are epoch seconds)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "template_id": {"type": "string"},
                "start_epoch": {
                    "type": "number",
                    "description": "Optional. Start of range (epoch seconds).",
                },
                "end_epoch": {
                    "type": "number",
                    "description": "Optional. End of range (epoch seconds).",
                },
            },
            "required": ["template_id"],
        },
    },
    {
        "name": "compare_rates",
        "description": (
            "Compare the event count of a template before vs after a pivot timestamp "
            "(within a symmetric window)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "template_id": {"type": "string"},
                "pivot_epoch": {"type": "number"},
                "window_seconds": {"type": "integer", "default": 300},
            },
            "required": ["template_id", "pivot_epoch"],
        },
    },
    {
        "name": "get_events",
        "description": "Retrieve sample events for an entity (block), ordered by time.",
        "input_schema": {
            "type": "object",
            "properties": {
                "entity_id": {"type": "string"},
                "limit": {"type": "integer", "default": 10},
            },
            "required": ["entity_id"],
        },
    },
    {
        "name": "sample_template_events",
        "description": "Retrieve sample event ids for a given template id.",
        "input_schema": {
            "type": "object",
            "properties": {
                "template_id": {"type": "string"},
                "limit": {"type": "integer", "default": 5},
            },
            "required": ["template_id"],
        },
    },
]


def execute_tool(con, name: str, args: dict[str, Any]) -> Any:
    """Dispatch a tool call and return the result as a JSON-serializable value."""
    if name == "count_template":
        tid = args["template_id"]
        s = args.get("start_epoch")
        e = args.get("end_epoch")
        if s is not None and e is not None:
            return {"template_id": tid, "count": db.count_template_in_range(con, tid, s, e)}
        # No time range: count all events.
        rows = db.template_frequencies(con)
        total = sum(r["count"] for r in rows if r["template_id"] == tid)
        return {"template_id": tid, "count": total}

    if name == "compare_rates":
        return db.compare_template_rate(
            con, args["template_id"], args["pivot_epoch"], args.get("window_seconds", 300)
        )

    if name == "get_events":
        events = db.sample_events_for_entity(con, args["entity_id"], args.get("limit", 10))
        for ev in events:
            if ev.get("ts"):
                ev["ts"] = str(ev["ts"])
        return {"entity_id": args["entity_id"], "events": events}

    if name == "sample_template_events":
        return {
            "template_id": args["template_id"],
            "event_ids": db.sample_event_ids(con, args["template_id"], args.get("limit", 5)),
        }

    return {"error": f"unknown tool: {name}"}
