import re
import secrets
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from psycopg.errors import UniqueViolation
from pydantic import EmailStr, TypeAdapter

from app.adapters.base import ProviderError
from app.adapters.google_auth import (
    InvalidGoogleSubject,
    UnverifiedGoogleEmail,
    build_auth_url,
    exchange_login_code,
)
from app.api.routes.auth import profile_out
from app.schemas.auth import profile_timezone
from app.core import turnstile
from app.core.config import get_settings
from app.core.db import get_db
from app.core import tenancy
from app.core.cloud_auth import workspace_user_id
from app.api.deps import ensure_cloud_user
from app.models import User
from app.services import invitations

from . import verification
from .accounts import (
    account,
    accounts,
    landing,
    remember,
    rename_account,
)
from .database import database
from .pages import page, redirect
from .registration import register_password_account
from .security import (
    browser_token,
    check_form,
    check_origin,
    create_user,
    csrf,
    directory_principal,
    digest,
    hash_password,
    hosted_principal,
    limited,
    logout,
    new_session,
    password_matches,
    revoke_user_sessions,
    signed_in,
    user_for,
    full_name,
)

router = APIRouter()
PROFILE = "/profile"


def local_target(value):
    """Return to a dashboard page on this origin after a first-party sign-in."""
    if not value.startswith("/") or value.startswith("//") or any(ord(c) < 32 for c in value):
        return "/"
    path = unquote(urlsplit(value).path)
    if "\\" in path or "//" in path or any(part in (".", "..") for part in path.split("/")):
        return "/"
    section = path.split("/", 2)[1]
    if section not in ("", "accounts", "billing", "brand", "brands", "connections", "integrations", "invite", "notifications",
                       "profile", "providers", "setup", "staff", "system-settings", "team", "usage", "workspace"):
        return "/"
    return value


def target_for(pk, next):
    target = local_target(next)
    if not pk:
        return target
    params = {"organization": str(pk)}
    if target != "/":
        params["next"] = target
    return "/api/auth/cloud/login?" + urlencode(params)


def auth_link(path, pk=None, next="/"):
    params = {"workspace": str(pk)} if pk else {}
    if next != "/":
        params["next"] = next
    return path + ("?" + urlencode(params) if params else "")


@router.get("/")
def workspace(request: Request, db=Depends(database)):
    user = user_for(request, db)
    if not user:
        return redirect("/login")
    return page(request, "dashboard_page.html", title="Brands", account=landing(db, user))


@router.get("/console/")
@router.get("/dashboard")
def old_dashboard():
    return redirect("/")


@router.get("/api/auth/cloud/login")
def workspace_login(
    request: Request, organization: UUID | None = None, next: str = "/", db=Depends(database)
):
    target = local_target(next)
    user = user_for(request, db)
    if not user:
        return redirect(auth_link("/login", organization, target))
    if organization:
        account(db, user["id"], organization)
        remember(db, user["id"], organization)
    return redirect(target)


@router.get("/dashboard/workspaces/{pk:uuid}")
@router.get("/dashboard/workspaces/{pk:uuid}/{path:path}")
@router.get("/dashboard/accounts/{pk:uuid}")
@router.get("/dashboard/accounts/{pk:uuid}/{path:path}")
@router.get("/dashboard/org/{pk:uuid}")
@router.get("/dashboard/org/{pk:uuid}/{path:path}")
def old_bookmark(request: Request, pk: UUID, path: str = "", db=Depends(database)):
    path = path.rstrip("/")
    query = "?" + request.url.query if request.url.query else ""
    if path in ("account/notifications", "notifications"):
        return redirect("/notifications" + query)
    if re.fullmatch(r"(?:brand/[^/]+/)?profile", path):
        return redirect(PROFILE + query)
    return workspace_login(request, organization=pk, next="/" + quote(path, safe="/") + query, db=db)


@router.get("/api/auth/cloud/context")
def account_context(request: Request, user=Depends(signed_in), private=Depends(database), db=Depends(get_db)):
    check_origin(request)
    row = landing(private, user)
    # The restricted product connection must see a newly provisioned default account.
    private.commit()
    principal = directory_principal(request, db, row, user)
    return {"account_id": row["id"], "user": profile_out(principal)}


