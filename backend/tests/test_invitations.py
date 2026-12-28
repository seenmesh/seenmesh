"""One invitation covers people with and without a login; nobody joins before accepting as the invited email."""
import os
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.router import api_router
from app.core.db import get_engine, session_scope
from app.core.security import hash_token
from app.models import AccountMembership, Base, Brand, BrandMember, Invitation, User, UserSession

pytestmark = pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="requires test PostgreSQL")


def test_invited_people_join_only_after_accepting_as_the_invited_email(monkeypatch):
    from app.api.routes import auth
    from app.core.ratelimit import RateLimiter
    monkeypatch.setattr(auth, "_login_limiter", RateLimiter(100))
    Base.metadata.create_all(get_engine())
    with session_scope() as db:
        owner, existing, other = [User(email=f"{uuid4()}@example.com", password_hash="!") for _ in range(3)]
        db.add_all([owner, existing, other])
        db.flush()
        brand = Brand(account_id=owner.personal_account_id, name="Shared", brand_name="Shared", slug=str(uuid4()))
        db.add(brand)
        tokens = {}
        for user in (owner, existing, other):
            tokens[user.id] = str(uuid4())
            db.add(UserSession(token_hash=hash_token(tokens[user.id]), user_id=user.id,
                               expires_at=datetime.now(UTC) + timedelta(days=1)))
        db.flush()
        account, brand_id = owner.personal_account_id, brand.id
        owner_id, existing_id, existing_email, other_id = owner.id, existing.id, existing.email, other.id

    app = FastAPI()
    app.include_router(api_router)
    client = TestClient(app, base_url="http://testserver/api")
    admin = {"X-Auth-Token": tokens[owner_id]}
    access = [{"brand_id": str(brand_id), "role": "editor"}]

    def invite(email, **extra):
        return client.post("/invitations", headers=admin, json={"email": email, "brand_assignments": access, **extra})

    def path(response):
        assert response.status_code == 201, response.text
        assert response.json()["email_sent"] is False
        return "/auth" + urlsplit(response.json()["link"]).path.replace("/invite/", "/invitations/")

    assert client.post("/invitations", headers={"X-Auth-Token": tokens[existing_id]},
                       json={"email": "x@example.com"}).status_code == 201  # their own workspace
    assert invite("bad@example.com", role="owner").status_code == 400
    assert invite(existing_email.upper()).json()["email"] == existing_email
    # Inviting again replaces the link instead of adding a second invitation.
    stale, link = path(invite(existing_email)), path(invite(existing_email))
    assert len([i for i in client.get("/invitations", headers=admin).json() if i["email"] == existing_email]) == 1
    assert client.get(stale).status_code == 404
    assert client.get(link).json() == {"email": existing_email, "workspace": client.get("/workspace", headers=admin).json()["display_name"], "registered": True}
    with session_scope() as db:
        assert db.get(AccountMembership, (account, existing_id)) is None
    # An existing login must be the one signed in.
    assert client.post(link + "/accept", json={}).status_code == 401
    assert client.post(link + "/accept", json={}, headers={"X-Auth-Token": tokens[other_id]}).status_code == 403
    assert client.post(link + "/accept", json={"full_name": "Taken", "password": "A-long-passphrase-91", "password_confirmation": "A-long-passphrase-91"}).status_code == 401
    assert client.post(link + "/accept", json={}, headers={"X-Auth-Token": tokens[existing_id]}).status_code == 200
    assert client.get(link).status_code == 404
    with session_scope() as db:
        assert db.get(AccountMembership, (account, existing_id)).role == "member"
        assert db.scalar(select(BrandMember.role).where(BrandMember.brand_id == brand_id, BrandMember.user_id == existing_id)) == "editor"
    assert invite(existing_email).status_code == 409

    # A new email sets its password from the link and is signed in.
    email = f"{uuid4()}@example.com"
    link = path(invite(email, role="admin"))
    assert client.get(link).json()["registered"] is False
    assert client.post(link + "/accept", json={"full_name": "New Person", "password": "A-long-passphrase-91", "password_confirmation": "different"}).status_code == 422
    joined = client.post(link + "/accept", json={"full_name": "New Person", "password": "A-long-passphrase-91", "password_confirmation": "A-long-passphrase-91"})
    assert joined.status_code == 200, joined.text
    session = {"X-Auth-Token": joined.json()["token"]}
    assert joined.json()["user"]["email"] == email
    assert client.post("/auth/login", json={"email": email, "password": "A-long-passphrase-91"}).status_code == 200
    workspaces = {a["id"]: a["role"] for a in client.get("/auth/workspaces", headers=session).json()}
    assert workspaces[str(account)] == "admin" and len(workspaces) == 2
    assert client.post(link + "/accept", json={}, headers=session).status_code == 404

    # Revoking retires the link.
    link = path(invite(f"{uuid4()}@example.com"))
    pending = [i for i in client.get("/invitations", headers=admin).json()]
    assert all(i["link"] is None for i in pending)
    for item in pending:
        assert client.delete("/invitations/" + item["id"], headers=admin).status_code == 204
    assert client.get(link).status_code == 404
    with session_scope() as db:
        assert db.scalar(select(Invitation).where(Invitation.account_id == account)) is None
