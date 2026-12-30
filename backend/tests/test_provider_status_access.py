"""Only the deployment administrator can inspect shared credentials."""
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import Principal, get_principal
from app.api.routes import integrations
from app.core.config import get_settings
from app.models import User


def test_system_settings_require_deployment_admin(monkeypatch):
    app = FastAPI()
    app.include_router(integrations.router)
    app.include_router(integrations.status_router)
    app.dependency_overrides[integrations.system_db] = lambda: MagicMock()
    user = User(role="member")
    principal = Principal(user=user, account_role="admin")
    app.dependency_overrides[get_principal] = lambda: principal
    settings = get_settings()
    monkeypatch.setattr(settings, "shared_cloud", False)
    monkeypatch.setattr(settings, "cloud_client_id", "")
    monkeypatch.setattr(settings, "serpapi_api_key", "test")
    with TestClient(app) as client:
        status = "/integrations/provider-status"
        assert client.get(status).status_code == 403
        for path in ("provider-settings", "providers", "system-connections", "llm-settings", "analyst-options"):
            assert client.get("/integrations/" + path).status_code == 403
        assert client.put("/integrations/configurations", json=[]).status_code == 403
        assert client.put("/integrations/llm-settings", json={"analyst": None, "visibility": []}).status_code == 403
        assert "api_key_configured" not in client.get("/integrations/google/status").json()
        user.role = "admin"
        assert client.get(status).status_code == 200
        principal.account_role = "member"
        assert client.get(status).status_code == 200
        groups = client.get("/integrations/provider-settings").json()
        assert all(set(group) == {"id", "name", "provider_keys"} for group in groups)
        assert {"rss", "SerpApi"} <= {group["id"] for group in groups}
        monkeypatch.setattr(settings, "shared_cloud", True)
        assert client.get(status).status_code == 403
        monkeypatch.setattr(settings, "shared_cloud", False)
        principal.user, principal.is_system = None, True
        assert client.get(status).status_code == 403


def test_pair_status_uses_original_positions_and_invalidates_changed_credentials(monkeypatch, tmp_path):
    from app.adapters.base import HealthResult
    from app.adapters.registry import get_adapter_class

    settings = get_settings()
    monkeypatch.setattr(settings, "artifacts_dir", str(tmp_path))
    monkeypatch.setattr(settings, "shared_cloud", False)
    monkeypatch.setattr(settings, "dataforseo_login", "userA, , userC, userA, userE")
    monkeypatch.setattr(settings, "dataforseo_password", "passA, passB, passC, passA")
    calls = []

    def check(adapter):
        calls.append(adapter.credentials)
        return HealthResult(True, "passC", {"sensitive": "userC"})

    monkeypatch.setattr(get_adapter_class("dataforseo_labs"), "health_check", check)
    app = FastAPI()
    app.include_router(integrations.status_router)
    app.dependency_overrides[integrations.system_db] = lambda: MagicMock()
    user = User(role="member")
    app.dependency_overrides[get_principal] = lambda: Principal(user=user, account_role="admin")
    with TestClient(app) as client:
        path = "/integrations/provider-status"

        def checks():
            report = client.get(path)
            assert "passC" not in report.text and "userC" not in report.text
            rows = next(row["checks"] for row in report.json() if row["id"] == "DataForSEO")
            assert {row.pop("source") for row in rows} == {"environment"}
            return rows

        def run(position):
            return client.post(f"{path}/dataforseo_labs/{position}/test")

        assert run(3).status_code == 403
        user.role = "admin"
        assert checks() == [
            {"position": 1, "status": "untested"},
            {"position": 2, "status": "incomplete", "missing": ["DATAFORSEO_LOGIN"]},
            {"position": 3, "status": "untested"},
            {"position": 4, "status": "duplicate", "duplicate_of": 1},
            {"position": 5, "status": "incomplete", "missing": ["DATAFORSEO_PASSWORD"]},
        ]
        assert run(0).status_code == run(6).status_code == 404
        assert run(2).status_code == run(4).status_code == run(5).status_code == 409
        assert client.post(f"{path}/unknown/1/test").status_code == 404
        assert calls == []
        result = run(3).json()
        assert result["status"] == "passed" and result["elapsed_ms"] >= 0 and result["checked_at"]
        assert checks()[2] == result
        assert calls == [{"login": "userC", "password": "passC"}]
        assert all("passC" not in f.read_text() and "userC" not in f.read_text() for f in tmp_path.rglob("*.json"))
        monkeypatch.setattr(settings, "dataforseo_password", "passA,passB,newPassword,passA")
        assert checks()[2]["status"] == "untested"


