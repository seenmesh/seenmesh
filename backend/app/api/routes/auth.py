from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.base import ProviderError
from app.adapters.google_auth import LOGIN_SCOPE, UnverifiedGoogleEmail, build_auth_url, exchange_login_code
from app.api.deps import Principal, can_manage_system_settings, require_system_admin, get_principal, get_brand, require_admin
from app.identity.accounts import preferred_account
from app.identity.registration import register_password_account
from app.core import cloud_auth, turnstile
from app.core.config import get_settings
from app.core.db import get_db
from app.core.ratelimit import RateLimiter
from app.core.security import hash_password, hash_token, needs_rehash, new_session_token, verify_login_password, verify_password
from app.models import Organization, GoogleLoginState, Brand, BrandMember, User, UserSession
from app.models.account import AccountMembership, INITIAL_ACCOUNT
from app.models.user import MEMBER_ROLES, ROLES, USER_ROLES, split_role, unified_role
from app.models import Invitation
from app.services import invitations
from app.schemas.auth import (InvitationAccept, InvitationIn, InvitationOut, InvitationPreview, AccountSettings, LoginChallenge, LoginIn, MemberIn, MemberOut, PasswordChange, ProfileOut, ProfileUpdate, RoleIn, SessionOut, SignupIn,
                              UserCreate, UserOut, UserUpdate)

router = APIRouter(tags=["auth"])
identity_router = APIRouter(tags=["auth"])
identity_router.add_api_route("/auth/cloud/login", cloud_auth.start, methods=["GET"])
identity_router.add_api_route("/auth/cloud/callback", cloud_auth.callback, methods=["GET"])
_login_limiter = RateLimiter(10)  # per client IP per minute — slows credential stuffing
GOOGLE_LOGIN_STATE_TTL = timedelta(minutes=15)


def _issue_session(db: Session, user: User, request: Request) -> SessionOut:
    token = new_session_token()
    expires = datetime.now(UTC) + timedelta(days=get_settings().session_days)
    db.add(UserSession(token_hash=hash_token(token), user_id=user.id, expires_at=expires,
                       user_agent=(request.headers.get("user-agent") or "")[:300]))
    user.last_login_at = datetime.now(UTC)
    db.execute(delete(UserSession).where(UserSession.expires_at < datetime.now(UTC)))
    db.commit()
    db.refresh(user)
    return SessionOut(token=token, expires_at=expires, user=ProfileOut(**_user_out(user, "admin", owner=True).model_dump(), timezone=user.timezone))


def _check_login(request: Request, token: str):
    from app.api.deps import client_ip
    if not _login_limiter.allow(client_ip(request)):
        raise HTTPException(429, "Too many sign-in attempts. Wait a minute and try again.")
    turnstile.verify(token)


@identity_router.post("/auth/token", status_code=204)
def token_login(body: LoginChallenge, request: Request):
    """Check a browser's installation token without issuing a session."""
    settings = get_settings()
    if settings.cloud_client_id:
        raise HTTPException(403, "Use SeenMesh Cloud to sign in")
    _check_login(request, body.turnstile_token)
    supplied = request.headers.get("x-auth-token", "")
    expected = settings.app_auth_token
    if not expected or not secrets.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(401, "Invalid access token")
    return Response(status_code=204)


@identity_router.post("/auth/login", response_model=SessionOut)
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    if get_settings().cloud_client_id:
        raise HTTPException(403, "Use SeenMesh Cloud to sign in")
    _check_login(request, body.turnstile_token)
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    if not verify_login_password(body.password, user.password_hash if user else None) or not user or not user.is_active:
        raise HTTPException(401, "Incorrect email or password")
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    return _issue_session(db, user, request)


