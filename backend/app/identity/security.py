"""Browser authentication for the account directory.

The table and cookie names below are persisted identifiers used by existing
installations. Tenant-scoped product requests still authorize through core's
normal principal and membership checks.
"""

import gzip
import hashlib
import hmac
import secrets
import unicodedata
from functools import cache
from pathlib import Path

from fastapi import Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from psycopg.errors import UniqueViolation
from sqlalchemy.orm import Session

from app.api.deps import resolve_cloud_user
from app.core.cloud_auth import workspace_account, workspace_user_id
from app.core.config import get_settings
from app.core.db import get_db
from app.core.ratelimit import RateLimiter
from app.core.security import ITERATIONS, new_session_token, verify_login_password
from app.core.security import hash_password as encode_password
from app.core.security import hash_token as digest

from .accounts import account
from .database import database

SESSION = "__Host-brandup-session"
BROWSER = "__Host-brandup-browser"
ORIGIN = get_settings().public_base_url.rstrip("/")
limiter = RateLimiter(12)
USER_COLUMNS = "u.id,COALESCE(NULLIF(trim(concat_ws(' ',u.first_name,u.last_name)),''),u.username) AS full_name,u.email,u.password,u.is_active,u.is_staff,u.is_superuser,u.date_joined,u.last_login,u.timezone"
PASSWORD_ITERATIONS = 1_000_000
BROWSER_SESSION_DAYS = 14
BROWSER_SESSION_SECONDS = BROWSER_SESSION_DAYS * 86400


def csrf(token):
    return hmac.new(token.encode(), b"seenmesh-form", hashlib.sha256).hexdigest()


def cookie(response, name, token, seconds):
    response.set_cookie(
        name,
        token,
        max_age=seconds,
        secure=True,
        httponly=True,
        samesite="lax",
        path="/",
    )


def browser_token(request):
    return request.cookies.get(BROWSER, "")


def check_form(request: Request, token: str):
    browser = browser_token(request)
    if (
        not browser
        or request.headers.get("origin", ORIGIN) != ORIGIN
        or not secrets.compare_digest(csrf(browser).encode(), token.encode())
    ):
        raise HTTPException(403, "Form expired. Reload and try again.")


def limited(request):
    # Starlette's client address is set by the trusted ingress proxy.
    if not limiter.allow(request.client.host if request.client else "unknown"):
        raise HTTPException(429, "Wait a minute and try again.")


def user_for(request, db):
    token = request.cookies.get(SESSION)
    if token:
        return db.execute(
            f"""SELECT {USER_COLUMNS}, u.verified_email=lower(u.email) AS email_verified
            FROM hosted_session s JOIN auth_user u ON u.id=s.user_id
            WHERE s.digest=%s AND s.expires_at>now() AND u.is_active
              AND (NOT %s OR u.verified_email=lower(u.email))""",
            (digest(token), get_settings().require_email_verification),
        ).fetchone()


def signed_in(request: Request, db=Depends(database)):
    user = user_for(request, db)
    if not user:
        raise HTTPException(401, "Sign in required")
    return user


def check_origin(request: Request):
    if request.headers.get("origin", ORIGIN) != ORIGIN:
        raise HTTPException(403, "Invalid account request")


def directory_principal(request, db, row, user):
    principal = resolve_cloud_user(
        request,
        db,
        row["id"],
        {
            "name": user["full_name"],
            "email": user["email"].lower(),
            "owner": row["owner_id"] == user["id"],
        },
        user_id=workspace_user_id(row["id"], user["id"]),
    )
    principal.directory_timezone = user.get("timezone")
    return principal


def hosted_principal(
    request: Request,
    user=Depends(signed_in),
    private=Depends(database),
    db: Session = Depends(get_db),
):
    check_origin(request)
    pk = workspace_account(request.headers.get("X-Auth-Token", ""))
    return directory_principal(request, db, account(private, user["id"], pk), user)


def new_session(request, db, user, target):
    token = new_session_token(40)
    db.execute(
        "DELETE FROM hosted_session WHERE expires_at<=now() OR digest=%s",
        (digest(request.cookies.get(SESSION, "")),),
    )
    db.execute(
        """INSERT INTO hosted_session(digest,user_id,expires_at) VALUES (%s,%s,now() + %s * interval '1 day')""",
        (digest(token), user["id"], BROWSER_SESSION_DAYS),
    )
    db.execute("UPDATE auth_user SET last_login=now() WHERE id=%s", (user["id"],))
    response = RedirectResponse(target, status_code=303)
    cookie(response, SESSION, token, BROWSER_SESSION_SECONDS)
    cookie(response, BROWSER, secrets.token_urlsafe(32), BROWSER_SESSION_SECONDS)
    return response


def revoke_user_sessions(db, uid):
    db.execute("DELETE FROM hosted_session WHERE user_id=%s", (uid,))


def logout(request, db, response):
    db.execute(
        "DELETE FROM hosted_session WHERE digest=%s",
        (digest(request.cookies.get(SESSION, "")),),
    )
    for name in (SESSION, BROWSER):
        response.delete_cookie(
            name, path="/", secure=True, httponly=True, samesite="lax"
        )
    return response


def full_name(value):
    value = unicodedata.normalize("NFC", value.strip())
    if not 1 <= len(value) <= 150 or not value.isprintable():
        raise HTTPException(422, "Enter a full name of up to 150 characters.")
    return value


@cache
def common_passwords():
    # The password list distributed with Django preserves the existing signup policy.
    with gzip.open(
        Path(__file__).parent / "passwords/common-passwords.txt.gz", "rt"
    ) as source:
        return frozenset(source.read().splitlines())


def validate_signup_password(password: str, identifier: str) -> None:
    normalized = password.strip().casefold()
    if (
        not 8 <= len(password) <= 256
        or password.isdigit()
        or normalized == identifier.casefold()
        or normalized in common_passwords()
    ):
        raise HTTPException(
            422, "Choose a stronger password of at least eight characters."
        )


def hash_password(password, identifier, *, text_salt=True):
    validate_signup_password(password, identifier)
    iterations = PASSWORD_ITERATIONS if text_salt else ITERATIONS
    return encode_password(password, iterations=iterations, text_salt=text_salt)


def password_matches(value, stored):
    return len(value) <= 256 and verify_login_password(
        value, stored, text_salt=True, dummy_iterations=PASSWORD_ITERATIONS
    )


def create_user(db, name, email, password_hash):
    try:
        return db.execute(
            """INSERT INTO auth_user(username,email,password,is_superuser,is_staff,is_active,
          first_name,last_name,date_joined) VALUES (%s,%s,%s,false,false,true,%s,'',now()) RETURNING *, first_name AS full_name""",
            (secrets.token_hex(20), email, password_hash, name),
        ).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "This email is already registered")
