"""Queue, scheduling and usage behavior while a brand awaits permanent deletion."""
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from app.core import account_scope  # noqa: F401 - install account scoping
from app.core.db import get_engine
from app.models import AccountPolicy, Base, Brand, CollectionJob, Schedule, UsageEntry
from app.queue.postgres import PostgresTaskQueue
from app.services.brand_deletion import mark_deleted, restore
from app.services.policy import account_usage, check_new_brand, require_active, reserve
from app.services.policy_jobs import check_schedule, skip_unavailable
from app.services.usage import BudgetExceeded

pytestmark = pytest.mark.skipif(os.getenv("RUN_DB_TESTS") != "1", reason="requires disposable PostgreSQL")


@pytest.fixture
def workspace():
    engine, account = get_engine(), uuid4()
    Base.metadata.create_all(engine)
    with Session(engine, info={"account_id": account}, expire_on_commit=False) as db:
        brand = Brand(name="Paused", slug="paused", brand_name="Paused")
        db.add(brand)
        db.commit()
        try:
            yield db, brand, PostgresTaskQueue()
        finally:
            db.rollback()
            db.execute(delete(Brand).where(Brand.account_id == account))
            db.execute(delete(UsageEntry).where(UsageEntry.account_id == account))
            db.execute(delete(AccountPolicy).where(AccountPolicy.account_id == account))
            db.commit()


def test_no_policy_still_blocks_all_entry_points_and_restore_allows_new_work(workspace):
    db, brand, queue = workspace
    task = "snapshot_scorecard"
    schedule = Schedule(brand_id=brand.id, task_type=task, interval_minutes=1440)
    db.add(schedule)
    job = queue.enqueue(db, brand_id=brand.id, task_type=task, params={})
    db.commit()
    assert queue.cancel(db, job.id)
    brand.deleted_at = datetime.now(UTC)
    db.commit()

    for source in ("user", "system", "schedule"):
        with pytest.raises(BudgetExceeded):
            queue.enqueue(db, brand_id=brand.id, task_type=task, params={}, triggered_by=source)
    with pytest.raises(BudgetExceeded):
        queue.retry(db, job.id)
    with pytest.raises(BudgetExceeded):
        check_schedule(db, brand.id, task, {}, 1440, saving=True)
    with pytest.raises(BudgetExceeded):
        skip_unavailable(db, schedule)
    with pytest.raises(BudgetExceeded):
        reserve(db, "provider_requests", 1, brand_id=brand.id)

    brand.deleted_at = None
    db.commit()
    assert job.status == "cancelled" and schedule.is_enabled
    assert not skip_unavailable(db, schedule)
    replacement = queue.enqueue(db, brand_id=brand.id, task_type=task, params={})
    db.commit()
    assert queue.claim(db, "worker", [task]).id == replacement.id
    assert queue.heartbeat(db, replacement.id, 50)
    queue.complete(db, replacement.id)
    db.refresh(replacement)
    assert replacement.status == "succeeded"


def test_claim_skips_stale_queued_work_without_charging_or_blocking_other_brands(workspace):
    db, brand, queue = workspace
    other = Brand(name="Active", slug="active", brand_name="Active")
    db.add(other)
    db.flush()
    task = "snapshot_scorecard"
    stale = queue.enqueue(db, brand_id=brand.id, task_type=task, params={}, priority=1)
    live = queue.enqueue(db, brand_id=other.id, task_type=task, params={})
    # Even if a legacy queue row missed cancellation, it must never run.
    brand.deleted_at = datetime.now(UTC)
    db.commit()

    assert queue.claim(db, "worker", [task]).id == live.id
    assert queue.claim(db, "worker", [task]) is None
    assert not db.scalar(select(UsageEntry.id).where(UsageEntry.job_id == stale.id))
    assert account_usage(db)["used"]["jobs"] == 1