@identity_router.post("/auth/signup", response_model=SessionOut, status_code=201)
def signup(body: SignupIn, request: Request, db: Session = Depends(get_db)):
    if get_settings().cloud_client_id:
        raise HTTPException(403, "Use SeenMesh Cloud to register")
    _check_login(request, body.turnstile_token)

    def create_personal_account(name, email, encoded):
        if db.scalar(select(User.id).where(func.lower(User.email) == email)):
            raise HTTPException(409, "This email is already registered")
        # User.personal_account_id gives each new owner an independent account.
        user = db.scalar(insert(User).values(email=email, name=name, password_hash=encoded,
                             google_link_required=True).on_conflict_do_nothing().returning(User))
        if user is None:
            raise HTTPException(409, "This email is already registered")
        return _issue_session(db, user, request)

    return register_password_account(name=body.full_name, email=body.email, password=body.password,
            confirmation=body.password_confirmation, create_account=create_personal_account)


# ------------------------------------------------------------------ Sign in with Google
@identity_router.get("/auth/google/login")
def google_login_start(db: Session = Depends(get_db)):
    # Preserve direct links only when sign-in does not require a challenge.
    if turnstile.public_config():
        raise HTTPException(403, turnstile.REJECTED)
    return _start_google_login(db)


@identity_router.post("/auth/google/login")
def google_login_post(request: Request, turnstile_token: str = Form("", alias="cf-turnstile-response"),
                      db: Session = Depends(get_db)):
    _check_login(request, turnstile_token)
    return _start_google_login(db)


def _start_google_login(db: Session):
    if get_settings().cloud_client_id:
        raise HTTPException(403, "Use SeenMesh Cloud to sign in")
    s = get_settings()
    if not s.google_login_enabled:
        raise HTTPException(404, "Google sign-in is not configured")
    db.execute(delete(GoogleLoginState).where(GoogleLoginState.expires_at < datetime.now(UTC)))
    state = secrets.token_urlsafe(24)
    db.add(GoogleLoginState(state=state, expires_at=datetime.now(UTC) + GOOGLE_LOGIN_STATE_TTL))
    db.commit()
    url = build_auth_url(s.google_oauth_client_id, s.google_login_redirect_uri, state, LOGIN_SCOPE,
                         access_type="online", prompt="select_account")
    return RedirectResponse(url=url, status_code=302)


GOOGLE_LINK_COOKIE = "seenmesh-google-link"
GOOGLE_CALLBACK_PATH = "/api/auth/google/callback"


@identity_router.post("/auth/google/link")
def start_google_link(request: Request, response: Response, principal: Principal = Depends(get_principal),
                      db: Session = Depends(get_db)):
    settings = get_settings()
    if settings.cloud_client_id or not settings.google_login_enabled:
        raise HTTPException(404, "Google linking unavailable")
    if not principal.user or not principal.user.google_link_required:
        raise HTTPException(409, "This account does not need Google linking")
    from app.api.deps import _bearer
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    db.add(GoogleLoginState(state=state, link_session_hash=hash_token(_bearer(request)),
                            expires_at=datetime.now(UTC) + GOOGLE_LOGIN_STATE_TTL))
    db.commit()
    response.set_cookie(GOOGLE_LINK_COOKIE, verifier, httponly=True, samesite="lax", path=GOOGLE_CALLBACK_PATH,
                        secure=settings.public_base_url.startswith("https://"),
                        max_age=int(GOOGLE_LOGIN_STATE_TTL.total_seconds()))
    return {"url": build_auth_url(settings.google_oauth_client_id, settings.google_login_redirect_uri, state,
                                  LOGIN_SCOPE, access_type="online", prompt="select_account", code_verifier=verifier)}


def _finish_google_link(db: Session, session_hash: str, identity) -> RedirectResponse:
    session = db.get(UserSession, session_hash, with_for_update=True)
    if not session or session.expires_at <= datetime.now(UTC):
        return _link_result("expired")
    user = db.get(User, session.user_id, with_for_update=True)
    if (not user or not user.is_active or not user.google_link_required
            or user.email.lower() != identity.email or len(identity.subject) > 64):
        return _link_result("mismatch")
    user.google_sub = identity.subject
    user.google_link_required = False
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(exc.orig, "sqlstate", None) != "23505":
            raise
        return _link_result("mismatch")
    return _link_result("linked")


