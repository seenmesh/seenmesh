"""PostgreSQL-backed TaskQueue using SELECT ... FOR UPDATE SKIP LOCKED."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.orm import Session

from app.models import Brand, CollectionJob, JobLog, UsageEntry
from app.services.credits import CREDIT_METRIC
from app.services.policy import charge_job, lock_account
from app.services.policy_jobs import check_job, check_scheduled_dispatch
from app.services.usage import BudgetExceeded
from app.queue.base import TaskQueue

ACTIVE_STATUSES = ("queued", "running")


def _active_brand():
    return or_(CollectionJob.brand_id.is_(None),
               CollectionJob.brand_id.in_(select(Brand.id).where(Brand.deleted_at.is_(None))))


class PostgresTaskQueue(TaskQueue):
    def enqueue(self, db: Session, *, task_type: str, params: dict[str, Any], brand_id: uuid.UUID | None,
                idempotency_key: str | None = None, priority: int = 100, max_attempts: int = 3,
                scheduled_at: datetime | None = None, triggered_by: str = "user",
                run_id: uuid.UUID | None = None, run_label: str | None = None) -> CollectionJob:
        policy = check_job(db, brand_id, task_type, params)
        if policy and triggered_by == "schedule":
            # Protect enqueue against another scheduler tick even for a long-running task.
            idempotency_key = ":".join(idempotency_key.split(":")[:2])
        if idempotency_key:
            existing = db.scalar(select(CollectionJob).where(CollectionJob.idempotency_key == idempotency_key))
            if existing is not None:
                if existing.status in ACTIVE_STATUSES:
                    # Already queued or running: adopt it into the caller's run so the pipeline shows the
                    # job the user just asked for rather than silently dropping a box from the graph.
                    if run_id is not None and existing.run_id is None:
                        existing.run_id, existing.run_label = run_id, run_label
                        db.flush()
                    return existing
                # Terminal job with the same key: release the key so it stays in history and a new run can start.
                existing.idempotency_key = f"{idempotency_key}#{existing.id.hex[:8]}"
                db.flush()
        job = CollectionJob(brand_id=brand_id, task_type=task_type, params=params,
                            idempotency_key=idempotency_key, priority=priority, max_attempts=max_attempts,
                            scheduled_at=scheduled_at or datetime.now(UTC), triggered_by=triggered_by,
                            run_id=run_id, run_label=run_label)
        db.add(job)
        db.flush()
        self.log(db, job.id, f"Job queued ({task_type})")
        return job

    def claim(self, db: Session, worker_id: str, task_types: list[str] | None = None) -> CollectionJob | None:
        if db.info.get("tenant_id"):
            # Serialize only the claim transaction. Concurrent workers can execute
            # independently after commit without exceeding this organization's cap.
            locked = db.scalar(text("SELECT pg_try_advisory_xact_lock(hashtextextended(seenmesh_tenant()::text, 0))"))
            if not locked or not db.scalar(text(
                    "SELECT (SELECT count(*) FROM collection_jobs WHERE status='running') < max_running_jobs "
                    "FROM organizations WHERE cloud_id=seenmesh_tenant() AND active")):
                return None
        stmt = (select(CollectionJob)
                .where(CollectionJob.status == "queued", CollectionJob.scheduled_at <= datetime.now(UTC),
                       CollectionJob.cancel_requested.is_(False), _active_brand())
                .order_by(CollectionJob.priority.asc(), CollectionJob.scheduled_at.asc())
                .with_for_update(skip_locked=True).limit(1).execution_options(populate_existing=True))
        if task_types:
            stmt = stmt.where(CollectionJob.task_type.in_(task_types))
        job = db.scalar(stmt)
        if job is None:
            return None
        account = db.info.get("tenant_id") or db.info.get("account_id")
        if job.brand_id is not None:
            # Deletion locks the brand before the jobs. Never wait for its lock
            # while holding the job row, or either transaction can deadlock.
            owner = db.scalar(select(Brand.account_id).where(
                Brand.id == job.brand_id, Brand.deleted_at.is_(None)).with_for_update(read=True, skip_locked=True))
            if owner is None:
                return None
            account = account or owner
        if account:
            db.info["account_id"] = account
            try:
                policy = check_job(db, job.brand_id, job.task_type, job.params, dispatch=True)
                if policy:
                    lock_account(db, "jobs")
                    if job.triggered_by == "schedule":
                        check_scheduled_dispatch(db, job)
                    running = db.scalar(select(func.count()).select_from(CollectionJob).where(
                        CollectionJob.status == "running"))
                    if running >= policy.limits["concurrent_jobs"]:
                        return None
                charge_job(db, job, account)
            except BudgetExceeded as exc:
                self.fail(db, job.id, f"BudgetExceeded: {exc}", retry=False)
                return None
        now = datetime.now(UTC)
        job.status = "running"
        job.worker_id = worker_id
        job.started_at = now
        job.heartbeat_at = now
        job.attempts += 1
        job.error = None
        db.flush()
        self.log(db, job.id, f"Claimed by {worker_id} (attempt {job.attempts}/{job.max_attempts})")
        db.commit()
        return job

    def heartbeat(self, db: Session, job_id: uuid.UUID, progress: int | None = None, message: str | None = None) -> bool:
        values: dict[str, Any] = {"heartbeat_at": datetime.now(UTC)}
        if progress is not None:
            values["progress"] = max(0, min(100, int(progress)))
        if message is not None:
            values["progress_message"] = message[:500]
        updated = db.scalar(update(CollectionJob).where(
            CollectionJob.id == job_id, CollectionJob.status == "running",
            CollectionJob.cancel_requested.is_(False), _active_brand(),
        ).values(**values).returning(CollectionJob.id))
        if updated is None:
            db.rollback()
            return False
        db.commit()
        return True

    def log(self, db: Session, job_id: uuid.UUID, message: str, level: str = "info") -> None:
        db.add(JobLog(job_id=job_id, level=level, message=message[:4000]))
        db.flush()

    def complete(self, db: Session, job_id: uuid.UUID, result: dict[str, Any] | None = None) -> None:
        updated = db.scalar(update(CollectionJob).where(
            CollectionJob.id == job_id, CollectionJob.status == "running",
            CollectionJob.cancel_requested.is_(False), _active_brand(),
        ).values(status="succeeded", finished_at=datetime.now(UTC), progress=100,
                 result=result or {}).returning(CollectionJob.id))
        if updated is None:
            db.rollback()
            self.fail(db, job_id, "Cancelled by user", retry=False)
            return
        self.log(db, job_id, "Job succeeded")
        db.commit()

    def fail(self, db: Session, job_id: uuid.UUID, error: str, retry: bool = True) -> None:
        # A handler or stale-job reaper may have cached the row before cancellation.
        job = db.get(CollectionJob, job_id, populate_existing=True, with_for_update=True)
        if job is None or job.status not in ACTIVE_STATUSES:
            return
        if job.brand_id is not None and db.scalar(select(Brand.id).where(
                Brand.id == job.brand_id, Brand.deleted_at.is_(None))) is None:
            job.cancel_requested = True
        can_retry = retry and job.attempts < job.max_attempts and not job.cancel_requested
        # Never automatically replay paid work after a partial failure or worker crash.
        # A manual retry is a new user decision and still goes through admission.
        if can_retry and db.scalar(select(UsageEntry.id).where(
                UsageEntry.job_id == job.id, UsageEntry.metric == CREDIT_METRIC,
                func.coalesce(UsageEntry.actual, UsageEntry.reserved) > 0).limit(1)):
            can_retry = False
        job.error = error[:4000]
        job.finished_at = datetime.now(UTC)
        if can_retry:
            backoff = timedelta(seconds=min(600, 15 * (2 ** (job.attempts - 1))))
            job.status = "queued"
            job.scheduled_at = datetime.now(UTC) + backoff
            self.log(db, job_id, f"Attempt failed: {error[:500]} — retrying in {int(backoff.total_seconds())}s", "warning")
        else:
            job.status = "cancelled" if job.cancel_requested else "failed"
            self.log(db, job_id, f"Job failed: {error[:500]}", "error")
        db.commit()

    def cancel(self, db: Session, job_id: uuid.UUID) -> bool:
        job = db.get(CollectionJob, job_id, populate_existing=True, with_for_update=True)
        if job is None or job.status not in ACTIVE_STATUSES:
            return False
        if job.status == "queued":
            job.status = "cancelled"
            job.finished_at = datetime.now(UTC)
        job.cancel_requested = True
        self.log(db, job_id, "Cancellation requested", "warning")
        db.commit()
        return True

    def retry(self, db: Session, job_id: uuid.UUID) -> bool:
        job = db.get(CollectionJob, job_id)
        if job is None or job.status not in ("failed", "cancelled"):
            return False
        check_job(db, job.brand_id, job.task_type, job.params)
        job.status = "queued"
        job.cancel_requested = False
        job.attempts = 0
        job.error = None
        job.progress = 0
        job.scheduled_at = datetime.now(UTC)
        job.finished_at = None
        self.log(db, job_id, "Manually retried")
        db.commit()
        return True

    def reap_stale(self, db: Session, timeout_seconds: int) -> int:
        cutoff = datetime.now(UTC) - timedelta(seconds=timeout_seconds)
        stale = db.scalars(select(CollectionJob).where(CollectionJob.status == "running",
                                                       CollectionJob.heartbeat_at < cutoff)).all()
        for job in stale:
            self.fail(db, job.id, f"Worker heartbeat lost (no heartbeat since {job.heartbeat_at:%Y-%m-%d %H:%M:%S})")
        return len(stale)
