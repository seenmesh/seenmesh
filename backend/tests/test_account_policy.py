"""Real PostgreSQL tests for account-level admission, dispatch and reservation accounting."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_engine
from app.core import account_scope  # noqa: F401 - install account scoping
from app.models import AccountPolicy, Brand, PromptDefinition, ProviderConnection, Schedule, UsageEntry
from app.queue.postgres import PostgresTaskQueue
from app.services.policy import account_usage, check_new_brand, require_active, reserve
from app.services.policy_jobs import check_job, check_schedule, estimated_checks
from app.services.usage import BudgetExceeded

pytestmark = pytest.mark.skipif(os.getenv("RUN_DB_TESTS") != "1", reason="requires disposable PostgreSQL")


@pytest.fixture
def account():
    engine, key = get_engine(), uuid4()
    with Session(engine, info={"account_id": key}, expire_on_commit=False) as db:
        now = datetime.now(UTC)
        brand = Brand(name="Metering", slug="metering", brand_name="Metering")
        policy = AccountPolicy(account_id=key, enabled=True, starts_at=now - timedelta(days=1),
            ends_at=now + timedelta(days=1), limits={
                "brands": 1, "jobs": 2, "concurrent_jobs": 1, "checks": 4, "crawl_urls": 30,
                "schedule_intervals": {"snapshot_scorecard": [1440]}})
        db.add_all([brand, policy])
        db.commit()
        try:
            yield db, key, brand, policy
        finally:
            db.rollback()
            db.execute(delete(ProviderConnection).where(ProviderConnection.account_id == key))
            db.execute(delete(Brand).where(Brand.account_id == key))
            db.execute(delete(AccountPolicy).where(AccountPolicy.account_id == key))
            db.execute(delete(UsageEntry).where(UsageEntry.account_id == key))
            db.commit()


def test_simultaneous_reservations_cannot_overspend(account):
    db, key, brand, _ = account
    barrier = Barrier(8)
    def dispatch(_):
        with Session(get_engine(), info={"account_id": key}) as request:
            barrier.wait(timeout=10)
            try:
                with reserve(request, "checks", 1, brand_id=brand.id):
                    return True
            except BudgetExceeded:
                return False
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(dispatch, range(8))) == 4
    assert account_usage(db)["used"]["checks"] == 4
    with Session(get_engine(), info={"account_id": uuid4()}) as other:
        assert account_usage(other)["used"]["checks"] == 0


def test_durable_reservations_settlement_and_period_boundaries(account):
    db, key, brand, policy = account
    hold = reserve(db, "crawl_urls", 25, brand_id=brand.id)
    db.rollback()
    assert account_usage(db)["reserved"]["crawl_urls"] == 25
    with pytest.raises(BudgetExceeded, match="5 remaining"):
        reserve(db, "crawl_urls", 6)
    with reserve(db, "crawl_urls", 20, up_to=True) as remaining:
        assert remaining.amount == 5
    with pytest.raises(BudgetExceeded):
        reserve(db, "crawl_urls", 1, up_to=True)
    hold.settle(2)
    hold.settle(0)
    db.delete(brand)
    db.commit()
    assert account_usage(db)["used"]["crawl_urls"] == 7
    assert account_usage(db)["reserved"]["crawl_urls"] == 0
    policy.starts_at = datetime.now(UTC)
    db.commit()
    assert account_usage(db)["used"]["crawl_urls"] == 0
    with pytest.raises(TimeoutError), reserve(db, "checks", 1):
        raise TimeoutError("unknown outcome")
    assert account_usage(db)["used"]["checks"] == 1


def test_standalone_without_policy_and_required_policy_failure(account, monkeypatch):
    db, _, brand, policy = account
    db.delete(policy)
    db.commit()
    with reserve(db, "checks", 7, brand_id=brand.id):
        pass
    assert account_usage(db)["managed"] is False
    assert account_usage(db)["used"]["checks"] == 7
    monkeypatch.setattr(get_settings(), "require_account_policy", True)
    with pytest.raises(BudgetExceeded):
        reserve(db, "checks", 1)
    with pytest.raises(BudgetExceeded):
        check_new_brand(db)


def test_downgrade_keeps_history_and_enforces_oldest_brand(account):
    db, _, brand, policy = account
    with pytest.raises(BudgetExceeded):
        check_new_brand(db)
    newer = Brand(name="New", slug="new", brand_name="New")
    db.add(newer)
    db.commit()
    assert require_active(db, brand.id)
    with pytest.raises(BudgetExceeded, match="brand allowance"):
        require_active(db, newer.id)
    policy.enabled = False
    db.commit()
    assert not account_usage(db)["enabled"]
    assert account_usage(db)["used"]["brands"] == 2
    with pytest.raises(BudgetExceeded):
        check_job(db, brand.id, "snapshot_scorecard", {})


def test_full_sample_cost_checked_before_queueing(account):
    db, key, brand, _ = account
    first = PromptDefinition(brand_id=brand.id, text="One", samples_per_run=1)
    db.add_all([first, PromptDefinition(brand_id=brand.id, text="Two", samples_per_run=3),
                PromptDefinition(brand_id=brand.id, text="Disabled", is_active=False),
                ProviderConnection(account_id=key, provider_key="openai", display_name="Models",
                                   category="ai", visibility_models=["model-1", "model-2"])])
    db.commit()
    assert estimated_checks(db, brand.id) == 8
    params = {"prompt_ids": [str(first.id)], "samples": 2, "provider_keys": ["openai"]}
    assert estimated_checks(db, brand.id, params) == 4
    assert check_job(db, brand.id, "run_ai_visibility", params)
    with pytest.raises(BudgetExceeded, match="8 requested"):
        check_job(db, brand.id, "run_ai_visibility", {})
    assert account_usage(db)["used"]["jobs"] == 0


def test_claim_serializes_concurrency_and_charges_retries(account):
    db, key, brand, policy = account
    queue = PostgresTaskQueue()
    task = "snapshot_scorecard"
    a, b = [queue.enqueue(db, brand_id=brand.id, task_type=task, params={}) for _ in range(2)]
    db.commit()
    assert queue.claim(db, "one", [task]).id == a.id
    with Session(get_engine(), info={"account_id": key}) as other:
        assert queue.claim(other, "two", [task]) is None
    queue.fail(db, a.id, "failed", retry=False)
    assert queue.claim(db, "one", [task]).id == b.id
    queue.complete(db, b.id)
    assert account_usage(db)["used"]["jobs"] == 2
    with pytest.raises(BudgetExceeded, match="Jobs"):
        queue.retry(db, a.id)
    policy.limits = {**policy.limits, "jobs": 3}
    db.commit()
    assert queue.retry(db, a.id)
    assert queue.claim(db, "two", [task]).id == a.id
    assert account_usage(db)["used"]["jobs"] == 3


def test_recheck_paused_schedule_and_expiry_before_dispatch(account):
    db, _, brand, policy = account
    queue, task = PostgresTaskQueue(), "snapshot_scorecard"
    schedule = Schedule(brand_id=brand.id, task_type=task, interval_minutes=1440)
    db.add(schedule)
    db.flush()
    with pytest.raises(BudgetExceeded, match="frequency"):
        check_schedule(db, brand.id, task, {}, 15)
    with pytest.raises(BudgetExceeded, match="already enabled"):
        check_schedule(db, brand.id, task, {}, 1440, saving=True)
    job = queue.enqueue(db, task_type=task, params={}, brand_id=brand.id, triggered_by="schedule",
                        idempotency_key=f"schedule:{schedule.id}:date")
    schedule.is_enabled = False
    db.commit()
    assert queue.claim(db, "worker", [task]) is None
    assert job.status == "failed" and job.attempts == 0
    queued = queue.enqueue(db, task_type=task, params={}, brand_id=brand.id)
    policy.ends_at = datetime.now(UTC)
    db.commit()
    assert queue.claim(db, "worker", [task]) is None
    assert queued.status == "failed"
    assert not db.scalar(select(UsageEntry.id).where(UsageEntry.account_id == policy.account_id))
