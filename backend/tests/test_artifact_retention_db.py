"""Retention against PostgreSQL metadata and real payloads in a private test directory."""
import os
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.core import artifacts
from app.core.config import get_settings
from app.core.db import get_engine
from app.models import Base, Brand, CollectionJob, CompetitorObservation, RawArtifact
from app.services.artifact_retention import cleanup_artifacts

pytestmark = pytest.mark.skipif(os.getenv("RUN_DB_TESTS") != "1", reason="requires disposable PostgreSQL")


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "artifacts_dir", str(tmp_path))
    engine = get_engine()
    Base.metadata.create_all(engine)
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            with Session(conn, join_transaction_mode="create_savepoint", expire_on_commit=False) as session:
                yield session
        finally:
            transaction.rollback()


def _brand(db):
    brand = Brand(name="Retention", slug=uuid4().hex, brand_name="Retention")
    db.add(brand)
    db.flush()
    return brand.id


def _artifact(db, brand, kind, created, *, meta=None, job_id=None):
    # Use production hashing and dated paths, including HTML for watched pages.
    with patch.object(artifacts, "datetime") as clock:
        clock.now.return_value = created
        if kind == "watched_page":
            path, digest, size = artifacts.store_bytes(brand, kind, f"<p>{uuid4()}</p>".encode(), "html")
        else:
            path, digest, size = artifacts.store_json(brand, kind, {"sample": str(uuid4())})
    payload = artifacts.artifacts_root() / path
    os.utime(payload, (created.timestamp(), created.timestamp()))
    row = RawArtifact(brand_id=brand, job_id=job_id, provider_key="test", kind=kind, storage_path=path,
                      sha256=digest, size_bytes=size, created_at=created, meta=meta or {})
    db.add(row)
    db.flush()
    return row, payload


@pytest.mark.parametrize(("kind", "days"), [
    ("ga4_runreport", 7), ("searchanalytics", 7), ("crawl", 30), ("ai_answer", 90), ("brand_mentions", 90),
])
def test_age_threshold_preview_apply_and_repeated_run(db, kind, days):
    now = datetime.now(UTC)
    brand = _brand(db)
    cutoff = now - timedelta(days=days)
    old, expired = _artifact(db, brand, kind, cutoff - timedelta(minutes=1), meta={"source": "keep"})
    recent, retained = _artifact(db, brand, kind, cutoff + timedelta(minutes=1))
    size = expired.stat().st_size
    for apply in (False, True):
        result = cleanup_artifacts(db, apply=apply, now=now)
        assert (result["files"], result["bytes"], result["errors"]) == (1, size, 0)
        db.commit()
        db.refresh(old)
        db.refresh(recent)
        assert retained.is_file() and "payload_deleted_at" not in recent.meta
        assert old.meta["source"] == "keep"
        if apply:
            assert not expired.exists()
            assert old.meta["payload_deleted_at"]
        else:
            assert expired.is_file() and "payload_deleted_at" not in old.meta

    repeat = cleanup_artifacts(db, apply=True, now=now)
    assert (repeat["files"], repeat["bytes"], repeat["missing"], repeat["errors"]) == (0, 0, 0, 0)


def test_unknown_kinds_active_jobs_and_shared_paths_are_protected(db):
    now = datetime.now(UTC)
    old = now - timedelta(days=365)
    brand = _brand(db)
    protected = [_artifact(db, brand, "unrecognized_kind", old)]
    for status in ("queued", "running"):
        job = CollectionJob(brand_id=brand, task_type="crawl_domain", status=status)
        db.add(job)
        db.flush()
        protected.append(_artifact(db, brand, "crawl", old, job_id=job.id))

    original, path = _artifact(db, brand, "crawl", old)
    fresh = RawArtifact(brand_id=brand, provider_key=original.provider_key, kind=original.kind,
                        storage_path=original.storage_path, sha256=original.sha256,
                        size_bytes=original.size_bytes, created_at=now)
    db.add(fresh)
    db.flush()
    protected.extend([(original, path), (fresh, path)])

    result = cleanup_artifacts(db, apply=True, now=now)
    assert (result["files"], result["bytes"], result["errors"]) == (0, 0, 0)
    db.commit()
    for row, payload in protected:
        db.refresh(row)
        assert payload.is_file() and "payload_deleted_at" not in row.meta


def test_watched_page_history_uses_observation_time_brand_and_matching_url(db):
    now = datetime.now(UTC)
    first, second = _brand(db), _brand(db)
    pricing = "https://example.test/pricing"
    keep, remove = [], []

    def observe(brand, url, age, meta):
        # Reverse the artifact creation order so a ranking by created_at would fail.
        row, path = _artifact(db, brand, "watched_page", now - timedelta(days=400 - age), meta=meta)
        db.add(CompetitorObservation(brand_id=brand, artifact_id=row.id, url=url,
                                     observed_at=now - timedelta(days=age)))
        return row, path

    for brand, url in [(first, pricing), (first, "https://example.test/news"), (second, pricing)]:
        for age in (121, 122, 123):
            pair = observe(brand, url, age, {"url": url})
            (remove if age == 123 else keep).append(pair)
    keep.append(observe(first, pricing, 124, {"url": "https://different.test/"}))
    keep.append(observe(first, pricing, 125, {}))
    keep.append(_artifact(db, first, "watched_page", now - timedelta(days=180), meta={"url": pricing}))
    db.flush()

    expected_bytes = sum(path.stat().st_size for _, path in remove)
    result = cleanup_artifacts(db, apply=True, now=now)
    assert (result["files"], result["bytes"], result["errors"]) == (len(remove), expected_bytes, 0)
    db.commit()
    for row, path in keep:
        db.refresh(row)
        assert path.is_file() and "payload_deleted_at" not in row.meta
    for row, path in remove:
        db.refresh(row)
        assert not path.exists() and row.meta["payload_deleted_at"]


def test_missing_payload_does_not_block_other_expired_files(db):
    now = datetime.now(UTC)
    brand = _brand(db)
    old = now - timedelta(days=45)
    _, missing = _artifact(db, brand, "crawl", old)
    missing.unlink()
    row, present = _artifact(db, brand, "crawl", old)
    size = present.stat().st_size

    result = cleanup_artifacts(db, apply=True, now=now)
    assert (result["files"], result["bytes"], result["missing"], result["errors"]) == (1, size, 1, 0)
    db.commit()
    db.refresh(row)
    assert not present.exists() and row.meta["payload_deleted_at"]


def test_shared_file_expires_once_and_another_worker_cannot_overlap(db):
    now = datetime.now(UTC)
    old = now - timedelta(days=91)
    brand = _brand(db)
    first, path = _artifact(db, brand, "ai_answer", old)
    second = RawArtifact(brand_id=brand, provider_key=first.provider_key, kind=first.kind,
                         storage_path=first.storage_path, sha256=first.sha256,
                         size_bytes=first.size_bytes, created_at=old)
    db.add(second)
    db.flush()
    # A file copied during a move can have a much newer modification time.
    os.utime(path, None)
    assert cleanup_artifacts(db, now=now)["files"] == 1
    with Session(get_engine()) as other:
        assert cleanup_artifacts(other, apply=True, now=now)["locked"]
    assert path.is_file()
    result = cleanup_artifacts(db, apply=True, now=now)
    assert result["files"] == 1 and result["bytes"] == first.size_bytes
    db.commit()
    for record in (first, second):
        db.refresh(record)
        assert record.meta["payload_deleted_at"]
    assert not path.exists()
