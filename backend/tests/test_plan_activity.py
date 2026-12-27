"""The activity ledger must outlive the mutable plan, retain scope and avoid recording retries twice."""
import os
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import Principal, get_principal
from app.api.routes import actions, content, plan
from app.core.db import get_engine, session_scope
from app.models import Base, Brand, BrandMember, PlanItem, User
from app.tasks import content as content_task

pytestmark = pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="requires test PostgreSQL")


@pytest.fixture
def activity_client():
    Base.metadata.create_all(get_engine())
    with session_scope() as db:
        brand, other = [Brand(name="test", slug=str(uuid4()), brand_name="test") for _ in range(2)]
        editor = User(email=f"{uuid4()}@example.test", password_hash="test")
        db.add_all([brand, other, editor])
        db.flush()
        db.add_all([BrandMember(brand_id=b.id, user_id=editor.id, role="owner") for b in (brand, other)])
    app = FastAPI()
    for module in (plan, actions, content):
        app.include_router(module.router)
    app.dependency_overrides[get_principal] = lambda: Principal(user=editor)
    with TestClient(app) as client:
        yield client, brand, other, editor


def test_plan_activity_survives_deletion_and_cursors_are_brand_scoped(activity_client):
    client, brand, other, editor = activity_client
    base = f"/brands/{brand.id}/plan"
    task = client.post(base + "/items", json={"title": "Call distributor", "category": "business"}).json()
    path = f"{base}/items/{task['id']}"
    assignment = {"user_id": str(editor.id), "due_date": "2026-12-15T00:00:00Z"}
    for _ in range(2):
        client.post(path + "/assign", json=assignment).raise_for_status()
        client.post(path + "/status", json={"status": "in_progress"}).raise_for_status()
    for _ in range(2):
        client.post(path + "/status", json={"status": "done", "note": "Called"}).raise_for_status()
    client.put(path + "/manual-result", json={"note": "Meeting arranged"}).raise_for_status()
    client.post(path + "/uncomplete").raise_for_status()
    client.delete(path).raise_for_status()
    full = client.get(base + "/activity", params={"item_id": task["id"]}).json()["events"]
    assert [row["event"] for row in reversed(full)] == [
        "created", "assigned", "status_changed", "completed", "result_updated", "completion_undone", "deleted",
    ]
    for row in full:
        assert row["actor"] == editor.email and not row["task_exists"]
        assert row["code"] == task["code"] == 900
        assert row["seq"] == task["seq"] and row["title"] == task["title"] and row["category"] == "business"
    assert full[1]["details"]["undone_at"] == full[3]["occurred_at"].replace("Z", "+00:00")
    assert full[2]["details"] == {"cadence": "once", "note": "Meeting arranged", "previous_note": "Called"}
    assert full[3]["details"]["note"] == "Called"
    assert full[-2]["details"]["to"] == editor.email

    first = client.get(base + "/activity", params={"limit": 2}).json()
    second = client.get(base + "/activity", params={"cursor": first["next_cursor"]}).json()
    assert first["events"] + second["events"] == full and second["next_cursor"] is None
    assert first["total"] == second["total"] == len(full)
    assert client.get(base + "/activity", params={"offset": 2}).json()["events"] == full[2:]
    assert client.get(base + "/activity", params={"offset": -1}).status_code == 422
    assert client.get(base + "/activity", params={"offset": 1, "cursor": first["next_cursor"]}).status_code == 400
    foreign = f"/brands/{other.id}/plan/activity"
    assert client.get(foreign, params={"item_id": task["id"]}).json()["events"] == []
    assert client.get(foreign, params={"cursor": first["next_cursor"]}).status_code == 400
    next_task = client.post(base + "/items", json={"title": "Follow up"}).json()
    assert next_task["seq"] == task["seq"] + 1
    filters = {"task": "DISTRIBUTOR", "actor": editor.email, "code": "9xx", "event": "assigned"}
    matched = client.get(base + "/activity", params=filters).json()
    assert matched["total"] == 1 and matched["events"][0]["plan_item_id"] == task["id"]
    assert client.get(base + "/activity", params={"code": "#900"}).json()["total"] == len(full) + 1
    assert client.get(base + "/activity", params={"code": "203"}).json()["total"] == 0
    assert client.get(base + "/activity", params={"item_id": task["id"]}).json()["total"] == len(full)
    assert client.get(foreign).json()["total"] == 0
    assert next_task["code"] == task["code"] == 900 and next_task["id"] != task["id"]


