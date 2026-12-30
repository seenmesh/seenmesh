"""Deployment keys are shared, but never forwarded to a tenant-selected URL."""
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.api.routes import integrations
from app.core.config import get_settings
from app.services import providers
from app.adapters.registry import get_adapter_class


@pytest.mark.parametrize("cloud", [False, True])
def test_deployment_keys_rotate_across_accounts_and_ignore_database(monkeypatch, cloud):
    settings = get_settings()
    monkeypatch.setattr(settings, "shared_cloud", cloud)
    monkeypatch.setattr(settings, "serpapi_api_key", " one , , two ,one, ")
    monkeypatch.setattr(providers, "_turns", {("SERPAPI_API_KEY",): iter(range(5))})
    first = providers.build_connectionless_adapter("serpapi_serp", account_id=uuid.uuid4())
    assert first.credentials == {"api_key": "one"}
    rows = integrations.provider_status(MagicMock())
    row, = [r for r in rows if r["id"] == "SerpApi"]
    assert row["configured"] and "serpapi_ai" in row["provider_keys"]
    assert row["environment"] == row["environment_variables"] == ["SERPAPI_API_KEY"]
    assert "one" not in str(row) and "two" not in str(row)
    conn = SimpleNamespace(provider_key="serpapi_ai", account_id=uuid.uuid4(),
                           credentials_encrypted="invalid legacy key", config={"surface": "google_ai_mode"})
    adapter = providers.build_adapter(conn)
    assert adapter.credentials == {"api_key": "two"}
    assert adapter.config["surface"] == "google_ai_mode"
    assert providers.build_adapter(conn).credentials == first.credentials
    monkeypatch.setattr(settings, "serpapi_api_key", " , ")
    assert providers.resolved_credentials(None, get_adapter_class("serpapi_ai"), conn.account_id,
                                          stored={"api_key": "old"}) == {}


def test_destinations_and_account_grants(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "shared_cloud", True)
    monkeypatch.setattr(settings, "bing_api_key", "private")
    assert not providers.env_credentials("bing_webmaster")
    for key, var, url in [("openai", "openai_api_key", "https://api.openai.com/v1"),
                          ("openai_compatible", "openai_compatible_api_key", "https://operator.example/v1")]:
        monkeypatch.setattr(settings, var, "secret")
        monkeypatch.setattr(settings, "openai_compatible_base_url", "https://operator.example/v1/")
        cls = get_adapter_class(key)
        found = providers.resolved_credentials(None, cls, None, {"base_url": url})
        assert found.pop("api_key") == "secret"
        elsewhere = providers.resolved_credentials(None, cls, None, {"base_url": "https://other.example"})
        if key == "openai":
            assert not found and not elsewhere
            continue
        # The key travels with its own endpoint, so a saved address cannot send it anywhere else.
        assert found == {"base_url": "https://operator.example/v1/"} and elsewhere["base_url"] == found["base_url"]
        with providers.build_connectionless_adapter(key, {"base_url": "https://other.example"})._client() as client:
            assert str(client.base_url) == "https://operator.example/v1/"
    assert providers.resolved_credentials(None, get_adapter_class("google_search_console"), None,
                                          stored={"refresh_token": "grant"}) == {"refresh_token": "grant"}


def test_paired_credentials_keep_indices(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "dataforseo_login", "alice, ,bob")
    monkeypatch.setattr(settings, "dataforseo_password", "1,2,3")
    assert [providers.env_credentials("dataforseo_labs") for _ in range(2)] == [
        {"login": "alice", "password": "1"}, {"login": "bob", "password": "3"}]


def test_key_edit_routes_are_gone_and_connections_reject_keys():
    assert not any("credential" in route.path for route in integrations.router.routes if hasattr(route, "path"))
    with pytest.raises(HTTPException, match="deployment"):
        integrations._create_connection(integrations.ConnectionIn(provider_key="openai", credentials={"api_key": "x"}), None)
    with pytest.raises(HTTPException, match="deployment"):
        integrations._update_connection(SimpleNamespace(provider_key="openai", config={}),
                                        integrations.ConnectionUpdate(config={"api_key": "x"}), None)


@pytest.mark.parametrize("query", [True, False])
def test_failover_only_on_429_and_only_once_per_key(monkeypatch, query):
    import httpx
    from app.adapters.key_rotation import key_rotation
    monkeypatch.setattr(get_settings(), "openai_api_key", "a,b,c,a")
    attempts = []

    def send(request):
        attempts.append(request.url.params["key"] if query else request.headers["authorization"].split()[1])
        assert request.content == b"body"
        return httpx.Response(429 if len(attempts) < 3 else 200)

    with httpx.Client(transport=httpx.MockTransport(send), **key_rotation("openai_api_key", "b")) as client:
        kwargs = {"params": {"key": "b"}} if query else {"headers": {"Authorization": "Bearer b"}}
        assert client.post("https://provider.example", content=b"body", **kwargs).status_code == 200
    assert attempts == ["b", "c", "a"]


@pytest.mark.parametrize("cloud", [False, True])
def test_retired_json_provider_is_unavailable_even_with_saved_settings(monkeypatch, cloud):
    monkeypatch.setattr(get_settings(), "shared_cloud", cloud)
    db = MagicMock()
    db.scalars.return_value = ["custom_source", "custom_backlinks"]
    for group in integrations.provider_status(db):
        assert providers.RETIRED_PROVIDERS.isdisjoint(group["provider_keys"])
    for key in providers.RETIRED_PROVIDERS:
        assert key not in providers.ENV_CREDENTIALS
        assert providers.find_connection(db, None, key) is None
        with pytest.raises(HTTPException) as error:
            integrations.test_provider_key(key, 1)
        assert error.value.status_code == 404
