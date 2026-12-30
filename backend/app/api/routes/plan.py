from __future__ import annotations

import uuid
from datetime import UTC, datetime

import httpx
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import delete, func, or_, select, tuple_
from sqlalchemy.orm import Session

from app.api.deps import get_editable_brand, Principal, get_principal, get_brand
from app.core.db import get_db
from app.intelligence.developer_brief import build_brief, is_developer_item
from app.intelligence import data as D
from app.intelligence.plan_catalog import CODE_ALIASES, plan_code, plan_code_expression, task_template
from app.intelligence.playbook import (JOURNEY_CHECKS, JOURNEY_KEY, JOURNEY_LABELS, JOURNEY_SUMMARY, JOURNEY_TITLE, LISTING_TARGETS,
                                       mark_complete, plan_summary, recheck_item, undo_complete)
from app.intelligence.scorecard import INDEX_LABELS, INDEX_LEVERS
from app.models.growth import plan_status_to_action
from app.models import ActionRecord, CollectionJob, CrawlRun, PlanActivity, PlanItem, Brand, BrandMember, Schedule, User
from app.models.plan import PLAN_SECTIONS, PLAN_STATUSES
from app.queue import get_queue
from app.schemas.common import JobOut
from app.services.manual_tasks import add_manual_task
from app.services.outcomes import measure_action
from app.services.archived_outcomes import archive_plan_outcomes
from app.services.plan_activity import record_activity, record_status_change
from app.services.plan_tracking import (auto_measurable, complete_actions_for_item, implementation_date, linked_actions_for_item, plan_targets,
                                        refresh_action_targets, sync_reopened_action_status)
from app.services.plan_verification import confirm_conversion_event, verification_source
from app.adapters.base import ProviderError
from app.services.policy import require_active
from app.services.providers import ProviderNotConfigured, record_usage, website_adapter
from app.services.usage import BudgetExceeded

router = APIRouter(prefix="/brands/{brand_id}/plan", tags=["plan"])


class ChecklistIn(BaseModel):
    checked: bool


class StatusIn(BaseModel):
    status: str
    note: str | None = None


class CompleteIn(BaseModel):
    note: str | None = None


class ManualResultIn(BaseModel):
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class TrackIn(BaseModel):
    title: str | None = None
    note: str | None = None


class AssignIn(BaseModel):
    user_id: uuid.UUID | None = None
    due_date: datetime | None = None


