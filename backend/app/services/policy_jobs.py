"""Validate work at admission and again at dispatch, including older queued work."""
from __future__ import annotations

import uuid

from sqlalchemy import func, select

from app.models import CollectionJob, Domain, PromptDefinition, Schedule
from app.services.onboarding import DEFAULT_SCHEDULES
from app.services.policy import check_capacity, lock_account, require_active
from app.services.recurrence import repeat_limits
from app.services.usage import BudgetExceeded

DOMAIN_TASKS = {task for task, _, per_domain in DEFAULT_SCHEDULES if per_domain} | {"sync_backlinks"}


def estimated_checks(db, brand_id, params=None):
    return visibility_estimate(db, brand_id, params)["estimated_checks"]


def visibility_estimate(db, brand_id, params=None):
    from app.services.providers import list_connections_for
    from app.tasks.geo import can_sample, prefer_surfaces
    params = params or {}
    override = params.get("samples")
    repeats = PromptDefinition.samples_per_run
    stmt = select(func.count(), func.sum(repeats), func.min(repeats), func.max(repeats)).where(
        PromptDefinition.brand_id == brand_id, PromptDefinition.is_active.is_(True))
    if params.get("prompt_ids"):
        try:
            ids = [uuid.UUID(str(raw)) for raw in params["prompt_ids"]]
        except ValueError:
            raise BudgetExceeded("Select valid prompts to run.") from None
        stmt = stmt.where(PromptDefinition.id.in_(ids))
    prompts, samples, low, high = db.execute(stmt).one()
    if override:
        samples, low, high = prompts * override, override, override
    wanted = params.get("provider_keys")
    available = [conn for conn in list_connections_for(db, brand_id, "ai")
                 if can_sample(conn) and conn.visibility_models != []
                 and (not wanted or conn.provider_key in wanted)]
    connections, _ = prefer_surfaces(available, keep_all=bool(wanted) or bool(params.get("include_superseded")))
    sources = sum(len(c.visibility_models) if c.visibility_models is not None else 1 for c in connections)
    return {"estimated_checks": int(samples or 0) * sources, "source_count": sources,
            "active_prompts": prompts, "prompt_samples": int(samples or 0),
            "samples_per_prompt": low if low == high else None}


def validate_target(db, brand_id, task_type, params):
    if task_type in DOMAIN_TASKS:
        try:
            domain_id = uuid.UUID(str(params.get("domain_id")))
        except ValueError:
            raise BudgetExceeded("Select a website to run this task.") from None
        if not db.scalar(select(Domain.id).where(Domain.id == domain_id, Domain.brand_id == brand_id,
                                                 Domain.role == "primary", Domain.is_active.is_(True))):
            raise BudgetExceeded("This monitored website is no longer available.")
    elif "domain_id" in params:
        raise BudgetExceeded("This task runs for the entire brand.")


def check_schedule(db, brand_id, task, params, interval, *, editing_id=None, saving=False, repeat=None):
    policy = require_active(db, brand_id, lock_brand=saving)
    if policy is None:
        return
    flexible = repeat_limits(policy.limits).get(task, {})
    if repeat and repeat.repeat_count and flexible:
        permitted = repeat.repeat_count <= flexible[repeat.repeat_period]
    else:
        permitted = interval in policy.limits["schedule_intervals"].get(task, [])
    if not permitted:
        raise BudgetExceeded("This monitoring frequency is unavailable for your workspace.")
    if set(params) - {"domain_id"}:
        raise BudgetExceeded("Choose a monitoring preset without custom parameters.")
    validate_target(db, brand_id, task, params)
    if saving:
        lock_account(db, "schedules")
        duplicate = select(Schedule.id).where(Schedule.brand_id == brand_id,
            Schedule.task_type == task, Schedule.is_enabled.is_(True))
        if editing_id:
            duplicate = duplicate.where(Schedule.id != editing_id)
        if db.scalar(duplicate):
            raise BudgetExceeded("A schedule for this task is already enabled.")
    return policy


# Only the specialized endpoints may provide structured, bounded inputs. Every field the writing endpoint
# accepts must be listed here, or managed accounts cannot request a draft.
JOB_PARAMS = {
    "sync_search_console": {"days"},
    "run_ai_visibility": {"prompt_ids", "provider_keys", "samples"},
    "analyze_ai_answers": {"limit"},
    "generate_content": {"kind", "topic", "channel", "plan_item_id", "notes", "provider_key", "created_by",
                         "source_text", "target_url"},
}


