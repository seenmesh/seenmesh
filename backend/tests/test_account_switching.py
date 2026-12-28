"""A single session can switch accounts without inheriting its personal administrator privileges."""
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
from app.models import AccountMembership, Base, Brand, BrandMember, ProviderConnection, User, UserSession

pytestmark = pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="requires test PostgreSQL")


def add_member(client, admin, guest, email, role="member", brands=()):
    """Invite an email and accept as that login. `client` paths are relative to its base URL."""
    prefix = "" if str(client.base_url).rstrip("/").endswith("/api") else "/api"
    invited = client.post(prefix + "/invitations", headers=admin, json={
        "email": email, "role": role, "brand_assignments": [{"brand_id": str(b), "role": r} for b, r in brands]})
    assert invited.status_code == 201, invited.text
    link = prefix + "/auth" + urlsplit(invited.json()["link"]).path.replace("/invite/", "/invitations/")
    accepted = client.post(link + "/accept", json={}, headers=guest)
    assert accepted.status_code == 200, accepted.text


def test_account_selection_memberships_and_connections():
    Base.metadata.create_all(get_engine())
    with session_scope() as db:
        owner, guest = [User(email=f"{uuid4()}@example.com", password_hash="original") for _ in range(2)]
        db.add_all([owner, guest])
        db.flush()
        slug = str(uuid4())
        shared, personal, hidden = [
            Brand(account_id=a, name=n, brand_name=n, slug=s) for a, n, s in [
                (owner.personal_account_id, "Shared", slug), (guest.personal_account_id, "Personal", slug),
                (owner.personal_account_id, "Private", str(uuid4()))]]
        db.add_all([shared, personal, hidden])
        connection = ProviderConnection(account_id=owner.personal_account_id, provider_key="google_search_console",
                                        display_name="Owner login", category="search_performance", config={})
        db.add(connection)
        owner_token, guest_token = str(uuid4()), str(uuid4())
        for user, token in [(owner, owner_token), (guest, guest_token)]:
            db.add(UserSession(token_hash=hash_token(token), user_id=user.id, expires_at=datetime.now(UTC)+timedelta(days=1)))

    app = FastAPI()
    app.include_router(api_router)
    client = TestClient(app, base_url="http://testserver/api")
    owner_headers = {"X-Auth-Token": owner_token}
    client.headers["X-Auth-Token"] = guest_token
    shared_headers = {"X-Account-ID": str(owner.personal_account_id)}

    assert len(client.get("/auth/workspaces").json()) == 1
    assert client.get("/brands", headers=shared_headers).status_code == 403
    add_member(client, owner_headers, {}, guest.email, brands=[(shared.id, "viewer")])
    assert client.get("/auth/me").json()["timezone"] is None
    assert client.patch("/auth/me", json={"timezone": "Asia/Dubai"}).json()["timezone"] == "Asia/Dubai"
    assert client.get("/auth/me", headers=shared_headers).json()["timezone"] == "Asia/Dubai"
    assert client.get("/auth/me", headers=owner_headers).json()["timezone"] is None
    for invalid in ("Not/AZone", "../UTC", "localtime"):
        assert client.patch("/auth/me", json={"timezone": invalid}).status_code == 422
    assert client.get("/auth/me").json()["timezone"] == "Asia/Dubai"
    assert client.patch("/auth/me", json={"timezone": None}).json()["timezone"] is None
    assert client.patch("/workspace", headers=shared_headers, json={"display_name": "Denied"}).status_code == 403
    options = client.get("/auth/workspaces").json()
    assert [(a["is_own"], a["role"]) for a in options] == [(True, "admin"), (False, "member")]
    assert [a["id"] for a in options if a["is_selected"]] == [str(guest.personal_account_id)]
    preferred = {"X-Preferred-Account-ID": str(owner.personal_account_id)}
    options = client.get("/auth/workspaces", headers=preferred).json()
    assert [a["id"] for a in options if a["is_selected"]] == [str(owner.personal_account_id)]
    # Passing a directory preference never changes a product request's selected account.
    assert client.get(f"/brands/{shared.id}", headers=preferred).status_code == 404
    assert [b["id"] for b in client.get("/brands").json()] == [str(personal.id)]
    assert [b["id"] for b in client.get("/brands", headers=shared_headers).json()] == [str(shared.id)]
    assert client.get(f"/brands/{shared.id}").status_code == 404
    assert client.get("/integrations/connections", headers=shared_headers).status_code == 403
    assert client.get("/integrations/connections").json() == []
    assert client.delete(f"/integrations/connections/{connection.id}").status_code == 404

    assert client.patch(f"/users/{guest.id}", headers=owner_headers, json={"role": "admin"}).status_code == 200
    renamed = {"display_name": "Shared account"}
    assert client.patch("/workspace", headers=shared_headers, json=renamed).json() == renamed
    assert client.get("/workspace", headers=owner_headers).json() == renamed
    assert client.get("/workspace").json() == {"display_name": guest.email}
    assert client.get("/auth/workspaces").json()[1]["name"] == "Shared account"
    assert client.get("/auth/me", headers=owner_headers).json()["name"] == owner.name
    assert len(client.get("/brands", headers=shared_headers).json()) == 2
    assert client.get("/integrations/connections", headers=shared_headers).json()[0]["id"] == str(connection.id)
    assert client.get(f"/brands/{personal.id}", headers=shared_headers).status_code == 404
    assert client.delete(f"/users/{guest.id}", headers=owner_headers).status_code == 204
    assert client.get("/brands", headers=shared_headers).status_code == 403
    remaining = client.get("/auth/workspaces", headers=preferred).json()
    assert [(a["id"], a["is_selected"]) for a in remaining] == [(str(guest.personal_account_id), True)]
    assert client.get(f"/brands/{personal.id}").status_code == 200
    with session_scope() as db:
        assert db.get(User, guest.id).password_hash == "original"

    other = User(email=f"{uuid4()}@example.com", password_hash="original")
    with session_scope() as db:
        db.add(other)
        db.flush()
        db.add(AccountMembership(account_id=other.personal_account_id, user_id=guest.id, role="admin"))
    assert client.delete(f"/auth/workspaces/{guest.personal_account_id}/membership").status_code == 400
    for role in ("viewer", "admin"):
        add_member(client, owner_headers, {}, guest.email, "admin" if role == "admin" else "member",
                   [(shared.id, "viewer")])
        # Leave a specific account from the switcher, including while a different account is open.
        active_headers = shared_headers if role == "admin" else {"X-Account-ID": str(other.personal_account_id)}
        assert client.delete(f"/auth/workspaces/{owner.personal_account_id}/membership", headers=active_headers).status_code == 204
        assert client.get("/brands", headers=shared_headers).status_code == 403
        assert {a["id"] for a in client.get("/auth/workspaces").json()} == {
            str(guest.personal_account_id), str(other.personal_account_id)}
        with session_scope() as db:
            assert db.scalar(select(BrandMember).where(BrandMember.user_id == guest.id, BrandMember.brand_id == shared.id)) is None