TaskTarget = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class ManualTaskIn(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    category: Literal["general", "website", "content", "conversion", "brand", "competitors", "ai_visibility",
                      "business", "backlinks", "community"] = "general"
    description: str | None = None
    target_urls: list[TaskTarget] = Field(default_factory=list, max_length=50)
    target_keywords: list[TaskTarget] = Field(default_factory=list, max_length=50)

    @field_validator("target_urls")
    @classmethod
    def validate_urls(cls, urls: list[str]) -> list[str]:
        for url in urls:
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.hostname or any(c.isspace() for c in url):
                raise ValueError("Use a full http:// or https:// URL for each target page")
        return urls

    @field_validator("target_urls", "target_keywords")
    @classmethod
    def unique_targets(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(values))


def _affects(category: str) -> list[dict]:
    return [{"key": key, "label": INDEX_LABELS[key]}
            for key, cats in INDEX_LEVERS.items() if category in cats]


def _tracked_metric_scope(brand_id, item_id, item_key):
    """Completed actions can retain measurable targets that no longer appear in the live task."""
    return select(ActionRecord.id).where(
        ActionRecord.brand_id == brand_id,
        or_(ActionRecord.plan_item_id == item_id,
            (ActionRecord.plan_item_id.is_(None)) & (ActionRecord.plan_item_key == item_key)),
        or_(func.cardinality(ActionRecord.target_urls) > 0,
            func.cardinality(ActionRecord.target_keywords) > 0,
            func.cardinality(ActionRecord.target_prompt_ids) > 0,
            ActionRecord.plan_item_key.startswith("legacy-action:")),
    ).exists()


def _out(i: PlanItem, people: dict[uuid.UUID, dict] | None = None, tracked_metrics: bool = False) -> dict:
    now = datetime.now(UTC)
    assignee = (people or {}).get(i.assignee_id) if i.assignee_id else None
    verifies = verification_source(i)
    measures = auto_measurable(i)
    template = task_template(i.key) if i.origin == "rule" else None
    title, why, steps, suggestions = i.title, i.why, i.steps, i.suggestions or {}
    if template:
        title = template.title
    if i.key == JOURNEY_KEY:
        # Older plans stored the long instructions and eight questions in the generated payload.
        title, why, steps = JOURNEY_TITLE, JOURNEY_SUMMARY, []
        suggestions = {
            "coverage": [{**c, "label": JOURNEY_LABELS.get(c["area"], c["area"])} for c in suggestions.get("coverage", [])],
            "audit_at": suggestions.get("audit_at"),
            "checklist": [{"id": key, "label": label, "checked": key in suggestions.get("completed_checks", [])}
                          for key, label in JOURNEY_CHECKS.items()],
        }
    return {
        "assignee_id": str(i.assignee_id) if i.assignee_id else None, "assignee": assignee, "due_date": i.due_date,
        "confidence": i.confidence, "score_breakdown": i.score_breakdown, "origin": i.origin, "auto_measurable": measures,
        "result_mode": "auto" if verifies or measures or tracked_metrics else "manual", "verification_source": verifies,
        "target_urls": i.target_urls, "target_keywords": i.target_keywords, "history": i.history, "affects": _affects(i.category),
        "code": plan_code(i.key), "summary": template.summary if template else None,
        "previous_code": template.previous_code if template else None,
        "quick_steps": template.steps if template else None,
        "original_title": i.title if template and i.title != title and i.key != JOURNEY_KEY else None,
        "developer": is_developer_item(i), "id": str(i.id), "seq": i.seq, "key": i.key, "section": i.section, "cadence": i.cadence, "category": i.category, "title": title, "why": why,
        "steps": steps, "suggestions": suggestions, "evidence": i.evidence, "impact": i.impact, "effort": i.effort, "priority": i.priority,
            "status": i.status, "completions": i.completions, "next_due_at": i.next_due_at, "last_done_at": i.last_done_at, "resolved_at": i.resolved_at,
            "source": i.source, "note": i.note, "updated_at": i.updated_at,
            "due": i.section == "routine" and i.status != "skipped" and (i.next_due_at is None or i.next_due_at <= now)}


def _updated_item(db: Session, i: PlanItem, people: dict[uuid.UUID, dict] | None = None) -> dict:
    tracked = db.scalar(select(_tracked_metric_scope(i.brand_id, i.id, i.key)))
    return _out(i, people, tracked_metrics=bool(tracked))


def _people(db: Session, brand_id: uuid.UUID) -> dict[uuid.UUID, dict]:
    rows = db.execute(select(User).join(BrandMember, BrandMember.user_id == User.id)
                      .where(BrandMember.brand_id == brand_id)).scalars().all()
    return {u.id: {"id": str(u.id), "email": u.email, "name": u.name} for u in rows}


def _result_schedules(db: Session, brand_id: uuid.UUID) -> dict:
    jobs = ("build_growth_plan", "measure_outcomes")
    schedules = db.scalars(select(Schedule).where(Schedule.brand_id == brand_id, Schedule.task_type.in_(jobs))
                           .order_by(Schedule.is_enabled.desc(), Schedule.next_run_at, Schedule.id)).all()

    def next_schedule(task_types: tuple[str, ...]) -> dict:
        schedule = next((s for s in schedules if s.task_type in task_types), None)
        if schedule is None:
            return {"status": "missing", "task_type": None, "next_run_at": None, "interval_minutes": None}
        return {"status": "enabled" if schedule.is_enabled else "disabled", "task_type": schedule.task_type,
                "next_run_at": schedule.next_run_at if schedule.is_enabled else None,
                "interval_minutes": schedule.interval_minutes}

    return {"verification": next_schedule(jobs), "measurement": next_schedule(("measure_outcomes",))}


def _website_audit(db: Session, brand_id: uuid.UUID, domain_id: uuid.UUID) -> CollectionJob | None:
    active = CollectionJob.status.in_(("queued", "running"))
    return db.scalar(select(CollectionJob).where(
        CollectionJob.brand_id == brand_id, CollectionJob.task_type == "crawl_domain",
        CollectionJob.params["domain_id"].astext == str(domain_id),
    ).order_by(active.desc(), CollectionJob.created_at.desc()).limit(1))


@router.get("")
def get_plan(brand: Brand = Depends(get_brand), assignee_id: uuid.UUID | None = None,
             db: Session = Depends(get_db)):
    stmt = select(PlanItem, _tracked_metric_scope(brand.id, PlanItem.id, PlanItem.key)).where(
        PlanItem.brand_id == brand.id).order_by(PlanItem.priority.desc())
    if assignee_id:
        stmt = stmt.where(PlanItem.assignee_id == assignee_id)
    people = _people(db, brand.id)
    sections = {section: [] for section in PLAN_SECTIONS}
    # Read job state first so a completed job always comes with its committed findings.
    domains = D.primary_domains(db, brand.id)
    domain = next(iter(domains), None)
    hosts = {str(d.id): d.hostname for d in domains}
    audit = _website_audit(db, brand.id, domain.id) if domain else None
    merged_items = {}
    for item, tracked in db.execute(stmt):
        if item.status == "merged":
            merged_items[str(item.id)] = item.suggestions["merged_into_id"]
            continue
        if item.section in sections:
            row = _out(item, people, tracked_metrics=tracked)
            if len(hosts) > 1 and item.key.startswith("fix:"):
                row["website"] = hosts.get(item.key.split(":")[1])
            if item.key == "business:listings" and domain:
                # Existing tasks previously omitted sites inferred from any domain citation.
                from app.services.placements import verified_listing_hosts
                verified = verified_listing_hosts(db, brand, domain.hostname)
                row["suggestions"] = {**row["suggestions"], "already_present": sorted(verified),
                                      "listings": [site for site in LISTING_TARGETS if site["domain"] not in verified]}
            if item.key == JOURNEY_KEY and domain:
                if audit:
                    row["suggestions"]["audit_job"] = {
                        "id": str(audit.id), "status": audit.status, "progress": audit.progress,
                        "applied": (item.suggestions or {}).get("audit_job_id") == str(audit.id),
                    }
                # Legacy findings predate audit_at. Never attribute them to a newer crawl.
                if not row["suggestions"]["audit_at"]:
                    row["suggestions"]["audit_at"] = db.scalar(select(func.max(CrawlRun.finished_at)).where(
                        CrawlRun.domain_id == domain.id, CrawlRun.brand_id == brand.id, CrawlRun.finished_at <= item.last_seen_at))
            sections[item.section].append(row)
    cadence_order = {"daily": 0, "weekly": 1, "monthly": 2}
    sections["routine"].sort(key=lambda i: (cadence_order.get(i["cadence"], 9), -i["priority"]))
    return {"merged_items": merged_items, "summary": plan_summary(db, brand.id), "members": list(people.values()),
            "result_schedules": _result_schedules(db, brand.id), **sections}


@router.post("/items", status_code=201)
def create_manual_task(body: ManualTaskIn, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db),
                       principal: Principal = Depends(get_principal)):
    item = add_manual_task(db, brand.id, **body.model_dump(), actor=principal.label)
    db.commit()
    return _out(item)


