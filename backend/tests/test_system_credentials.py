"""Credentials saved from System settings fill in only what the environment leaves empty."""
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.deps import Principal, get_principal
from app.api.routes import integrations
from app.core.config import get_settings
from app.models import User
from app.models.provider import SystemCredential
from app.services import providers, system_credentials


@pytest.fixture
def db(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "shared_cloud", False)
    monkeypatch.setattr(settings, "cloud_client_id", "")
    for name in system_credentials.variables():
        monkeypatch.setattr(settings, name.lower(), "")
    monkeypatch.setattr(settings, "openai_api_key", "from-env")
    # Each test starts as a fresh process would, with only the environment applied.
    monkeypatch.setattr(system_credentials, "_environment", None)
    monkeypatch.setattr(system_credentials, "_applied", {})
    monkeypatch.setattr(system_credentials, "_version", None)
    # One shared in-memory connection, also used by the route test from the server thread.
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SystemCredential.__table__.create(engine)
    with Session(engine) as session:
        yield session


def test_saved_value_is_used_until_the_environment_or_a_removal_replaces_it(db):
    settings = get_settings()
    allowed = system_credentials.variables()
    system_credentials.save(db, {"SERPAPI_API_KEY": " one , two "}, allowed)
    assert settings.serpapi_api_key == "one,two"
    assert system_credentials.saved_in_use("SERPAPI_API_KEY")
    assert providers.env_credentials("serpapi_serp", rotate=False) == {"api_key": "one"}
    stored = db.scalar(select(SystemCredential.encrypted))
    assert stored.startswith("pq2:") and "one" not in stored
    system_credentials.save(db, {"SERPAPI_API_KEY": ""}, allowed)
    assert settings.serpapi_api_key == "" and not db.scalar(select(SystemCredential.variable))
    assert not system_credentials.saved_in_use("SERPAPI_API_KEY")


def test_environment_takes_priority_and_cannot_be_replaced_here(db):
    allowed = system_credentials.variables()
    with pytest.raises(system_credentials.Locked, match="OPENAI_API_KEY"):
        system_credentials.save(db, {"OPENAI_API_KEY": "from-ui"}, allowed)
    # A value saved before the deployment set the variable stays dormant.
    db.add(SystemCredential(variable="OPENAI_API_KEY", encrypted=system_credentials.encrypt_credentials({"value": "old"}),
                            updated_at=system_credentials.datetime.now(system_credentials.UTC)))
    db.commit()
    system_credentials.refresh(db)
    assert get_settings().openai_api_key == "from-env"
    assert system_credentials.from_environment("OPENAI_API_KEY") and not system_credentials.saved_in_use("OPENAI_API_KEY")
    system_credentials.save(db, {"OPENAI_API_KEY": ""}, allowed)
    assert not db.scalar(select(SystemCredential.variable))


def test_pairs_keep_their_positions_and_bad_input_is_rejected(db):
    allowed = system_credentials.variables()
    system_credentials.save(db, {"DATAFORSEO_LOGIN": "alice, ,bob", "DATAFORSEO_PASSWORD": "1,2,3"}, allowed)
    assert [providers.env_credentials("dataforseo_labs") for _ in range(2)] == [
        {"login": "alice", "password": "1"}, {"login": "bob", "password": "3"}]
    for values in ({"APP_SECRET_KEY": "x" * 40}, {"OLLAMA_BASE_URL": "http://internal"}, {"SERPAPI_API_KEY": "a\nb"},
                   {"SERPAPI_API_KEY": "x" * 4001}):
        with pytest.raises(system_credentials.Rejected):
            system_credentials.save(db, values, allowed)
    with pytest.raises(system_credentials.Rejected):
        system_credentials.save(db, {"SERPAPI_API_KEY": "key"}, allowed - {"SERPAPI_API_KEY"})
    assert get_settings().serpapi_api_key == ""


def test_another_process_follows_changes_and_unreadable_rows_count_as_unset(db, monkeypatch):
    settings = get_settings()
    system_credentials.save(db, {"SERPAPI_API_KEY": "key"}, system_credentials.variables())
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
    with TestClient(app) as client:
        path = "/integrations/credentials"
        assert client.put(path, json={"values": {"SERPAPI_API_KEY": "secret-one"}}).status_code == 403
        principal.user.role = "admin"
        saved = client.put(path, json={"values": {"SERPAPI_API_KEY": "secret-one"}})
        assert saved.status_code == 204 and not saved.content
        report = client.get("/integrations/provider-status")
        row, = [r for r in report.json() if r["id"] == "SerpApi"]
        assert row["configured"] and row["saved"] == row["environment"] == row["editable_variables"] == ["SERPAPI_API_KEY"]
        assert [check["status"] for check in row["checks"]] == ["untested"] and "secret-one" not in report.text
        openai, = [r for r in report.json() if r["id"] == "OpenAI"]
        assert openai["environment"] == ["OPENAI_API_KEY"] and openai["saved"] == []
        compatible, = [r for r in report.json() if "OPENAI_COMPATIBLE_BASE_URL" in r["environment_variables"]]
        assert compatible["editable_variables"] == ["OPENAI_COMPATIBLE_API_KEY"]
        assert client.put(path, json={"values": {"OPENAI_API_KEY": "other"}}).status_code == 409
        assert client.put(path, json={"values": {"OPENAI_COMPATIBLE_BASE_URL": "http://x"}}).status_code == 400
        assert client.put(path, json={"values": {"SERPAPI_API_KEY": ""}}).status_code == 204
        row, = [r for r in client.get("/integrations/provider-status").json() if r["id"] == "SerpApi"]
        assert not row["configured"] and row["saved"] == row["environment"] == []


def test_cloud_hides_the_operator_bing_key(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "shared_cloud", True)
    allowed = {name for group, _ in integrations._provider_groups() for name in group["editable_variables"]}
    assert "BING_API_KEY" not in allowed and "SERPAPI_API_KEY" in allowed
    monkeypatch.setattr(integrations, "system_credentials", MagicMock(Rejected=system_credentials.Rejected))
    integrations.save_credentials(integrations.CredentialChange(values={"SERPAPI_API_KEY": "k"}), db)
    assert integrations.system_credentials.save.call_args.args[2] == allowed
