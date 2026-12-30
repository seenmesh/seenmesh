"""The environment supplies entry 1. Entries saved from System settings follow it and are used together."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.adapters.registry import get_adapter_class
from app.api.deps import Principal, get_principal
from app.api.routes import integrations
from app.core.config import get_settings
from app.models import User
from app.models.provider import SystemCredential
from app.services import providers, system_credentials

SERPAPI = ("SERPAPI_API_KEY",)
DATAFORSEO = ("DATAFORSEO_LOGIN", "DATAFORSEO_PASSWORD")
COMPATIBLE = ("OPENAI_COMPATIBLE_BASE_URL", "OPENAI_COMPATIBLE_API_KEY")


@pytest.fixture
def db(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "shared_cloud", False)
    monkeypatch.setattr(settings, "cloud_client_id", "")
    for name in system_credentials.variables():
        monkeypatch.setattr(settings, name.lower(), "")
    monkeypatch.setattr(settings, "openai_api_key", "from-env, ignored-second")
    # Each test starts as a fresh process would, with only the environment applied.
    monkeypatch.setattr(system_credentials, "_environment", None)
    monkeypatch.setattr(system_credentials, "_applied", {})
    monkeypatch.setattr(system_credentials, "_saved", {})
    monkeypatch.setattr(system_credentials, "_version", None)
    monkeypatch.setattr(providers, "_turns", providers.defaultdict(providers.count))
    # One shared in-memory connection, also used by the route test from the server thread.
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SystemCredential.__table__.create(engine)
    with Session(engine) as session:
        yield session


def test_saved_keys_are_added_and_removed_one_at_a_time(db):
    settings = get_settings()
    system_credentials.change(db, SERPAPI, [{"SERPAPI_API_KEY": " one "}, {"SERPAPI_API_KEY": "two"}], [])
    assert settings.serpapi_api_key == "one,two"
    assert system_credentials.saved_positions(SERPAPI) == {1, 2}
    assert [providers.env_credentials("serpapi_serp")["api_key"] for _ in range(3)] == ["one", "two", "one"]
    stored = db.scalar(select(SystemCredential.encrypted))
    assert stored.startswith("pq2:") and "one" not in stored
    system_credentials.change(db, SERPAPI, [{"SERPAPI_API_KEY": "three"}], [1])
    assert settings.serpapi_api_key == "two,three"
    system_credentials.change(db, SERPAPI, [], [1, 2])
    assert settings.serpapi_api_key == "" and not db.scalar(select(SystemCredential.variable))
    assert system_credentials.saved_positions(SERPAPI) == set()


def test_environment_holds_one_key_that_stays_first_and_cannot_be_removed(db):
    settings, group = get_settings(), ("OPENAI_API_KEY",)
    system_credentials.refresh(db)
    assert settings.openai_api_key == "from-env"  # Only the first value in the environment counts.
    system_credentials.change(db, group, [{"OPENAI_API_KEY": "saved-a"}, {"OPENAI_API_KEY": "saved-b"}], [])
    assert settings.openai_api_key == "from-env,saved-a,saved-b"
    assert system_credentials.saved_positions(group) == {2, 3}
    with pytest.raises(system_credentials.Rejected, match="environment"):
        system_credentials.change(db, group, [], [1])
    with pytest.raises(system_credentials.Rejected, match="already listed"):
        system_credentials.change(db, group, [{"OPENAI_API_KEY": "from-env"}], [])
    system_credentials.change(db, group, [], [2])
    assert settings.openai_api_key == "from-env,saved-b"


def test_pairs_stay_aligned_behind_an_incomplete_environment_pair(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "dataforseo_login", "env-login")
    system_credentials.change(db, DATAFORSEO, [{"DATAFORSEO_LOGIN": "alice", "DATAFORSEO_PASSWORD": "1"},
                                               {"DATAFORSEO_LOGIN": "bob", "DATAFORSEO_PASSWORD": "2"}], [])
    assert [row for _, row in providers.env_credential_slots("dataforseo_labs")] == [
        {"login": "env-login", "password": ""}, {"login": "alice", "password": "1"}, {"login": "bob", "password": "2"}]
    assert [providers.env_credentials("dataforseo_labs") for _ in range(2)] == [
        {"login": "alice", "password": "1"}, {"login": "bob", "password": "2"}]
    assert system_credentials.saved_positions(DATAFORSEO) == {2, 3}
    with pytest.raises(system_credentials.Rejected, match="DATAFORSEO_PASSWORD"):
        system_credentials.change(db, DATAFORSEO, [{"DATAFORSEO_LOGIN": "carol"}], [])


def test_openai_compatible_keys_stay_with_their_endpoints(db, monkeypatch):
    system_credentials.change(db, COMPATIBLE, [
        {"OPENAI_COMPATIBLE_BASE_URL": "https://one.example/v1/", "OPENAI_COMPATIBLE_API_KEY": "key-one"},
        {"OPENAI_COMPATIBLE_BASE_URL": "http://local.example:8000/v1"}], [])
    cls = get_adapter_class("openai_compatible")
    assert providers.deployment_endpoint("openai_compatible") == "https://one.example/v1"
    # Saved settings cannot redirect a key. Each one is sent only to the endpoint it was entered with.
    seen = []
    for _ in range(2):
        adapter = providers.build_connectionless_adapter("openai_compatible", {"base_url": "https://other.example"})
        with adapter._client() as client:
            seen.append((str(client.base_url), client.headers.get("authorization"), client.auth))
    assert seen == [("https://one.example/v1/", "Bearer key-one", None), ("http://local.example:8000/v1/", None, None)]
    assert [c["status"] for c in integrations.provider_checks.credential_checks("openai_compatible", {})] == ["untested"] * 2
    for bad in ("ftp://x.example", "https://user:pass@x.example/v1", "not a url", "https://a.example,https://b.example"):
        with pytest.raises(system_credentials.Rejected):
            system_credentials.change(db, COMPATIBLE, [{"OPENAI_COMPATIBLE_BASE_URL": bad, "OPENAI_COMPATIBLE_API_KEY": "k"}], [])
    with pytest.raises(system_credentials.Rejected, match="OPENAI_COMPATIBLE_BASE_URL"):
        system_credentials.change(db, COMPATIBLE, [{"OPENAI_COMPATIBLE_API_KEY": "key-without-endpoint"}], [])
    system_credentials.change(db, COMPATIBLE, [], [1, 2])
    assert not providers.resolved_credentials(None, cls, None, {})


def test_bad_input_is_rejected_and_nothing_changes(db):
    for group, entry in ((SERPAPI, {"SERPAPI_API_KEY": "a,b"}), (SERPAPI, {"SERPAPI_API_KEY": "a\nb"}),
                         (SERPAPI, {"SERPAPI_API_KEY": "x" * 501}), (SERPAPI, {"SERPAPI_API_KEY": ""}),
                         (SERPAPI, {"SERPAPI_API_KEY": "k", "OPENAI_API_KEY": "k"}),
                         (("APP_SECRET_KEY",), {"APP_SECRET_KEY": "x" * 40}), (("OLLAMA_BASE_URL",), {"OLLAMA_BASE_URL": "http://x"}),
                         ((), {"SERPAPI_API_KEY": "k"}), (("DATAFORSEO_LOGIN",), {"DATAFORSEO_LOGIN": "half-a-pair"})):
        with pytest.raises(system_credentials.Rejected):
            system_credentials.change(db, group, [entry], [])
    with pytest.raises(system_credentials.Rejected, match="up to 20"):
        system_credentials.change(db, SERPAPI, [{"SERPAPI_API_KEY": f"key-{n}"} for n in range(21)], [])
    with pytest.raises(system_credentials.Rejected):
        system_credentials.change(db, SERPAPI, [], [1])
    assert get_settings().serpapi_api_key == "" and not db.scalar(select(SystemCredential.variable))


def test_another_process_follows_changes_and_unreadable_rows_count_as_unset(db, monkeypatch):
    settings = get_settings()
    system_credentials.change(db, SERPAPI, [{"SERPAPI_API_KEY": "key"}], [])
    # A worker starts later with the same environment and reads the table itself.
    monkeypatch.setattr(system_credentials, "_applied", {})
    monkeypatch.setattr(system_credentials, "_version", None)
    monkeypatch.setattr(settings, "serpapi_api_key", "")
    monkeypatch.setattr(system_credentials, "get_engine", lambda: db.get_bind())
    system_credentials.refresh()
    assert settings.serpapi_api_key == "key"
    row = db.get(SystemCredential, "SERPAPI_API_KEY")
    row.encrypted, row.updated_at = "pq2:AAAA", system_credentials.datetime.now(system_credentials.UTC)
    db.commit()
    system_credentials.refresh()
    assert settings.serpapi_api_key == ""


def test_route_is_write_only_and_limited_to_the_deployment_admin(db, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "artifacts_dir", str(tmp_path))
    monkeypatch.setattr(integrations, "provider_settings", lambda db: [])  # Saved provider options are not under test.
    app = FastAPI()
    app.include_router(integrations.status_router)
    app.dependency_overrides[integrations.system_db] = lambda: db
    principal = Principal(user=User(role="member"), account_role="admin")
    app.dependency_overrides[get_principal] = lambda: principal

    def row(client, name):
        report = client.get("/integrations/provider-status")
        assert "secret-" not in report.text
        return next(r for r in report.json() if r["id"] == name)

    with TestClient(app) as client:
        path = "/integrations/credentials"
        add = {"provider_key": "serpapi_ai", "add": [{"SERPAPI_API_KEY": "secret-one"}]}
        assert client.put(path, json=add).status_code == 403
        principal.user.role = "admin"
        saved = client.put(path, json=add)
        assert saved.status_code == 204 and not saved.content
        serpapi = row(client, "SerpApi")
        assert serpapi["configured"] and serpapi["environment"] == serpapi["editable_variables"] == ["SERPAPI_API_KEY"]
        assert serpapi["checks"] == [{"position": 1, "status": "untested", "source": "saved"}]
        assert client.put(path, json={"provider_key": "openai", "add": [{"OPENAI_API_KEY": "secret-two"}]}).status_code == 204
        assert [(c["position"], c["source"]) for c in row(client, "OpenAI")["checks"]] == [(1, "environment"), (2, "saved")]
        assert row(client, "OpenAI")["origins"] == {"OPENAI_API_KEY": ["environment", "saved"]}
        assert serpapi["origins"] == {"SERPAPI_API_KEY": ["saved"]} and row(client, "DataForSEO")["origins"]["DATAFORSEO_LOGIN"] == []
        compatible = row(client, "OpenAI-compatible API")
        assert compatible["paired"] and compatible["editable_variables"] == list(COMPATIBLE) == compatible["environment_variables"]
        assert row(client, "Ollama")["editable_variables"] == ["OLLAMA_API_KEY"]
        for bad in ({"provider_key": "openai", "remove": [1]}, {"provider_key": "unknown", "add": [{"SERPAPI_API_KEY": "k"}]},
                    {"provider_key": "ollama", "add": [{"OLLAMA_BASE_URL": "http://internal"}]},
                    {"provider_key": "serpapi_serp", "add": [{"SERPAPI_API_KEY": "secret-one"}]}):
            assert client.put(path, json=bad).status_code == 400
        assert client.put(path, json={"provider_key": "serpapi_serp", "remove": [1]}).status_code == 204
        serpapi = row(client, "SerpApi")
        assert not serpapi["configured"] and serpapi["environment"] == serpapi["checks"] == []


def test_bing_has_no_installation_key_in_any_edition(db, monkeypatch):
    for cloud in (False, True):
        monkeypatch.setattr(get_settings(), "shared_cloud", cloud)
        assert "BING_API_KEY" not in system_credentials.variables()
        assert not any("bing_webmaster" in group["provider_keys"] for group, _ in integrations._provider_groups())
        with pytest.raises(integrations.HTTPException) as error:
            integrations.save_credentials(integrations.CredentialChange(provider_key="bing_webmaster", add=[{"BING_API_KEY": "k"}]), db)
        assert error.value.status_code == 400
