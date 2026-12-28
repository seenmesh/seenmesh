"""Shared types for AI provider adapters."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit


# Model catalogs also contain audio, embedding and other models without hosted search.
# Share the supported text model IDs with the editor. Unknown IDs omit optional tools.
# https://developers.openai.com/api/docs/guides/tools-web-search
# https://ai.google.dev/gemini-api/docs/google-search#supported-models
SEARCH_MODELS = {
    "openai": (
        "chat-latest", "gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini", "o3", "o4-mini",
        "gpt-5", "gpt-5-mini", "gpt-5-nano", "gpt-5-pro", "gpt-5.1", "gpt-5.2", "gpt-5.2-pro",
        "gpt-5.4", "gpt-5.4-mini", "gpt-5.4-nano", "gpt-5.4-pro", "gpt-5.5", "gpt-5.5-pro",
        "gpt-5.6-sol", "gpt-5.6-luna", "gpt-5.6-terra", "gpt-6-astra", "gpt-6-luna", "gpt-6-sol",
        "gpt-6.1-sol", "gpt-6.1-terra", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.3-astra",
    ),
    "gemini": (
        "gemini-flash-latest", "gemini-flash-lite-latest", "gemini-pro-latest",
        "gemini-2.0-flash", "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro",
        "gemini-3-flash-preview", "gemini-3.1-pro-preview", "gemini-3.1-flash-lite",
        "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.7-flash",
        "gemini-3.8-flash", "gemini-4-carbon", "gemini-4-neon", "gemini-4-helium",
        "gemini-4-hydrogen", "gemini-helium",
    ),
}


def supports_search(provider: str, model: str) -> bool:
    base = re.sub(r"-[0-9]{4}-[0-9]{2}-[0-9]{2}$", "", model)
    return base in SEARCH_MODELS.get(provider, ())


def visibility_search(provider: str, config: dict, model: str, request: dict, field: str) -> bool:
    if not supports_search(provider, model):
        return False
    settings = config.get("visibility_sampling", {}).get(model, {})
    return bool(request.get(field, settings.get("grounding", config[field])))


@dataclass
class Citation:
    url: str
    domain: str
    title: str | None = None


@dataclass
class AIAnswer:
    text: str
    model: str
    model_version: str | None
    grounded: bool
    grounding_type: str
    citations: list[Citation]
    usage: dict[str, Any]
    latency_ms: int
    request_config: dict[str, Any] = field(default_factory=dict)
    raw: Any = None
    search_queries: list[str] = field(default_factory=list)


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ChatTurn:
    """Result of one model call in a tool-calling loop."""
    text: str | None
    tool_calls: list[ToolCall]
    usage: dict[str, Any]
    raw_message: Any  # provider-specific assistant message to append to history


def search_queries_of(provider_key: str, raw: Any) -> list[str]:
    """The web searches a model ran before answering, as the provider reports them.

    Only OpenAI web search and Gemini Google Search expose these. Scraped surfaces return the finished answer.
    """
    found: list[Any] = []
    if not isinstance(raw, dict):
        return []
    if provider_key == "openai":
        for item in raw.get("output") or []:
            action = item.get("action") if isinstance(item, dict) and item.get("type") == "web_search_call" else None
            if isinstance(action, dict):
                found.extend(action.get("queries") or [action.get("query")])
    elif provider_key == "gemini":
        candidate = (raw.get("candidates") or [{}])[0]
        found.extend((candidate.get("groundingMetadata") or {}).get("webSearchQueries") or [])
    out: list[str] = []
    for query in found:
        text = re.sub(r"\s+", " ", query).strip()[:300] if isinstance(query, str) else ""
        if text and text.lower() not in {q.lower() for q in out}:
            out.append(text)
    return out[:20]


def domain_of(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def dedupe_citations(items: list[Citation]) -> list[Citation]:
    seen: set[str] = set()
    out: list[Citation] = []
    for c in items:
        if c.url and c.url not in seen:
            seen.add(c.url)
            out.append(c)
    return out
