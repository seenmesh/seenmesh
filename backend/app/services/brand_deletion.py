"""Recoverable brand removal and final cleanup in the owning workspace."""
from __future__ import annotations

import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services.recurrence import next_run
from app.core.db import session_scope
from app.core.logging import get_logger
from app.core.tenancy import active_worker_org
from app.models import Brand, CollectionJob, Notification, Schedule
from app.services.policy import lock_account

RECOVERY_WINDOW = timedelta(days=7)
log = get_logger("brand_deletion")


def mark_deleted(db: Session, brand: Brand) -> None:
    # Admission locks the same brand for reading until the new job is committed.
    db.refresh(brand, ["deleted_at"], with_for_update=True)
    if brand.deleted_at is not None:
        return
    now = datetime.now(UTC)
    jobs = update(CollectionJob).where(CollectionJob.brand_id == brand.id)
    db.execute(jobs.where(CollectionJob.status == "queued").values(
        status="cancelled", cancel_requested=True, finished_at=now))
    db.execute(jobs.where(CollectionJob.status == "running").values(cancel_requested=True))
    db.execute(update(Notification).where(Notification.brand_id == brand.id, Notification.email_pending.is_(True))
               .values(email_pending=False))
    brand.deleted_at = now


def restore(db: Session, brand: Brand) -> bool:
    # Restoring history is allowed even at capacity. Join the end of the
    # monitoring order so an already monitored brand never loses its slot.
    lock_account(db, "brands")
    # Read the database clock after waiting for any concurrent restore.
    now = db.scalar(select(func.clock_timestamp()))
    if brand.deleted_at is None or brand.deleted_at + RECOVERY_WINDOW <= now:
        return False
    brand.restored_at = now
    # Preserve the enabled/disabled choices and skip missed runs without a catch-up burst.
    overdue = select(Schedule).where(Schedule.brand_id == brand.id, Schedule.is_enabled.is_(True),
                                      Schedule.next_run_at <= now).with_for_update()
    for schedule in db.scalars(overdue):
        if schedule.repeat_count:
            schedule.next_run_at = next_run(schedule, now)
            continue
        interval = timedelta(minutes=schedule.interval_minutes)
        schedule.next_run_at += ((now - schedule.next_run_at) // interval + 1) * interval
    brand.deleted_at = None
    return True


def _remove_files(db: Session, brand_id: UUID) -> None:
    # Only a locked, expired database record can supply a directory name.
    settings = get_settings()
    root = Path(settings.artifacts_dir)
    if settings.shared_cloud:
        org = active_worker_org()
        if org is None or db.scalar(text("SELECT seenmesh_tenant()")) != org:
            raise RuntimeError("Brand cleanup requires a matching workspace")
        root /= str(org)
    try:
        directory = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return  # A workspace that never collected data has no directory.
    try:
        # fd-relative rmtree never follows links to other brands or workspaces.
        shutil.rmtree(str(brand_id), dir_fd=directory)
    except FileNotFoundError:
        pass  # No payloads, or a previous attempt removed them before commit.
    finally:
        os.close(directory)


def purge_expired_brand(db: Session, brand_id: UUID, cutoff: datetime) -> bool:
    expired = db.scalar(select(Brand.id).where(Brand.id == brand_id, Brand.deleted_at <= cutoff)
                        .with_for_update(skip_locked=True))
    if not expired or db.scalar(select(CollectionJob.id).where(
            CollectionJob.brand_id == expired, CollectionJob.status.in_(("running", "queued"))).limit(1)):
        return False
    # Database cascades cover the full history. A filesystem failure rolls back
    # the deletion, leaving the expired record available for the next attempt.
    db.execute(delete(Brand).where(Brand.id == expired))
    _remove_files(db, expired)
    return True


def purge_deleted_brands() -> None:
    cutoff = datetime.now(UTC) - RECOVERY_WINDOW
    with session_scope() as db:
        ids = db.scalars(select(Brand.id).where(Brand.deleted_at <= cutoff)).all()
    for brand_id in ids:
        try:
            with session_scope() as db:
                removed = purge_expired_brand(db, brand_id, cutoff)
            if removed:
                log.info("brand.purged", brand_id=str(brand_id))
        except Exception:
            log.exception("brand.purge_failed", brand_id=str(brand_id))
