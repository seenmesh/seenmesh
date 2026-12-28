"""Invite a person to a workspace by email. They join only after opening the link as that email's owner."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from html import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import hash_token, new_session_token
from app.models import Brand, BrandMember, Invitation, User
from app.models.account import AccountMembership
from app.services.notify import send_email

INVITE_DAYS = 7
log = get_logger("invitations")


def invite_link(account: uuid.UUID, token: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/invite/{account}/{token}"


def create(db: Session, account: uuid.UUID, email: str, role: str, brand_roles: dict[str, str],
           invited_by: uuid.UUID | None) -> tuple[Invitation, str]:
    """Create the invitation, or replace the link of one already pending for this email."""
    token = new_session_token()
    row = db.scalar(select(Invitation).where(Invitation.account_id == account, Invitation.email == email))
    if row is None:
        row = Invitation(account_id=account, email=email)
        db.add(row)
    row.role, row.brand_roles, row.invited_by = role, brand_roles, invited_by
    row.token_hash = hash_token(token)
    row.expires_at = datetime.now(UTC) + timedelta(days=INVITE_DAYS)
    return row, token


def find(db: Session, account: uuid.UUID, token: str) -> Invitation | None:
    return db.scalar(select(Invitation).where(
        Invitation.account_id == account, Invitation.token_hash == hash_token(token),
        Invitation.expires_at > datetime.now(UTC)).with_for_update())


def accept(db: Session, invitation: Invitation, user: User) -> None:
    """Give the person the invited workspace role and brand access, then retire the invitation."""
    account = invitation.account_id
    if user.personal_account_id != account:
        member = db.get(AccountMembership, (account, user.id))
        if member is None:
            db.add(AccountMembership(account_id=account, user_id=user.id, role=invitation.role))
        else:
            member.role, member.is_active = invitation.role, True
    for brand_id, role in (invitation.brand_roles if invitation.role != "admin" else {}).items():
        # A brand may have been deleted since the invitation was sent.
        # Read the table directly: the caller's session may be scoped to a different workspace.
        brands = Brand.__table__.c
        brand = db.scalar(select(brands.id).where(brands.id == uuid.UUID(brand_id), brands.account_id == account,
                                                 brands.deleted_at.is_(None)))
        if brand is None:
            continue
        existing = db.scalar(select(BrandMember).where(BrandMember.brand_id == brand, BrandMember.user_id == user.id))
        if existing:
            existing.role = role
        else:
            db.add(BrandMember(brand_id=brand, user_id=user.id, role=role))
    db.delete(invitation)


def send(email: str, link: str, workspace: str, inviter: str) -> bool:
    """Email the link. Returns False when email is not configured or delivery failed, so the link can be shared by hand."""
    if not get_settings().email_enabled:
        return False
    subject = f"You're invited to join {workspace} on Seenmesh"
    text = (f"{inviter} invited you to join {workspace} on Seenmesh.\n\nAccept the invitation:\n{link}\n\n"
            f"The link expires in {INVITE_DAYS} days and only works for {email}. "
            "If you were not expecting this, ignore this email.")
    html = (f"<p>{escape(inviter)} invited you to join <strong>{escape(workspace)}</strong> on Seenmesh.</p>"
            f'<p><a href="{escape(link)}">Accept the invitation</a></p>'
            f"<p>The link expires in {INVITE_DAYS} days and only works for {escape(email)}. "
            "If you were not expecting this, ignore this email.</p>")
    try:
        send_email(email, subject, text, html=html)
    except OSError as exc:
        log.warning("invitation.email_failed", error=str(exc))
        return False
    return True
