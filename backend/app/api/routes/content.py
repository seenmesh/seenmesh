from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_editable_brand, get_principal, get_brand
from app.core.db import get_db
from app.models import ContentDraft, Brand, PlanItem, CollectionJob
from app.models.content import CHANNELS, CONTENT_KINDS, CONTENT_STATUSES
from app.queue import get_queue
from app.schemas.common import JobOut
from app.services.content_studio import GENERATOR_PROVIDERS
from app.services.plan_activity import record_activity
from app.services.placements import public_url
from app.services.usage import public_job_error
from app.services.providers import list_connections_for

router = APIRouter(prefix="/brands/{brand_id}/content", tags=["content"])


class GenerateIn(BaseModel):
    kind: str
    topic: str = Field(min_length=3, max_length=400)
    channel: str = "blog"
    plan_item_id: uuid.UUID | None = None
    notes: str | None = Field(None, max_length=4000)
    source_text: str | None = Field(None, max_length=20000)
    target_url: str | None = Field(None, max_length=2000)
    provider_key: str | None = None

    @field_validator("target_url")
    @classmethod
    def validate_target(cls, url):
        return public_url(url) if url else None


class DraftUpdate(BaseModel):
    title: str | None = Field(None, max_length=400)
    body: str | None = Field(None, max_length=100000)
    status: str | None = None
    published_url: str | None = None
    published_on: date | None = None
    dismissed_edits: list[int] | None = Field(None, max_length=20)

    @field_validator("published_url")
    @classmethod
    def validate_link(cls, url):
        return public_url(url) if url else None


def _out(d: ContentDraft) -> dict:
    return {"id": str(d.id), "plan_item_id": str(d.plan_item_id) if d.plan_item_id else None, "kind": d.kind,
            "channel": d.channel, "topic": d.topic, "title": d.title, "body": d.body, "assets": d.assets,
            "evidence": d.evidence, "provider_key": d.provider_key, "model": d.model, "status": d.status,
            "published_url": d.published_url, "published_at": d.published_at, "created_at": d.created_at, "updated_at": d.updated_at}


@router.get("/writers")
def writers(brand: Brand = Depends(get_brand), db: Session = Depends(get_db)):
    """AI providers available for writing."""
    conns = [c for c in list_connections_for(db, brand.id, "ai") if c.provider_key in GENERATOR_PROVIDERS]
    return {"writers": [{"provider_key": c.provider_key, "display_name": c.display_name, "status": c.status,
                         "model": c.analysis_model_choice or (c.config or {}).get("analysis_model") or (c.config or {}).get("model"),
                         "local": c.provider_key == "ollama"} for c in conns],
            "kinds": list(CONTENT_KINDS), "channels": list(CHANNELS)}


@router.get("")
def list_drafts(brand: Brand = Depends(get_brand), plan_item_id: uuid.UUID | None = None,
                kind: str | None = None, status: str | None = None, limit: int = Query(100, le=500),
                db: Session = Depends(get_db)):
    stmt = select(ContentDraft).where(ContentDraft.brand_id == brand.id).order_by(desc(ContentDraft.created_at)).limit(limit)
    if plan_item_id:
        stmt = stmt.where(ContentDraft.plan_item_id == plan_item_id)
    if kind:
        stmt = stmt.where(ContentDraft.kind == kind)
    if status:
        stmt = stmt.where(ContentDraft.status == status)
    return [_out(d) for d in db.scalars(stmt).all()]


@router.get("/jobs/{job_id}")
def writing_progress(job_id: uuid.UUID, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db)):
    # Editors can write without gaining access to the administrator's jobs, inputs or logs.
    job = db.scalar(select(CollectionJob).where(CollectionJob.brand_id == brand.id, CollectionJob.id == job_id,
                                                CollectionJob.task_type == "generate_content"))
    if not job:
        raise HTTPException(404, "Writing job not found.")
    return {"status": job.status, "error": public_job_error(job.error) if job.status == "failed" else None}


