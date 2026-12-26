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
from app.models.provider import SystemProvider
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
            db.execute(delete(SystemProvider).where(SystemProvider.id == key))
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
                SystemProvider(id=key, provider_key="openai", display_name="Models",
                                   category="ai", visibility_models=["model-1", "model-2"])])
    db.commit()
    from app.services.policy_jobs import visibility_estimate
    assert visibility_estimate(db, brand.id) == {
        "estimated_checks": 8, "source_count": 2, "active_prompts": 2, "prompt_samples": 4,
        "samples_per_prompt": None}
    assert estimated_checks(db, brand.id) == 8
    params = {"prompt_ids": [str(first.id)], "samples": 2, "provider_keys": ["openai"]}
    assert estimated_checks(db, brand.id, params) == 4
    assert visibility_estimate(db, brand.id, params)["samples_per_prompt"] == 2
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


def credit_policy(db, policy, credits=10):
    policy.limits = {
        "credits": credits, "brands": 2, "jobs": 750, "storage_bytes": 1024**2, "concurrent_jobs": 1,
        "credit_rates_tenths": {"checks": 10, "provider_requests": 10, "ai_calls": 20, "content": 50, "crawl_urls": 1},
    }
    db.commit()


def test_cross_metric_credit_reservations_are_atomic(account):
    db, key, brand, policy = account
    credit_policy(db, policy, 4)
    other = Brand(name="Other", slug="other-credit", brand_name="Other")
    db.add(other)
    db.commit()
    barrier = Barrier(8)

    def dispatch(i):
        with Session(get_engine(), info={"account_id": key}) as request:
            barrier.wait(timeout=10)
            try:
                metric, count = [("checks", 1), ("crawl_urls", 10), ("provider_requests", 1)][i % 3]
                with reserve(request, metric, count, brand_id=brand.id if i % 2 else other.id):
                    return True
            except BudgetExceeded:
                return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(dispatch, range(8))) == 4
    result = account_usage(db)
    assert result["used"]["credits"] == sum(result["credit_breakdown"].values()) == 4
    assert result["reserved"]["credits"] == 0
    with pytest.raises(BudgetExceeded, match="Not enough credits"):
        reserve(db, "ai_calls", 1)
    with Session(get_engine(), info={"account_id": uuid4()}) as outside:
        assert not account_usage(outside)["used"].get("credits")


def test_shared_credit_holds_settlements_and_included_work(account):
    db, _, brand, policy = account
    credit_policy(db, policy)
    reserve(db, "ai_calls", 1, operation="content:article").settle(1)
    reserve(db, "ai_calls", 1, operation="brand_chat").settle(1)
    for metric, operation in (("provider_requests", "credential_check"), ("provider_requests", "render"),
                              ("ai_calls", "embedding_batch"), ("ai_calls", "chat_followup"),
                              ("ai_calls", "analysis_followup"), ("storage_bytes", "audit")):
        reserve(db, metric, 1, operation=operation).settle(1)
    hold = reserve(db, "crawl_urls", 200, operation="crawl", up_to=True)
    assert hold.amount == 30
    assert account_usage(db)["reserved"]["credits"] == 3
    with pytest.raises(BudgetExceeded):
        reserve(db, "checks", 1)
    hold.settle(11)
    hold.settle(18)
    reserve(db, "crawl_urls", 1, operation="watched_page").settle(1)
    assert account_usage(db)["used"]["credits"] == 9.1
    with pytest.raises(BudgetExceeded):
        reserve(db, "crawl_urls", 1, operation="crawl", up_to=True)
    with pytest.raises(BudgetExceeded):
        check_job(db, brand.id, "generate_content", {})
    reserve(db, "crawl_urls", 9, operation="page_inspect").settle(11)
    summary = account_usage(db)
    assert summary["used"]["credits"] == 10
    assert summary["used"]["crawl_urls"] == 23
    assert summary["credit_breakdown"] == {"content": 5, "ai_calls": 2, "crawl_urls": 2, "provider_requests": 1}
    assert summary["credit_rates"]["crawl_urls"] == 0.1
    assert not summary["reserved"]["credits"]
    assert check_job(db, brand.id, "snapshot_scorecard", {})
    reserve(db, "provider_requests", 1, operation="oauth_connect").settle(1)
    policy.starts_at = datetime.now(UTC)
    db.commit()
    assert account_usage(db)["used"]["credits"] == 0
    reserve(db, "crawl_urls", 1, operation="crawl").settle(1)
    assert account_usage(db)["used"]["credits"] == 1


