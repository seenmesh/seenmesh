"""Reporting windows around publications, using the same first-party and sampled observations as Plan."""
from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import func, select

from app.intelligence import data as D
from app.models import AIAnswerObservation, AnalyticsEvent, ContentDraft, Placement
from app.services.placements import host, safe_link


def comparable_ai(db, brand_id, start, anchor, end):
    o = AIAnswerObservation
    is_before = (o.observed_at < anchor).label("is_before")
    grouped = db.execute(select(
        o.prompt_id, o.provider_key, o.model, o.language, o.country, is_before,
        func.count(), func.count().filter(o.brand_mentioned), func.count().filter(o.own_domain_cited)
    ).where(o.brand_id == brand_id, o.error.is_(None), o.observed_at >= start, o.observed_at < end,
            (o.observed_at < anchor) | (o.observed_at >= anchor + timedelta(days=1)),
            func.length(func.trim(o.answer_text)) > 0).group_by(
        o.prompt_id, o.provider_key, o.model, o.language, o.country, is_before))
    cohorts = defaultdict(dict)
    for *key, before, n, mentions, citations in grouped:
        cohorts[tuple(key)][before] = (n, mentions / n, citations / n)
    matched = [r for r in cohorts.values() if len(r) == 2]
    if not matched:
        return None
    def period(side):
        return {"samples": sum(m[side][0] for m in matched),
                "mentions": sum(m[side][1] for m in matched) / len(matched),
                "citations": sum(m[side][2] for m in matched) / len(matched)}
    return {"groups": len(matched), "before": period(True), "after": period(False)}


def publications(db, brand):
    records = []
    for r in db.scalars(select(Placement).where(Placement.brand_id == brand.id, Placement.status == "published",
                                                Placement.published_on.is_not(None))):
        records.append({"id": str(r.id), "name": r.name, "url": r.public_url, "day": r.published_on, "kind": "referral"})
    drafts = db.scalars(select(ContentDraft).where(ContentDraft.brand_id == brand.id, ContentDraft.status == "published",
                          ContentDraft.published_at.is_not(None), ContentDraft.published_url.is_not(None)))
    for d in drafts:
        if safe_link(d.published_url):
            records.append({"id": str(d.id), "name": d.title or d.topic, "url": d.published_url,
                            "day": d.published_at.date(), "kind": "page"})
    if launch := brand.launch_plan:
        records.append({"id": "launch", "day": date.fromisoformat(launch["day"]), "name": launch["name"],
                        "url": None, "kind": "launch"})
    return sorted(records, key=lambda r: r["day"], reverse=True)


def undated(db, brand):
    """Published work that cannot anchor a comparison until its date or live URL is recorded."""
    rows = [{"name": r.name, "kind": "placement", "missing": "date"} for r in db.scalars(select(Placement).where(
        Placement.brand_id == brand.id, Placement.status == "published", Placement.published_on.is_(None)
    ).order_by(Placement.updated_at.desc()).limit(20))]
    drafts = db.scalars(select(ContentDraft).where(ContentDraft.brand_id == brand.id, ContentDraft.status == "published")
                        .order_by(ContentDraft.updated_at.desc()).limit(200))
    rows += [{"name": d.title or d.topic, "kind": "draft", "missing": "url"} for d in drafts if not safe_link(d.published_url)]
    return rows[:20]


def analytics_summary(db, brand):
    domain = next(iter(D.primary_domains(db, brand.id)), None)
    end = datetime.now(UTC).date()
    a = AnalyticsEvent
    days, sessions, conversions = (0, None, None)
    if domain:
        days, sessions, conversions = db.execute(select(func.count(func.distinct(a.date)), func.sum(a.sessions),
            func.sum(a.conversions)).where(a.domain_id == domain.id, a.brand_id == brand.id,
                                          a.date >= end - timedelta(days=28), a.date < end)).one()
    return {"ga4": bool(domain and domain.ga4_property), "days": days, "sessions": sessions, "conversions": conversions,
            "event": (brand.marketing_profile or {}).get("fields", {}).get("conversion_event", ""),
            "publications": publications(db, brand), "undated": undated(db, brand)}


def compare_publication(db, brand, publication_id):
    events = publications(db, brand)
    item = next((r for r in events if r["id"] == publication_id), None)
    if not item:
        return None
    day = item["day"]
    # Symmetric complete days, excluding release day and allowing three days for reporting.
    days = min(28, (datetime.now(UTC).date() - day).days - 3)
    if days < 7:
        return {"ready": False, "available_on": day + timedelta(days=10)}
    start, end = day - timedelta(days=days), day + timedelta(days=days+1)
    domain = next(iter(D.primary_domains(db, brand.id)), None)
    source = host(item["url"]) if item["url"] else None
    by_page = bool(domain and source == domain.hostname.lower().removeprefix("www.") and item["kind"] == "page")
    def period(first, stop):
        a = AnalyticsEvent
        if not domain:
            return None
        stmt = select(func.count(func.distinct(a.date)), func.sum(a.sessions), func.sum(a.conversions),
                      func.sum(a.revenue)).where(a.brand_id == brand.id, a.domain_id == domain.id,
                                                 a.date >= first, a.date < stop)
        if by_page:
            path = urlsplit(item["url"]).path.rstrip("/")
            urls = [v + suffix for v in (path, domain.base_url.rstrip("/") + path, item["url"].split("?")[0].rstrip("/"))
                    for suffix in ("", "/")]
            stmt = stmt.where(func.split_part(a.landing_page, "?", 1).in_(urls))
        elif source:
            stmt = stmt.where((func.lower(a.source) == source) |
                              func.lower(a.source).endswith("." + source, autoescape=True))
        covered, sessions, conversions, revenue = db.execute(stmt).one()
        return {"days": covered, "sessions": sessions, "conversions": conversions, "revenue": revenue} if covered else None
    def midnight(day):
        return datetime.combine(day, datetime.min.time(), UTC)
    return {"ready": True, "days": days, "start": start, "end": end - timedelta(days=1),
            "scope": "Landing page" if by_page else ("Source domain" if source else "Whole website"),
            "before": period(start, day), "after": period(day + timedelta(days=1), end),
            "overlaps": sum(1 for r in events if r != item and start <= r["day"] < end),
            "ai": comparable_ai(db, brand.id, midnight(start), midnight(day), midnight(end))}