def test_technical_seo_codes_follow_task_keys_in_plans_and_archived_activity(activity_client):
    brand_client, brand, _, _ = activity_client
    base = f"/brands/{brand.id}/plan"
    with session_scope() as db:
        task = PlanItem(brand_id=brand.id, key=f"fix:{uuid4()}:structured_data", section="fix",
                        category="content", title="Structured data", why="", source="signal:jsonld")
        db.add(task)
        db.flush()
        plan.record_activity(db, task, "created", None)
    row = brand_client.get(base).json()["fix"][0]
    assert (row["id"], row["code"], row["previous_code"]) == (str(task.id), 324, 609)
    with session_scope() as db:
        db.delete(db.get(PlanItem, task.id))
    for code in ("#609", "324", "3xx"):
        events = brand_client.get(base + "/activity", params={"code": code}).json()["events"]
        assert len(events) == 1 and events[0]["code"] == 324 and not events[0]["task_exists"]
        assert events[0]["plan_item_id"] == str(task.id)
    assert brand_client.get(base + "/activity", params={"code": "6xx"}).json()["total"] == 0


def test_routine_undo_and_legacy_completion_keep_original_targets(activity_client):
    client, brand, _, editor = activity_client
    with session_scope() as db:
        routine = PlanItem(brand_id=brand.id, key="weekly", section="routine", cadence="weekly", category="content",
                           title="Write a post", why="", source="playbook")
        db.add(routine)
    base = f"/brands/{brand.id}"
    route = f"{base}/plan/items/{routine.id}"
    for note in ("First post", "Second post"):
        client.post(route + "/complete", json={"note": note}).raise_for_status()
    client.post(route + "/uncomplete").raise_for_status()
    events = client.get(base + "/plan/activity", params={"item_id": str(routine.id)}).json()["events"]
    assert [e["event"] for e in events] == ["completion_undone", "completed", "completed"]
    assert [e["details"]["note"] for e in events[1:]] == ["Second post", "First post"]

    action = client.post(base + "/actions", json={"title": "Rewrite title", "target_keywords": ["old keyword"],
                                                  "owner": "owner field is not the actor"}).json()
    action_path = f"{base}/actions/{action['id']}"
    client.patch(action_path, json={"status": "done", "notes": "Published"}).raise_for_status()
    assert client.post(action_path + "/measure").json() == []
    client.patch(action_path, json={"target_keywords": ["new keyword"]}).raise_for_status()
    client.delete(action_path).raise_for_status()
    events = client.get(base + "/plan/activity", params={"item_id": action["plan_item_id"]}).json()["events"]
    completed, = [e for e in events if e["event"] == "completed"]
    assert completed["details"]["target_keywords"] == ["old keyword"]
    assert all(e["actor"] == editor.email for e in events)
    assert events[0]["event"] == "deleted"
    assert any(e["event"] == "measurement_requested" and e["details"]["window_days"] == 28 for e in events)


def test_linked_draft_events_distinguish_request_writing_and_publication(activity_client, monkeypatch):
    client, brand, other, editor = activity_client
    base = f"/brands/{brand.id}"
    item_id = client.post(base + "/plan/items", json={"title": "Write guide"}).json()["id"]
    params = {"plan_item_id": item_id, "kind": "article", "channel": "blog", "topic": "A guide"}
    assert client.post(f"/brands/{other.id}/content/generate", json=params).status_code == 404
    queued = client.post(base + "/content/generate", json=params)
    queued.raise_for_status()
    monkeypatch.setattr(content_task, "check_budget", lambda *_: None)
    monkeypatch.setattr(content_task, "generate", lambda *_, **__: {
        "title": "The guide", "body": "A guide", "assets": {}, "evidence": [],
        "provider_key": "local", "model": "test", "context": {},
    })
    with session_scope() as db:
        ctx = SimpleNamespace(db=db, brand_id=brand.id, params=params, job=SimpleNamespace(id=UUID(queued.json()["id"])),
                              progress=Mock(), save_artifact=Mock())
        draft = content_task.generate_content(ctx)
    path = f"{base}/content/{draft['draft_id']}"
    client.patch(path, json={"body": "Edited"}).raise_for_status()
    for _ in range(2):
        client.patch(path, json={"status": "published", "published_url": "https://example.com/guide"}).raise_for_status()
    client.delete(path).raise_for_status()
    events = client.get(base + "/plan/activity", params={"item_id": item_id}).json()["events"]
    assert [e["event"] for e in reversed(events)] == [
        "created", "draft_requested", "draft_created", "draft_updated", "draft_published", "draft_deleted",
    ]
    assert events[1]["actor"] == editor.email and events[1]["details"]["published_url"] == "https://example.com/guide"
    assert events[3]["actor"] == "system" and events[3]["details"]["draft_id"] == draft["draft_id"]