@router.get("/activity")
def activity(brand: Brand = Depends(get_brand), db: Session = Depends(get_db), *,
             item_id: uuid.UUID | None = None, cursor: uuid.UUID | None = None,
             limit: int = Query(50, ge=1, le=100), offset: Annotated[int, Query(ge=0)] = 0,
             task: Annotated[str, Query(max_length=300)] = "", actor: Annotated[str, Query(max_length=300)] = "",
             event: Annotated[str, Query(max_length=60)] = "", code: Annotated[str, Query(max_length=8)] = ""):
    scope = [PlanActivity.brand_id == brand.id]
    if item_id is not None:
        scope.append(PlanActivity.plan_item_id == item_id)
    if task:
        scope.append(PlanActivity.title.icontains(task, autoescape=True))
    if actor:
        scope.append(PlanActivity.actor.icontains(actor, autoescape=True))
    if event:
        scope.append(PlanActivity.event == event)
    if code:
        number = code.strip().lower().removeprefix("#")
        if len(number) == 3 and number.endswith("xx"):
            number = number[0]
        if not (1 <= len(number) <= 3 and number.isascii() and number.isdigit()):
            raise HTTPException(400, "Enter a task code or prefix, such as 203 or 2xx.")
        multiplier = 10 ** (3 - len(number))
        start = int(number) * multiplier
        if multiplier == 1:
            start = CODE_ALIASES.get(start, start)
        scope.append(plan_code_expression(PlanActivity.plan_item_key).between(start, start + multiplier - 1))
    if cursor is not None and offset:
        raise HTTPException(400, "Choose cursor or offset pagination.")
    total = db.scalar(select(func.count()).select_from(PlanActivity).where(*scope))
    if cursor is not None:
        anchor = db.scalar(select(PlanActivity.occurred_at).where(*scope, PlanActivity.id == cursor))
        if anchor is None:
            raise HTTPException(400, "Unknown activity cursor")
        scope.append(tuple_(PlanActivity.occurred_at, PlanActivity.id) < tuple_(anchor, cursor))
    task_exists = select(PlanItem.id).where(PlanItem.id == PlanActivity.plan_item_id,
                                           PlanItem.brand_id == PlanActivity.brand_id).exists()
    stmt = select(PlanActivity, task_exists).where(*scope).order_by(
        PlanActivity.occurred_at.desc(), PlanActivity.id.desc()).offset(offset).limit(limit + 1)
    rows = db.execute(stmt).all()
    events = [{"id": e.id, "plan_item_id": e.plan_item_id, "plan_item_key": e.plan_item_key,
               "code": plan_code(e.plan_item_key), "seq": e.seq, "title": e.title, "category": e.category, "source": e.source,
               "occurred_at": e.occurred_at, "event": e.event, "actor": e.actor, "details": e.details,
               "task_exists": present} for e, present in rows[:limit]]
    return {"events": events, "total": total, "next_cursor": events[-1]["id"] if len(rows) > limit else None}