def test_check_pins_key_and_sanitizes_errors(monkeypatch, tmp_path):
    import httpx
    from app.adapters.key_rotation import key_rotation
    from app.services import provider_checks

    settings = get_settings()
    monkeypatch.setattr(settings, "artifacts_dir", str(tmp_path))
    monkeypatch.setattr(settings, "gemini_api_key", "first-private,,second-private")
    calls = []

    def send(transport, request):
        calls.append(request.url.params["key"])
        return httpx.Response(429 if len(calls) == 1 else 200, text="first-private")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    result = provider_checks.check_credential("gemini", {}, 1)
    assert calls == ["first-private"]
    assert result["status"] == "failed" and result["http_status"] == 429 and result["reason"] == "quota"
    assert "first-private" not in str(result)
    assert "auth" in key_rotation("gemini_api_key", "first-private")
    assert provider_checks.check_credential("gemini", {}, 3)["status"] == "passed"
    assert calls == ["first-private", "second-private"]
    assert [c["status"] for c in provider_checks.credential_checks("gemini", {})] == ["failed", "passed"]


def test_check_uses_only_operator_endpoint(monkeypatch, tmp_path):
    from app.adapters.registry import get_adapter_class
    from app.services import provider_checks

    settings = get_settings()
    monkeypatch.setattr(settings, "artifacts_dir", str(tmp_path))
    monkeypatch.setattr(settings, "openai_compatible_api_key", "private-key")
    monkeypatch.setattr(settings, "openai_compatible_base_url", "https://operator.example/v1")
    calls = []

    def check(adapter):
        calls.append(adapter.config["base_url"])
        raise RuntimeError("private-key timed out")

    monkeypatch.setattr(get_adapter_class("openai_compatible"), "health_check", check)
    app = FastAPI()
    app.include_router(integrations.status_router)
    app.dependency_overrides[integrations.system_db] = lambda: MagicMock()
    app.dependency_overrides[get_principal] = lambda: Principal(user=User(role="admin"), account_role="member")
    with TestClient(app) as client:
        path = "/integrations/provider-status/openai_compatible/1/test"
        response = client.post(path, json={"base_url": "https://other.example"})
        assert response.json()["reason"] == "timeout" and "private-key" not in response.text
        assert calls == ["https://operator.example/v1"]
        monkeypatch.setattr(settings, "openai_compatible_base_url", "https://changed.example")
        assert next(provider_checks.credential_checks("openai_compatible", {"base_url": "https://changed.example"}))["status"] == "untested"
        monkeypatch.setattr(settings, "openai_compatible_base_url", "")
        assert client.post(path).status_code == 409
        assert len(calls) == 1


def test_dataforseo_checks_application_errors_even_on_http_success(monkeypatch):
    import httpx
    from app.adapters.registry import get_adapter_class

    replies = iter([{"status_code": 40100}, {"tasks": [{"status_code": 40200}]},
                    {"status_code": 20000, "tasks": [{"status_code": 20000, "result": [{"money": {"balance": 5}}]}]}])
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: httpx.Response(200, json=next(replies)))
    adapter = get_adapter_class("dataforseo_labs")(credentials={"login": "user", "password": "test"})
    assert [adapter.health_check().ok for _ in range(3)] == [False, False, True]


def test_saved_settings_can_be_reviewed_and_disabled_without_credentials(monkeypatch):
    from app.models.provider import SystemProvider
    db = MagicMock()
    db.scalars.return_value = ["dataforseo_labs"]
    monkeypatch.setattr(get_settings(), "dataforseo_login", "")
    monkeypatch.setattr(get_settings(), "dataforseo_password", "")
    row = next(g for g in integrations.provider_status(db) if g["id"] == "DataForSEO")
    assert not row["configured"]
    assert row["editable"]["provider_keys"] == ["dataforseo_labs"]
    saved = SystemProvider(provider_key="dataforseo_labs", config={}, is_enabled=True)
    db.get.return_value = saved
    from uuid import uuid4
    integrations.save_configurations([integrations.ConfigurationChange(
        connection_id=uuid4(), provider_key="dataforseo_labs", config={}, is_enabled=False)], db)
    assert saved.is_enabled is False
