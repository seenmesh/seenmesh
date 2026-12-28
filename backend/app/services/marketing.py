"""Owner-reviewed marketing facts and brand-local research from observations already collected."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from app.core.safe_http import validate_url
from app.intelligence import data as D
from app.models import Brand, CompetitorObservation, Keyword, PageSnapshot


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_max_length=800)
    tagline: str = Field("", max_length=100)
    industry: str = ""
    business_model: str = ""
    audience: str = ""
    markets: str = ""
    problems: str = ""
    features: str = ""
    benefits: str = ""
    use_cases: str = ""
    differentiators: str = ""
    proof: str = ""
    proof_urls: str = ""
    voice: str = ""
    avoid: str = ""
    goals: str = ""
    conversion_event: str = Field("", pattern=r"^(?:[A-Za-z][A-Za-z0-9_]{0,39})?$")

    @field_validator("proof_urls")
    @classmethod
    def public_urls(cls, links: str) -> str:
        return "\n".join(dict.fromkeys(validate_url(s.strip()) for s in links.splitlines() if s.strip()))


def brief(brand: Brand) -> dict:
    """Never pass general settings, feed URLs, unpublished research or analytics credentials to a writer."""
    approved = (getattr(brand, "marketing_profile", None) or {}).get("fields", {})
    return {k: approved[k] for k in Profile.model_fields if approved.get(k) and k != "conversion_event"}


def compact(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return (text[:limit - 1].rsplit(" ", 1)[0].rstrip(" .,") or text[:limit - 1]) + "…"


def profile_data(db, brand):
    profile = brand.marketing_profile or {}
    domain = next(iter(D.primary_domains(db, brand.id)), None)
    keywords = list(db.scalars(select(Keyword.text).where(Keyword.brand_id == brand.id)
                               .order_by(Keyword.importance.desc(), Keyword.text).limit(12)))
    suggestions = {"markets": brand.default_country, "use_cases": ", ".join(keywords)[:800]}
    sources = []
    if domain:
        run = D.latest_crawl_run(db, domain.id)
        home = db.scalar(select(PageSnapshot).where(
            PageSnapshot.crawl_run_id == run.id, PageSnapshot.status_code == 200, PageSnapshot.path.in_(("/", "")),
        ).limit(1)) if run else None
        if home:
            suggestions["tagline"] = compact(home.h1 or home.title or "", 100)
            suggestions["benefits"] = compact(home.meta_description or "", 800)
            sources.append(home.url)
    name = brand.brand_name
    facts = brief(brand)
    tagline = facts.get("tagline") or brand.description or name
    desc = " ".join(dict.fromkeys(s for s in (brand.description, facts.get("benefits"), facts.get("features"),
                                                facts.get("differentiators")) if s))
    # Use only reviewed text and values the owner already entered in Brand settings.
    kit = {"Name": name, "Website": domain.base_url if domain else "", "Tagline": compact(tagline, 60),
           "Short description": compact(desc or tagline, 160), "Full description": compact(desc or tagline, 1000),
           "Audience": facts.get("audience"), "Use cases": facts.get("use_cases"), "Evidence": facts.get("proof_urls"),
           "Keywords": ", ".join(keywords[:8])}
    return {"fields": profile.get("fields", {}), "approved_at": profile.get("approved_at"),
            "suggestions": {k: v for k, v in suggestions.items() if v}, "sources": sources,
            "kit": {k: v for k, v in kit.items() if v}, "has_logo": bool(brand.logo_version)}


def competitor_profiles(db, brand):
    """Each price or text change is an observation on a dated page, not the competitor's current price."""
    by_id = {c.id: {"id": str(c.id), "name": c.name, "topic": f"{brand.brand_name} vs {c.name}",
                    "notes": (c.notes or "")[:1200], "pages": []}
             for c in D.competitors(db, brand.id)}
    if not by_id:
        return []
    o = CompetitorObservation
    rows = db.scalars(select(o).where(o.brand_id == brand.id, o.competitor_id.in_(by_id), o.status_code == 200)
                      .distinct(o.competitor_id, o.url).order_by(o.competitor_id, o.url, o.observed_at.desc())).all()
    changes = {(r.competitor_id, r.url): r for r in db.scalars(select(o).where(
        o.brand_id == brand.id, o.competitor_id.in_(by_id), o.changed.is_(True), o.status_code == 200
    ).distinct(o.competitor_id, o.url).order_by(o.competitor_id, o.url, o.observed_at.desc()))}
    for r in sorted(rows, key=lambda x: x.observed_at, reverse=True):
        pages = by_id[r.competitor_id]["pages"]
        if len(pages) >= 8:
            continue
        change = changes.get((r.competitor_id, r.url))
        diff = change.diff_summary if change else {}
        pages.append({"url": r.url, "title": (r.title or "")[:180], "observed_at": r.observed_at.isoformat(),
                      "changed_at": change.observed_at.isoformat() if change else None,
                      "additions": [compact(t, 200) for t in (diff or {}).get("added", [])[:3]],
                      "prices_added": (diff or {}).get("prices_added", [])[:5],
                      "prices_removed": (diff or {}).get("prices_removed", [])[:5]})
    return sorted(by_id.values(), key=lambda c: c["name"].casefold())


