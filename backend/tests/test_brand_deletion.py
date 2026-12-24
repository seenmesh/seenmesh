"""Recoverable brand deletion through the real routes and PostgreSQL cascades."""
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_principal
from app.api.routes import brands
from app.core.artifacts import store_json
from app.core.config import get_settings
from app.core.db import get_db, get_engine
from app.models import Base, Brand, BrandMember, CollectionJob, Notification, RawArtifact, Schedule, User
from app.services.artifact_retention import cleanup_artifacts
from app.services.brand_deletion import RECOVERY_WINDOW, purge_expired_brand

pytestmark = pytest.mark.skipif(os.getenv("RUN_DB_TESTS") != "1", reason="requires disposable PostgreSQL")


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "artifacts_dir", str(tmp_path))
    monkeypatch.setattr(settings, "require_account_policy", False)
    engine = get_engine()
    Base.metadata.create_all(engine)
    account, other_account = uuid4(), uuid4()
    # Each request has a fresh identity map. Commits release savepoints inside
    # one outer transaction so cleanup cannot affect other test workspaces.
    with engine.connect() as conn, conn.begin() as transaction:
        def session(**info):
            return Session(conn, join_transaction_mode="create_savepoint", info=info, expire_on_commit=False)

        with session() as setup:
            target, active, foreign = [
                Brand(name=name, slug=name, brand_name=name, account_id=account_id)
                for name, account_id in (("target", account), ("active", account), ("foreign", other_account))
            ]
            users = {role: User(email=f"{uuid4()}@example.test", password_hash="!")
                     for role in ("owner", "editor")}
            setup.add_all([target, active, foreign, *users.values()])
            setup.flush()
            setup.add_all([BrandMember(brand_id=target.id, user_id=user.id, role=role)
                           for role, user in users.items()])
            setup.commit()

        actors = {"admin": Principal(account_id=account, account_role="admin"),
                  "other": Principal(account_id=other_account, account_role="admin")}
        actors.update({role: Principal(user=user, account_id=account, account_role="member")
                       for role, user in users.items()})

        def principal(request: Request):
            return actors[request.headers.get("x-role", "admin")]

        def request_db(request: Request):
            with session(account_id=principal(request).account_id) as db:
                yield db

        app = FastAPI()
        app.include_router(brands.router)
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_principal] = principal
        try:
            with TestClient(app) as client:
                yield SimpleNamespace(client=client, session=session, account=account, target=target.id,
                                      active=active.id, foreign=foreign.id, root=tmp_path)
        finally:
            transaction.rollback()


def test_only_account_admin_or_brand_owner_can_delete_list_and_restore(workspace):
    w, client = workspace, workspace.client
    url = f"/brands/{w.target}"
    owner, editor, other = ({"x-role": role} for role in ("owner", "editor", "other"))
    assert client.delete(url, headers=editor).status_code == 403
    assert client.delete(url, headers=other).status_code == 404
    assert client.delete(url, headers=owner).status_code == 204
    assert client.get(url).status_code == 404
    assert client.get(url + "/domains", headers=owner).status_code == 404
    assert [row["id"] for row in client.get("/brands").json()] == [str(w.active)]
    assert client.get("/brands", headers=owner).json() == []
    assert client.delete(f"/brands/{w.foreign}", headers=other).status_code == 204

    deleted = client.get("/brands/deleted").json()
    assert [row["id"] for row in deleted] == [str(w.target)]
    assert datetime.fromisoformat(deleted[0]["purge_at"]) - datetime.fromisoformat(
        deleted[0]["deleted_at"]) == timedelta(days=7)
    assert client.get("/brands/deleted", headers=owner).json() == deleted
    assert client.get("/brands/deleted", headers=editor).json() == []
    assert [row["id"] for row in client.get("/brands/deleted", headers=other).json()] == [str(w.foreign)]
    for headers in (editor, other):
        assert client.post(url + "/restore", headers=headers).status_code == 404
    assert client.post(url + "/restore", headers=owner).status_code == 204
    assert client.get(url, headers=editor).status_code == 200
    assert client.get("/brands/deleted").json() == []
    assert client.post(url + "/restore").status_code == 404