@router.post("/api/auth/cloud/select")
def select_account(
    principal=Depends(hosted_principal), user=Depends(signed_in), db=Depends(database)
):
    remember(db, user["id"], principal.account_id)
    return profile_out(principal)


@router.get("/signup")
@router.get("/login")
def signin_page(request: Request, workspace: UUID | None = None, next: str = "/", db=Depends(database)):
    signup = request.url.path.rstrip("/") == "/signup"
    enabled = get_settings().public_signup_enabled
    if signup and not enabled:
        raise HTTPException(403, "Public signup is disabled")
    next = local_target(next)
    target = target_for(workspace, next)
    if user_for(request, db):
        return redirect(target)
    alternate = auth_link("/login" if signup else "/signup", workspace, next)
    return page(
        request,
        "auth.html",
        title="Create account" if signup else "Sign in",
        signup=signup,
        target=target,
        alternate=alternate if signup or enabled else None,
    )


def auth_form(action: str = turnstile.AUTH_ACTION):
    # Apply the browser checks before acquiring a directory database connection.
    def check(
        request: Request,
        csrf_token: str = Form(),
        token: str = Form("", alias="cf-turnstile-response"),
    ):
        check_form(request, csrf_token)
        limited(request)
        turnstile.verify(token, action)

    return Depends(check)


@router.post("/signup", dependencies=[auth_form()])
def signup(
    request: Request,
    name: str = Form(alias="full_name"),
    email: EmailStr = Form(),
    password1: str = Form(),
    password2: str = Form(),
    workspace: UUID | None = None,
    next: str = "/",
    db=Depends(database),
):
    target = target_for(workspace, next)

    def create_account(name, email, password_hash):
        if get_settings().require_email_verification:
            if db.execute("SELECT id FROM cloud_logins WHERE lower(email)=%s", (email,)).fetchone():
                raise HTTPException(409, "This email is already registered")
            return verification.challenge(request, db, email, password_hash, target, name=name)
        user = create_user(db, name, email, password_hash)
        landing(db, user)
        request.state.signup_method = "email"
        return new_session(request, db, user, target)

    return register_password_account(
        name=name,
        directory=True,
        email=str(email),
        password=password1,
        confirmation=password2,
        create_account=create_account,
    )


@router.post("/login/verify", dependencies=[auth_form(turnstile.VERIFY_ACTION)])
def verify_email(request: Request, code: str = Form(max_length=12), db=Depends(database)):
    return verification.confirm(request, db, code)


@router.post("/login", dependencies=[auth_form()])
def login(
    request: Request,
    email: EmailStr = Form(),
    password: str = Form(),
    workspace: UUID | None = None,
    next: str = "/",
    db=Depends(database),
):
    user = db.execute(
        "SELECT * FROM cloud_logins WHERE lower(email)=%s FOR UPDATE", (email.lower(),)
    ).fetchone()
    valid = password_matches(password, user["password_hash"] if user else None)
    if not (valid and user and user["is_active"]):
        raise HTTPException(401, "Incorrect email or password")
    target = target_for(workspace, next)
    if get_settings().require_email_verification and user["verified_email"] != email.lower():
        return verification.challenge(request, db, email.lower(), user["password_hash"], target, user_id=user["id"])
    return new_session(request, db, user, target)


@router.post("/logout/")
def sign_out(request: Request, csrf_token: str = Form(), db=Depends(database)):
    check_form(request, csrf_token)
    return logout(request, db, redirect("/login"))


@router.post("/api/auth/logout")
def api_logout(
    request: Request, principal=Depends(hosted_principal), db=Depends(database)
):
    return logout(request, db, Response(status_code=204))


def google_target(target):
    if target == "/dashboard/profile":
        return PROFILE
    if target.startswith("/api/auth/cloud/login?"):
        params = parse_qs(urlsplit(target).query)
        try:
            return target_for(UUID(params["organization"][0]), params.get("next", ["/"])[0])
        except (KeyError, ValueError):
            pass
    return local_target(target)


@router.get("/login/google/", dependencies=[Depends(signed_in)])
def google_link(request: Request):
    if not get_settings().google_login_enabled:
        raise HTTPException(503, "Google login is unavailable")
    return page(request, "verify.html", title="Link Google account", google_link=True)


