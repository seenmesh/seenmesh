"""Verify sampling, visibility reporting and scheduling without any provider calls."""
import os
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api.routes.jobs import create_schedule, jobs_catalog, update_schedule
from app.core.db import get_engine
from app.intelligence.data import repeated_absences, visibility_trend
from app.models import AIAnswerMention, AIAnswerObservation, Brand, PromptDefinition
from app.schemas.common import ScheduleIn
from app.schemas.geo import PromptIn
from app.services.policy_jobs import estimated_checks


@pytest.fixture
def workspace():
    if os.environ.get("RUN_DB_TESTS") != "1":
        pytest.skip("requires migrated PostgreSQL")
    with get_engine().connect() as sql:
        transaction = sql.begin()
        try:
            with Session(sql, join_transaction_mode="create_savepoint", expire_on_commit=False) as db:
                account = db.info["account_id"] = uuid.uuid4()
                brand = Brand(account_id=account, name="Test", brand_name="Test", slug=uuid.uuid4().hex)
                db.add(brand)
                db.flush()
                prompt = PromptDefinition(brand_id=brand.id, text="Example prompt")
                db.add(prompt)
                db.flush()
                yield db, brand, prompt
        finally:
            transaction.rollback()


def test_one_sample_by_default_and_explicit_overrides(workspace, monkeypatch):
    db, brand, prompt = workspace
    assert prompt.samples_per_run == PromptIn(text=prompt.text).samples_per_run == 1
    assert PromptIn(text=prompt.text, samples_per_run=10).samples_per_run == 10
    for count in [0, 11]:
        with pytest.raises(ValidationError):
            PromptIn(text=prompt.text, samples_per_run=count)
    source = SimpleNamespace(provider_key="openai", visibility_models=["one", "two"])
    monkeypatch.setattr("app.services.providers.list_connections_for", lambda *_: [source])
    monkeypatch.setattr("app.tasks.geo.can_sample", lambda _: True)
    assert estimated_checks(db, brand.id) == 2
    prompt.samples_per_run = 3
    db.flush()
    assert estimated_checks(db, brand.id) == 6
    assert estimated_checks(db, brand.id, {"samples": 1}) == 2


def test_four_week_windows_and_repeat_misses(workspace):
    db, brand, prompt = workspace
    now = datetime.now(UTC)

    def observe(days, hit, count=1, error=None, answer="answer"):
        run = uuid.uuid4()
        for index in range(count):
            obs = AIAnswerObservation(brand_id=brand.id, prompt_id=prompt.id, run_id=run,
                provider_key="openai", model="m", language="en", country="US", sample_index=index,
                observed_at=now - timedelta(days=days), brand_mentioned=hit, own_domain_cited=hit,
                answer_text=answer, error=error)
            db.add(obs)
            db.flush()
            if hit:
                db.add(AIAnswerMention(brand_id=brand.id, observation_id=obs.id,
                                       entity_type="competitor", entity_name="Other"))
        db.flush()

    observe(0, False)
    observe(1, False, error="timeout")
    observe(28, True)
    observe(56, False)
    assert not repeated_absences(db, brand.id)
    assert visibility_trend(db, brand.id)["previous"] is None
    observe(27, True, count=3)
    assert visibility_trend(db, brand.id)["previous"] is None
    observe(55, True)
    trend = visibility_trend(db, brand.id)
    current = trend["current"]
    assert current["samples"] == 4 and current["runs"] == 2
    assert current["brand_mention_rate"] == current["own_domain_cited_rate"] == .5
    assert current["competitors"] == {"Other": .5}
    assert trend["previous"]["samples"] == 2 and trend["previous"]["brand_mention_rate"] == 1
    assert len(trend["history"]) == 5 and trend["history"][-1] == current
    assert not repeated_absences(db, brand.id)
    assert visibility_trend(db, uuid.uuid4())["current"] is None
    observe(0, False, count=2)
    observe(3, False, answer=None)
    assert not repeated_absences(db, brand.id)
    db.query(AIAnswerObservation).filter_by(brand_id=brand.id, brand_mentioned=True).delete()
    assert not repeated_absences(db, brand.id)
    observe(4, False)
    assert repeated_absences(db, brand.id) == {(str(prompt.id), "openai")}


def test_schedule_waits_for_interval_and_catalog_exposes_only_cadence(workspace, monkeypatch):
    db, brand, _ = workspace
    task = "snapshot_scorecard"
    monkeypatch.setattr("app.services.job_catalog.build_catalog", lambda *_: [{"task_type": task}])
    body = ScheduleIn(task_type=task, interval_minutes=1440, label="Private label")
    start = datetime.now(UTC)
    row = create_schedule(body, brand, db)
    assert row.next_run_at >= start + timedelta(days=1)
    assert jobs_catalog(brand, db) == [{"task_type": task, "schedule_minutes": [1440]}]
    body.interval_minutes = 10080
    update_schedule(row.id, body, brand, db)
    assert row.next_run_at >= start + timedelta(days=7)
    body.is_enabled = False
    update_schedule(row.id, body, brand, db)
    assert jobs_catalog(brand, db)[0]["schedule_minutes"] == []
