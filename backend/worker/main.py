"""Seenmesh worker: consumes the PostgreSQL task queue and runs recurring schedules (APScheduler)."""
from __future__ import annotations

import os
import signal
import socket
import threading
import time
import traceback
import uuid
from datetime import UTC, datetime

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select

from app.core.account_scope import scope_to_brand
from app.core.config import get_settings
from app.core.db import get_engine, get_sessionmaker
from app.core.safe_http import UnsafeURLError
from app.core.tenancy import worker_organization, workspace_ids, verify_shared_database, active_worker_org
from app.core.logging import configure_logging, get_logger
from app.models import Schedule
from app.queue import get_queue
from app.services.artifact_retention import run_retention
from app.services.brand_deletion import purge_deleted_brands
from app.services import system_credentials
from app.services.providers import ProviderNotConfigured
from app.services.policy import get_policy, monitored_brand_ids, require_active
from app.services.recurrence import next_run
from app.services.policy_jobs import skip_unavailable
from app.services.usage import BudgetExceeded, public_job_error
from app.tasks.context import JobCancelled, TaskContext
from app.tasks.registry import get_task, load_all, task_types_for_queue

settings = get_settings()
configure_logging(settings.log_level, json_output=settings.app_env != "development")
log = get_logger("worker")
load_all()
queue = get_queue()
STOP = threading.Event()
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"
HEARTBEAT_FILE = os.environ.get("WORKER_HEARTBEAT_FILE", "/tmp/seenmesh-worker-heartbeat")
# Errors caused by configuration or invalid input: retrying cannot help, fail immediately.
NON_RETRYABLE = (ValueError, KeyError, ImportError, ProviderNotConfigured, UnsafeURLError, BudgetExceeded)


def claim_types() -> list[str] | None:
    """Task types this worker may take, or None for all of them.

    A worker whose image lacks the crawler binary must not claim a crawl: it would fail the job rather than leave
    it for the worker that can run it. Blank WORKER_QUEUE keeps the old single-worker behaviour.
    """
    name = (settings.worker_queue or "").strip()
    if not name:
        return None
    types = task_types_for_queue(name)
    if not types:
        raise SystemExit(f"WORKER_QUEUE={name!r} matches no registered task types")
    return types


CLAIM_TYPES = claim_types()


def workspace_session_info():
    org = active_worker_org()
    return {"account_id": org, "tenant_id": org} if org else {}


def run_one(worker_name: str) -> bool:
    for org in workspace_ids(queued=True, task_types=CLAIM_TYPES):
        with worker_organization(org):
            if _claim_and_execute(worker_name):
                return True
    return False


def _claim_and_execute(worker_name: str) -> bool:
    Session = get_sessionmaker()
    db = Session(info=workspace_session_info())
    try:
        job = queue.claim(db, worker_name, CLAIM_TYPES)
        if job is None:
            return False
        log.info("job.start", job_id=str(job.id), task_type=job.task_type, attempt=job.attempts)
        ctx = TaskContext(db=db, queue=queue, job=job)
        try:
            scope_to_brand(db, job.brand_id)
            if not queue.heartbeat(db, job.id):
                raise JobCancelled()
            handler = get_task(job.task_type)
            result = handler(ctx)
            queue.complete(db, job.id, result)
            log.info("job.done", job_id=str(job.id), task_type=job.task_type)
        except JobCancelled:
            db.rollback()
            queue.fail(db, job.id, "Cancelled by user", retry=False)
            log.info("job.cancelled", job_id=str(job.id))
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            retry = not isinstance(exc, NON_RETRYABLE)
            queue.fail(db, job.id, f"{type(exc).__name__}: {exc}", retry=retry)
            log.error("job.failed", job_id=str(job.id), task_type=job.task_type, error=str(exc), tb=traceback.format_exc()[-2000:])
            if job.status == "failed":
                _notify_job_failure(db, job, exc)
        return True
    finally:
        db.close()


def worker_loop(index: int) -> None:
    name = f"{WORKER_ID}#{index}"
    while not STOP.is_set():
        try:
            if not run_one(name):
                STOP.wait(settings.worker_poll_interval_seconds)
        except Exception as exc:  # noqa: BLE001 — e.g. DB connection hiccup
            log.error("worker.loop_error", error=str(exc))
            STOP.wait(5)


