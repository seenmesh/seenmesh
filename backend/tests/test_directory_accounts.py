"""The core image serves the multi-account browser flow without any cloud extension."""

import os
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4, uuid5

import pytest
from fastapi.testclient import TestClient


def join(owner, guest, workspace, email):
    """Invite an email to a workspace and open the emailed link as the guest."""
    invited = owner.post("/api/invitations", json={"email": email},
                         headers={"X-Auth-Token": f"seenmesh-cloud-session:{workspace}"})
    assert invited.status_code == 201, invited.text
    return guest.get(urlsplit(invited.json()["link"]).path)


def test_workspace_marker_requires_the_current_prefix_and_account():
    from fastapi import HTTPException

    from app.core.cloud_auth import SESSION_MARKERS, workspace_account

    account = uuid4()
    assert SESSION_MARKERS == ("seenmesh-cloud-session",)
    assert workspace_account(f"seenmesh-cloud-session:{account}") == account
    for marker in (f"other-session:{account}", "seenmesh-cloud-session", "seenmesh-cloud-session:invalid"):
        with pytest.raises(HTTPException) as error:
            workspace_account(marker)
        assert error.value.status_code == 401


def test_workspace_user_id_is_stable_and_scoped_to_the_account(monkeypatch):
    from app.core.cloud_auth import workspace_user_id
    from app.core.config import get_settings

    account = uuid4()
    settings = get_settings()
    monkeypatch.setattr(settings, "cloud_issuer", "https://cloud.example.com/")
    expected = uuid5(account, "users/42")
    assert workspace_user_id(account, 42) == expected
    assert workspace_user_id(account, 43) != expected
    assert workspace_user_id(uuid4(), 42) != expected
    monkeypatch.setattr(settings, "cloud_issuer", "https://other.example.com")
    assert workspace_user_id(account, "42") == expected


def test_federated_subjects_remain_scoped_to_the_external_issuer(monkeypatch):
    from app.core.cloud_auth import federated_user_id
    from app.core.config import get_settings

    namespace = uuid4()
    settings = get_settings()
    monkeypatch.setattr(settings, "cloud_issuer", "https://external.example.com/")
    expected = uuid5(namespace, "https://external.example.com/users/42")
    assert federated_user_id(namespace, "42") == expected
    monkeypatch.setattr(settings, "cloud_issuer", "https://other.example.com")
    assert federated_user_id(namespace, "42") != expected


@pytest.mark.skipif(
    os.getenv("HOSTED_TEST_DATABASE") != "disposable"
    or os.getenv("IDENTITY_MODE") != "directory",
    reason="requires a disposable shared identity directory",
)
def test_directory_account_switch_survives_new_clients(monkeypatch):
    from app.core.config import get_settings
    from app.identity.security import BROWSER, csrf
    from app.main import app

    def browser(cookies=None):
        return TestClient(
            app,
            base_url=os.environ["PUBLIC_BASE_URL"],
            cookies=cookies,
            follow_redirects=False,
        )

    def submit(client, path, **data):
        return client.post(
            path, data={**data, "csrf_token": csrf(client.cookies[BROWSER])}
        )

    def signup(client):
        name = "directory-" + uuid4().hex
        assert client.get("/signup").status_code == 200
        result = submit(
            client, "/signup", full_name="Alex Smith", email=name + "@example.com",
            password1="Example#password24", password2="Example#password24",
        )
        assert result.status_code == 303 and result.headers["location"] == "/"
        context = client.get("/api/auth/cloud/context").json()
        assert context["user"]["email"] == name + "@example.com"
        return name, context["account_id"]

    owner, guest = browser(), browser()
    assert owner.get("/api/auth/cloud/context").status_code == 401
    _, shared = signup(owner)
    name, personal = signup(guest)
    marker = {"X-Auth-Token": "seenmesh-cloud-session:" + shared}
    assert guest.post("/api/auth/cloud/select", headers=marker).status_code == 404
    assert (
        join(owner, guest, shared, name + "@example.com").status_code == 303
    )
    selected = guest.post("/api/auth/cloud/select", headers=marker)
    assert selected.status_code == 200
    monkeypatch.setattr(get_settings(), "cloud_issuer", "https://moved.example.com")
    returning = browser(guest.cookies)
    assert returning.get("/api/auth/cloud/context").json()["user"]["id"] == selected.json()["id"]
    assert returning.get("/api/auth/cloud/context", headers={"Origin": "https://example.invalid"}).status_code == 403
    assert returning.get("/api/auth/cloud/context").json()["account_id"] == shared
    assert returning.get("/dashboard").headers["location"] == "/"
    assert returning.get("/api/brands").status_code == 401
    old_tab = {"X-Auth-Token": "seenmesh-cloud-session:" + personal}
    assert returning.get("/api/brands", headers=old_tab).status_code == 200
    assert returning.get("/api/auth/cloud/context").json()["account_id"] == shared
    assert set(
        a["id"] for a in returning.get("/api/auth/cloud/workspaces").json()["workspaces"]
    ) == {shared, personal}
    settings = returning.get(f"/console/{shared}/settings/").json()
    assert settings["can_manage"] is False and "plans" not in settings
    assert submit(returning, "/logout/").status_code == 303
    assert guest.post("/api/auth/cloud/select", headers=marker).status_code == 401

    # Legacy deep links restore the intended account, including across sign-in.
    path = "/brand/example/overview?tab=search"
    legacy_url = f"/dashboard/org/{personal}{path}"
    signin = guest.get(legacy_url).headers["location"]
    assert urlsplit(signin).path == "/login"
    assert parse_qs(urlsplit(signin).query) == {"workspace": [personal], "next": [path]}
    assert guest.get(signin).status_code == 200
    follow = submit(guest, signin, email=name + "@example.com", password="Example#password24").headers["location"]
    assert guest.get(follow).headers["location"] == path
    assert guest.get("/api/auth/cloud/context").json()["account_id"] == personal
    shared_bookmark = f"/dashboard/accounts/{shared}/providers"
    assert guest.get(shared_bookmark).headers["location"] == "/providers"
    assert guest.get("/api/auth/cloud/context").json()["account_id"] == shared

    assert submit(guest, "/logout/").status_code == 303
    signin = "/login?" + urlencode({"next": path})
    assert guest.get(signin).status_code == 200
    assert submit(guest, signin, email=name + "@example.com", password="Example#password24").headers["location"] == path
    monkeypatch.setattr(get_settings(), "public_signup_enabled", False)
    assert browser().get("/signup").status_code == 403
    assert (
        submit(
            guest,
            "/signup",
            full_name="Alex Smith",
            email=name + "@example.com",
            password1="Example#password24",
            password2="Example#password24",
        ).status_code
        == 403
    )


def test_directory_accepts_only_local_dashboard_return_paths():
    from app.identity.routes import google_target, local_target

    for value in ("https://example.invalid", "//example.invalid", "/%2fexample.invalid",
                  "/%5cexample.invalid", "/brand/../api/docs", "/brand/%2e%2e/api/docs",
                  "/api/health", "/login"):
        assert local_target(value) == "/"
        assert google_target(value) == "/"
    for path in ("/brand/shop/overview?tab=metrics#clicks", "/brands/recently-deleted", "/#recently-deleted"):
        assert local_target(path) == google_target(path) == path
