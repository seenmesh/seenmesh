from app.adapters.ai.gemini import GeminiAdapter
from app.adapters.ai.openai import OpenAIAdapter
from app.adapters.ai.openai_compat import PerplexityAdapter
from app.adapters.base import CollectResult


def test_openai_responses_normalize_with_citations():
    raw = {"model": "gpt-4.1-mini-2025-04-14", "usage": {"input_tokens": 10, "output_tokens": 20},
           "output": [{"type": "web_search_call"}, {"type": "message", "content": [{"type": "output_text", "text": "Try Hirelala.",
                      "annotations": [{"type": "url_citation", "url": "https://www.hirelala.com/x", "title": "Hirelala"}]}]}]}
    a = OpenAIAdapter(credentials={"api_key": "k"}).normalize(CollectResult(raw=raw, meta={"latency_ms": 5, "request": {"model": "gpt-4.1-mini", "input": "q"}, "grounded": True}))
    assert a.grounded and a.grounding_type == "web_search" and a.model_version == "gpt-4.1-mini-2025-04-14"
    assert a.citations[0].domain == "hirelala.com" and "input" not in a.request_config


def test_gemini_normalize_grounding():
    raw = {"modelVersion": "gemini-2.5-flash", "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 4},
           "candidates": [{"content": {"parts": [{"text": "Answer"}]}, "groundingMetadata": {"webSearchQueries": ["q"],
                           "groundingChunks": [{"web": {"uri": "https://news.example.org/a", "title": "News"}}]}}]}
    a = GeminiAdapter(credentials={"api_key": "k"}).normalize(CollectResult(raw=raw, meta={"latency_ms": 1, "model": "gemini-2.5-flash", "request": {}}))
    assert a.grounded and a.citations[0].domain == "news.example.org" and a.text == "Answer"


def test_perplexity_always_grounded():
    raw = {"model": "sonar", "choices": [{"message": {"content": "Hi"}}], "citations": ["https://a.com/1", "https://a.com/1"], "usage": {}}
    a = PerplexityAdapter(credentials={"api_key": "k"}).normalize(CollectResult(raw=raw, meta={"latency_ms": 1, "request": {"model": "sonar", "messages": []}}))
    assert a.grounded and a.grounding_type == "provider_search" and len(a.citations) == 1


def test_visibility_requests_use_the_selected_models_settings_only(monkeypatch):
    from unittest.mock import MagicMock
    from app.adapters.ai.openai_compat import OpenRouterAdapter

    config = {"temperature": 0.9, "web_search": True, "google_search": True, "visibility_sampling": {
        "first": {"temperature": 0, "grounding": False},
        "second": {"temperature": 1.5, "grounding": True},
    }}
    openai = OpenAIAdapter(config=config)
    gemini = GeminiAdapter(config=config)
    client = MagicMock()
    client.__enter__.return_value.post.return_value.status_code = 200
    monkeypatch.setattr(openai, "_client", lambda: client)
    monkeypatch.setattr(gemini, "_post", lambda *args: {})
    router = OpenRouterAdapter(config={"visibility_sampling": {"first": {"temperature": 0}}})
    for name, temp, search in [("first", 0, False), ("second", 1.5, True), ("new", 0.9, True), ("first", 0, False)]:
        request = {"prompt": "Test", "model": name}
        body = openai.collect(request).meta["request"]
        assert body["temperature"] == temp and bool(body.get("tools")) is search
        body = gemini.collect(request).meta["request"]
        assert body["generationConfig"]["temperature"] == temp and bool(body["tools"]) is search
        assert router._build_body(request)["temperature"] == (0 if name == "first" else 1)
    assert openai.config["temperature"] == gemini.config["temperature"] == 0.9