def enqueue_due_schedules() -> None:
    Session = get_sessionmaker()
    with Session(info=workspace_session_info()) as db:
        now = datetime.now(UTC)
        active = monitored_brand_ids(get_policy(db))
        due = db.scalars(select(Schedule).where(Schedule.is_enabled.is_(True), Schedule.next_run_at <= now,
                                               Schedule.brand_id.in_(active))
                         .order_by(Schedule.next_run_at).limit(500).with_for_update(skip_locked=True)).all()
        runs: dict[uuid.UUID, uuid.UUID] = {}
        for s in due:
            s.next_run_at = next_run(s, now)
            try:
                if skip_unavailable(db, s):
                    continue
                run_id = runs.setdefault(s.brand_id, uuid.uuid4())
                queue.enqueue(db, task_type=s.task_type, params=s.params, brand_id=s.brand_id,
                              idempotency_key=f"schedule:{s.id}:{now:%Y%m%d%H%M}", triggered_by="schedule",
                              run_id=run_id, run_label="Scheduled run")
            except BudgetExceeded as exc:
                log.info("schedule.skipped", schedule_id=str(s.id), reason=str(exc))
                continue
            s.last_enqueued_at = now
            log.info("schedule.enqueued", schedule_id=str(s.id), task_type=s.task_type)
        db.commit()


def _notify_job_failure(db, job, exc) -> None:
    if job.brand_id is None or job.triggered_by == "user":
        return  # user-triggered failures are visible in the UI already; alert on autonomous ones
    try:
        from app.services.notify import notify_brand
        notify_brand(db, job.brand_id, kind="job_failed", severity="warning",
                       title=f"Scheduled task failed: {job.task_type}",
                       body=public_job_error(f"{type(exc).__name__}: {exc}")[:500], link="/settings",
                       dedupe_key=f"job_failed:{job.brand_id}:{job.task_type}:{job.scheduled_at:%Y-%m-%d}")
        db.commit()
    except Exception as e:  # noqa: BLE001
        log.warning("notify.job_failure_failed", error=str(e))


def flush_emails() -> None:
    Session = get_sessionmaker()
    with Session(info=workspace_session_info()) as db:
        from app.services.notify import flush_email_queue
        res = flush_email_queue(db)
        if res["sent"] or res["failed"]:
            log.info("email.flush", **res)


def weekly_digests() -> None:
    Session = get_sessionmaker()
    with Session(info=workspace_session_info()) as db:
        from app.services.digest import send_weekly_digests
        log.info("digest.run", **send_weekly_digests(db))


def sync_listings() -> None:
    """Refresh each directory catalog independently when its snapshot is stale."""
    Session = get_sessionmaker()
    with Session(info=workspace_session_info()) as db:
        from app.services.destinations import sync_destinations
        try:
            log.info("listings.sync", **sync_destinations(db))
        except Exception as exc:  # noqa: BLE001 — a failed external fetch must not take the worker down
            log.warning("listings.sync_failed", error=str(exc))


def backfill_target_embeddings() -> None:
    """Embed submission targets that still lack an embedding, a little each run so a rate-limited free tier catches
    up over time. No-op once everything is embedded or when no embedding key is configured."""
    Session = get_sessionmaker()
    with Session(info=workspace_session_info()) as db:
        from app.services.destinations import backfill_embeddings
        try:
            res = backfill_embeddings(db)
            if res["embedded"]:
                log.info("listings.embed_backfill", **res)
        except Exception as exc:  # noqa: BLE001
            log.warning("listings.embed_backfill_failed", error=str(exc))


def reap_stale_jobs() -> None:
    Session = get_sessionmaker()
    with Session(info=workspace_session_info()) as db:
        n = queue.reap_stale(db, settings.job_heartbeat_timeout_seconds)
        if n:
            log.warning("jobs.reaped", count=n)


def expire_artifacts() -> None:
    result = run_retention(apply=True)
    report = log.warning if result["errors"] or result["missing"] else log.info
    report("artifacts.retention", organization=str(active_worker_org()), **result)


