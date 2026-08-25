"""Provider-agnostic LLM interface.

Rule (initiative-wide): never import a vendor SDK outside its adapter. Choose the backend with the
``SIFT_LLM_PROVIDER`` env var ("anthropic" | "openai" | "offline"); the provider's API key comes from its
usual env var. Structured output is enforced by passing a JSON schema; an adapter must return a dict
conforming to it so the rest of the system stays vendor-neutral.

The default is ``auto``: use Anthropic if ``ANTHROPIC_API_KEY`` is set, else OpenAI if ``OPENAI_API_KEY``
is set, else the deterministic :class:`OfflineClient`. The offline client lets the whole pipeline (and the
groundedness eval) run with no key and no network — it reads the same structured evidence the real models
read and emits a grounded, schema-shaped object. It is a baseline/test double, not a fake provider: when a
key is present, the eval scores the real model.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Callable, Protocol

DEFAULT_CACHE_DIR = "data/.llm_cache"
_EVIDENCE_FENCE = re.compile(r"```json\s*(\{.*?\})\s*```", re.DOTALL)


class LLMClient(Protocol):
    """The only contract the rest of Sift depends on."""

    def complete(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> dict[str, Any]:
        """Return a JSON object conforming to ``schema``. ``messages`` are {role, content} dicts."""
        ...


# --------------------------------------------------------------------------- response cache


def _cache_key(provider: str, model: str, messages: list[dict], schema: dict) -> str:
    blob = json.dumps(
        {"provider": provider, "model": model, "messages": messages, "schema": schema},
        sort_keys=True,
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _cached(
    cache_dir: str | None,
    provider: str,
    model: str,
    messages: list[dict],
    schema: dict,
    call: Callable[[], dict],
) -> dict:
    """Return a cached response if present, else call the model and cache the result."""
    if not cache_dir:
        return call()
    key = _cache_key(provider, model, messages, schema)
    path = Path(cache_dir) / f"{key}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    result = call()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def _split_system(messages: list[dict[str, str]]) -> tuple[str, list[dict[str, str]]]:
    """Anthropic takes ``system`` as a top-level argument, not a message role."""
    system = "\n\n".join(m["content"] for m in messages if m.get("role") == "system")
    rest = [m for m in messages if m.get("role") != "system"]
    return system, rest


# --------------------------------------------------------------------------- adapters

_TOOL_NAME = "emit_incident_summary"


class AnthropicAdapter:
    """Structured output via a forced tool call whose ``input_schema`` is our JSON schema."""

    def __init__(self, model: str = "claude-sonnet-4-6", cache_dir: str | None = DEFAULT_CACHE_DIR):
        self.model = model
        self.cache_dir = cache_dir

    def complete(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> dict[str, Any]:
        def call() -> dict:
            import anthropic  # imported only inside the adapter

            client = anthropic.Anthropic()
            system, convo = _split_system(messages)
            resp = client.messages.create(
                model=self.model,
                max_tokens=2000,
                system=system or anthropic.NOT_GIVEN,
                messages=convo,
                tools=[
                    {
                        "name": _TOOL_NAME,
                        "description": "Emit the grounded incident summary as structured data.",
                        "input_schema": schema,
                    }
                ],
                tool_choice={"type": "tool", "name": _TOOL_NAME},
            )
            for block in resp.content:
                if block.type == "tool_use" and block.name == _TOOL_NAME:
                    return dict(block.input)
            raise RuntimeError("Anthropic response contained no tool_use block")

        return _cached(self.cache_dir, "anthropic", self.model, messages, schema, call)

    def complete_with_tools(
        self, messages: list[dict], schema: dict, tools: list[dict]
    ) -> dict | list[dict]:
        """Multi-turn: return structured output or a list of tool-call requests."""
        import anthropic

        client = anthropic.Anthropic()
        system, convo = _split_system(messages)
        api_tools = [
            {"name": t["name"], "description": t["description"], "input_schema": t["input_schema"]}
            for t in tools
        ]
        api_tools.append(
            {
                "name": _TOOL_NAME,
                "description": "Emit the grounded incident summary as structured data.",
                "input_schema": schema,
            }
        )
        resp = client.messages.create(
            model=self.model,
            max_tokens=4000,
            system=system or anthropic.NOT_GIVEN,
            messages=convo,
            tools=api_tools,
        )
        tool_calls = []
        for block in resp.content:
            if block.type == "tool_use":
                if block.name == _TOOL_NAME:
                    return dict(block.input)
                tool_calls.append({"id": block.id, "name": block.name, "input": dict(block.input)})
        if tool_calls:
            return tool_calls
        raise RuntimeError("Anthropic response contained no tool_use block")

    @staticmethod
    def append_tool_results(
        messages: list[dict], calls: list[dict], results: list[dict]
    ) -> list[dict]:
        """Append assistant tool_use + user tool_result messages for the next turn."""
        import json as _json

        assistant_content = [
            {"type": "tool_use", "id": c["id"], "name": c["name"], "input": c.get("input", {})}
            for c in calls
        ]
        user_content = [
            {
                "type": "tool_result",
                "tool_use_id": r["tool_use_id"],
                "content": _json.dumps(r["result"]),
            }
            for r in results
        ]
        return messages + [
            {"role": "assistant", "content": assistant_content},
            {"role": "user", "content": user_content},
        ]


class OpenAIAdapter:
    """Structured output via the ``json_schema`` response format."""

    def __init__(self, model: str = "gpt-4o", cache_dir: str | None = DEFAULT_CACHE_DIR):
        self.model = model
        self.cache_dir = cache_dir

    def complete(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> dict[str, Any]:
        def call() -> dict:
            import openai  # imported only inside the adapter

            client = openai.OpenAI()
            resp = client.chat.completions.create(
                model=self.model,
                messages=messages,
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "incident_summary", "schema": schema},
                },
            )
            return json.loads(resp.choices[0].message.content)

        return _cached(self.cache_dir, "openai", self.model, messages, schema, call)


class OfflineClient:
    """Deterministic, no-network client. Reads the JSON evidence embedded in the prompt and composes a
    grounded summary from the top rare templates and baseline deviations. Used when no API key is set and
    in tests; by construction every cited id is real, which is exactly what makes it a clean groundedness
    baseline.
    """

    model = "offline-deterministic"

    def complete(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> dict[str, Any]:
        evidence = self._extract_evidence(messages)
        rares = evidence.get("rare_templates", [])[:3]
        spikes = evidence.get("error_rate_spikes", [])
        deviations = evidence.get("baseline_deviations", [])[:2]
        clusters = evidence.get("incident_clusters", [])

        hypotheses = []
        for r in rares:
            ev_ids = list(r.get("event_ids", []))
            hypotheses.append(
                {
                    "cause": (
                        f"Rare event type {r.get('template_id')} "
                        f"(\"{r.get('template', '').strip()}\") appears in only "
                        f"{r.get('entity_share', 0) * 100:.2f}% of blocks, indicating an abnormal code path."
                    ),
                    "confidence": round(float(r.get("score", 0.5)), 3),
                    "evidence_event_ids": ev_ids,
                    "evidence_template_ids": [r.get("template_id")] if r.get("template_id") else [],
                }
            )
        for d in deviations:
            ev_ids = list(d.get("event_ids", []))
            hypotheses.append(
                {
                    "cause": (
                        f"Block {d.get('entity_id')} has an unusual template mix "
                        f"(JSD={d.get('jsd', 0):.4f}), deviating from the baseline distribution."
                    ),
                    "confidence": round(min(0.7, float(d.get("jsd", 0.3))), 3),
                    "evidence_event_ids": ev_ids,
                    "evidence_template_ids": list(d.get("template_ids", [])),
                }
            )

        n_templates = evidence.get("stats", {}).get("templates")
        n_events = evidence.get("stats", {}).get("events")
        n_clusters = len(clusters)
        summary = (
            f"Across {n_events} events and {n_templates} mined templates, "
            f"{len(rares)} rare event type(s), {len(spikes)} error-rate spike window(s), "
            f"and {len(deviations)} baseline-deviation block(s) stand out"
            + (f", grouped into {n_clusters} incident cluster(s)" if n_clusters else "")
            + ". The rare event types concentrate in a small fraction of blocks and are the leading "
            "candidates for the incident's root cause."
        )
        return {"summary": summary, "hypotheses": hypotheses}

    @staticmethod
    def _extract_evidence(messages: list[dict[str, str]]) -> dict:
        """Recover the JSON evidence block embedded in the prompt (the offline client's input)."""
        for m in reversed(messages):
            match = _EVIDENCE_FENCE.search(m.get("content", ""))
            if match:
                try:
                    return json.loads(match.group(1))
                except json.JSONDecodeError:
                    continue
        return {}


# --------------------------------------------------------------------------- factory


def get_llm_client() -> LLMClient:
    """Factory selected by SIFT_LLM_PROVIDER (default: auto-detect from available keys)."""
    provider = os.environ.get("SIFT_LLM_PROVIDER", "auto").lower()
    if provider == "auto":
        if os.environ.get("ANTHROPIC_API_KEY"):
            provider = "anthropic"
        elif os.environ.get("OPENAI_API_KEY"):
            provider = "openai"
        else:
            provider = "offline"
    if provider == "anthropic":
        return AnthropicAdapter()
    if provider == "openai":
        return OpenAIAdapter()
    if provider == "offline":
        return OfflineClient()
    raise ValueError(
        f"Unknown SIFT_LLM_PROVIDER: {provider!r} (expected 'anthropic', 'openai', or 'offline')"
    )