def _link_result(status: str) -> RedirectResponse:
    response = RedirectResponse("/profile?google_link=" + status, status_code=303)
    response.delete_cookie(GOOGLE_LINK_COOKIE, path=GOOGLE_CALLBACK_PATH)
    return response


@identity_router.get("/auth/google/callback")
def google_login_callback(request: Request, state: str = Query(...), code: str | None = None,
                          error: str | None = None, db: Session = Depends(get_db)):
    if get_settings().cloud_client_id:
        raise HTTPException(403, "Use SeenMesh Cloud to sign in")
    flow = db.execute(delete(GoogleLoginState).where(GoogleLoginState.state == state)
                      .returning(GoogleLoginState.expires_at, GoogleLoginState.link_session_hash)).one_or_none()
    db.commit()
    linking = flow.link_session_hash if flow else None
    if flow is None or flow.expires_at < datetime.now(UTC):
        if linking:
            return _link_result("expired")
        return RedirectResponse(url="/#gauth_error=expired", status_code=302)
    if error or not code:
        if linking:
            return _link_result("cancelled")
        return RedirectResponse(url=f"/#gauth_error={error or 'access_denied'}", status_code=302)
    s = get_settings()
    verifier = request.cookies.get(GOOGLE_LINK_COOKIE) if linking else None
    if linking and not verifier:
        return _link_result("expired")
    try:
        identity = exchange_login_code(s.google_oauth_client_id, s.google_oauth_client_secret, code,
                                       s.google_login_redirect_uri, code_verifier=verifier)
    except UnverifiedGoogleEmail:
        if linking:
            return _link_result("mismatch")
        return RedirectResponse(url="/#gauth_error=unverified", status_code=302)
    except ProviderError:
        if linking:
            return _link_result("failed")
        return RedirectResponse(url="/#gauth_error=google", status_code=302)
    if linking:
        return _finish_google_link(db, linking, identity)
    email, sub = identity.email, identity.subject
    if len(sub) > 64:
        return RedirectResponse(url="/#gauth_error=google", status_code=302)

    by_email = select(User).where(func.lower(User.email) == email).with_for_update()
    user = db.scalar(by_email)
    if user is None:
        # Database uniqueness handles simultaneous first sign-ins. A Google-only login
        # has no password credential and receives the normal personal account UUID.
        db.execute(insert(User).values(email=email, google_sub=sub, name=(identity.name or "")[:200] or None,
                                       password_hash="!").on_conflict_do_nothing())
        user = db.scalar(by_email)
    if user is None or (user.google_sub and user.google_sub != sub):
        return RedirectResponse(url="/#gauth_error=mismatch", status_code=302)
    if not user.is_active:
        return RedirectResponse(url="/#gauth_error=disabled", status_code=302)
    if user.google_link_required:
        return RedirectResponse(url="/#gauth_error=link_required", status_code=302)
    if user.google_sub is None:
        user.google_sub = sub
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            if getattr(exc.orig, "sqlstate", None) != "23505":
                raise
            return RedirectResponse(url="/#gauth_error=mismatch", status_code=302)
    session = _issue_session(db, user, request)  # commits google_sub too
    return RedirectResponse(url=f"/#gauth={session.token}", status_code=302)