def customer_research(db, brand):
    """Group distinct public conversations. No author or account identity goes into the brief."""
    buckets = defaultdict(dict)
    for m in D.recent_mentions(db, brand.id, 90, 500):
        if not m.is_relevant or m.entity_type == "competitor":
            continue
        excerpt = compact(m.title or m.content_excerpt or "", 240)
        if not excerpt:
            continue
        intent = m.intent if m.intent != "none" else ("question" if "?" in excerpt else "mention")
        for topic in (m.topics or ["General"])[:3]:
            buckets[(topic, intent)].setdefault(m.source_url or excerpt.casefold(), {
                "text": excerpt, "url": m.source_url, "at": m.published_at or m.collected_at,
            })
    groups = [{"topic": k[0], "intent": k[1], "count": len(v), "examples": list(v.values())[:4]}
              for k, v in sorted(buckets.items(), key=lambda t: -len(t[1]))[:15]]
    questions = []
    domain = next(iter(D.primary_domains(db, brand.id)), None)
    if domain:
        for row in D.gsc_query_page_rows(db, domain.id, 90, 1, 500):
            query = row["query"]
            if "?" in query or re.match(r"^(how|which|why|who|can|where|what|when|is|does)\b", query, re.I):
                questions.append({"query": query, "impressions": row["impressions"], "page": row["page"]})
    return {"groups": groups, "questions": questions[:12]}


LAUNCH_STEPS = {
    "page": (-14, "Check the landing page, pricing and signup"),
    "kit": (-10, "Approve product copy, proof and screenshots"),
    "destinations": (-7, "Choose directories and check their launch rules"),
    "posts": (-2, "Prepare channel drafts and tracking links"),
    "release": (0, "Publish the release and record live URLs"),
    "responses": (2, "Review mentions and answer questions"),
    "measure": (14, "Compare referral visits, signups and AI citations"),
}


class Launch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=140)
    day: date
    completed: list[Literal["page", "kit", "destinations", "posts", "release", "responses", "measure"]] = Field(default_factory=list, max_length=7)

    @field_validator("day")
    @classmethod
    def valid_day(cls, day):
        if day.year < 2000 or day.year > 2200:
            raise ValueError("Enter a launch year from 2000 to 2200.")
        return day


def website_tools(db, brand):
    """Use successful pages in the latest first-party crawl. Produce suggestions without any new requests."""
    from app.services.placements import belongs, current_evidence, host, safe_link
    from app.models import Placement
    from urllib.parse import urlsplit

    domain = next(iter(D.primary_domains(db, brand.id)), None)
    run = D.latest_crawl_run(db, domain.id) if domain else None
    if not run:
        return {"pages": [], "links": []}
    site = host(domain.base_url)
    rows = db.scalars(select(PageSnapshot).where(
        PageSnapshot.crawl_run_id == run.id, PageSnapshot.brand_id == brand.id, PageSnapshot.domain_id == domain.id,
        PageSnapshot.content_type == "html", PageSnapshot.status_code == 200, PageSnapshot.robots_index.is_not(False),
        PageSnapshot.denied_by_robots_txt.is_not(True),
    ).order_by(PageSnapshot.path).limit(250))
    pages = [row for row in rows if safe_link(row.url) and belongs(row.url, site) and not urlsplit(row.url).query
             and (not row.canonical or row.canonical == row.url) and not (row.signals or {}).get("noindex")]
    profiles = db.scalars(select(Placement).where(Placement.brand_id == brand.id, Placement.kind == "listing",
                       Placement.status == "published", Placement.claimed.is_(True)))
    verified = [p.public_url for p in profiles if current_evidence(p, brand, site).get("profile") and safe_link(p.public_url)]
    drafts = []
    for page in pages:
        signals = page.signals or {}
        types = signals.get("jsonld_types") or []
        heading = compact(page.h1 or page.title or "", 190)
        home = page.path == "/"
        kind = "Organization" if home else "WebPage"
        if not home and not heading:
            continue
        obj = {"@context": "https://schema.org", "@type": kind, "name": brand.brand_name if home else heading, "url": page.url}
        if home:
            logo = safe_link(signals.get("logo_img"))
            if logo and belongs(logo, site):
                obj["logo"] = logo
            if verified:
                obj["sameAs"] = sorted(set(verified))
        drafts.append({"url": page.url, "title": heading or page.path, "jsonld": obj, "found": types,
                       "checked": bool(signals.get("checked")) and not signals.get("unrendered"),
                       "logo_in_schema": bool(signals.get("logo_in_schema"))})

    # An observed link is evidence of one route. Absence on a sampled hub is only a suggestion to investigate.
    def words(page):
        text = " ".join((page.path, page.h1 or page.title or "")).casefold()
        return set(re.findall(r"[^\W_]{4,}", text)) - {"with", "from", "your", "this", "that", "what", "when", "https",
                                                     "home", "page", "blog", "guide", *brand.brand_name.lower().split()}

    vocabulary = {p.url: words(p) for p in pages}
    hubs = [p for p in pages if "link_paths" in (p.signals or {})]
    candidates = []
    for target in pages:
        if target.path == "/" or not vocabulary[target.url]:
            continue
        choices = []
        for hub in hubs:
            if hub.url == target.url or target.path.rstrip("/") in hub.signals["link_paths"]:
                continue
            common = vocabulary[hub.url] & vocabulary[target.url]
            if common:
                choices.append((len(common), -len(hub.path), hub.url, sorted(common)[:4]))
        if choices:
            score, _, source, shared = max(choices)
            candidates.append({"from": source, "to": target.url, "shared": shared, "score": score})
    return {"observed_at": run.finished_at, "pages": drafts, "hubs": len(hubs),
            "links": sorted(candidates, key=lambda item: -item["score"])[:15],
            "discovery": (run.stats or {}).get("discovery", {}).get("status")}
