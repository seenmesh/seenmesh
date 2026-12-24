"""Browser sign-in checks, with no database, OAuth or Siteverify traffic."""

import json
from unittest.mock import MagicMock, Mock

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Response
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.api.routes import auth
from app.core import db as core_db, turnstile
from app.core.config import get_settings
from app.core.ratelimit import RateLimiter
from app.identity import routes, security, verification

VALID = {"success": True, "hostname": "cloud.example.com", "action": "cloud_auth"}
FORM = {"csrfmiddlewaretoken": security.csrf("browser"), "cf-turnstile-response": "answer"}
LOGIN = {"email": "someone@example.com", "password": "password"}
SIGNUP = {"full_name": "Example User", "email": LOGIN["email"], "password1": "p", "password2": "p"}


def reply(payload):
    return httpx.Response(200, json=payload, request=httpx.Request("POST", turnstile.SITEVERIFY))


@pytest.fixture
def siteverify(monkeypatch):
    settings = get_settings()
    for key, value in {
        "turnstile_site_key": "public-widget-key",
        "turnstile_secret_key": "private-server-key",
        "public_base_url": "https://cloud.example.com:8443/",
        "google_oauth_client_id": "test-id",
        "google_oauth_client_secret": "test-secret",
        "public_signup_enabled": True,
        "cloud_client_id": "",
    }.items():
        monkeypatch.setattr(settings, key, value)
    post = Mock(return_value=reply(VALID))
    monkeypatch.setattr(httpx, "post", post)
    return post


@pytest.fixture
def db():
    return MagicMock()


@pytest.fixture
def client(monkeypatch, db, siteverify):
    app = FastAPI()
    app.include_router(routes.router)
    app.include_router(auth.identity_router, prefix="/api")
    app.dependency_overrides[routes.database] = lambda: db
    app.dependency_overrides[core_db.get_db] = lambda: db
    monkeypatch.setattr(security, "limiter", RateLimiter(12))
    monkeypatch.setattr(auth, "_login_limiter", RateLimiter(10))
    with TestClient(app, base_url="https://testserver", follow_redirects=False) as browser:
        browser.cookies.set(security.BROWSER, "browser")
        yield browser


def login_config(html):
    return json.loads(html.split('<script id="login-config" type="application/json">')[1].split("</script>")[0])


def test_public_settings_and_action_per_form(client, monkeypatch):
    from app.main import meta

    monkeypatch.setattr(core_db, "session_scope", MagicMock())
    expected = {"siteKey": "public-widget-key", "action": "cloud_auth"}
    assert meta()["turnstile"] == expected
    for path in ("/login", "/signup"):
        html = client.get(path).text
        assert login_config(html)["turnstile"] == expected
        assert "private-server-key" not in html
    prompt = verification.prompt(Request({"type": "http", "headers": []}), LOGIN["email"]).body
    assert b'data-action="cloud_verify"' in prompt and b'data-sitekey="public-widget-key"' in prompt
    assert b"private-server-key" not in prompt
    assert client.get("/login/google/").status_code == 401
    client.app.dependency_overrides[security.signed_in] = lambda: {"id": 1}
    link = client.get("/login/google/").text
    assert 'data-action="cloud_auth"' in link and 'value="/profile"' in link


@pytest.mark.parametrize("missing", ["turnstile_site_key", "turnstile_secret_key"])
def test_partial_configuration_fails_closed(client, monkeypatch, missing, siteverify):
    monkeypatch.setattr(get_settings(), missing, " ")
    assert client.get("/login").status_code == 503
    assert client.post("/login", data={**FORM, **LOGIN}).status_code == 503
    assert client.get("/api/auth/google/login").status_code == 503
    siteverify.assert_not_called()


def test_no_keys_preserves_optional_authentication(client, monkeypatch, siteverify):
    monkeypatch.setattr(get_settings(), "turnstile_site_key", "")
    monkeypatch.setattr(get_settings(), "turnstile_secret_key", "")
    assert login_config(client.get("/login").text)["turnstile"] is None
    assert client.get("/api/auth/google/login").status_code == 302
    assert client.post("/login/google/", data={"csrfmiddlewaretoken": FORM["csrfmiddlewaretoken"]}).status_code == 303
    siteverify.assert_not_called()


@pytest.mark.parametrize("payload", [
    {**VALID, "success": False}, {**VALID, "action": "cloud_verify"},
    {**VALID, "hostname": "other.example.com"}, {"success": True},
])
def test_siteverify_requires_success_host_and_action(siteverify, payload):
    siteverify.return_value = reply(payload)
    with pytest.raises(HTTPException) as exc:
        turnstile.verify("answer")
    assert exc.value.status_code == 403


