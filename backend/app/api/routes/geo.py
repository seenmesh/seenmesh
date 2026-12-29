from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import get_editable_brand, get_brand
from app.core.db import get_db
from app.intelligence import data as D
from app.models import AIAnswerMention, AIAnswerObservation, Brand, PromptDefinition
from app.queue import get_queue
from app.schemas.common import JobOut
from app.schemas.geo import MentionOut, ObservationOut, PromptIn, PromptOut, PromptUpdate, RunPromptsIn
from app.services import answer_perception, geo_insights

router = APIRouter(prefix="/brands/{brand_id}/geo", tags=["geo"])

METHODOLOGY = {
    "sampling": "Each prompt runs once per source by default. You can increase the sample count for individual prompts.",
    "trend": "The four-week average gives each run with valid results equal weight. Comparisons require results on at least two days in each four-week period.",
    "mention_rate": "Share of samples in which the entity name or an alias appears (case-insensitive, whole word).",
    "position": "Order of first appearance among tracked entities; list_rank is the rank inside a numbered/bulleted list when present.",
    "grounded": "Whether the provider used a search tool (OpenAI web_search, Gemini Google Search, Perplexity). Non-grounded answers reflect model knowledge only.",
    "caveat": "API responses do not exactly reproduce consumer ChatGPT, Gemini or Perplexity experiences. One answer is not a ranking; compare rates over repeated samples and time.",
}


BRANDED_NOTE = ("A prompt is branded when it names your brand or one of its aliases. Non-branded prompts show whether "
                "AI answers bring you up on their own.")


def _prompts_out(db: Session, brand: Brand, rows: list[PromptDefinition]) -> list[PromptOut]:
    demand = geo_insights.demand(db, brand, rows)
    out = []
    for row in rows:
        item = PromptOut.model_validate(row)
        item.branded = geo_insights.is_branded(row.text, brand)
        item.demand = demand.get(row.id)
        out.append(item)
    return out


@router.get("/prompts", response_model=list[PromptOut])
def list_prompts(brand: Brand = Depends(get_brand), db: Session = Depends(get_db)):
    rows = db.scalars(select(PromptDefinition).where(PromptDefinition.brand_id == brand.id).order_by(PromptDefinition.created_at)).all()
    return _prompts_out(db, brand, list(rows))


@router.post("/prompts", response_model=list[PromptOut], status_code=201)
def create_prompts(body: list[PromptIn], brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db)):
    rows = [PromptDefinition(brand_id=brand.id, **p.model_dump()) for p in body]
    db.add_all(rows)
    db.commit()
    for r in rows:
        db.refresh(r)
    return _prompts_out(db, brand, rows)


@router.patch("/prompts/{prompt_id}", response_model=PromptOut)
def update_prompt(prompt_id: uuid.UUID, body: PromptUpdate, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db)):
    p = db.get(PromptDefinition, prompt_id)
    if p is None or p.brand_id != brand.id:
        raise HTTPException(404, "Prompt not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(p, k, v)
    db.commit()
    db.refresh(p)
    return _prompts_out(db, brand, [p])[0]


@router.delete("/prompts/{prompt_id}", status_code=204)
def delete_prompt(prompt_id: uuid.UUID, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db)):
    p = db.get(PromptDefinition, prompt_id)
    if p is None or p.brand_id != brand.id:
        raise HTTPException(404, "Prompt not found")
    db.delete(p)
    db.commit()


@router.post("/run", response_model=JobOut, status_code=202)
def run_prompts(body: RunPromptsIn, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db)):
    params = {"prompt_ids": [str(p) for p in body.prompt_ids], "provider_keys": body.provider_keys}
    if body.samples:
        params["samples"] = body.samples
    job = get_queue().enqueue(db, task_type="run_ai_visibility", params=params, brand_id=brand.id,
                              idempotency_key=f"run_ai_visibility:{brand.id}", max_attempts=1, run_label="AI visibility sampling")
    db.commit()
    db.refresh(job)
    return job


@router.get("/runs")
def list_runs(brand: Brand = Depends(get_brand), db: Session = Depends(get_db)):
    runs = D.latest_runs(db, brand.id, 30)
    return [D.visibility_summary(db, brand.id, r) for r in runs]


