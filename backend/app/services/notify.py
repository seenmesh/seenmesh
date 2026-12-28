"""Notifications: recorded in-app always, emailed when SMTP is configured.

Email failures never block the work that raised the notification — the record persists and can be retried.
"""
from __future__ import annotations

import smtplib
import ssl
import uuid
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.account import AccountMembership
from app.models import Notification, Brand, BrandMember, User

log = get_logger("notify")


def notify(db: Session, *, title: str, kind: str, user_id: uuid.UUID | None = None, brand_id: uuid.UUID | None = None,
           body: str | None = None, severity: str = "info", link: str | None = None, data: dict[str, Any] | None = None,
           dedupe_key: str | None = None, email: bool = True) -> Notification | None:
    """Create one notification. If dedupe_key matches an unread one for the same user, skip (returns None)."""
    if dedupe_key:
        existing = db.scalar(select(Notification).where(Notification.dedupe_key == dedupe_key,
                                                        Notification.user_id == user_id, Notification.read_at.is_(None)))
        if existing is not None:
            return None
    n = Notification(user_id=user_id, brand_id=brand_id, kind=kind, severity=severity, title=title[:300],
                     body=body, link=link, data=data or {}, dedupe_key=dedupe_key,
                     email_pending=bool(email and user_id is not None))
    db.add(n)
    db.flush()
    return n


def notify_brand(db: Session, brand_id: uuid.UUID, *, roles: tuple[str, ...] = ("owner", "editor"), admins: bool = True,
                   **kwargs: Any) -> int:
    """Notify every member of a brand (and optionally all admins). Returns how many notifications were created."""
    link = kwargs.get("link")
    if link and link.startswith("/"):
        brand = db.get(Brand, brand_id)
        if brand and not link.startswith(f"/brand/{brand.slug}/"):
            link = link.removeprefix(f"/{brand.slug}") if link.startswith(f"/{brand.slug}/") else link
            kwargs["link"] = f"/brand/{brand.slug}{'/overview' if link == '/' else link}"
    account = db.scalar(select(Brand.account_id).where(Brand.id == brand_id, Brand.deleted_at.is_(None)))
    if account is None:
        return 0
    members = select(BrandMember.user_id).where(BrandMember.brand_id == brand_id, BrandMember.role.in_(roles))
    allowed = User.id.in_(members)
    if admins:
        allowed = or_(allowed, User.personal_account_id == account, AccountMembership.role == "admin")
    recipients = db.scalars(select(User.id).outerjoin(AccountMembership, and_(
        AccountMembership.user_id == User.id, AccountMembership.account_id == account
    )).where(User.is_active, or_(User.personal_account_id == account, AccountMembership.is_active), allowed)).all()
    made = 0
    for uid in recipients:
        key = kwargs.get("dedupe_key")
        per_user = {**kwargs, "dedupe_key": f"{key}:{uid}" if key else None}
        if notify(db, user_id=uid, brand_id=brand_id, **per_user) is not None:
            made += 1
    return made


# ----------------------------------------------------------------------- email delivery
def send_email(to: str, subject: str, text: str, html: str | None = None) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr(("Seenmesh", s.smtp_from))
    msg["To"] = to
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    tls = ssl.create_default_context()
    implicit_tls = s.smtp_port == 465
    connection = (smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=30, context=tls)
                  if implicit_tls else smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30))
    with connection as server:
        if not implicit_tls and s.smtp_starttls:
            server.starttls(context=tls)
        if s.smtp_user:
            server.login(s.smtp_user, s.smtp_password)
        server.send_message(msg)


def flush_email_queue(db: Session, limit: int = 100) -> dict[str, int]:
    """Send any notifications marked email_pending. Called by the worker; a no-op when SMTP is not configured."""
    s = get_settings()
    active = select(Brand.id).where(Brand.deleted_at.is_(None))
    pending = db.scalars(select(Notification).where(
        Notification.email_pending.is_(True),
        or_(Notification.brand_id.is_(None), Notification.brand_id.in_(active)),
    ).limit(limit)).all()
    if not pending:
        return {"sent": 0, "skipped": 0, "failed": 0}
    if not s.email_enabled:
        for n in pending:  # nothing to send to; stop trying but keep the in-app record
            n.email_pending = False
        db.commit()
        return {"sent": 0, "skipped": len(pending), "failed": 0}
    emails = {u.id: u.email for u in db.scalars(select(User).where(User.id.in_([n.user_id for n in pending if n.user_id]))).all()}
    sent = failed = 0
    for n in pending:
        to = emails.get(n.user_id)
        if not to:
            n.email_pending = False
            continue
        try:
            link = _notification_url(n)
            send_email(to, f"[Seenmesh] {n.title}", (n.body or n.title) + (f"\n\n{link}" if link else ""),
                        _html_email(n, link))
            n.emailed_at = datetime.now(UTC)
            n.email_pending = False
            sent += 1
        except Exception as exc:  # noqa: BLE001 — leave email_pending=True to retry next cycle
            log.warning("email.failed", notification_id=str(n.id), error=str(exc))
            failed += 1
    db.commit()
    return {"sent": sent, "skipped": 0, "failed": failed}


def _notification_url(notification: Notification) -> str:
    link = notification.link
    if not link:
        return ""
    if link.startswith(("https://", "http://")):
        return link
    settings = get_settings()
    base = settings.public_base_url.rstrip("/")
    if settings.notification_item_base_url:
        return f"{settings.notification_item_base_url.rstrip('/')}/{notification.id}"
    if settings.shared_cloud and base == settings.cloud_issuer.rstrip("/"):
        from app.core.tenancy import active_worker_org
        if active_worker_org():
            base += f"/dashboard/workspaces/{active_worker_org()}"
    return f"{base}{link}"


def _html_email(n: Notification, link: str) -> str:
    cta = f'<p><a href="{link}" style="color:#2563eb">Open in Seenmesh</a></p>' if link else ""
    body = (n.body or "").replace("\n", "<br>")
    return (f'<div style="font-family:system-ui,sans-serif;max-width:640px">'
            f'<h2 style="margin:0 0 8px">{n.title}</h2><div style="color:#334155">{body}</div>{cta}'
            f'<hr style="border:none;border-top:1px solid #e2e8f0;margin:16px 0">'
            f'<p style="color:#94a3b8;font-size:12px">Seenmesh — customer acquisition intelligence</p></div>')
