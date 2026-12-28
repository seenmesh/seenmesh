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

from sqlalchemy import case, create_engine, func, select, text, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import AccountPolicy, Brand, CollectionJob, UsageEntry
from app.services.credits import CREDIT_METRIC, CreditRate, affordable_units, credit_totals, rate_for
from app.services.credit_notifications import notify_credit_threshold
from app.services.recurrence import repeat_limits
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
        raise BudgetExceeded("Workspace limits are unavailable. Please contact support.")
    return policy


def current(policy: AccountPolicy, now: datetime) -> bool:
    return policy.enabled and policy.starts_at <= now < policy.ends_at


def monitored_brand_ids(policy: AccountPolicy | None):
    active = select(Brand.id).where(Brand.deleted_at.is_(None))
    if policy is None:
        return active
    if not current(policy, datetime.now(UTC)):
        return active.where(False)
    return active.where(Brand.account_id == policy.account_id).order_by(
        func.coalesce(Brand.restored_at, Brand.created_at), Brand.id).limit(policy.limits["brands"])


def require_active(db: Session, brand_id: UUID | None = None, *, lock_brand: bool = False) -> AccountPolicy | None:
    policy = get_policy(db)
    if policy is not None and not current(policy, datetime.now(UTC)):
        raise BudgetExceeded("Monitoring is paused for this workspace. Existing reports are still available.")
    if brand_id is not None:
        active = select(Brand.id).where(Brand.id == brand_id, Brand.deleted_at.is_(None))
        if lock_brand:
            # Admission and manual retry must finish before deletion cancels the queue.
            active = active.with_for_update(read=True)
        if policy is not None:
            active = active.where(Brand.id.in_(monitored_brand_ids(policy)))
        if db.scalar(active) is None:
            if policy is not None:
                raise BudgetExceeded("This brand is outside the active brand allowance.")
            raise BudgetExceeded("This brand is unavailable.")
    return policy


def lock_account(db: Session, purpose: str) -> None:
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": f"allowance:{_account(db)}:{purpose}"})


def check_new_brand(db: Session) -> None:
    policy = require_active(db)
    if policy is not None:
        lock_account(db, "brands")
        if db.scalar(select(func.count()).select_from(Brand).where(
                Brand.account_id == policy.account_id, Brand.deleted_at.is_(None))) >= policy.limits["brands"]:
            raise BudgetExceeded("Active brand allowance reached. Remove a brand or increase the allowance.")


def _entries(account: UUID, starts_at: datetime, ends_at: datetime):
    return (UsageEntry.account_id == account, UsageEntry.created_at >= starts_at, UsageEntry.created_at < ends_at)


