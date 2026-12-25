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

    # Previously saved temperatures must be ignored by every visibility request.
    config = {"temperature": 0.9, "web_search": True, "google_search": True, "visibility_sampling": {
        "gpt-6-astra": {"temperature": 0, "grounding": False},
        "gemini-3.8-flash": {"temperature": 1.5, "grounding": False},
    }}
    openai = OpenAIAdapter(config=config)
    gemini = GeminiAdapter(config=config)
    client = MagicMock()
    client.__enter__.return_value.post.return_value.status_code = 200
    monkeypatch.setattr(openai, "_client", lambda: client)
    monkeypatch.setattr(gemini, "_post", lambda *args: {})
    router = OpenRouterAdapter(config=config)
    for model, search in [("gpt-6-astra", False), ("gpt-6.2-sol", True), ("gpt-4.1-nano", False),
                          ("gpt-4.1-mini-2025-04-14", True), ("unknown", False)]:
        request = {"prompt": "Test", "model": model}
        body = openai.collect(request).meta["request"]
        assert "temperature" not in body and bool(body.get("tools")) is search
        if search:
            assert body["tools"][0]["type"] == "web_search"
        assert "temperature" not in router._build_body(request)
    for model, search in [("gemini-3.8-flash", False), ("gemini-3.6-flash", True),
                          ("gemini-3.8-flash-tts", False), ("unknown", False)]:
        body = gemini.collect({"prompt": "Test", "model": model}).meta["request"]
        assert "generationConfig" not in body and bool(body["tools"]) is search
    assert openai.config["temperature"] == gemini.config["temperature"] == 0.9