# Jobs that cannot start without at least one model call left.
AI_CALL_OPERATIONS = {"generate_content": "content:draft", "ai_analysis": "ai_analysis",
                      "analyze_ai_answers": "answer_perception"}


def check_job(db, brand_id, task, params, *, dispatch=False):
    policy = require_active(db, brand_id, lock_brand=not dispatch)
    if policy is None:
        return None
    validate_target(db, brand_id, task, params)
    if set(params) - {"domain_id"} - JOB_PARAMS.get(task, set()):
        raise BudgetExceeded("Custom execution parameters are unavailable for this workspace.")
    if "days" in params and (type(params["days"]) is not int or not 1 <= params["days"] <= 90):
        raise BudgetExceeded("Select a range of up to 90 days.")
    if task == "generate_content" and len(params.get("notes") or "") > 8000:
        raise BudgetExceeded("Keep content instructions to 8,000 characters or fewer.")
    if task == "generate_content" and (len(params.get("source_text") or "") > 20000 or len(params.get("target_url") or "") > 2000):
        raise BudgetExceeded("Keep the source text to 20,000 characters or fewer.")
    if task == "run_ai_visibility":
        if (type(params.get("samples", 1)) is not int or not 1 <= params.get("samples", 1) <= 10
                or len(params.get("prompt_ids") or []) > 1000 or len(params.get("provider_keys") or []) > 50):
            raise BudgetExceeded("Choose fewer prompts, models or samples per run.")
        # The worker reserves the exact batch again immediately before dispatch.
        check_capacity(db, policy, "checks", max(1, estimated_checks(db, brand_id, params)))
    if task == "crawl_domain":
        check_capacity(db, policy, "crawl_urls", 1, operation="crawl")
    if task in AI_CALL_OPERATIONS:
        check_capacity(db, policy, "ai_calls", 1, operation=AI_CALL_OPERATIONS[task])
    if "credits" in policy.limits and task in {
        "watch_competitor_pages", "measure_performance", "sync_backlinks", "sync_keyword_metrics",
        "sync_ranked_keywords", "sync_rankings", "sync_keyword_seasonality", "discover_keywords",
    }:
        check_capacity(db, policy, "provider_requests", 1)
    if not dispatch:
        lock_account(db, "backlog")
        queued = db.scalar(select(func.count()).select_from(CollectionJob).where(CollectionJob.status == "queued"))
        if queued >= max(32, 16 * policy.limits["brands"]):
            raise BudgetExceeded("Too many jobs are waiting. Let the current work finish before starting more.")
        check_capacity(db, policy, "jobs", queued + 1)
    return policy


def check_scheduled_dispatch(db, job):
    # A schedule can be deleted, paused or downgraded while the job waits.
    try:
        schedule_id = uuid.UUID(job.idempotency_key.split(":")[1])
    except (AttributeError, IndexError, ValueError):
        raise BudgetExceeded("Schedule is no longer available.") from None
    item = db.get(Schedule, schedule_id)
    if not item or not item.is_enabled or item.brand_id != job.brand_id or item.task_type != job.task_type or item.params != job.params:
        raise BudgetExceeded("Schedule changed or paused.")
    check_schedule(db, job.brand_id, job.task_type, job.params, item.interval_minutes, repeat=item)


def skip_unavailable(db, schedule):
    """Coalesce missed runs and avoid charging for integrations that have never been connected."""
    from app.services.job_catalog import build_catalog
    from app.models import Brand

    policy = check_schedule(db, schedule.brand_id, schedule.task_type, schedule.params, schedule.interval_minutes, repeat=schedule)
    if policy is None:
        return False
    if schedule.task_type in {"sync_analytics", "sync_search_console", "sync_bing_webmaster",
                              "run_ai_visibility", "monitor_brand_mentions", "sync_backlinks",
                              "sync_rankings", "sync_keyword_metrics"}:
        available = build_catalog(db, db.get(Brand, schedule.brand_id))
        if not any(row["task_type"] == schedule.task_type for row in available):
            return True
    return bool(db.scalar(select(CollectionJob.id).where(
        CollectionJob.brand_id == schedule.brand_id, CollectionJob.task_type == schedule.task_type,
        CollectionJob.status.in_(("queued", "running")))))