def test_restore_preserves_schedule_cadence_and_does_not_requeue_cancelled_work(workspace):
    w = workspace
    now = datetime.now(UTC)
    past, future = now - timedelta(minutes=125), now + timedelta(hours=2)
    with w.session() as db:
        schedules = [Schedule(brand_id=w.target, task_type="snapshot_scorecard", interval_minutes=60,
                              next_run_at=due, is_enabled=enabled)
                     for due, enabled in ((past, True), (future, True), (past, False))]
        jobs = [CollectionJob(brand_id=brand, task_type="snapshot_scorecard", status=status)
                for brand, status in ((w.target, "queued"), (w.target, "running"), (w.target, "succeeded"),
                                      (w.active, "queued"), (w.foreign, "running"))]
        notices = [Notification(brand_id=brand, title="Pending", kind="system", email_pending=True)
                   for brand in (w.target, w.active)]
        db.add_all([*schedules, *jobs, *notices])
        db.commit()
    url = f"/brands/{w.target}"
    assert w.client.delete(url).status_code == 204
    with w.session() as db:
        queued, running, complete, sibling, foreign = [db.get(CollectionJob, job.id) for job in jobs]
        assert queued.status == "cancelled" and queued.cancel_requested and queued.finished_at
        assert running.status == "running" and running.cancel_requested and running.finished_at is None
        assert complete.status == "succeeded" and not complete.cancel_requested
        assert sibling.status == "queued" and not sibling.cancel_requested
        assert foreign.status == "running" and not foreign.cancel_requested
        assert [db.get(Notification, n.id).email_pending for n in notices] == [False, True]
    assert w.client.post(url + "/restore").status_code == 204
    with w.session() as db:
        restored = [db.get(Schedule, schedule.id) for schedule in schedules]
        assert [(s.next_run_at, s.is_enabled) for s in restored] == [
            (past + timedelta(hours=3), True), (future, True), (past, False),
        ]
        assert db.get(CollectionJob, queued.id).status == "cancelled"
        assert db.get(CollectionJob, running.id).cancel_requested


def test_expired_restore_and_purge_respect_account_jobs_and_file_boundaries(workspace):
    w = workspace
    now = datetime.now(UTC)
    cutoff = now - RECOVERY_WINDOW
    with w.session() as db:
        for brand_id in (w.target, w.foreign):
            db.get(Brand, brand_id).deleted_at = cutoff - timedelta(minutes=1)
        job = CollectionJob(brand_id=w.target, task_type="snapshot_scorecard", status="running")
        db.add(job)
        db.commit()
    files = []
    for brand_id in (w.target, w.active, w.foreign):
        path = w.root / str(brand_id) / "crawl" / "payload.json"
        path.parent.mkdir(parents=True)
        path.write_text("keep")
        files.append(path)
    (w.root / str(w.target) / "outside").symlink_to(w.root / str(w.active), target_is_directory=True)
    assert w.client.get("/brands/deleted").json() == []
    assert w.client.post(f"/brands/{w.target}/restore").status_code == 410
    with w.session(account_id=w.account) as db:
        for brand_id in (w.foreign, w.active, w.target):
            assert not purge_expired_brand(db, brand_id, cutoff)
        assert all(file.is_file() for file in files)
        db.get(CollectionJob, job.id).status = "cancelled"
        db.flush()
        assert purge_expired_brand(db, w.target, cutoff)
        assert not purge_expired_brand(db, w.target, cutoff)
        db.commit()
    assert not (w.root / str(w.target)).exists()
    assert all(file.read_text() == "keep" for file in files[1:])
    with w.session() as db:
        assert db.get(Brand, w.target) is None
        assert db.get(CollectionJob, job.id) is None
        assert db.get(Brand, w.active) and db.get(Brand, w.foreign)


def test_pending_recovery_keeps_expired_payload_and_brand_history(workspace):
    w = workspace
    now = datetime.now(UTC)
    path, digest, size = store_json(w.target, "crawl", {"pages": 12})
    with w.session() as db:
        artifact = RawArtifact(brand_id=w.target, kind="crawl", provider_key="test", storage_path=path,
                               sha256=digest, size_bytes=size, created_at=now - timedelta(days=100))
        db.add(artifact)
        db.commit()
    assert w.client.delete(f"/brands/{w.target}").status_code == 204
    with w.session() as db:
        assert not purge_expired_brand(db, w.target, now - RECOVERY_WINDOW)
        cleanup_artifacts(db, apply=True, now=now)
        db.commit()
    assert (w.root / path).is_file()
    with w.session() as db:
        assert "payload_deleted_at" not in db.get(RawArtifact, artifact.id).meta
        assert db.scalar(select(Brand.deleted_at).where(Brand.id == w.target)) is not None
