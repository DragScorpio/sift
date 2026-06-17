"""Provider-agnostic LLM interface.

Rule (initiative-wide): never import a vendor SDK outside its adapter. Choose the backend with the
``SIFT_LLM_PROVIDER`` env var ("anthropic" | "openai"); the provider's API key comes from its usual env
var. Structured output is enforced by passing a JSON schema; an adapter must return a dict conforming to
it so the rest of the system stays vendor-neutral.
"""

from __future__ import annotations

import os
from typing import Any, Protocol


class LLMClient(Protocol):
    """The only contract the rest of Sift depends on."""

    def complete(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> dict[str, Any]:
        """Return a JSON object conforming to ``schema``. ``messages`` are {role, content} dicts."""
        ...


class AnthropicAdapter:
    """Worker: implement ``complete`` using the anthropic SDK with tool/structured output."""

    def __init__(self, model: str = "claude-sonnet-4-6") -> None:
        self.model = model

    def complete(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class OpenAIAdapter:
    """Worker: implement ``complete`` using the openai SDK with response_format / function calling."""

    def __init__(self, model: str = "gpt-4o") -> None:
        self.model = model

    def complete(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


def get_llm_client() -> LLMClient:
    """Factory selected by SIFT_LLM_PROVIDER (default: anthropic)."""
    provider = os.environ.get("SIFT_LLM_PROVIDER", "anthropic").lower()
    if provider == "anthropic":
        return AnthropicAdapter()
    if provider == "openai":
        return OpenAIAdapter()
    raise ValueError(f"Unknown SIFT_LLM_PROVIDER: {provider!r} (expected 'anthropic' or 'openai')")
