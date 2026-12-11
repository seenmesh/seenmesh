"""Exercise standalone registration, personal account creation, and explicit Google verification."""
import os
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters import google_auth
from app.api.router import api_router
from app.core.config import get_settings
from app.core.db import get_engine, session_scope
from app.core.security import pkce_challenge
from app.models import Base, GoogleLoginState

pytestmark = pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="requires PostgreSQL")


def test_signup_and_authenticated_email_verification(monkeypatch):
    Base.metadata.create_all(get_engine())
    app = FastAPI()
    app.include_router(api_router)
    client = TestClient(app, base_url="https://testserver", follow_redirects=False)
    settings = get_settings()
    monkeypatch.setattr(settings, "public_signup_enabled", False)
    monkeypatch.setattr(settings, "google_oauth_client_id", "client")
    monkeypatch.setattr(settings, "google_oauth_client_secret", "secret")
    address = f"{uuid4()}@example.com"
    pw = "strong-password-393!"
    signup = {"email": address, "password": pw, "password_confirmation": pw}
    assert client.post("/api/auth/signup", json=signup).status_code == 403
    monkeypatch.setattr(settings, "public_signup_enabled", True)
    assert client.post("/api/auth/signup", json={**signup, "password_confirmation": "typo"}).status_code == 422
    response = client.post("/api/auth/signup", json=signup)
    assert response.status_code == 201, response.text
    user = response.json()["user"]
    assert user["email_verification_pending"] and user["is_account_owner"]
    local = {"X-Auth-Token": response.json()["token"]}
    personal, = client.get("/api/auth/accounts", headers=local).json()
    assert personal["is_own"] and client.get("/api/brands", headers=local).json() == []
    assert client.post("/api/auth/signup", json=signup).status_code == 409

    invite = {"email": address, "role": "member"}
    owner = client.post("/api/auth/signup", json={**signup, "email": f"{uuid4()}@example.com"}).json()
    admin = {"X-Auth-Token": owner["token"]}
    assert client.post("/api/users", headers=admin, json=invite).status_code == 409
    subject = str(uuid4())
    verifier = []
    def exchange(*args, **kwargs):
        verifier.append(kwargs["code_verifier"])
        return {"access_token": "test-google"}

    monkeypatch.setattr(google_auth, "exchange_code", exchange)
    profile = {"email": address, "email_verified": True, "sub": subject}
    monkeypatch.setattr(google_auth, "fetch_userinfo", lambda *args, **kwargs: profile)
    def callback(state):
        return client.get("/api/auth/google/callback", params={"state": state, "code": "test"}).headers["location"]

    def ordinary_sign_in():
        state = uuid4().hex
        with session_scope() as db:
            db.add(GoogleLoginState(state=state, expires_at=datetime.now(UTC) + timedelta(minutes=1)))
        return callback(state)

    def start_link():
        response = client.post("/api/auth/google/link", headers=local)
        assert response.status_code == 200, response.text
        return parse_qs(urlsplit(response.json()["url"]).query)

    assert ordinary_sign_in() == "/#gauth_error=link_required"
    flow = start_link()
    profile["email"] = "other@example.com"
    assert callback(flow["state"][0]) == "/profile?google_link=mismatch"
    assert client.get("/api/auth/me", headers=local).json()["email_verification_pending"]
    profile["email"] = address
    flow = start_link()
    assert flow["code_challenge_method"] == ["S256"]
    assert client.post("/api/auth/logout", headers=local).status_code == 204
    assert callback(flow["state"][0]) == "/profile?google_link=expired"
    local["X-Auth-Token"] = client.post("/api/auth/login", json={"email": address, "password": pw}).json()["token"]
    flow = start_link()
    assert callback(flow["state"][0]) == "/profile?google_link=linked"
    assert pkce_challenge(verifier[-1]) == flow["code_challenge"][0]
    assert callback(flow["state"][0]) == "/#gauth_error=expired"
    assert not client.get("/api/auth/me", headers=local).json()["email_verification_pending"]
    assert ordinary_sign_in().startswith("/#gauth=")
    assert client.post("/api/users", headers=admin, json=invite).status_code == 201
    assert len(client.get("/api/auth/accounts", headers=local).json()) == 2
