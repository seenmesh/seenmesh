"""Vendor grouping and per-connection capabilities — the two things the Integrations page is now built on."""
import pytest

from app.adapters.base import ConfigField
from app.adapters.registry import ADAPTERS, provider_features, providers_with_feature
from app.core.secrets import encrypt_credentials
from app.services.providers import connection_features


class FakeConnection:
    def __init__(self, provider_key, config=None, credentials=None):
        self.provider_key = provider_key
        self.config = config or {}
        self.credentials_encrypted = encrypt_credentials(credentials) if credentials else None


# ------------------------------------------------------------------ vendor grouping
def test_every_provider_names_a_vendor_so_nothing_falls_out_of_the_page():
    missing = [k for k, c in ADAPTERS.items() if not (c.vendor or "").strip()]
    assert missing == []


def test_one_key_one_vendor_row():
    """The complaint this was built for: SerpApi used to appear six times under four category headings."""
    serpapi = [k for k, c in ADAPTERS.items() if c.vendor == "SerpApi"]
    assert len(serpapi) >= 6
    assert len({ADAPTERS[k].category for k in serpapi}) >= 4          # spread across categories
    assert len({ADAPTERS[k].vendor for k in serpapi}) == 1            # but one row


def test_vendors_that_sell_across_categories_are_grouped_not_duplicated():
    from collections import defaultdict
    by_vendor = defaultdict(list)
    for k, c in ADAPTERS.items():
        by_vendor[c.vendor].append(k)
    multi = {v: ks for v, ks in by_vendor.items() if len(ks) > 1}
    assert {"SerpApi", "Google", "DataForSEO", "Ahrefs", "Semrush"} <= set(multi)
    # Fewer vendor rows than adapters is the whole point.
    assert len(by_vendor) < len(ADAPTERS)


def test_the_subclassed_ai_providers_are_their_own_vendors():
    """Perplexity and OpenRouter inherit from the generic OpenAI-compatible adapter but are not that vendor."""
    assert ADAPTERS["perplexity"].vendor == "Perplexity"
    assert ADAPTERS["openrouter"].vendor == "OpenRouter"
    assert "ollama" not in ADAPTERS
    assert ADAPTERS["openai_compatible"].vendor == "OpenAI-compatible API"


def test_describe_carries_what_the_page_groups_and_labels_by():
    d = ADAPTERS["serpapi_bing"].describe()
    assert d["vendor"] == "SerpApi" and d["vendor_url"].startswith("https://")
    assert "rank_tracking" in d["features"]


def test_apify_semrush_is_a_backlink_provider_with_an_optional_env_token():
    d = ADAPTERS["apify_semrush_backlinks"].describe()
    assert d["category"] == "backlinks" and d["vendor"] == "Apify"
    assert {"referring_domains", "backlinks", "profile_totals"} <= set(d["features"])


# ------------------------------------------------------------------ per-connection capability
@pytest.mark.parametrize("key", ["custom_source", "custom_backlinks"])
def test_retired_json_providers_cannot_be_selected(key):
    assert key not in ADAPTERS
    assert not provider_features(key)
    for feature in ("mentions", "referring_domains"):
        assert key not in providers_with_feature(feature)
        assert not connection_features(FakeConnection(key, {"capability": feature}))


def test_a_real_vendors_capabilities_do_not_depend_on_config():
    for key in ("dataforseo_labs", "serpapi_bing", "openai"):
        plain = connection_features(FakeConnection(key))
        odd = connection_features(FakeConnection(key, {"capability": "referring_domains"}))
        assert plain == odd == set(provider_features(key))


def test_an_unknown_provider_key_yields_no_capabilities_rather_than_raising():
    assert connection_features(FakeConnection("deleted_provider")) == set()


def test_show_if_defaults_to_empty_so_existing_adapters_are_unaffected():
    assert ConfigField("x", "X").show_if == {}
    assert all(f.show_if == {} for f in ADAPTERS["serpapi_bing"].config_fields)


@pytest.mark.parametrize("status", [200, 401])
def test_openrouter_checks_the_selected_key_at_its_fixed_endpoint(monkeypatch, status):
    import httpx

    def send(client, request, **kwargs):
        assert str(request.url) == "https://openrouter.ai/api/v1/key"
        assert request.headers["Authorization"] == "Bearer selected"
        return httpx.Response(status, json={"data": {}}, request=request)

    monkeypatch.setattr(httpx.Client, "send", send)
    adapter = ADAPTERS["openrouter"](credentials={"api_key": "selected"}, config={"base_url": "https://other.example"})
    assert adapter.health_check().ok == (status == 200)


def test_claude_uses_anthropic_for_key_checks_and_chat(monkeypatch):
    import httpx

    def send(client, request, **kwargs):
        assert request.url.host == "api.anthropic.com"
        if request.url.path == "/v1/models":
            assert request.headers["x-api-key"] == "selected"
            assert request.headers["anthropic-version"] == "2023-06-01"
            payload = {"data": [{"id": "claude-sonnet-4-6"}]}
        else:
            assert request.url.path == "/v1/chat/completions"
            assert request.headers["Authorization"] == "Bearer selected"
            payload = {"choices": [{"message": {"role": "assistant", "content": "Hello"}}]}
        return httpx.Response(200, json=payload, request=request)

    monkeypatch.setattr(httpx.Client, "send", send)
    adapter = ADAPTERS["claude"](credentials={"api_key": "selected"}, config={"base_url": "https://other.example"})
    assert adapter.health_check().ok
    assert adapter.chat([{"role": "user", "content": "Hi"}]).text == "Hello"
    assert not ADAPTERS["claude"]().health_check().ok
