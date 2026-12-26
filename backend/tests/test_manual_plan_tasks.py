"""Growth Plan is the entry point for both manual tasks and their measured results."""
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select

from app.api.deps import Principal, get_principal
from app.api.routes import plan
from app.core.db import get_engine, session_scope
from app.intelligence.playbook import stage_journey_coverage, sync_plan
from app.queue import get_queue
from app.models import ActionRecord, Base, Brand, BrandMember, CollectionJob, OutcomeMeasurement, PlanItem, PlanOutcomeArchive, Schedule, User


def test_manual_task_input():
    fields = plan.ManualTaskIn(title="  Rewrite pricing page  ", target_keywords=["pricing", " pricing "])
    assert fields.title == "Rewrite pricing page"
    assert fields.target_keywords == ["pricing"]
    assert fields.target_urls == []
    assert fields.category == "general"
    with pytest.raises(ValidationError):
        plan.ManualTaskIn(title="Fix checkout", category="unknown")
    with pytest.raises(ValidationError):
        plan.ManualTaskIn(title="  ")
    with pytest.raises(ValidationError):
        plan.ManualTaskIn(title="Rewrite page", target_urls=["not-a-page"])


@pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="requires test PostgreSQL")
def test_create_rebuild_complete_and_delete_manual_task(monkeypatch):
    Base.metadata.create_all(get_engine())
    with session_scope() as db:
        brand, other = (Brand(name="Test", slug=str(uuid4()), brand_name="Test") for _ in range(2))
        viewer = User(email=f"{uuid4()}@example.test", password_hash="test")
        db.add_all([brand, other, viewer])
        db.flush()
        db.add(BrandMember(brand_id=brand.id, user_id=viewer.id, role="viewer"))

    principal = Principal(is_system=True)
    app = FastAPI()
    app.include_router(plan.router)
    app.dependency_overrides[get_principal] = lambda: principal
    base = f"/brands/{brand.id}/plan"
    monkeypatch.setattr("app.intelligence.playbook.build_drafts", lambda db, brand: [])
    with TestClient(app) as client:
        created = client.post(base + "/items", json={"title": "Rewrite pricing page", "category": "conversion",
                                                     "target_urls": ["https://example.test/pricing"]})
        assert created.status_code == 201
        item = created.json()
        assert item["section"] == "manual" and item["status"] == "todo" and item["auto_measurable"]
        assert [index["key"] for index in item["affects"]] == ["monetization"]
        assert item["result_mode"] == "auto" and item["verification_source"] is None
        path = f"{base}/items/{item['id']}"
        with session_scope() as db:
            sync_plan(db, db.get(Brand, brand.id))
        assert client.get(base).json()["manual"][0]["id"] == item["id"]
        done = client.post(path + "/status", json={"status": "done", "note": "Published"}).json()
        assert done["note"] == "Published"
        assert client.put(path + "/manual-result", json={"note": "Recorded manually"}).status_code == 409
        assert client.post(path + "/complete", json={}).json()["last_done_at"] == done["last_done_at"]
        assert client.post(path + "/uncomplete").json()["status"] == "todo"
        with session_scope() as db:
            tracking = db.scalars(select(ActionRecord).where(ActionRecord.plan_item_id == UUID(item["id"]))).one()
            assert tracking.status == "planned" and tracking.completed_at is None
        assert client.post(path + "/complete", json={}).json()["status"] == "done"
        with session_scope() as db:
            action = db.scalars(select(ActionRecord).where(ActionRecord.plan_item_id == UUID(item["id"]))).one()
            assert action.id == tracking.id and action.status == "done" and action.target_urls == item["target_urls"]
            outcome = OutcomeMeasurement(action_id=action.id, brand_id=brand.id, metric_key="gsc_clicks",
                                         source="google_search_console", measurement_type="first_party")
            db.add(outcome)
        assert client.delete(path.replace(str(brand.id), str(other.id))).status_code == 404
        principal = Principal(user=viewer)
        assert client.get(base).status_code == 200
        assert client.post(base + "/items", json={"title": "Read only"}).status_code == 403
        assert client.delete(path).status_code == 403
        principal = Principal(is_system=True)
        assert client.delete(path).status_code == 204
        with session_scope() as db:
            assert db.get(PlanItem, UUID(item["id"])) is None
            assert db.get(ActionRecord, action.id) is None
            assert db.get(OutcomeMeasurement, outcome.id) is None
            archived = db.get(PlanOutcomeArchive, outcome.id)
            assert archived.plan_item_id == UUID(item["id"]) and archived.metric_key == outcome.metric_key


@pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="requires test PostgreSQL")
def test_manual_result_and_scheduled_verification_contract():
    Base.metadata.create_all(get_engine())
    with session_scope() as db:
        brand = Brand(name="Test", slug=str(uuid4()), brand_name="Test")
        viewer = User(email=f"{uuid4()}@example.test", password_hash="test")
        db.add_all([brand, viewer])
        db.flush()
        db.add(BrandMember(brand_id=brand.id, user_id=viewer.id, role="viewer"))
        setup = PlanItem(brand_id=brand.id, key="setup:website", section="setup", category="setup",
                         title="Add your website", why="Set up tracking", source="playbook")
        db.add(setup)

    principal = Principal(is_system=True)
    app = FastAPI()
    app.include_router(plan.router)
    app.dependency_overrides[get_principal] = lambda: principal
    base = f"/brands/{brand.id}/plan"
    with TestClient(app) as client:
        data = client.get(base).json()
        assert data["setup"][0]["verification_source"]
        assert data["setup"][0]["result_mode"] == "auto" and not data["setup"][0]["auto_measurable"]
        assert data["result_schedules"]["measurement"]["status"] == "missing"
        with session_scope() as db:
            db.add_all([
                Schedule(brand_id=brand.id, task_type="measure_outcomes", interval_minutes=240, is_enabled=False),
                Schedule(brand_id=brand.id, task_type="build_growth_plan", interval_minutes=10080, is_enabled=True),
            ])
        schedules = client.get(base).json()["result_schedules"]
        assert schedules["measurement"] == {
            "status": "disabled", "task_type": "measure_outcomes", "interval_minutes": 240, "next_run_at": None,
        }
        assert schedules["verification"]["status"] == "enabled" and schedules["verification"]["next_run_at"]
        assert schedules["verification"]["task_type"] == "build_growth_plan"

        task = client.post(base + "/items", json={"title": "Call the partner"}).json()
        path = f"{base}/items/{task['id']}"
        assert task["result_mode"] == "manual" and task["verification_source"] is None
        assert client.put(path + "/manual-result", json={"note": "Reached the team"}).status_code == 409
        completed = client.post(path + "/status", json={"status": "done"}).json()
        assert client.put(path + "/manual-result", json={"note": "  "}).status_code == 422
        principal = Principal(user=viewer)
        assert client.put(path + "/manual-result", json={"note": "Reached the team"}).status_code == 403
        principal = Principal(is_system=True)
        updated = client.put(path + "/manual-result", json={"note": "Reached the team"}).json()
        assert updated["status"] == "done" and updated["last_done_at"] == completed["last_done_at"]
        assert updated["history"] == completed["history"] and updated["note"] == "Reached the team"
        assert client.get(base).json()["manual"][0]["note"] == "Reached the team"
        with session_scope() as db:
            assert db.scalar(select(ActionRecord).where(ActionRecord.plan_item_id == UUID(task["id"]))) is None
            # A historic measurement scope can outlive the target list on the live task.
            db.add(ActionRecord(brand_id=brand.id, plan_item_id=UUID(task["id"]), plan_item_key=task["key"],
                                title="Existing tracked result", status="done", target_keywords=["partner visits"]))
        assert client.get(base).json()["manual"][0]["result_mode"] == "auto"
        assert client.put(path + "/manual-result", json={"note": "Replaced"}).status_code == 409

        # Older builds marked a rule as resolved solely because it disappeared. Its
        # disappearance date must not become the start date for a new comparison.
        with session_scope() as db:
            detected = datetime.now(UTC) - timedelta(days=12)
            historic = PlanItem(brand_id=brand.id, key="fix:old-resolution", section="fix", category="content",
                                title="Existing task", why="", source="gsc:low_ctr", status="done", resolved_at=detected,
                                history=[{"event": "auto_resolved", "at": detected.isoformat()}],
                                target_keywords=["partner"])
            db.add(historic)
        assert client.post(f"{base}/items/{historic.id}/track", json={}).status_code == 409


@pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="requires test PostgreSQL")
def test_recheck_is_scoped_and_preserves_human_decisions(monkeypatch):
    from unittest.mock import Mock

    from app.adapters.base import CollectResult
    from app.adapters.crawling.siteone import NormalizedCrawl, NormalizedPage
    from app.tasks import crawl
    from app.tasks.context import TaskContext
    from app.models import CrawlRun, Domain, PageSnapshot, PlanActivity, SearchObservation

    Base.metadata.create_all(get_engine())
    now = datetime.now(UTC)
    completed = now - timedelta(days=15)
    with session_scope() as db:
        brand, other = (Brand(name="Test", slug=str(uuid4()), brand_name="Test") for _ in range(2))
        viewer = User(email=f"{uuid4()}@example.test", password_hash="test")
        db.add_all([brand, other, viewer])
        db.flush()
        db.add(BrandMember(brand_id=brand.id, user_id=viewer.id, role="viewer"))
        domain = Domain(brand_id=brand.id, hostname="site.test", base_url="https://site.test")
        db.add(domain)
        db.flush()
        run = CrawlRun(brand_id=brand.id, domain_id=domain.id, provider_key="siteone", html_pages=1, finished_at=now)
        db.add(run)
        db.flush()
        db.add(PageSnapshot(brand_id=brand.id, domain_id=domain.id, crawl_run_id=run.id, url="https://site.test/pricing",
                            path="/pricing", status_code=200, title="Plans", content_type="html"))

        def task(key, **values):
            section = key.split(":")[0]
            return PlanItem(brand_id=brand.id, section=section, category="business", source="test", key=key,
                            title=key, why="Check", last_seen_at=completed, **values)

        loop = task("business:closed_loop", status="in_progress", note="Review checkout")
        website = task("setup:website")
        skipped = task("setup:crawl", status="skipped")
        custom = task("manual:task", origin="user", status="done", note="Signed off", last_done_at=completed)
        tracked = task("manual:tracked", origin="user", status="done", last_done_at=completed, target_keywords=["pricing"])
        ai = task("strategy:discovery", origin="ai", suggestions={"personalized": True})
        db.add_all([loop, website, skipped, custom, tracked, ai])
        for days, clicks in ((-1, 2), (1, 4)):
            db.add(SearchObservation(brand_id=brand.id, domain_id=domain.id, property_uri="site.test",
                                     date=completed.date() + timedelta(days=days), page="https://site.test/pricing",
                                     query="pricing", clicks=clicks, impressions=100, position=3))

    principal = Principal(is_system=True)
    app = FastAPI()
    app.include_router(plan.router)
    app.dependency_overrides[get_principal] = lambda: principal
    with TestClient(app) as client:
        def check(item, target=brand):
            return client.post(f"/brands/{target.id}/plan/items/{item.id}/recheck")

        assert check(loop, other).status_code == 404
        principal = Principal(user=viewer)
        assert check(loop).status_code == 403
        principal = Principal(is_system=True)
        result = check(loop)
        assert result.status_code == 202 and check(loop).json() == result.json()
        job_id = UUID(result.json()["audit_job_id"])
        with session_scope() as db:
            job = db.get(CollectionJob, job_id)
            assert job.task_type == "crawl_domain" and job.params == {"domain_id": str(domain.id)}
            assert job.brand_id == brand.id and job.max_attempts == 1
            assert not (db.get(PlanItem, loop.id).suggestions or {}).get("coverage")
            job.status = "running"
            db.commit()
            # Exercise the real crawler task and completion transaction without external traffic.
            adapter = Mock(config={})
            adapter.collect.return_value = CollectResult(raw={})
            page = NormalizedPage("https://site.test/plans", "/plans", 200, "html", 10, 100)
            adapter.normalize.return_value = NormalizedCrawl([page], [], {}, [], {}, "test", 1, 1, {"200": 1})
            monkeypatch.setattr(crawl, "get_adapter", lambda *_: (adapter, None))
            monkeypatch.setattr(crawl, "_collect_signals", lambda *_: 0)
            monkeypatch.setattr(crawl, "_check_ai_crawlers", lambda *_: {})
            ctx = TaskContext(db, get_queue(), job)
            monkeypatch.setattr(ctx, "save_artifact", Mock(return_value=Mock(id=None)))
            report = crawl.crawl_domain(ctx)
            ctx.queue.complete(db, job.id, report)
            adapter.collect.assert_called_once()
        with session_scope() as db:
            changed = db.get(PlanItem, loop.id)
            assert changed.suggestions["coverage"][0]["examples"] == ["https://site.test/plans"]
            assert changed.status == "in_progress" and changed.note == "Review checkout"
            assert db.get(PlanItem, website.id).status == "todo"
            assert len(db.scalars(select(PlanItem).where(PlanItem.brand_id == brand.id)).all()) == 6
        assert check(website).json()["verified"]
        assert not check(website).json()["verified"]
        assert not check(skipped).json()["verified"]
        assert not check(custom).json()["refreshed"]
        assert not check(ai).json()["refreshed"]
        metrics = check(tracked).json()["metrics"]
        assert metrics > 0 and check(tracked).json()["metrics"] == metrics
        with session_scope() as db:
            assert db.get(PlanItem, website.id).status == "done"
            assert db.get(PlanItem, skipped.id).status == "skipped"
            assert db.get(PlanItem, custom.id).note == "Signed off"
            assert db.get(PlanItem, ai.id).suggestions == {"personalized": True}
            assert len(db.scalars(select(OutcomeMeasurement).where(OutcomeMeasurement.brand_id == brand.id)).all()) == metrics
            assert db.scalars(select(PlanActivity).where(PlanActivity.plan_item_id == loop.id,
                                                         PlanActivity.event == "audit_requested")).one().actor == "system"


@pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="requires test PostgreSQL")
def test_journey_checklist_survives_new_audits_and_plan_rebuilds():
    from app.models import CrawlRun, Domain, PageSnapshot, PlanActivity

    Base.metadata.create_all(get_engine())
    now = datetime.now(UTC)
    with session_scope() as db:
        brand, other = (Brand(name="Journey", slug=str(uuid4()), brand_name="Journey") for _ in range(2))
        viewer = User(email=f"{uuid4()}@example.test", password_hash="test")
        db.add_all([brand, other, viewer])
        db.flush()
        domain = Domain(brand_id=brand.id, hostname="site.test", base_url="https://site.test")
        db.add_all([domain, BrandMember(brand_id=brand.id, user_id=viewer.id, role="viewer")])
        db.flush()
        for hours, path in [(4, "/pricing"), (1, "/contact")]:
            run = CrawlRun(brand_id=brand.id, domain_id=domain.id, provider_key="siteone",
                           html_pages=1, finished_at=now - timedelta(hours=hours))
            db.add(run)
            db.flush()
            db.add(PageSnapshot(brand_id=brand.id, domain_id=domain.id, crawl_run_id=run.id,
                                url="https://site.test" + path, path=path, status_code=200, content_type="html"))
        task = PlanItem(brand_id=brand.id, key="business:closed_loop", section="business", category="business",
                        title="Old title", why="Old explanation", steps=["Old instructions"], source="business:loop",
                        last_seen_at=now - timedelta(hours=2), note="Keep my note",
                        suggestions={"checks": [{"stage": "old"}], "coverage": [{"area": "What you sell / pricing",
                                     "found": True, "examples": ["https://site.test/pricing"]}]})
        unrelated = PlanItem(brand_id=brand.id, key="setup:test", section="setup", category="setup",
                             title="Other task", why="Other", source="playbook")
        db.add_all([task, unrelated])

    principal = Principal(is_system=True)
    app = FastAPI()
    app.include_router(plan.router)
    app.dependency_overrides[get_principal] = lambda: principal
    base = f"/brands/{brand.id}/plan"
    path = f"{base}/items/{task.id}"
    with TestClient(app) as client:
        def current():
            return next(i for i in client.get(base).json()["business"] if i["id"] == str(task.id))

        def change(key, checked=True, item_path=path):
            return client.put(f"{item_path}/checks/{key}", json={"checked": checked})

        before = current()
        assert before["code"] == 10003
        assert before["title"] == "Check your customer journey end to end" and not before["steps"]
        assert before["suggestions"]["coverage"][0]["label"] == "Pricing"
        assert datetime.fromisoformat(before["suggestions"]["audit_at"]) == now - timedelta(hours=4)
        assert len(before["suggestions"]["checklist"]) == 5 and "checks" not in before["suggestions"]
        assert change("invalid").status_code == 404
        assert change("offer", item_path=f"{base}/items/{unrelated.id}").status_code == 404
        assert change("offer", item_path=path.replace(str(brand.id), str(other.id))).status_code == 404
        principal = Principal(user=viewer)
        assert change("offer").status_code == 403
        principal = Principal(is_system=True)
        for key in ("offer", "offer", "purchase", "delivery", "support", "feedback"):
            assert change(key).status_code == 204
        assert current()["status"] == "todo"
        assert change("feedback", False).status_code == 204
        job_id = client.post(path + "/recheck").json()["audit_job_id"]
        pending = current()["suggestions"]
        assert pending["audit_job"]["status"] == "queued" and pending["audit_job"]["id"] == job_id
        assert pending["coverage"] == before["suggestions"]["coverage"]
        with session_scope() as db:
            job = db.get(CollectionJob, UUID(job_id))
            job.status = "running"
            crawl = db.get(CrawlRun, run.id)
            crawl.job_id = job.id
            db.commit()
            stage_journey_coverage(db, db.get(Domain, domain.id), crawl)
            get_queue().complete(db, job.id)
        assert current()["suggestions"]["audit_job"]["applied"]
        assert sum(c["checked"] for c in current()["suggestions"]["checklist"]) == 4
        with session_scope() as db:
            sync_plan(db, db.get(Brand, brand.id))
            events = db.scalars(select(PlanActivity).where(PlanActivity.plan_item_id == task.id,
                                                          PlanActivity.event == "checklist_updated")).all()
            assert len(events) == 6
        after = current()
        assert after["note"] == "Keep my note" and after["status"] == "todo"
        assert [c["checked"] for c in after["suggestions"]["checklist"]] == [True, True, True, True, False]
        assert datetime.fromisoformat(after["suggestions"]["audit_at"]) == now - timedelta(hours=1)
        assert after["suggestions"]["coverage"][1]["examples"] == ["https://site.test/contact"]
        assert after["suggestions"]["audit_job"]["applied"]

        for cancel in (False, True):
            job_id = UUID(client.post(path + "/recheck").json()["audit_job_id"])
            with session_scope() as db:
                job = db.get(CollectionJob, job_id)
                job.status, job.cancel_requested = "running", cancel
                crawl = CrawlRun(brand_id=brand.id, domain_id=domain.id, provider_key="siteone", job_id=job.id,
                                 html_pages=int(cancel), finished_at=datetime.now(UTC))
                db.add(crawl)
                db.flush()
                if cancel:
                    db.add(PageSnapshot(brand_id=brand.id, domain_id=domain.id, crawl_run_id=crawl.id,
                                        url="https://site.test/about", path="/about", status_code=200, content_type="html"))
                db.commit()
                stage_journey_coverage(db, db.get(Domain, domain.id), crawl)
                get_queue().complete(db, job_id)
                sync_plan(db, db.get(Brand, brand.id))
            kept = current()["suggestions"]
            assert kept["audit_job"]["status"] == ("cancelled" if cancel else "succeeded")
            assert not kept["audit_job"]["applied"]
            assert kept["coverage"] == after["suggestions"]["coverage"]
            assert kept["audit_at"] == after["suggestions"]["audit_at"]