def check_capacity(db: Session, policy: AccountPolicy, metric: str, amount: int, *,
                   operation: str | None = None, up_to: bool = False) -> int:
    if "credits" in policy.limits and metric not in ("jobs", "storage_bytes"):
        rate = rate_for(policy.limits, metric, operation)
        return affordable_units(db, policy, rate, amount, up_to=up_to) if rate else amount

    total = db.scalar(select(func.sum(func.coalesce(UsageEntry.actual, UsageEntry.reserved))).where(
        *_entries(policy.account_id, policy.starts_at, policy.ends_at), UsageEntry.metric == metric)) or 0
    remaining = max(0, policy.limits[metric] - int(total))
    if up_to and remaining:
        return min(remaining, amount)
    if amount > remaining:
        if "credits" in policy.limits:
            raise BudgetExceeded(f"{LABELS[metric]} safety limit reached. Contact support for higher capacity.")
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
    breakdown = {}
    # One snapshot keeps the balance and its breakdown consistent during settlement.
    category = case((UsageEntry.metric == CREDIT_METRIC, UsageEntry.operation))
    for key, activity, consumed, held in db.execute(select(
            UsageEntry.metric, category, func.sum(UsageEntry.actual),
            func.sum(UsageEntry.reserved).filter(UsageEntry.actual.is_(None)))
            .where(*_entries(account, start, end)).group_by(UsageEntry.metric, category)):
        if key == CREDIT_METRIC:
            if consumed:
                breakdown[activity] = int(consumed) / 10
            used[key] = used.get(key, 0) + int(consumed or 0)
            reserved[key] = reserved.get(key, 0) + int(held or 0)
        else:
            used[key], reserved[key] = int(consumed or 0), int(held or 0)
    used["brands"] = db.scalar(select(func.count()).select_from(Brand).where(
        Brand.account_id == account, Brand.deleted_at.is_(None)))
    limits = dict(policy.limits) if policy else {}
    repeats = repeat_limits(limits)
    schedules = limits.pop("schedule_intervals", {})
    extra = {}
    if "credits" in limits:
        rates = limits.pop("credit_rates_tenths")
        used["credits"] = used.pop(CREDIT_METRIC, 0) / 10
        reserved["credits"] = reserved.pop(CREDIT_METRIC, 0) / 10
        extra["credit_breakdown"] = breakdown
        extra["credit_rates"] = {key: value / 10 for key, value in rates.items()}
    return {**extra, "managed": policy is not None, "enabled": policy is None or current(policy, now),
            "starts_at": start, "ends_at": end, "limits": limits, "used": used, "reserved": reserved,
            "schedules": schedules, "repeat_limits": repeats}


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
    credit_id: UUID | None = None
    rate: CreditRate | None = None
    closed: bool = False

    def settle(self, actual: int) -> None:
        self._settle(actual, billable=True)

    def _settle(self, actual: int, *, billable: bool) -> None:
        if self.closed or self.entry_id is None:
            return
        if not isinstance(actual, int) or actual < 0:
            raise ValueError("Usage must be a nonnegative integer")
        with _independent(self.db) as ledger, ledger.begin():
            if self.credit_id:
                lock_account(ledger, CREDIT_METRIC)

            def settle_entry(entry_id, units):
                return ledger.scalar(update(UsageEntry).where(
                    UsageEntry.account_id == _account(self.db), UsageEntry.id == entry_id,
                    UsageEntry.actual.is_(None)).values(actual=units, settled_at=func.clock_timestamp())
                    .returning(UsageEntry.created_at))

            # Keep actual provider overruns for diagnostics, but never bill above the hold.
            settle_entry(self.entry_id, actual)
            if self.credit_id and self.rate:
                charge = self.rate.cost(min(actual, self.amount)) if billable else 0
                created = settle_entry(self.credit_id, charge)
                policy = get_policy(ledger)
                if (charge and created and policy and "credits" in policy.limits
                        and policy.starts_at <= created < policy.ends_at):
                    spent, _ = credit_totals(ledger, policy)
                    notify_credit_threshold(ledger, policy, spent - charge, spent)
        self.closed = True

    def __exit__(self, exc_type, exc_value, traceback):
        # A failed crawl, for example, must not consume its entire estimated URL
        # ceiling. Explicitly settled batches still count the work dispatched.
        self._settle(self.amount, billable=exc_type is None)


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
        if isinstance(db, Session):
            require_active(db, brand_id)
        return Reservation(db, None, amount)
    if account is None:
        raise BudgetExceeded("A workspace is required to authorize work.")
    entry_id = uuid4()
    with _independent(db) as ledger, ledger.begin():
        # All priced operations compete for the same account balance, including
        # concurrent API calls, different brands and workers on different queues.
        lock_account(ledger, metric if metric in ("storage_bytes", "jobs") else CREDIT_METRIC)
        policy = require_active(ledger, brand_id)
        # A rapid restore must not restart a cancelled job between provider calls.
        if job_id is not None and ledger.scalar(select(CollectionJob.cancel_requested).where(
                CollectionJob.id == job_id)):
            raise BudgetExceeded("Job cancelled.")
        rate = rate_for(policy.limits, metric, operation) if policy else None
        if policy:
            amount = check_capacity(ledger, policy, metric, amount, operation=operation, up_to=up_to)
        ledger.add(UsageEntry(id=entry_id, account_id=account, brand_id=brand_id, job_id=job_id,
                              operation=operation, metric=metric, reserved=amount))
        credit_id = None
        if rate and amount:
            # Snapshot the charge when work starts. A later plan or rate change
            # must not reprice previously settled work or outstanding holds.
            credit_id = uuid4()
            ledger.add(UsageEntry(id=credit_id, account_id=account, brand_id=brand_id, job_id=job_id,
                                  operation=rate.category, metric=CREDIT_METRIC, reserved=rate.cost(amount)))
    return Reservation(db, entry_id, amount, credit_id, rate)
