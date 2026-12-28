"""Session compatibility for independently deployed account-directory installations."""
import hashlib
import os
import secrets
from http.cookies import SimpleCookie
from uuid import uuid4

import pytest
from starlette.requests import Request


@pytest.mark.skipif(os.getenv("HOSTED_TEST_DATABASE") != "disposable", reason="requires disposable directory database")
def test_existing_cookie_survives_upgrade_and_rotates_on_login():
    from app.identity.database import connect
    from app.identity.security import BROWSER, SESSION, BROWSER_SESSION_SECONDS, create_user, new_session, revoke_user_sessions, user_for

    def request(token):
        return Request({"type": "http", "headers": [(b"cookie", f"{SESSION}={token}".encode())]})

    old_token = secrets.token_urlsafe(40)
    with connect() as db, db.transaction(force_rollback=True):
        user = create_user(db, str(uuid4()), "sample@example.test", "!")
        # This is how previous releases stored the browser's token.
        previous_digest = hashlib.sha256(old_token.encode()).hexdigest()
        db.execute("INSERT INTO cloud_sessions VALUES (%s,%s,now()+interval '1 hour')", (previous_digest, user["id"]))
        old_request = request(old_token)
        assert user_for(old_request, db)["id"] == user["id"]
        response = new_session(old_request, db, user, "/dashboard")
        assert user_for(old_request, db) is None

        cookies = SimpleCookie()
        for header in response.headers.getlist("set-cookie"):
            cookies.load(header)
        for name in (SESSION, BROWSER):
            assert cookies[name]["secure"] and cookies[name]["httponly"]
            assert cookies[name]["samesite"] == "lax" and cookies[name]["path"] == "/"
            assert int(cookies[name]["max-age"]) == BROWSER_SESSION_SECONDS
        current_request = request(cookies[SESSION].value)
        assert user_for(current_request, db)["id"] == user["id"]
        revoke_user_sessions(db, user["id"])
        assert user_for(current_request, db) is None
