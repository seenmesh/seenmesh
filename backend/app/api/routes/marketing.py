"""Brand-local marketing tools shared by the standalone and hosted API."""
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.base import ProviderError
from app.api.deps import Principal, get_admin_brand, get_brand, get_editable_brand, get_principal
from app.core.db import get_db
from app.intelligence import data as D
from app.models import Brand, Placement, PlanItem
from app.services import marketing as M
from app.services import placements as P
from app.services import profile_draft
from app.services.marketing_results import analytics_summary, compare_publication
from app.services.plan_verification import verify_plan_completions
from app.services.policy import require_active
from app.services.providers import ProviderNotConfigured, record_usage, website_adapter
from app.services.usage import BudgetExceeded, check_budget

router = APIRouter(prefix="/brands/{brand_id}/marketing", tags=["marketing"])


@router.get("/profile")
def profile(brand: Brand = Depends(get_brand), db: Session = Depends(get_db)):
    return M.profile_data(db, brand)


@router.put("/profile")
def approve_profile(body: M.Profile, brand: Brand = Depends(get_admin_brand), db: Session = Depends(get_db)):
    fields = body.model_dump(exclude_defaults=True)
    brand.marketing_profile = {"fields": fields, "approved_at": datetime.now(UTC).isoformat()} if fields else {}
    brand.profile_hash = brand.profile_embedding = None
    # Write the brand row before locking its task, the same order a plan rebuild uses.
    db.flush()
    if fields:
        # Close the setup task now. A cleared profile reopens it on the next plan refresh.
        task = db.scalar(select(PlanItem).where(PlanItem.brand_id == brand.id, PlanItem.key == "setup:marketing_profile")
                         .with_for_update())
        if task:
            verify_plan_completions(db, brand.id, [task])
    db.commit()
    return M.profile_data(db, brand)


@router.post("/profile/draft")
def draft_profile(brand: Brand = Depends(get_admin_brand), db: Session = Depends(get_db)):
    """Suggest profile fields from the brand's own pages. The owner reviews and approves them separately."""
    try:
        check_budget(db, brand)
        return profile_draft.draft_profile(db, brand)
    except ProviderNotConfigured as exc:
        raise HTTPException(409, str(exc)) from exc
    except BudgetExceeded as exc:
        raise HTTPException(429, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (ProviderError, httpx.HTTPError) as exc:
        raise HTTPException(502, "The writing model could not draft the profile. Try again.") from exc


@router.get("/research")
def research(brand: Brand = Depends(get_brand), db: Session = Depends(get_db)):
    return M.customer_research(db, brand)


@router.get("/competitors")
def competitors(brand: Brand = Depends(get_brand), db: Session = Depends(get_db)):
    return M.competitor_profiles(db, brand)


@router.get("/launch")
def launch(brand: Brand = Depends(get_brand)):
    if not brand.launch_plan:
        return None
    saved = M.Launch.model_validate(brand.launch_plan)
    return {**saved.model_dump(), "steps": [
        {"key": k, "task": task, "due": saved.day + timedelta(days=offset)}
        for k, (offset, task) in M.LAUNCH_STEPS.items()]}


@router.put("/launch")
def save_launch(body: M.Launch, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db)):
    brand.launch_plan = body.model_dump(mode="json")
    db.commit()
    return launch(brand)


@router.delete("/launch", status_code=204)
def clear_launch(brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db)):
    brand.launch_plan = {}
    db.commit()


@router.get("/placements")
def placements(brand: Brand = Depends(get_brand), db: Session = Depends(get_db)):
    records = P.placements(db, brand)
    own = P.primary_host(db, brand.id)
    tracked = {P.host(row["site_url"]) for row in records}
    linked = P.referring_hosts(db, brand.id)
    citations = P.citation_counts(db, brand.id)
    rivals = P.competitor_hosts(db, brand.id)
    leads = []
    for name in sorted(citations, key=lambda d: (d in linked, -citations[d], d)):
        site = P.safe_link("https://" + name)
        if not site or name in tracked or P.host(site) != name or P.belongs(site, own):
            continue
        # A competitor will not place a link. Its citations belong in competitor research.
        if any(P.belongs(site, rival) for rival in rivals):
            continue
        leads.append({"name": name, "site_url": site, "citations": citations[name], "referring": name in linked})
    return {"placements": records, "opportunities": leads[:25], "has_referrals": bool(linked),
            "mentions": P.link_requests(db, brand, own, linked, rivals, tracked)}


@router.put("/placements")
def track(body: P.PlacementIn, record_id: UUID | None = None, brand: Brand = Depends(get_editable_brand),
          db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    if P.belongs(body.site_url, P.primary_host(db, brand.id)):
        raise HTTPException(422, "Use an external website for this placement.")
    try:
        row = P.save_placement(db, brand, body, principal.label, expected_id=record_id, create_only=record_id is None)
    except P.DuplicatePlacement as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"id": row.id}


def _placement(db, brand, placement_id):
    row = db.scalar(select(Placement).where(Placement.brand_id == brand.id, Placement.id == placement_id)
                    .with_for_update())
    if row is None:
        raise HTTPException(404, "Placement not found.")
    return row


@router.post("/placements/{placement_id}/check")
def check(placement_id: UUID, brand: Brand = Depends(get_editable_brand),
          db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    row = _placement(db, brand, placement_id)
    try:
        return P.check_placement(db, brand, row, P.primary_host(db, brand.id), principal.label)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/placements/{placement_id}", status_code=204)
def remove(placement_id: UUID, brand: Brand = Depends(get_editable_brand),
           db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    row = _placement(db, brand, placement_id)
    P.log_change(db, row, principal.label, "placement_removed")
    db.delete(row)
    db.commit()


@router.get("/results")
def results(brand: Brand = Depends(get_brand), db: Session = Depends(get_db)):
    return analytics_summary(db, brand)


@router.get("/results/{publication_id}")
def comparison(publication_id: str, brand: Brand = Depends(get_brand), db: Session = Depends(get_db)):
    result = compare_publication(db, brand, publication_id)
    if not result:
        raise HTTPException(404, "Publication not found.")
    return result


@router.post("/event")
def check_event(brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db)):
    require_active(db, brand.id)
    domain = next(iter(D.primary_domains(db, brand.id)), None)
    event = (brand.marketing_profile or {}).get("fields", {}).get("conversion_event")
    if not domain or not domain.ga4_property or not event:
        raise HTTPException(422, "Select a GA4 property and approve a conversion event in the marketing profile.")
    try:
        adapter, conn = website_adapter(db, "google_analytics_4", domain.ga4_connection_id)
        report = adapter.realtime_event(domain.ga4_property, event)
    except (ProviderError, ProviderNotConfigured, ValueError, httpx.HTTPError, LookupError) as exc:
        raise HTTPException(502, "Could not read the event. Check the GA4 connection and property access.") from exc
    record_usage(db, brand_id=brand.id, provider_key="google_analytics_4", operation="runRealtimeReport",
                 connection_id=conn.id if conn else None)
    db.commit()
    return {**report, "checked_at": datetime.now(UTC)}


@router.get("/website")
def website(brand: Brand = Depends(get_brand), db: Session = Depends(get_db)):
    return M.website_tools(db, brand)