def test_dispatch_skips_brand_locked_for_deletion(workspace):
    db, brand, queue = workspace
    job = queue.enqueue(db, brand_id=brand.id, task_type="snapshot_scorecard", params={})
    db.commit()
    with Session(get_engine()) as deleting:
        deleting.execute(select(Brand.id).where(Brand.id == brand.id).with_for_update())
        db.execute(text("SET LOCAL lock_timeout = '1s'"))
        assert queue.claim(db, "worker", [job.task_type]) is None
        db.rollback()
    assert queue.claim(db, "worker", [job.task_type]).id == job.id


@pytest.mark.parametrize("finish", ["heartbeat", "complete", "fail", "reaper"])
def test_cancellation_wins_over_cached_running_job(workspace, finish):
    db, brand, queue = workspace
    job = queue.enqueue(db, brand_id=brand.id, task_type="snapshot_scorecard", params={})
    db.commit()
    assert queue.claim(db, "worker", [job.task_type]).id == job.id
    with Session(get_engine()) as deleting:
        deleting.execute(update(Brand).where(Brand.id == brand.id).values(deleted_at=datetime.now(UTC)))
        deleting.execute(update(CollectionJob).where(CollectionJob.id == job.id).values(
            cancel_requested=True, heartbeat_at=datetime.now(UTC) - timedelta(hours=1)))
        deleting.commit()

    assert not job.cancel_requested  # This worker loaded the job before deletion.
    with pytest.raises(BudgetExceeded):
        reserve(db, "ai_calls", 1, brand_id=brand.id, job_id=job.id)
    if finish == "heartbeat":
        assert not queue.heartbeat(db, job.id, 80)
        queue.fail(db, job.id, "Cancelled by user", retry=False)
    elif finish == "complete":
        queue.complete(db, job.id, {"done": True})
    elif finish == "fail":
        queue.fail(db, job.id, "temporary error")
    else:
        assert queue.reap_stale(db, 900) == 1
    db.refresh(job)
    assert job.status == "cancelled" and job.finished_at is not None
    assert job.attempts == 1 and not job.result
    assert account_usage(db)["used"]["jobs"] == 1


def test_deleted_brand_releases_slot_but_keeps_prior_usage(workspace):
    db, brand, _ = workspace
    now = datetime.now(UTC)
    db.add(AccountPolicy(account_id=brand.account_id, enabled=True, starts_at=now - timedelta(days=1),
                         ends_at=now + timedelta(days=1), limits={"brands": 1, "checks": 10}))
    db.commit()
    reserve(db, "checks", 2, brand_id=brand.id).settle(2)
    with pytest.raises(BudgetExceeded):
        check_new_brand(db)
    brand.deleted_at = now
    db.commit()
    check_new_brand(db)
    other = Brand(name="Replacement", slug="replacement", brand_name="Replacement")
    db.add(other)
    db.commit()
    assert require_active(db, other.id)
    with pytest.raises(BudgetExceeded):
        require_active(db, brand.id)
    usage = account_usage(db)["used"]
    assert usage["brands"] == 1 and usage["checks"] == 2


def test_restoring_an_older_brand_when_full_preserves_current_monitoring(workspace):
    db, brand, queue = workspace
    now = datetime.now(UTC)
    db.add(AccountPolicy(account_id=brand.account_id, enabled=True, starts_at=now - timedelta(days=1),
                         ends_at=now + timedelta(days=1), limits={"brands": 1}))
    mark_deleted(db, brand)
    db.commit()
    replacement = Brand(name="New", slug="new", brand_name="New")
    db.add(replacement)
    db.commit()
    assert restore(db, brand)
    db.commit()
    assert brand.deleted_at is None
    assert require_active(db, replacement.id)
    with pytest.raises(BudgetExceeded, match="brand allowance"):
        queue.enqueue(db, brand_id=brand.id, task_type="snapshot_scorecard", params={})
    mark_deleted(db, replacement)
    db.commit()
    assert require_active(db, brand.id)