def _locked_item(db: Session, brand_id: uuid.UUID, item_id: uuid.UUID) -> PlanItem:
    item = db.scalar(select(PlanItem).where(PlanItem.brand_id == brand_id, PlanItem.id == item_id).with_for_update())
    if item is None:
        raise HTTPException(404, "Plan item not found")
    if item.status == "merged":
        raise HTTPException(409, "This task was merged. Refresh the plan.")
    return item


@router.put("/items/{item_id}/checks/{check_id}", status_code=204)
def set_journey_check(item_id: uuid.UUID, check_id: str, body: ChecklistIn, brand: Brand = Depends(get_editable_brand),
                      db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    item = _locked_item(db, brand.id, item_id)
    if item.key != JOURNEY_KEY or check_id not in JOURNEY_CHECKS:
        raise HTTPException(404, "Checklist step not found")
    suggestions = item.suggestions or {}
    completed = set(suggestions.get("completed_checks", []))
    if (check_id in completed) != body.checked:
        if body.checked:
            completed.add(check_id)
        else:
            completed.discard(check_id)
        item.suggestions = {**suggestions, "completed_checks": sorted(completed)}
        record_activity(db, item, "checklist_updated", principal.label,
                        details={"step": JOURNEY_CHECKS[check_id], "checked": body.checked})
        db.commit()
    return Response(status_code=204)


def _check_conversion_event(db: Session, brand: Brand, item: PlanItem) -> dict | None:
    """Read GA4's last half hour for the brand's conversion event. A counted key event completes the task."""
    domain = next(iter(D.primary_domains(db, brand.id)), None)
    event = (brand.marketing_profile or {}).get("fields", {}).get("conversion_event")
    if not domain or not domain.ga4_property or not event or item.key != f"fix:{domain.id}:no_conversion_event":
        return None
    try:
        require_active(db, brand.id)
        adapter, conn = website_adapter(db, "google_analytics_4", domain.ga4_connection_id)
        report = adapter.realtime_event(domain.ga4_property, event)
    except (BudgetExceeded, ProviderError, ProviderNotConfigured, ValueError, httpx.HTTPError, LookupError):
        return None
    record_usage(db, brand_id=brand.id, provider_key="google_analytics_4", operation="runRealtimeReport",
                 connection_id=conn.id if conn else None)
    if report["key_events"]:
        confirm_conversion_event(db, item, event, report["key_events"], datetime.now(UTC))
    return {"event": event, "events": report["events"], "key_events": report["key_events"]}


@router.post("/items/{item_id}/recheck")
def recheck(item_id: uuid.UUID, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db),
            principal: Principal = Depends(get_principal)):
    item = _locked_item(db, brand.id, item_id)
    if item.key == JOURNEY_KEY:
        domain = next(iter(D.primary_domains(db, brand.id)), None)
        if not domain:
            raise HTTPException(409, "Add an active primary website before running a website audit.")
        job = _website_audit(db, brand.id, domain.id)
        if not job or job.status not in ("queued", "running"):
            job = get_queue().enqueue(
                db, task_type="crawl_domain", brand_id=brand.id, params={"domain_id": str(domain.id)},
                idempotency_key=f"crawl_domain:{brand.id}:{domain.id}", run_label="Re-check website coverage",
                max_attempts=1,
            )
            record_activity(db, item, "audit_requested", principal.label, details={"job_id": str(job.id)})
        db.commit()
        return JSONResponse({"audit_job_id": str(job.id)}, status_code=202)
    result = recheck_item(db, brand, item)
    if item.source == "analytics:no_conversion_event" and item.status in ("todo", "in_progress"):
        # Imported daily reports lag by days. The realtime report confirms a test conversion within a minute.
        result["conversion_event"] = _check_conversion_event(db, brand, item)
        result["verified"] = item.status == "done"
    db.flush()  # Verification may have enrolled a new action.
    actions = linked_actions_for_item(db, item)
    if not actions and item.status == "done" and auto_measurable(item) and implementation_date(item):
        complete_actions_for_item(db, item)
        db.flush()
        actions = linked_actions_for_item(db, item)
    checked = measured = 0
    for action in actions:
        if item.status == "skipped" or action.status not in ("done", "in_progress"):
            continue
        refresh_action_targets(action, item)
        if not (action.target_urls or action.target_keywords or action.target_prompt_ids or item.key.startswith("legacy-action:")):
            continue
        measured += len(measure_action(db, action))
        checked += 1
    result.update(measurement_checked=bool(checked), metrics=measured)
    record_activity(db, item, "rechecked", principal.label, details={"refreshed": result["refreshed"], "metrics": measured})
    db.commit()
    return result