@router.get("/visibility")
def visibility(brand: Brand = Depends(get_brand), run_id: uuid.UUID | None = None, db: Session = Depends(get_db)):
    runs = D.latest_runs(db, brand.id, 2)
    current = run_id or (runs[0] if runs else None)
    previous = runs[1] if len(runs) > 1 and current == runs[0] else None
    return {"summary": D.visibility_summary(db, brand.id, current), "previous": D.visibility_summary(db, brand.id, previous) if previous else None,
            "trend": D.visibility_trend(db, brand.id) if run_id is None else None,
            "by_prompt": D.visibility_by_prompt(db, brand.id, current) if current else [],
            # Reports leave disabled competitors out. The competitor list still shows their last recorded figures.
            "disabled_competitors": D.disabled_competitor_visibility(db, brand.id),
            "methodology": {**METHODOLOGY, "branded": BRANDED_NOTE}}


@router.get("/observations", response_model=list[ObservationOut])
def observations(brand: Brand = Depends(get_brand), prompt_id: uuid.UUID | None = None, run_id: uuid.UUID | None = None,
                 provider_key: str | None = None, limit: int = Query(100, le=1000), db: Session = Depends(get_db)):
    stmt = select(AIAnswerObservation).where(AIAnswerObservation.brand_id == brand.id).order_by(desc(AIAnswerObservation.observed_at)).limit(limit)
    if prompt_id:
        stmt = stmt.where(AIAnswerObservation.prompt_id == prompt_id)
    if run_id:
        stmt = stmt.where(AIAnswerObservation.run_id == run_id)
    if provider_key:
        stmt = stmt.where(AIAnswerObservation.provider_key == provider_key)
    obs = db.scalars(stmt).all()
    ids = [o.id for o in obs]
    mentions = db.scalars(select(AIAnswerMention).where(AIAnswerMention.observation_id.in_(ids))).all() if ids else []
    by_obs: dict[uuid.UUID, list[MentionOut]] = {}
    for m in mentions:
        by_obs.setdefault(m.observation_id, []).append(MentionOut.model_validate(m))
    out = []
    for o in obs:
        item = ObservationOut.model_validate(o)
        item.mentions = sorted(by_obs.get(o.id, []), key=lambda m: m.position or 99)
        out.append(item)
    return out


@router.get("/ai-traffic")
def ai_traffic(brand: Brand = Depends(get_brand), days: int = Query(28, ge=7, le=365), db: Session = Depends(get_db)):
    """Visits that AI assistants actually sent — the downstream half of AI visibility."""
    out = []
    for d in D.primary_domains(db, brand.id):
        out.append({"domain_id": str(d.id), "hostname": d.hostname, **D.ai_referral_traffic(db, d.id, days)})
    runs = D.latest_runs(db, brand.id, 1)
    return {"domains": out, "visibility": D.visibility_summary(db, brand.id, runs[0]) if runs else None,
            "methodology": {"how": "GA4 session source/medium matched against known AI assistant referrers, plus GA4's own ai-assistant medium.",
                            "caveat": "Assistants that hide the referrer are not counted, so this is a lower bound.",
                            "link": "Compare it with the mention rates above: visibility is the cause, these sessions are the effect."}}


@router.get("/citations")
def citations(brand: Brand = Depends(get_brand), run_id: uuid.UUID | None = None, db: Session = Depends(get_db)):
    """Which sites influence AI answers: citation counts, share and source type across the run."""
    runs = D.latest_runs(db, brand.id, 1)
    current = run_id or (runs[0] if runs else None)
    if not current:
        return {"run_id": None, "domains": [], "types": [], "total_answers": 0, "total_citations": 0}
    return geo_insights.sources(db, brand, current)


@router.get("/fanouts")
def fanouts(brand: Brand = Depends(get_brand), run_id: uuid.UUID | None = None, db: Session = Depends(get_db)):
    """The web searches assistants ran before answering, for the latest run unless another is named."""
    runs = D.latest_runs(db, brand.id, 1)
    current = run_id or (runs[0] if runs else None)
    if not current:
        return {"run_id": None, "answers": 0, "answers_with_searches": 0, "reporting_answers": 0, "queries": []}
    return geo_insights.fanouts(db, brand, current)


@router.get("/perception")
def perception(brand: Brand = Depends(get_brand), days: int = Query(28, ge=7, le=365), db: Session = Depends(get_db)):
    """How analysed answers present the brand and its competitors."""
    return answer_perception.summary(db, brand, days)


@router.post("/perception/analyze", response_model=JobOut, status_code=202)
def analyze_perception(brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db)):
    """Queue the model pass over answers in the latest run that have not been read yet."""
    job = get_queue().enqueue(db, task_type="analyze_ai_answers", params={}, brand_id=brand.id,
                              idempotency_key=f"analyze_ai_answers:{brand.id}", max_attempts=1,
                              run_label="AI answer perception")
    db.commit()
    db.refresh(job)
    return job
