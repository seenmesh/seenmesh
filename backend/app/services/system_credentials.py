"""Deployment credentials saved from System settings.

A saved value is used only while its environment variable is empty, so the environment always takes priority.
Every reader keeps using the settings object. This module fills in the variables the environment left blank.
"""
from __future__ import annotations

import threading
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_engine
from app.core.logging import get_logger
from app.core.secrets import decrypt_credentials, encrypt_credentials
from app.models.provider import SystemCredential
from app.services.providers import ENV_CREDENTIALS

log = get_logger("system_credentials")
REFRESH_SECONDS = 10
MAX_LENGTH = 4000

_lock = threading.RLock()
_environment: dict[str, str] | None = None  # What the process started with, before any saved value was applied.
_applied: dict[str, str] = {}
_version = None


class Rejected(ValueError):
    """The submitted value cannot be saved. The message is safe to show."""


class Locked(Rejected):
    """The environment already supplies this variable."""


def variables() -> set[str]:
    return {name for fields in ENV_CREDENTIALS.values() for name in fields.values()}


def blank(value: str) -> bool:
    return not any(part.strip() for part in (value or "").split(","))


def _baseline() -> dict[str, str]:
    global _environment
    if _environment is None:
        settings = get_settings()
        _environment = {name: getattr(settings, name.lower(), "") for name in variables()}
    return _environment


def from_environment(name: str) -> bool:
    return not blank(_baseline().get(name, ""))


def saved_in_use(name: str) -> bool:
    """True while the running value is the saved one, not one a deployment or a test supplied."""
    value = _applied.get(name)
    return bool(value) and getattr(get_settings(), name.lower(), "") == value


def refresh(db: Session | None = None) -> None:
    """Apply saved values to the variables the environment left empty. Cheap when nothing changed."""
    global _applied, _version
    with _lock:
        baseline = _baseline()
        if db is None:
            with Session(get_engine()) as own:
                rows = own.scalars(select(SystemCredential)).all()
        else:
            rows = db.scalars(select(SystemCredential)).all()
        version = tuple(sorted((row.variable, row.updated_at.isoformat()) for row in rows))
        if version == _version:
            return
        saved = {}
        for row in rows:
            if row.variable not in baseline:
                continue
            try:
                saved[row.variable] = str(decrypt_credentials(row.encrypted).get("value") or "")
            except ValueError:
                # A changed APP_SECRET_KEY leaves the row unreadable. Treat it as unset and never log the value.
                log.warning("system_credentials.unreadable", variable=row.variable)
        settings = get_settings()
        applied = {}
        for name, initial in baseline.items():
            value = initial
            if blank(initial) and not blank(saved.get(name, "")):
                value = applied[name] = saved[name]
            setattr(settings, name.lower(), value)
        _applied, _version = applied, version


def save(db: Session, values: dict[str, str], allowed: set[str]) -> None:
    """Store or clear values. An empty value removes the saved one."""
    baseline = _baseline()
    cleaned = {}
    for name, value in values.items():
        if name not in allowed or name not in baseline:
            raise Rejected("This credential cannot be changed here.")
        # Paired credentials match by comma position, so keep empty positions.
        value = ",".join(part.strip() for part in value.split(","))
        if len(value) > MAX_LENGTH or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise Rejected("Enter the value on one line, without control characters.")
        if not blank(value) and from_environment(name):
            raise Locked(f"{name} is set in the deployment environment. Change it there.")
        cleaned[name] = "" if blank(value) else value
    with _lock:
        for name, value in sorted(cleaned.items()):
            row = db.get(SystemCredential, name, with_for_update=True)
            if not value:
                if row is not None:
                    db.delete(row)
                continue
            if row is None:
                row = SystemCredential(variable=name)
                db.add(row)
            row.encrypted = encrypt_credentials({"value": value})
            row.updated_at = datetime.now(UTC)
        db.commit()
        refresh(db)


def start(stop: threading.Event | None = None) -> None:
    """Load saved values now and keep following changes made by other processes."""
    stop = stop or threading.Event()

    def attempt():
        try:
            refresh()
        except Exception as exc:  # noqa: BLE001 — a database hiccup must not stop the service
            log.warning("system_credentials.refresh_failed", error=type(exc).__name__)

    def follow():
        while not stop.wait(REFRESH_SECONDS):
            attempt()

    attempt()
    threading.Thread(target=follow, name="system-credentials", daemon=True).start()