@router.delete("/items/{item_id}", status_code=204)
def delete_manual_task(item_id: uuid.UUID, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db),
                       principal: Principal = Depends(get_principal)):
    item = _locked_item(db, brand.id, item_id)
    if item.section != "manual":
        raise HTTPException(400, "Only manually added tasks can be deleted")
    record_activity(db, item, "deleted", principal.label, details={"status": item.status, "note": item.note})
    archive_plan_outcomes(db, item)
    db.execute(delete(ActionRecord).where(ActionRecord.plan_item_id == item.id, ActionRecord.brand_id == brand.id))
    db.delete(item)
    db.commit()


@router.put("/items/{item_id}/manual-result")
def save_manual_result(item_id: uuid.UUID, body: ManualResultIn, brand: Brand = Depends(get_editable_brand),
                       db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    item = _locked_item(db, brand.id, item_id)
    if item.cadence != "once" or item.status != "done":
        raise HTTPException(409, "Complete this one-time task before recording its result")
    result = _updated_item(db, item)
    if result["result_mode"] != "manual":
        raise HTTPException(409, "This task uses automatic results")
    if item.note != body.note:
        record_activity(db, item, "result_updated", principal.label,
                        details={"previous_note": item.note, "note": body.note})
        item.note = body.note
    db.commit()
    return _out(item)


@router.get("/listings")
def plan_listings(brand: Brand = Depends(get_brand), audience: str | None = None, q: str | None = None,
                  type: str | None = None, catalog: Literal["research", "awesome-submitlist", "marketingskills"] | None = None,
                  limit: int = Query(40, ge=1, le=200), db: Session = Depends(get_db)):
    """Recommended places to submit/claim a listing, matched to the brand by audience. Subreddits are collapsed
    into a single expandable group. Powers the dedicated page for the "Claim your profile…" plan item."""
    from app.services.destinations import recommend_for_brand
    return recommend_for_brand(db, brand, audience=audience, q=q, want_type=type, catalog=catalog, limit=limit)


@router.get("/developer-brief")
def developer_brief(brand: Brand = Depends(get_brand), include_done: bool = False, db: Session = Depends(get_db)):
    """Every plan item a developer can close by changing the site's code, as one Markdown file: a checklist plus the
    affected URLs, steps and done-when condition per task. Built to be handed to a developer or pasted into an AI
    coding assistant in one go. Open tasks only unless ``include_done`` is set."""
    md, filename = build_brief(db, brand, include_done=include_done)
    return Response(content=md, media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/items/{item_id}/track", status_code=201)
def track_result(item_id: uuid.UUID, body: TrackIn, brand: Brand = Depends(get_editable_brand),
                 db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    """Start measuring this item: creates an action carrying its target pages and keywords.

    Completing a checklist item records that you did it; this records whether it worked."""
    i = _locked_item(db, brand.id, item_id)
    existing_actions = linked_actions_for_item(db, i)
    if existing_actions:
        existing = existing_actions[0]
        return {"id": str(existing.id), "title": existing.title, "status": existing.status, "already_tracked": True}
    # Seed the action status from the plan item via the single shared mapping; tracking a not-yet-started item
    # means you are working on it now, so a "planned" result starts in progress instead.
    status = plan_status_to_action(i.status)
    if status == "planned":
        status = "in_progress"
    now = datetime.now(UTC)
    completed_at = implementation_date(i) if status == "done" else None
    if status == "done" and completed_at is None:
        raise HTTPException(409, "This task needs a recorded completion date before its results can be measured")
    urls, keywords, prompts = plan_targets(i)
    action = ActionRecord(brand_id=brand.id, plan_item_id=i.id, plan_item_key=i.key, title=(body.title or i.title)[:300],
                          description=i.why, status=status,
                          started_at=completed_at or (now if status == "in_progress" else None),
                          completed_at=completed_at,
                          owner=(principal.user.email if principal.user else None),
                          target_urls=urls, target_keywords=keywords, target_prompt_ids=prompts, notes=body.note)
    db.add(action)
    i.history = [*(i.history or []), {"at": now.isoformat(), "event": "tracking_started",
                                      "actor": principal.label}][-50:]
    record_activity(db, i, "tracking_started", principal.label, at=now, details={"note": body.note})
    db.commit()
    db.refresh(action)
    return {"id": str(action.id), "title": action.title, "status": action.status, "already_tracked": False,
            "target_urls": action.target_urls, "target_keywords": action.target_keywords}


@router.post("/items/{item_id}/assign")
def assign(item_id: uuid.UUID, body: AssignIn, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db),
           principal: Principal = Depends(get_principal)):
    """Give a checklist item an owner. Admins and brand owners can assign anyone; others can only claim it."""
    from app.api.deps import member_role
    i = _locked_item(db, brand.id, item_id)
    people = _people(db, brand.id)
    role = member_role(db, brand.id, principal.id) if principal.id else None
    can_assign_others = principal.is_admin or role == "owner"
    if body.user_id is not None:
        if not can_assign_others and body.user_id != principal.id:
            raise HTTPException(403, "You can only assign items to yourself")
        if body.user_id not in people:
            raise HTTPException(400, "That user is not a member of this brand")
    elif not can_assign_others and i.assignee_id not in (None, principal.id):
        raise HTTPException(403, "Only the assignee, an owner or an administrator can unassign this item")
    due_date = body.due_date
    if due_date is not None and due_date.tzinfo is None:
        due_date = due_date.replace(tzinfo=UTC)
    if i.assignee_id != body.user_id or i.due_date != due_date:
        record_activity(db, i, "assigned", principal.label, details={
            "from": people.get(i.assignee_id, {}).get("email"), "to": people.get(body.user_id, {}).get("email"),
            "previous_due_date": i.due_date.isoformat() if i.due_date else None,
            "due_date": due_date.isoformat() if due_date else None,
        })
    i.assignee_id = body.user_id
    i.due_date = due_date
    db.commit()
    db.refresh(i)
    return _updated_item(db, i, people)


@router.post("/generate", response_model=JobOut, status_code=202)
def generate(brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db)):
    job = get_queue().enqueue(db, task_type="build_growth_plan", params={}, brand_id=brand.id, idempotency_key=f"build_growth_plan:{brand.id}", priority=40, run_label="Rebuild growth plan")
    db.commit()
    db.refresh(job)
    return job


@router.post("/items/{item_id}/status")
def set_status(item_id: uuid.UUID, body: StatusIn, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db),
               principal: Principal = Depends(get_principal)):
    i = _locked_item(db, brand.id, item_id)
    if body.status not in PLAN_STATUSES:
        raise HTTPException(400, f"status must be one of {PLAN_STATUSES}")
    previous_status, previous_note = i.status, i.note
    i.status = body.status
    if body.note is not None:
        i.note = body.note
    if body.status == "done" and i.cadence == "once":
        if previous_status != "done":
            i.last_done_at = datetime.now(UTC)
        complete_actions_for_item(db, i)
    elif i.cadence == "once":
        i.last_done_at, i.resolved_at = None, None
        sync_reopened_action_status(db, i)
    record_status_change(db, i, previous_status, principal.label, note=body.note)
    if previous_status == i.status and previous_note != i.note:
        record_activity(db, i, "result_updated", principal.label, details={"previous_note": previous_note, "note": i.note})
    db.commit()
    db.refresh(i)
    return _updated_item(db, i)