def test_credits_charge_the_reserved_rate_and_do_not_auto_replay(account):
    db, key, brand, policy = account
    credit_policy(db, policy)
    queue = PostgresTaskQueue()
    job = queue.enqueue(db, brand_id=brand.id, task_type="generate_content", params={})
    db.commit()
    assert queue.claim(db, "worker", [job.task_type]).id == job.id
    hold = reserve(db, "ai_calls", 1, job_id=job.id, operation="content:article")
    policy.limits = {**policy.limits, "credit_rates_tenths": {**policy.limits["credit_rates_tenths"], "content": 80}}
    db.commit()
    hold.settle(1)
    assert account_usage(db)["used"]["credits"] == 5
    queue.fail(db, job.id, "post-processing error", retry=True)
    assert job.status == "failed"
    with pytest.raises(BudgetExceeded):
        queue.retry(db, job.id)


def test_failed_crawl_releases_credit_estimate_and_keeps_raw_attempt(account):
    db, _, _, policy = account
    credit_policy(db, policy)
    with pytest.raises(TimeoutError), reserve(db, "crawl_urls", 100, operation="crawl"):
        raise TimeoutError("crawler timed out before a result")
    usage = account_usage(db)
    assert usage["used"]["crawl_urls"] == 100
    assert usage["reserved"]["credits"] == usage["used"]["credits"] == 0
    with pytest.raises(TimeoutError), reserve(db, "checks", 10) as checks:
        checks.settle(4)
        raise TimeoutError("remaining batches not started")
    assert account_usage(db)["used"]["credits"] == 4


def test_flexible_repeat_limits_roundtrip_and_dispatch(account):
    from app.api.routes.jobs import create_schedule, jobs_catalog, update_schedule
    from app.schemas.common import ScheduleIn
    from app.services.policy_jobs import skip_unavailable
    db, _, brand, policy = account
    task = "snapshot_scorecard"
    monthly = ScheduleIn(task_type=task, interval_minutes=8640, repeat_count=5, repeat_period="month")
    twice = ScheduleIn(task_type=task, interval_minutes=720, repeat_count=2, repeat_period="day")
    with pytest.raises(BudgetExceeded):
        create_schedule(monthly, brand, db)
    policy.limits = {**policy.limits, "schedule_mode": "daily", "schedule_intervals": {task: [1440, 10080, 43200]}}
    db.commit()
    assert account_usage(db)["repeat_limits"][task] == {"day": 1, "week": 7, "month": 30}
    with pytest.raises(BudgetExceeded):
        create_schedule(twice, brand, db)
    row = create_schedule(monthly, brand, db)
    assert row.repeat_count == 5 and row.repeat_period == "month"
    assert row.next_run_at > row.repeat_anchor
    assert not skip_unavailable(db, row)
    info = next(i for i in jobs_catalog(brand, db) if i["task_type"] == task)
    assert info["schedule_repeats"] == [{"interval_minutes": 8640, "repeat_count": 5, "repeat_period": "month"}]
    policy.limits = {**policy.limits, "schedule_mode": "advanced", "schedule_intervals": {task: [360, 1440, 10080, 43200]}}
    db.commit()
    update_schedule(row.id, twice, brand, db)
    assert row.next_run_at == row.repeat_anchor + timedelta(hours=12)
    assert not skip_unavailable(db, row)
    policy.limits = {**policy.limits, "schedule_mode": "fixed", "schedule_intervals": {task: [1440]}}
    db.commit()
    with pytest.raises(BudgetExceeded):
        skip_unavailable(db, row)
    update_schedule(row.id, ScheduleIn(task_type=task, interval_minutes=1440), brand, db)
    assert row.repeat_count is None and row.repeat_anchor is None and row.repeat_period is None


def test_weekday_selection_respects_cloud_limits_and_retains_clock(account):
    from app.api.routes.jobs import create_schedule, jobs_catalog, update_schedule
    from app.schemas.common import ScheduleIn
    db, _, brand, policy = account
    task = "snapshot_scorecard"
    policy.limits = {**policy.limits, "schedule_mode": "daily", "schedule_intervals": {task: [1440, 10080]}}
    db.commit()
    body = ScheduleIn(task_type=task, interval_minutes=3360, repeat_count=3, repeat_period="week",
                      weekdays=[4, 0, 2], repeat_timezone="Asia/Dubai")
    row = create_schedule(body, brand, db)
    assert row.weekdays == [0, 2, 4] and row.next_run_at > row.repeat_anchor
    anchor = row.repeat_anchor
    body.weekdays = [1, 3, 5]
    update_schedule(row.id, body, brand, db)
    assert row.repeat_anchor == anchor
    info = next(i for i in jobs_catalog(brand, db) if i["task_type"] == task)
    assert info["schedule_repeats"][0]["weekdays"] == [1, 3, 5]
    policy.limits = {**policy.limits, "schedule_mode": "fixed", "schedule_intervals": {task: [10080]}}
    db.commit()
    with pytest.raises(BudgetExceeded):
        update_schedule(row.id, body, brand, db)
    body = ScheduleIn(task_type=task, interval_minutes=10080, repeat_count=1, repeat_period="week",
                      weekdays=[3], repeat_timezone="Asia/Dubai")
    update_schedule(row.id, body, brand, db)
    assert row.weekdays == [3]