def test_timeout_and_malformed_responses_fail_closed(siteverify):
    siteverify.side_effect = [httpx.ReadTimeout("offline"), httpx.Response(502, request=httpx.Request("POST", turnstile.SITEVERIFY)),
                              httpx.Response(200, content=b"invalid", request=httpx.Request("POST", turnstile.SITEVERIFY)),
                              reply([]), reply({**VALID, "success": 1}),
                              reply({"success": False, "error-codes": ["invalid-input-secret"]})]
    for _ in range(6):
        with pytest.raises(HTTPException) as exc:
            turnstile.verify("answer")
        assert exc.value.status_code == 503


def test_secret_is_never_rendered_as_site_key(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "turnstile_site_key", "private-server-key")
    response = client.get("/login")
    assert response.status_code == 503 and "private-server-key" not in response.text


@pytest.mark.parametrize("path, fields", [
    ("/login", LOGIN), ("/signup", SIGNUP), ("/login/google/", {"next": "/profile"}),
    ("/login/verify", {"code": "123456"}),
])
def test_directory_rejects_before_processing(client, siteverify, db, path, fields):
    for token in ("", "x" * 2049):
        data = {**FORM, **fields, "cf-turnstile-response": token}
        assert client.post(path, data=data).status_code == 403
    siteverify.assert_not_called()
    siteverify.return_value = reply({**VALID, "success": False})
    assert client.post(path, data={**FORM, **fields}).status_code == 403
    siteverify.assert_called_once_with(turnstile.SITEVERIFY, data={"secret": "private-server-key", "response": "answer"},
                                       timeout=5.0)
    assert not db.mock_calls


def test_csrf_and_throttle_precede_siteverify(client, siteverify, monkeypatch):
    assert client.post("/login", data={**FORM, **LOGIN, "csrfmiddlewaretoken": "wrong"}).status_code == 403
    monkeypatch.setattr(security.limiter, "allow", lambda _ip: False)
    assert client.post("/login", data={**FORM, **LOGIN}).status_code == 429
    siteverify.assert_not_called()


def test_directory_google_and_email_code_use_distinct_actions(client, siteverify, monkeypatch):
    confirm = Mock(return_value=Response(status_code=204))
    monkeypatch.setattr(verification, "confirm", confirm)
    assert client.post("/login/google/", data=FORM).status_code == 303
    data = {**FORM, "code": "123456"}
    assert client.post("/login/verify", data=data).status_code == 403
    confirm.assert_not_called()
    siteverify.return_value = reply({**VALID, "action": "cloud_verify"})
    assert client.post("/login/verify", data=data).status_code == 204
    confirm.assert_called_once()


def test_standalone_signin_signup_and_google_require_verification(client, siteverify, db, monkeypatch):
    signup = {**LOGIN, "full_name": SIGNUP["full_name"], "password_confirmation": LOGIN["password"]}
    for path, body in (("/api/auth/login", LOGIN), ("/api/auth/signup", signup)):
        assert client.post(path, json=body).status_code == 403
    assert client.get("/api/auth/google/login").status_code == 403
    assert client.post("/api/auth/google/login").status_code == 403
    assert not db.mock_calls
    siteverify.assert_not_called()

    monkeypatch.setattr(auth, "verify_login_password", lambda *_: False)
    monkeypatch.setattr(auth, "register_password_account", lambda **_: Response(status_code=201))
    assert client.post("/api/auth/login", json={**LOGIN, "turnstile_token": "answer"}).status_code == 401
    assert client.post("/api/auth/signup", json={**signup, "turnstile_token": "answer"}).status_code == 201
    assert client.post("/api/auth/google/login", data={"cf-turnstile-response": "answer"}).status_code == 302
    assert siteverify.call_count == 3


def test_browser_installation_token_is_checked_after_turnstile(client, db, monkeypatch, siteverify):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_auth_token", "installation-token")
    headers = {"X-Auth-Token": settings.app_auth_token}
    body = {"turnstile_token": "answer"}
    url = "/api/auth/token"
    assert client.post(url, headers=headers, json={}).status_code == 403
    siteverify.assert_not_called()
    assert client.post(url, headers={"X-Auth-Token": "wrong"}, json=body).status_code == 401
    assert client.post(url, json=body).status_code == 401
    result = client.post(url, headers=headers, json=body)
    assert result.status_code == 204 and not result.content and not result.cookies
    monkeypatch.setattr(settings, "app_auth_token", "")
    assert client.post(url, json=body).status_code == 401
    assert siteverify.call_count == 4
    assert not db.mock_calls