@identity_router.post("/auth/logout", status_code=204)
def logout(request: Request, db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    if get_settings().cloud_client_id:
        from fastapi import Response
        response = Response(status_code=204)
        cloud_auth.revoke(request.cookies[cloud_auth.SESSION])
        response.delete_cookie(cloud_auth.SESSION, secure=True, httponly=True)
        return response
    token = request.headers.get("x-auth-token") or request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if token:
        db.execute(delete(UserSession).where(UserSession.token_hash == hash_token(token)))
        db.commit()


def _user_out(user: User, role: str, active: bool = True, *, owner: bool = False) -> UserOut:
    return UserOut.model_validate(user).model_copy(update={"role": role, "is_active": user.is_active and active,
                                                    "is_account_owner": owner})


@router.get("/auth/accounts")
def accounts(request: Request, db: Session = Depends(get_db), principal: Principal = Depends(get_principal),
             system_access: bool = Depends(can_manage_system_settings)):
    if not principal.user:
        return []
    user = principal.user
    def option(owner, role, own):
        return {"id": owner.personal_account_id, "email": owner.email, "name": owner.account_display_name,
                "role": role, "is_own": own, "can_provision_password": user.personal_account_id == INITIAL_ACCOUNT,
                "can_manage_system_settings": system_access, "can_view_provider_status": system_access}
    if get_settings().shared_cloud:
        organization = db.get(Organization, user.organization_id)
        return [{"id": principal.account_id, "email": user.email, "name": organization.name,
                 "role": principal.account_role, "is_own": True, "can_provision_password": False,
                 "can_manage_system_settings": system_access, "can_view_provider_status": system_access}]
    if get_settings().cloud_client_id:
        owner = _account_owner(db, principal)
        return [dict(option(owner, principal.account_role, True), can_provision_password=False,
                     organization_switch_url=get_settings().cloud_console_url)]
    guests = db.execute(select(User, AccountMembership.role).join(
        AccountMembership, AccountMembership.account_id == User.personal_account_id
    ).where(AccountMembership.user_id == user.id, AccountMembership.is_active).order_by(User.email))
    accessible = [option(user, "admin", True), *(option(owner, role, False) for owner, role in guests)]
    selected = preferred_account(accessible, request.headers.get("x-preferred-account-id"))
    return [{**item, "is_selected": item["id"] == selected["id"]} for item in accessible]


def _account_owner(db: Session, principal: Principal) -> User:
    owner = db.scalar(select(User).where(User.personal_account_id == principal.account_id))
    if owner is None:
        raise HTTPException(404, "Workspace has no owner yet")
    return owner


def _workspace_name(db: Session, principal: Principal) -> str:
    if get_settings().shared_cloud:
        return db.get(Organization, principal.user.organization_id).name
    owner = _account_owner(db, principal)
    return owner.account_display_name or owner.email


@router.get("/account")
def account_settings(db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    return {"display_name": _workspace_name(db, principal)}


@router.patch("/account", response_model=AccountSettings)
def update_account_settings(body: AccountSettings, db: Session = Depends(get_db), principal: Principal = Depends(require_admin)):
    if get_settings().shared_cloud:
        raise HTTPException(409, "Manage the workspace name in Workspace settings")
    owner = _account_owner(db, principal)
    owner.account_display_name = body.display_name
    db.commit()
    return body


def profile_out(principal: Principal) -> ProfileOut:
    user = principal.user
    timezone = principal.directory_timezone if get_settings().shared_cloud else user.timezone
    return ProfileOut(**_user_out(user, principal.account_role or "admin").model_dump(), timezone=timezone)


@router.get("/auth/me", response_model=ProfileOut)
def me(principal: Principal = Depends(get_principal)):
    if principal.user is None:
        raise HTTPException(400, "Signed in with the system token, which is not a user account")
    return profile_out(principal)


@identity_router.post("/auth/cloud/select", response_model=UserOut)
def select_cloud_workspace(request: Request, principal: Principal = Depends(get_principal)):
    if not get_settings().shared_cloud:
        raise HTTPException(404, "Shared cloud workspace required")
    cloud_auth.identity(request.cookies[cloud_auth.SESSION], principal.account_id, remember=True)
    return _user_out(principal.user, principal.account_role)


@router.patch("/auth/me", response_model=ProfileOut)
def update_me(body: ProfileUpdate, db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    """Self-service profile edit. Changing role, email or active status still requires an administrator."""
    if get_settings().shared_cloud:
        raise HTTPException(403, "Manage your profile at /profile")
    if principal.user is None:
        raise HTTPException(400, "Signed in with the system token, which is not a user account")
    data = body.model_dump(exclude_unset=True)
    if "name" in data:
        principal.user.name = (data["name"] or "").strip() or None
    if "timezone" in data:
        principal.user.timezone = data["timezone"]
    db.commit()
    db.refresh(principal.user)
    return profile_out(principal)


@router.post("/auth/password", status_code=204)
def change_password(body: PasswordChange, db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    if get_settings().shared_cloud:
        raise HTTPException(403, "Manage your password at /profile")
    if principal.user is None:
        raise HTTPException(400, "System token has no password")
    if not verify_password(body.current_password, principal.user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    principal.user.password_hash = hash_password(body.new_password)
    principal.user.must_change_password = False
    # Sign out other sessions after a password change.
    db.execute(delete(UserSession).where(UserSession.user_id == principal.user.id))
    db.commit()


# ------------------------------------------------------------------ admin: invitations
@router.get("/invitations", response_model=list[InvitationOut])
def list_invitations(db: Session = Depends(get_db), principal: Principal = Depends(require_admin)):
    account = principal.account_id or INITIAL_ACCOUNT
    return db.scalars(select(Invitation).where(Invitation.account_id == account).order_by(Invitation.created_at)).all()


@router.post("/invitations", response_model=InvitationOut, status_code=201)
def invite(body: InvitationIn, db: Session = Depends(get_db), principal: Principal = Depends(require_admin)):
    """Invite an email whether or not it has a login. The person joins when they accept the link."""
    settings = get_settings()
    if settings.cloud_client_id and not settings.shared_cloud:
        raise HTTPException(409, "People join this workspace through SeenMesh Cloud")
    if body.role not in USER_ROLES:
        raise HTTPException(400, "Invalid workspace role")
    brand_roles: dict[str, str] = {}
    for assignment in body.brand_assignments if body.role != "admin" else []:
        if assignment.role not in MEMBER_ROLES:
            raise HTTPException(400, f"Brand role must be one of {MEMBER_ROLES}")
        brand = db.get(Brand, assignment.brand_id)
        if brand is None or brand.deleted_at is not None:
            raise HTTPException(404, "Brand not found")
        brand_roles[str(assignment.brand_id)] = assignment.role
    account = principal.account_id or INITIAL_ACCOUNT
    email = body.email.lower()
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if user is not None:
        member = db.get(AccountMembership, (account, user.id))
        owns = not settings.shared_cloud and user.personal_account_id == account
        if owns or (member and member.is_active):
            raise HTTPException(409, "This person already belongs to this workspace")
    invitation, token = invitations.create(db, account, email, body.role, brand_roles, principal.id)
    workspace = _workspace_name(db, principal) if principal.user else "Seenmesh"
    db.commit()
    db.refresh(invitation)
    link = invitations.invite_link(account, token)
    sent = invitations.send(email, link, workspace, principal.label if principal.user else "An administrator")
    return InvitationOut.model_validate(invitation).model_copy(update={"link": link, "email_sent": sent})


@router.delete("/invitations/{invitation_id}", status_code=204)
def revoke_invitation(invitation_id: uuid.UUID, db: Session = Depends(get_db), principal: Principal = Depends(require_admin)):
    invitation = db.get(Invitation, invitation_id)
    if invitation is None or invitation.account_id != (principal.account_id or INITIAL_ACCOUNT):
        raise HTTPException(404, "Invitation not found")
    db.delete(invitation)
    db.commit()


# ------------------------------------------------------------------ accepting an invitation with a local login
INVITATION_GONE = "This invitation is no longer valid. Ask for a new one."


def _local_invitation(db: Session, account: uuid.UUID, token: str) -> Invitation:
    if get_settings().cloud_client_id:
        raise HTTPException(404, "Not found")
    invitation = invitations.find(db, account, token)
    if invitation is None:
        raise HTTPException(404, INVITATION_GONE)
    return invitation


@identity_router.get("/auth/invitations/{account}/{token}", response_model=InvitationPreview)
def preview_invitation(account: uuid.UUID, token: str, db: Session = Depends(get_db)):
    invitation = _local_invitation(db, account, token)
    owner = db.scalar(select(User).where(User.personal_account_id == account))
    registered = db.scalar(select(User.id).where(func.lower(User.email) == invitation.email)) is not None
    return InvitationPreview(email=invitation.email, registered=registered,
                             workspace=(owner.account_display_name or owner.email) if owner else "Seenmesh")


@identity_router.post("/auth/invitations/{account}/{token}/accept", response_model=SessionOut | None)
def accept_invitation(account: uuid.UUID, token: str, body: InvitationAccept, request: Request,
                      db: Session = Depends(get_db)):
    """An existing login accepts while signed in. A new email sets its password here, which the link authorizes."""
    from app.api.deps import client_ip
    from app.identity.security import full_name, hash_password as checked_password
    if not _login_limiter.allow(client_ip(request)):
        raise HTTPException(429, "Too many attempts. Wait a minute and try again.")
    invitation = _local_invitation(db, account, token)
    user = db.scalar(select(User).where(func.lower(User.email) == invitation.email))
    if user is not None:
        principal = get_principal(request, db)
        if principal.user is None or principal.user.id != user.id:
            raise HTTPException(403, f"Sign in as {invitation.email} to accept this invitation")
        invitations.accept(db, invitation, user)
        db.commit()
        return None
    if body.password != body.password_confirmation:
        raise HTTPException(422, "Check the repeated password")
    user = User(email=invitation.email, name=full_name(body.full_name), role="member", google_link_required=True,
                password_hash=checked_password(body.password, invitation.email, text_salt=False))
    db.add(user)
    db.flush()
    invitations.accept(db, invitation, user)
    return _issue_session(db, user, request)


# ------------------------------------------------------------------ admin: users
@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), principal: Principal = Depends(require_admin)):
    account = principal.account_id
    has_membership = AccountMembership.user_id.is_not(None)
    visible = has_membership if get_settings().shared_cloud else or_(User.personal_account_id == account, has_membership)
    rows = db.execute(select(User, AccountMembership).outerjoin(AccountMembership, and_(
        AccountMembership.user_id == User.id, AccountMembership.account_id == account
    )).where(visible).order_by(User.created_at))
    return [_user_out(user, member.role, member.is_active) if member else _user_out(user, "admin", owner=True)
            for user, member in rows]


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, db: Session = Depends(get_db), principal: Principal = Depends(require_admin)):
    if body.role in MEMBER_ROLES:          # unified role: owner/editor/viewer implies a non-admin account
        account_role, brand_role = "member", body.role
    elif body.role in USER_ROLES:
        account_role, brand_role = body.role, body.brand_role
    else:
        raise HTTPException(400, f"role must be one of {ROLES}")
    if brand_role not in MEMBER_ROLES:
        raise HTTPException(400, f"brand_role must be one of {MEMBER_ROLES}")
    assignments = {pid: brand_role for pid in body.brand_ids}
    for assignment in body.brand_assignments:
        if assignment.role not in MEMBER_ROLES:
            raise HTTPException(400, f"Brand role must be one of {MEMBER_ROLES}")
        if assignment.brand_id in assignments:
            raise HTTPException(400, "Each brand can only be assigned once")
        assignments[assignment.brand_id] = assignment.role
    for pid in assignments:
        brand = db.get(Brand, pid)
        if brand is None or brand.deleted_at is not None:
            raise HTTPException(404, "Brand not found")
    account = principal.account_id or INITIAL_ACCOUNT
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    if user is None:
        # Only the installation owner provisions password logins. Other accounts can add existing
        # people or onboard a new email through verified Google sign-in.
        provision = principal.is_system or (principal.user and principal.user.personal_account_id == INITIAL_ACCOUNT)
        if not provision and not get_settings().google_login_enabled:
            raise HTTPException(400, "This email needs a SeenMesh login first. Contact the installation administrator.")
        if provision and not body.password and not get_settings().google_login_enabled:
            raise HTTPException(400, "Enter a temporary password for this new login.")
        password = body.password if provision else None
        user = User(email=body.email.lower(), name=body.name, password_hash=hash_password(password or secrets.token_urlsafe(32)),
                    role="member", must_change_password=bool(password and body.must_change_password))
        if principal.is_system and not db.scalar(select(User.id).where(User.personal_account_id == INITIAL_ACCOUNT)):
            user.personal_account_id = INITIAL_ACCOUNT
        db.add(user)
        db.flush()
    elif user.personal_account_id == account or db.get(AccountMembership, (account, user.id)):
        raise HTTPException(409, "This person already belongs to this workspace")
    if user.personal_account_id != account:
        db.add(AccountMembership(account_id=account, user_id=user.id, role=account_role))
    else:
        account_role = "admin"
    for pid, assigned_role in assignments.items():
        db.add(BrandMember(brand_id=pid, user_id=user.id, role=assigned_role))
    db.commit()
    db.refresh(user)
    return _user_out(user, account_role)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, body: UserUpdate, db: Session = Depends(get_db), principal: Principal = Depends(require_admin)):
    member = db.get(AccountMembership, (principal.account_id, user_id))
    if not member:
        raise HTTPException(400, "Only invited members can be updated")
    data = body.model_dump(exclude_unset=True)
    if data.keys() - {"role", "is_active"}:
        raise HTTPException(400, "Members manage their own login and profile")
    if "role" in data and data["role"] not in USER_ROLES:
        raise HTTPException(400, "Invalid workspace role")
    for key, value in data.items():
        setattr(member, key, value)
    db.commit()
    return _user_out(db.get(User, user_id), member.role, member.is_active)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: uuid.UUID, db: Session = Depends(get_db), principal: Principal = Depends(require_admin)):
    _remove_membership(db, principal.account_id, user_id)