@router.post("/login/google/", dependencies=[auth_form()])
def google_start(
    request: Request,
    next: str = Form("/"),
    db=Depends(database),
):
    cfg = get_settings()
    if not cfg.google_login_enabled:
        raise HTTPException(503, "Google login is unavailable")
    user = user_for(request, db)
    state, verifier = secrets.token_urlsafe(40), secrets.token_urlsafe(48)
    db.execute("DELETE FROM cloud_google_flows WHERE expires_at<=now()")
    db.execute(
        """INSERT INTO cloud_google_flows VALUES (%s,%s,%s,%s,%s,now()+interval '10 minutes')""",
        (
            digest(state),
            digest(browser_token(request)),
            verifier,
            user["id"] if user else None,
            google_target(next),
        ),
    )
    url = build_auth_url(
        cfg.google_oauth_client_id,
        cfg.google_login_redirect_uri,
        state,
        "openid email",
        access_type=None,
        prompt="select_account",
        code_verifier=verifier,
    )
    return redirect(url)


@router.get("/api/auth/google/callback")
def google_callback(request: Request, state: str, code: str = "", db=Depends(database)):
    user = user_for(request, db)
    flow = db.execute(
        """DELETE FROM cloud_google_flows WHERE state_digest=%s AND browser_digest=%s
        AND expires_at>now() RETURNING *""",
        (digest(state), digest(browser_token(request))),
    ).fetchone()
    db.commit()
    if not flow or flow["user_id"] != (user["id"] if user else None):
        raise HTTPException(403, "Google sign-in expired. Start sign-in again.")
    if not code:
        return redirect("/login")
    cfg = get_settings()
    try:
        identity = exchange_login_code(
            cfg.google_oauth_client_id,
            cfg.google_oauth_client_secret,
            code,
            cfg.google_login_redirect_uri,
            code_verifier=flow["verifier"],
            timeout=8,
        )
        email = str(TypeAdapter(EmailStr).validate_python(identity.email)).lower()
    except (UnverifiedGoogleEmail, InvalidGoogleSubject):
        raise HTTPException(403, "A verified Google identity is required") from None
    except (ProviderError, ValueError):
        raise HTTPException(502, "Google sign-in could not be completed") from None
    subject = identity.subject
    if len(subject) > 255 or len(email) > 254:
        raise HTTPException(403, "A verified Google identity is required")
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,1))", (subject,))
    linked = db.execute(
        """SELECT u.* FROM cloud_google_identities g JOIN cloud_logins u ON u.id=g.user_id
                           WHERE g.subject=%s FOR UPDATE OF u""",
        (subject,),
    ).fetchone()
    if linked:
        if user and user["id"] != linked["id"]:
            raise HTTPException(409, "This Google login belongs to another user")
        user = linked
    else:
        if user:
            if user["email"].lower() != email:
                raise HTTPException(
                    403, "Choose the Google account matching your email"
                )
        elif db.execute(
            "SELECT id FROM cloud_logins WHERE lower(email)=%s", (email,)
        ).fetchone():
            raise HTTPException(
                409, "Sign in with your password, then link Google from Profile"
            )
        else:
            if not cfg.public_signup_enabled:
                raise HTTPException(403, "Public signup is disabled")
            name = (identity.name or "").strip()[:150] or email[:150]
            user = create_user(db, name, email, "!")
            request.state.signup_method = "google"
            landing(db, user)
        try:
            db.execute(
                "INSERT INTO cloud_google_identities(subject,user_id) VALUES (%s,%s)",
                (subject, user["id"]),
            )
        except UniqueViolation:
            raise HTTPException(409, "A Google account is already linked")
    if not user["is_active"]:
        raise HTTPException(403, "Login disabled")
    if user["email"].lower() == email:
        db.execute("UPDATE cloud_logins SET verified_email=%s WHERE id=%s", (email, user["id"]))
    elif cfg.require_email_verification:
        raise HTTPException(403, "Choose the Google account matching your email")
    return new_session(request, db, user, google_target(flow["target"]))


@router.get("/dashboard/accounts")
@router.get("/api/auth/cloud/accounts")
def list_accounts(user=Depends(signed_in), db=Depends(database)):
    return {
        "accounts": [
            {"id": a["id"], "name": a["name"]} for a in accounts(db, user["id"])
        ]
    }