@router.post("/generate", response_model=JobOut, status_code=202)
def generate_draft(body: GenerateIn, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db),
                   principal: Principal = Depends(get_principal)):
    if body.kind not in CONTENT_KINDS:
        raise HTTPException(400, f"kind must be one of {CONTENT_KINDS}")
    if body.kind == "copy_review" and len((body.source_text or "").strip()) < 3:
        raise HTTPException(422, "Paste the original text to review.")
    if body.channel not in CHANNELS:
        raise HTTPException(400, f"channel must be one of {CHANNELS}")
    if body.kind == "pitch" and not body.target_url:
        raise HTTPException(422, "Choose the website to contact.")
    item = None
    if body.plan_item_id:
        item = db.scalar(select(PlanItem).where(PlanItem.brand_id == brand.id, PlanItem.id == body.plan_item_id))
        if item is None:
            raise HTTPException(404, "Plan item not found")
    params = {**body.model_dump(mode="json"), "created_by": str(principal.id) if principal.id else None}
    job = get_queue().enqueue(db, task_type="generate_content", params=params, brand_id=brand.id,
                              priority=30, max_attempts=1, run_label="Write content")
    if item:
        record_activity(db, item, "draft_requested", principal.label, details={
            "job_id": str(job.id), "draft_title": body.topic, "kind": body.kind, "channel": body.channel,
        })
    db.commit()
    db.refresh(job)
    return job


def _locked_draft(db: Session, brand_id: uuid.UUID, draft_id: uuid.UUID) -> ContentDraft:
    draft = db.scalar(select(ContentDraft).where(ContentDraft.id == draft_id, ContentDraft.brand_id == brand_id).with_for_update())
    if draft is None:
        raise HTTPException(404, "Draft not found")
    return draft


def _record_draft(db: Session, draft: ContentDraft, event: str, actor: str, **details) -> None:
    if draft.plan_item_id:
        item = db.scalar(select(PlanItem).where(PlanItem.brand_id == draft.brand_id, PlanItem.id == draft.plan_item_id))
        if item:
            record_activity(db, item, event, actor, details={"draft_id": str(draft.id),
                            "draft_title": draft.title or draft.topic, "published_url": draft.published_url,
                            "status": draft.status, **details})


@router.patch("/{draft_id}")
def update_draft(draft_id: uuid.UUID, body: DraftUpdate, brand: Brand = Depends(get_editable_brand),
                 db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    d = _locked_draft(db, brand.id, draft_id)
    data = body.model_dump(exclude_unset=True)
    if "status" in data and data["status"] not in CONTENT_STATUSES:
        raise HTTPException(400, f"status must be one of {CONTENT_STATUSES}")
    if "body" in data and data["body"] is None:
        raise HTTPException(422, "Draft text must be a string.")
    if day := data.pop("published_on", None):
        if day > datetime.now(UTC).date() + timedelta(days=1) or day.year < 2000:
            raise HTTPException(422, "Use the actual publication date.")
        data["published_at"] = datetime.combine(day, datetime.min.time(), UTC)
    if (dismissed := data.pop("dismissed_edits", None)) is not None:
        edits = d.assets.get("edits", [])
        data["assets"] = {**d.assets, "dismissed_edits": sorted({i for i in dismissed if 0 <= i < len(edits)})}
    changed = [k for k, v in data.items() if getattr(d, k) != v]
    for k, v in data.items():
        setattr(d, k, v)
    if data.get("status") == "published" and d.published_at is None:
        d.published_at = datetime.now(UTC)
    if changed:
        published = "status" in changed and d.status == "published"
        _record_draft(db, d, "draft_published" if published else "draft_updated", principal.label, fields=changed)
    db.commit()
    db.refresh(d)
    return _out(d)


@router.delete("/{draft_id}", status_code=204)
def delete_draft(draft_id: uuid.UUID, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db),
                 principal: Principal = Depends(get_principal)):
    d = _locked_draft(db, brand.id, draft_id)
    _record_draft(db, d, "draft_deleted", principal.label)
    db.delete(d)
    db.commit()