@router.delete("/auth/accounts/{account_id}/membership", status_code=204)
def leave_account(account_id: uuid.UUID, db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    if principal.user is None:
        raise HTTPException(403, "Sign in to leave a workspace")
    if account_id == principal.user.personal_account_id:
        raise HTTPException(400, "You own this workspace")
    _remove_membership(db, account_id, principal.user.id)


def _remove_membership(db: Session, account_id: uuid.UUID, user_id: uuid.UUID):
    member = db.get(AccountMembership, (account_id, user_id), with_for_update=True)
    if member is None:
        raise HTTPException(404, "Workspace membership not found")
    # The switcher can target a joined account other than the one currently open.
    brands = Brand.__table__.c
    db.execute(delete(BrandMember).where(BrandMember.user_id == user_id,
        BrandMember.brand_id.in_(select(brands.id).where(brands.account_id == account_id))))
    db.delete(member)
    db.commit()


def _brand_user(db, brand, user_id):
    user = db.get(User, user_id)
    if user and user.personal_account_id == brand.account_id:
        return user, "admin"
    member = db.get(AccountMembership, (brand.account_id, user_id), with_for_update=True)
    if not user or not member or not member.is_active:
        raise HTTPException(404, "Member not found in this workspace")
    return user, member.role


# ------------------------------------------------------------------ brand membership
@router.get("/brands/{brand_id}/members", response_model=list[MemberOut])
def list_members(brand: Brand = Depends(get_brand), db: Session = Depends(get_db)):
    rows = db.execute(select(BrandMember, User, AccountMembership).join(User, User.id == BrandMember.user_id)
                      .outerjoin(AccountMembership, and_(AccountMembership.user_id == User.id,
                                                        AccountMembership.account_id == brand.account_id))
                      .where(BrandMember.brand_id == brand.id).order_by(User.email))
    result = []
    for m, u, membership in rows:
        owner = u.personal_account_id == brand.account_id
        if not owner and membership is None:
            continue
        role = "admin" if owner else membership.role
        result.append(MemberOut(user_id=u.id, email=u.email, name=u.name, role=m.role, user_role=role,
                                effective_role=unified_role(role, m.role), is_active=u.is_active and
                                (owner or membership.is_active), added_at=m.created_at))
    return result


@router.post("/brands/{brand_id}/members", response_model=MemberOut, status_code=201)
def add_member(body: MemberIn, brand: Brand = Depends(get_brand), db: Session = Depends(get_db),
               principal: Principal = Depends(get_principal)):
    from app.api.deps import member_role
    if not (principal.is_admin or member_role(db, brand.id, principal.id) == "owner"):
        raise HTTPException(403, "Only an administrator or the brand owner can add members")
    if body.role not in MEMBER_ROLES:
        raise HTTPException(400, f"role must be one of {MEMBER_ROLES}")
    user, role = _brand_user(db, brand, body.user_id)
    existing = db.scalar(select(BrandMember).where(BrandMember.brand_id == brand.id, BrandMember.user_id == user.id))
    if existing:
        existing.role = body.role
        member = existing
    else:
        member = BrandMember(brand_id=brand.id, user_id=user.id, role=body.role)
        db.add(member)
    db.commit()
    db.refresh(member)
    return MemberOut(user_id=user.id, email=user.email, name=user.name, role=member.role, user_role=role,
                     effective_role=unified_role(role, member.role), is_active=user.is_active,
                     added_at=member.created_at)


@router.put("/brands/{brand_id}/members/{user_id}/role", response_model=MemberOut)
def set_member_role(user_id: uuid.UUID, body: RoleIn, brand: Brand = Depends(get_brand),
                    db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    """Set a person's role on this brand without changing their account-level permissions."""
    from app.api.deps import member_role
    if body.role not in MEMBER_ROLES:
        raise HTTPException(400, f"role must be one of {MEMBER_ROLES}")
    user, role = _brand_user(db, brand, user_id)
    if principal.user is not None and principal.user.id == user.id:
        raise HTTPException(400, "You cannot change your own role")
    is_owner = bool(principal.id) and member_role(db, brand.id, principal.id) == "owner"
    if not (principal.is_admin or is_owner):
        raise HTTPException(403, "Only an administrator or the brand owner can change roles")
    member = db.scalar(select(BrandMember).where(BrandMember.brand_id == brand.id,
                                                   BrandMember.user_id == user.id))
    if member is None:
        member = BrandMember(brand_id=brand.id, user_id=user.id, role=body.role)
        db.add(member)
    else:
        member.role = body.role
    db.commit()
    db.refresh(member)
    db.refresh(user)
    return MemberOut(user_id=user.id, email=user.email, name=user.name, role=member.role, user_role=role,
                     effective_role=unified_role(role, member.role), is_active=user.is_active,
                     added_at=member.created_at)


@router.delete("/brands/{brand_id}/members/{user_id}", status_code=204)
def remove_member(user_id: uuid.UUID, brand: Brand = Depends(get_brand), db: Session = Depends(get_db),
                  principal: Principal = Depends(get_principal)):
    from app.api.deps import member_role
    if not (principal.is_admin or member_role(db, brand.id, principal.id) == "owner"):
        raise HTTPException(403, "Only an administrator or the brand owner can remove members")
    db.execute(delete(BrandMember).where(BrandMember.brand_id == brand.id, BrandMember.user_id == user_id))
    db.commit()


@router.get("/organization", dependencies=[Depends(require_system_admin)])
def installation_organization(db: Session = Depends(get_db)):
    organization = db.get(Organization, 1)
    return {"id": organization.id, "name": organization.name, "console_url": get_settings().cloud_console_url,
            "can_rename": True}


@router.patch("/organization", dependencies=[Depends(require_system_admin)])
def rename_installation(body: AccountSettings, db: Session = Depends(get_db)):
    organization = db.get(Organization, 1)
    organization.name = body.display_name
    db.commit()
    return {"name": organization.name}