def for_each_workspace(task):
    for org in workspace_ids():
        try:
            with worker_organization(org):
                if settings.require_account_policy and task in (weekly_digests, sync_listings, backfill_target_embeddings):
                    with get_sessionmaker()(info=workspace_session_info()) as db:
                        require_active(db)
                task()
        except BudgetExceeded:
            continue
        except Exception:
            log.exception("workspace.maintenance_failed", organization=str(org), task=task.__name__)


def start_scheduler():
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(for_each_workspace, args=[enqueue_due_schedules], trigger="interval", seconds=60, id="schedules", max_instances=1)
    scheduler.add_job(for_each_workspace, args=[reap_stale_jobs], trigger="interval", seconds=120, id="reaper", max_instances=1)
    scheduler.add_job(for_each_workspace, args=[flush_emails], trigger="interval", seconds=60, id="emails", max_instances=1)
    # Weekly digest: Mondays 08:00 UTC. The dedupe key makes a missed run catch up on the next tick without duplicating.
    scheduler.add_job(for_each_workspace, args=[weekly_digests], trigger="cron", day_of_week="mon", hour=8, id="digest", max_instances=1)
    # Listing destinations: mirror the GitHub dataset monthly (1st, 04:00 UTC). Only the default-queue worker runs
    # it so the crawler image does not duplicate the fetch; an initial sync runs at startup when the table is empty.
    if not (settings.worker_queue or "").strip() or settings.worker_queue == "default":
        scheduler.add_job(for_each_workspace, args=[purge_deleted_brands], trigger="cron", minute="*/15",
                          id="purge_deleted_brands", max_instances=1, coalesce=True, misfire_grace_time=900)
        scheduler.add_job(for_each_workspace, args=[expire_artifacts], trigger="cron", hour=0, minute=30,
                          id="artifact_retention", max_instances=1, coalesce=True, misfire_grace_time=3600)
        scheduler.add_job(for_each_workspace, args=[sync_listings], trigger="cron", day=1, hour=4, id="listings", max_instances=1)
        # Embeddings fill in over time because the free-tier model is daily-capped; retry the backfill hourly.
        scheduler.add_job(for_each_workspace, args=[backfill_target_embeddings], trigger="interval", hours=1, id="embed_backfill", max_instances=1)
        threading.Thread(target=for_each_workspace, args=(sync_listings,), daemon=True, name="listings-initial").start()
    scheduler.start()
    return scheduler


def maintain_shared_scheduler():
    # One general worker schedules recurring tasks for the fleet. A dedicated
    # PostgreSQL session owns the lock; disconnecting releases it automatically.
    while not STOP.is_set():
        try:
            with get_engine().connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
                connection.detach()
                leader = connection.exec_driver_sql("SELECT pg_try_advisory_lock(18408241, 1)").scalar()
                if leader:
                    scheduler = start_scheduler()
                    try:
                        while not STOP.wait(5):
                            connection.exec_driver_sql("SELECT 1")
                    finally:
                        scheduler.shutdown(wait=True)
        except Exception:
            log.exception("scheduler.connection_failed")
        STOP.wait(5)


def main() -> None:
    verify_shared_database()
    system_credentials.start(STOP)
    log.info("worker.start", worker_id=WORKER_ID, concurrency=settings.worker_concurrency,
             queue=settings.worker_queue or "(all)", task_types=CLAIM_TYPES or "(all)")
    scheduler = None
    if not settings.shared_cloud:
        scheduler = start_scheduler()
    elif settings.worker_queue != "crawler":
        threading.Thread(target=maintain_shared_scheduler, name="scheduler-election", daemon=True).start()
    threads = [threading.Thread(target=worker_loop, args=(i,), daemon=True, name=f"worker-{i}") for i in range(settings.worker_concurrency)]
    for t in threads:
        t.start()

    def _stop(*_):
        log.info("worker.stopping")
        STOP.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    while not STOP.is_set():
        try:
            with open(HEARTBEAT_FILE, "w") as fh:  # consumed by the container health check
                fh.write(str(time.time()))
        except OSError:
            pass
        time.sleep(5)
    if scheduler:
        scheduler.shutdown(wait=False)
    for t in threads:
        t.join(timeout=30)
    log.info("worker.stopped")


if __name__ == "__main__":
    main()