@router.post("/items/{item_id}/uncomplete")
def uncomplete(item_id: uuid.UUID, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db),
               principal: Principal = Depends(get_principal)):
    """Undo the last completion: drops the newest log entry and puts the item back on the list."""
    i = _locked_item(db, brand.id, item_id)
    undone_at = implementation_date(i) or i.resolved_at
    previous_status = i.status
    if not undo_complete(i):
        raise HTTPException(400, "Nothing to undo on this item")
    if i.cadence == "once":
        i.resolved_at = None
        sync_reopened_action_status(db, i)
    record_activity(db, i, "completion_undone", principal.label, details={
        "from": previous_status, "to": i.status, "undone_at": undone_at.isoformat() if undone_at else None,
    })
    db.commit()
    db.refresh(i)
    return _updated_item(db, i)


@router.post("/items/{item_id}/complete")
def complete(item_id: uuid.UUID, body: CompleteIn, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db),
             principal: Principal = Depends(get_principal)):
    """Log one completion of a routine (or mark a one-time item done)."""
    i = _locked_item(db, brand.id, item_id)
    if i.status != "done" or i.cadence != "once":
        previous_status = i.status
        mark_complete(i, body.note)
        record_activity(db, i, "completed", principal.label, at=i.last_done_at,
                        details={"from": previous_status, "to": i.status, "note": body.note})
        if i.cadence == "once" and body.note is not None:
            i.note = body.note
    if i.status == "done":
        complete_actions_for_item(db, i)
    db.commit()
    db.refresh(i)
    return _updated_item(db, i)