def current_account(pk: UUID, user=Depends(signed_in), db=Depends(database)):
    return account(db, user["id"], pk)


def edition_account_details() -> dict:
    """Extensions can add fields to the account settings response."""
    return {}


@router.get("/console/{pk}/settings/")
def account_settings(
    request: Request,
    row=Depends(current_account),
    user=Depends(signed_in),
    details=Depends(edition_account_details),
):
    return {
        **details,
        "name": row["name"],
        "can_manage": row["owner_id"] == user["id"],
        "csrf_token": csrf(browser_token(request)),
    }


@router.post("/console/{pk}/rename/")
def rename(
    pk: UUID,
    request: Request,
    name: str = Form(),
    csrf_token: str = Form(),
    user=Depends(signed_in),
    db=Depends(database),
):
    check_form(request, csrf_token)
    account(db, user["id"], pk, owner=True)
    return {"name": rename_account(db, pk, name)}


@router.get("/invite/{pk}/{token}")
def accept_invitation(request: Request, pk: UUID, token: str, private=Depends(database), db=Depends(get_db)):
    """Opening the emailed link while signed in as the invited email joins the workspace."""
    user = user_for(request, private)
    if not user:
        # Signing in or registering returns here.
        return redirect(auth_link("/login", next=f"/invite/{pk}/{token}"))
    tenancy.bind_workspace(db, pk)
    invitation = invitations.find(db, pk, token)
    if invitation is None:
        raise HTTPException(404, "This invitation is no longer valid. Ask for a new one.")
    if user["email"].lower() != invitation.email:
        raise HTTPException(403, "This invitation was sent to a different email address. Sign in with that email to accept it.")
    private.execute(
        "INSERT INTO cloud_workspace_members(workspace_id,user_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
        (pk, user["id"]),
    )
    person = workspace_user_id(pk, user["id"])
    ensure_cloud_user(db, person, user["email"].lower(), user["name"])
    invitations.accept(db, invitation, db.get(User, person))
    db.commit()
    remember(private, user["id"], pk)
    return redirect("/")


@router.get("/dashboard/account")
@router.get("/dashboard/profile")
def old_profile():
    return redirect(PROFILE)


@router.get(PROFILE)
def profile(request: Request, db=Depends(database)):
    user = user_for(request, db)
    if not user:
        return redirect(auth_link("/login", next=PROFILE))
    linked = db.execute(
        "SELECT id FROM cloud_google_identities WHERE user_id=%s", (user["id"],)
    ).fetchone()
    return page(
        request,
        "personal.html",
        title="Profile",
        user=user,
        account=landing(db, user),
        linked=linked,
        usable=not user["password_hash"].startswith("!"),
    )


@router.post(PROFILE)
@router.post("/dashboard/profile", include_in_schema=False)
def save_profile(
    request: Request,
    action: str = Form(),
    csrf_token: str = Form(),
    name: str = Form("", alias="full_name"),
    timezone: str = Form(""),
    old_password: str = Form(""),
    new_password1: str = Form(""),
    new_password2: str = Form(""),
    user=Depends(signed_in),
    db=Depends(database),
):
    check_form(request, csrf_token)
    if action == "timezone":
        try:
            zone = profile_timezone(timezone)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        db.execute("UPDATE cloud_logins SET timezone=%s WHERE id=%s", (zone, user["id"]))
        return redirect(PROFILE + "?timezone=saved")
    if action == "full_name":
        db.execute("UPDATE cloud_logins SET name=%s WHERE id=%s", (full_name(name), user["id"]))
        return redirect(PROFILE)
    if action != "password" or new_password1 != new_password2:
        raise HTTPException(422, "Check the new password and confirmation")
    current = db.execute(
        "SELECT password_hash FROM cloud_logins WHERE id=%s FOR UPDATE", (user["id"],)
    ).fetchone()["password_hash"]
    if not current.startswith("!") and not password_matches(old_password, current):
        raise HTTPException(403, "Incorrect current password")
    db.execute(
        "UPDATE cloud_logins SET password_hash=%s WHERE id=%s",
        (hash_password(new_password1, user["email"]), user["id"]),
    )
    revoke_user_sessions(db, user["id"])
    return new_session(request, db, user, PROFILE)
