"""Deployment credentials: one from the environment, more saved from System settings.

The environment supplies at most one key, or one pair, per provider. It is always entry 1. Entries saved in
System settings follow it, and all of them are used together. Every reader keeps using the settings object, where
this module writes the combined comma-separated list.
"""
from __future__ import annotations

import threading
from datetime import UTC, datetime
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_engine
from app.core.logging import get_logger
from app.core.secrets import decrypt_credentials, encrypt_credentials
from app.models.provider import SystemCredential
from app.services.providers import ENV_CREDENTIALS, OPTIONAL_VARIABLES

log = get_logger("system_credentials")
REFRESH_SECONDS = 10
MAX_LENGTH = 500
MAX_ENTRIES = 20

_lock = threading.RLock()
_environment: dict[str, str] | None = None  # What the process started with, before any saved entry was applied.
_applied: dict[str, str] = {}
_saved: dict[str, list[str]] = {}
_version = None


class Rejected(ValueError):
    """The submitted change cannot be saved. The message is safe to show."""


def groups() -> list[tuple[str, ...]]:
    """Variables that form one credential, such as a login with its password."""
    return list(dict.fromkeys(tuple(fields.values()) for fields in ENV_CREDENTIALS.values()))


def variables() -> set[str]:
    return {name for group in groups() for name in group}


def _first(value: str) -> str:
    return next((part.strip() for part in (value or "").split(",") if part.strip()), "")


def _baseline() -> dict[str, str]:
    global _environment
    if _environment is None:
        settings = get_settings()
        _environment = {}
        for name in variables():
            value = getattr(settings, name.lower(), "") or ""
            _environment[name] = _first(value)
            if _environment[name] != value.strip():
                # The environment holds one key. More are added in System settings.
                log.warning("system_credentials.extra_environment_values_ignored", variable=name)
    return _environment


def _environment_entries(group: tuple[str, ...]) -> int:
    return int(any(_baseline()[name] for name in group))


def saved_positions(group: tuple[str, ...]) -> set[int]:
    """Positions holding saved entries, while the running values are still the ones applied here."""
    settings = get_settings()
    if not group or any(name not in _applied or getattr(settings, name.lower(), "") != _applied[name] for name in group):
        return set()
    first = _environment_entries(group) + 1
    return set(range(first, first + len(_saved.get(group[0], []))))


def origins(group: tuple[str, ...]) -> dict[str, list[str]]:
    """Where each variable's values come from: the environment, entries saved here, or both."""
    saved, baseline = bool(saved_positions(group)), _baseline()
    return {name: [label for label, present in (("environment", bool(baseline.get(name))),
                                                ("saved", saved and any(_saved.get(name, [])))) if present]
            for name in group}


def _read(db: Session):
    rows = db.scalars(select(SystemCredential)).all()
    version = tuple(sorted((row.variable, row.updated_at.isoformat()) for row in rows))
    return rows, version


def _decode(row) -> list[str]:
    try:
        data = decrypt_credentials(row.encrypted)
    except ValueError:
        # A changed APP_SECRET_KEY leaves the row unreadable. Treat it as unset and never log the value.
        log.warning("system_credentials.unreadable", variable=row.variable)
        return []
    values = data.get("values")
    return [str(value) for value in values] if isinstance(values, list) else []


def refresh(db: Session | None = None) -> None:
    """Write the environment entry followed by the saved entries to the settings. Cheap when nothing changed."""
    global _applied, _saved, _version
    with _lock:
        baseline = _baseline()
        if db is None:
            with Session(get_engine()) as own:
                rows, version = _read(own)
        else:
            rows, version = _read(db)
        if version == _version:
            return
        stored = {row.variable: _decode(row) for row in rows if row.variable in baseline}
        settings = get_settings()
        applied, saved = {}, {}
        for group in groups():
            # Keep the members of a pair aligned even if one row is missing or unreadable.
            count = min(len(stored.get(name, [])) for name in group)
            lead = _environment_entries(group)
            for name in group:
                saved[name] = stored.get(name, [])[:count]
                applied[name] = ",".join(([baseline[name]] if lead else []) + saved[name])
                setattr(settings, name.lower(), applied[name])
        _applied, _saved, _version = applied, saved, version


def _clean(name: str, value: str) -> str:
    value = (value or "").strip()
    if len(value) > MAX_LENGTH or "," in value or any(ord(c) < 33 or ord(c) == 127 for c in value):
        raise Rejected("Enter one value per field, without spaces, commas or line breaks.")
    if value and name.endswith("_BASE_URL"):
        try:
            parts = urlsplit(value)
            valid = parts.scheme in ("http", "https") and bool(parts.hostname) and not parts.username and not parts.password
        except ValueError:
            valid = False
        if not valid:
            raise Rejected("Enter the API base URL, starting with http:// or https://, without a username or password.")
        value = value.rstrip("/")
    return value


def change(db: Session, group: tuple[str, ...], add: list[dict[str, str]], remove: list[int]) -> None:
    """Remove saved entries by their position, then append new ones. The environment entry cannot be changed."""
    if not group or group not in groups():
        raise Rejected("This credential cannot be changed here.")
    baseline = _baseline()
    with _lock:
        rows = {name: db.get(SystemCredential, name, with_for_update=True) for name in sorted(group)}
        lists = {name: _decode(row) if row is not None else [] for name, row in rows.items()}
        count = min(len(values) for values in lists.values())
        entries = [tuple(lists[name][index] for name in group) for index in range(count)]
        lead = _environment_entries(group)
        doomed = set()
        for position in remove:
            index = position - lead - 1
            if not 0 <= index < count:
                raise Rejected("That entry is set in the deployment environment or no longer exists. Reload and try again.")
            doomed.add(index)
        entries = [entry for index, entry in enumerate(entries) if index not in doomed]
        existing = set(entries) | ({tuple(baseline[name] for name in group)} if lead else set())
        for item in add:
            if set(item) - set(group):
                raise Rejected("This credential cannot be changed here.")
            entry = tuple(_clean(name, item.get(name, "")) for name in group)
            missing = [name for name, value in zip(group, entry) if not value and name not in OPTIONAL_VARIABLES]
            if missing:
                raise Rejected(f"Enter {' and '.join(missing)}.")
            if entry in existing:
                raise Rejected("This entry is already listed.")
            existing.add(entry)
            entries.append(entry)
        if len(entries) > MAX_ENTRIES:
            raise Rejected(f"Save up to {MAX_ENTRIES} entries per provider.")
        now = datetime.now(UTC)
        for column, name in enumerate(group):
            row = rows[name]
            if not entries:
                if row is not None:
                    db.delete(row)
                continue
            if row is None:
                row = SystemCredential(variable=name)
                db.add(row)
            row.encrypted = encrypt_credentials({"values": [entry[column] for entry in entries]})
            row.updated_at = now
        db.commit()
        refresh(db)


def start(stop: threading.Event | None = None) -> None:
    """Load saved entries now and keep following changes made by other processes."""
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
