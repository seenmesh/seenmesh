"""Generic account allowances, independent of payment providers and plan definitions.

Usage is reserved in a short, separate transaction before external work. A caller
rollback cannot undo a dispatched request. Unsettled reservations still count
against capacity, including when the worker dies. No transaction spans a network call.
"""
from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from uuid import UUID, uuid4

from sqlalchemy import create_engine, func, select, text, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import AccountPolicy, Brand, UsageEntry
from app.services.usage import BudgetExceeded

METRICS = ("jobs", "checks", "crawl_urls", "ai_calls", "provider_requests", "storage_bytes")
LABELS = {"checks": "AI visibility checks", "crawl_urls": "Crawled URLs", "ai_calls": "AI calls",
          "provider_requests": "Provider requests", "jobs": "Jobs", "storage_bytes": "Raw data storage"}


def _account(db: Session) -> UUID | None:
    if isinstance(db, Session) and isinstance(db.info, dict):
        return db.info.get("tenant_id") or db.info.get("account_id")
    return None


def get_policy(db: Session) -> AccountPolicy | None:
    account = _account(db)
    policy = db.get(AccountPolicy, account, populate_existing=True) if account else None
    if policy is None and get_settings().require_account_policy:
        raise BudgetExceeded("Account limits are unavailable. Please contact support.")
    return policy


def current(policy: AccountPolicy, now: datetime) -> bool:
    return policy.enabled and policy.starts_at <= now < policy.ends_at


def require_active(db: Session, brand_id: UUID | None = None) -> AccountPolicy | None:
    policy = get_policy(db)
    if policy is None:
        return None
    if not current(policy, datetime.now(UTC)):
        raise BudgetExceeded("Monitoring is paused for this account. Existing reports are still available.")
    if brand_id is not None:
        # On a downgrade retain all history and keep the oldest authorized brands running.
        allowed = select(Brand.id).where(Brand.account_id == policy.account_id).order_by(
            Brand.created_at, Brand.id).limit(policy.limits["brands"])
        if not db.scalar(select(Brand.id).where(Brand.id == brand_id, Brand.id.in_(allowed))):
            raise BudgetExceeded("This brand is outside the active brand allowance.")
    return policy


def lock_account(db: Session, purpose: str) -> None:
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": f"allowance:{_account(db)}:{purpose}"})


def check_new_brand(db: Session) -> None:
    policy = require_active(db)
    if policy is not None:
        lock_account(db, "brands")
        if db.scalar(select(func.count()).select_from(Brand).where(
                Brand.account_id == policy.account_id)) >= policy.limits["brands"]:
            raise BudgetExceeded("Active brand allowance reached. Remove a brand or increase the allowance.")


def _entries(account: UUID, starts_at: datetime, ends_at: datetime):
    return (UsageEntry.account_id == account, UsageEntry.created_at >= starts_at, UsageEntry.created_at < ends_at)


def check_capacity(db: Session, policy: AccountPolicy, metric: str, amount: int, *, up_to: bool = False) -> int:
    total = db.scalar(select(func.sum(func.coalesce(UsageEntry.actual, UsageEntry.reserved))).where(
        *_entries(policy.account_id, policy.starts_at, policy.ends_at), UsageEntry.metric == metric)) or 0
    remaining = max(0, policy.limits[metric] - int(total))
    if up_to and remaining:
        return min(remaining, amount)
    if amount > remaining:
        raise BudgetExceeded(f"{LABELS[metric]} allowance exceeded. {remaining:,} remaining, "
                             f"{amount:,} requested. Resets {policy.ends_at:%Y-%m-%d %H:%M UTC}.")
    return amount


def account_usage(db: Session) -> dict:
    account = _account(db)
    policy = get_policy(db)
    now = datetime.now(UTC)
    start = policy.starts_at if policy else now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = policy.ends_at if policy else (start + timedelta(days=32)).replace(day=1)
    used = dict.fromkeys(METRICS, 0)
    reserved = dict.fromkeys(METRICS, 0)
    for key, consumed, held in db.execute(select(
            UsageEntry.metric, func.sum(UsageEntry.actual),
            func.sum(UsageEntry.reserved).filter(UsageEntry.actual.is_(None)))
            .where(*_entries(account, start, end)).group_by(UsageEntry.metric)):
        used[key], reserved[key] = int(consumed or 0), int(held or 0)
    used["brands"] = db.scalar(select(func.count()).select_from(Brand).where(Brand.account_id == account))
    limits = dict(policy.limits) if policy else {}
    schedules = limits.pop("schedule_intervals", {})
    return {"managed": policy is not None, "enabled": policy is None or current(policy, now),
            "starts_at": start, "ends_at": end, "limits": limits, "used": used, "reserved": reserved,
            "schedules": schedules}


def charge_job(db: Session, job, account: UUID) -> None:
    """Record an execution attempt atomically with the claim. Retries are new attempts."""
    policy = require_active(db, job.brand_id)
    if policy:
        check_capacity(db, policy, "jobs", 1)
    db.add(UsageEntry(account_id=account, metric="jobs", brand_id=job.brand_id, job_id=job.id,
                      operation=job.task_type, reserved=1, actual=1, settled_at=datetime.now(UTC)))


@dataclass
class Reservation(AbstractContextManager):
    db: Session
    entry_id: UUID | None
    amount: int
    closed: bool = False

    def settle(self, actual: int) -> None:
        if self.closed or self.entry_id is None:
            return
        if not isinstance(actual, int) or actual < 0:
            raise ValueError("Usage must be a nonnegative integer")
        # Never discard a provider overrun. Count it in full and block subsequent work.
        with _independent(self.db) as ledger, ledger.begin():
            ledger.execute(update(UsageEntry).where(
                UsageEntry.account_id == _account(self.db), UsageEntry.id == self.entry_id,
                UsageEntry.actual.is_(None)).values(actual=actual, settled_at=func.clock_timestamp()))
        self.closed = True

    def __exit__(self, exc_type, exc_value, traceback):
        self.settle(self.amount)


@lru_cache(maxsize=1)
def _ledger_engine(url):
    # Request sessions can occupy the entire application pool while awaiting
    # a reservation. Give these short transactions their own bounded pool.
    return create_engine(url, pool_size=4, max_overflow=0, pool_pre_ping=True)


def _independent(db: Session) -> Session:
    engine = db.get_bind().engine
    return Session(bind=_ledger_engine(engine.url),
                   info={"tenant_id": db.info.get("tenant_id"), "account_id": _account(db)})


def reserve(db: Session, metric: str, amount: int, *, brand_id: UUID | None = None,
            job_id: UUID | None = None, operation: str | None = None, up_to: bool = False) -> Reservation:
    if metric not in METRICS or not isinstance(amount, int) or amount < 0:
        raise ValueError("Invalid usage reservation")
    account = _account(db)
    if account is None and not get_settings().require_account_policy:
        return Reservation(db, None, amount)
    if account is None:
        raise BudgetExceeded("An account is required to authorize work.")
    entry_id = uuid4()
    with _independent(db) as ledger, ledger.begin():
        lock_account(ledger, metric)
        policy = require_active(ledger, brand_id)
        if policy:
            amount = check_capacity(ledger, policy, metric, amount, up_to=up_to)
        ledger.add(UsageEntry(id=entry_id, account_id=account, brand_id=brand_id, job_id=job_id,
                              operation=operation, metric=metric, reserved=amount))
    return Reservation(db, entry_id, amount)
