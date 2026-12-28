"""Owner-reviewed marketing facts and brand-local research from observations already collected."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from app.core.safe_http import validate_url
from app.intelligence import data as D
from app.models import Brand, BrandMention, CompetitorObservation, Keyword, PageSnapshot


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
    suggestions = {"markets": brand.default_country}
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
    # Reviewed text first, then the owner's published homepage, then Brand settings.
    approved = [facts[k] for k in ("benefits", "features", "differentiators") if facts.get(k)]
    tagline = facts.get("tagline") or suggestions.get("tagline") or brand.description or name
    if approved:
        desc = " ".join(dict.fromkeys(s for s in (brand.description, *approved) if s))
    else:
        desc = suggestions.get("benefits") or brand.description or tagline
    origin = ("profile" if approved or facts.get("tagline") else
              "website" if suggestions.get("tagline") or suggestions.get("benefits") else "settings")
    kit = {"Name": name, "Website": domain.base_url if domain else "", "Tagline": compact(tagline, 60),
           "Short description": compact(desc, 160), "Full description": compact(desc, 1000),
           "Audience": facts.get("audience"), "Use cases": facts.get("use_cases"), "Evidence": facts.get("proof_urls"),
           "Keywords": ", ".join(keywords[:8])}
    return {"fields": profile.get("fields", {}), "approved_at": profile.get("approved_at"),
            "suggestions": {k: v for k, v in suggestions.items() if v}, "sources": sources,
            "kit": {k: v for k, v in kit.items() if v}, "kit_source": origin, "has_logo": bool(brand.logo_version)}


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
    m = BrandMention
    since = datetime.now(UTC) - timedelta(days=90)
    rival = m.entity_type == "competitor"
    groups = []
    # Query each side separately so a heavily discussed competitor cannot crowd out the brand's own mentions.
    for about, side in (("brand", ~rival), ("competitors", rival)):
        buckets = defaultdict(dict)
        for row in db.scalars(select(m).where(m.brand_id == brand.id, m.collected_at >= since, m.is_relevant.is_(True), side)
                              .order_by(m.published_at.desc()).limit(500)):
            excerpt = compact(row.title or row.content_excerpt or "", 240)
            if not excerpt:
                continue
            intent = row.intent if row.intent != "none" else ("question" if "?" in excerpt else "mention")
            for topic in (row.topics or ["General"])[:3]:
                buckets[(topic, intent)].setdefault(row.source_url or excerpt.casefold(), {
                    "text": excerpt, "url": row.source_url, "at": row.published_at or row.collected_at,
                    "entity": row.entity_name,
                })
        groups += [{"about": about, "topic": k[0], "intent": k[1], "count": len(v), "examples": list(v.values())[:4]}
                   for k, v in sorted(buckets.items(), key=lambda t: -len(t[1]))[:10]]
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


# Folders that hold dated articles, and the listing pages inside them that are not articles.
ARTICLE_FOLDERS = {"blog", "posts", "post", "articles", "article", "news", "insights", "stories"}
ARTICLE_INDEXES = {"tag", "tags", "category", "categories", "author", "authors", "page", "archive", "feed"}
PRICING_PAGES = {"pricing", "plans", "prices", "price"}
# Most useful first. The response is capped, so breadcrumbs for a large site cannot crowd out the rest.
SCHEMA_ORDER = ("Organization", "Product", "FAQPage", "BlogPosting", "WebSite", "BreadcrumbList")
SCHEMA_LIMIT = 100


def question_headings(structure: str | None) -> list[str]:
    """Headings the audit stored as "<h2> text <h3> text". A quoted example question does not end in a question mark."""
    found = []
    for level, text in re.findall(r"<h([1-6])>(.*?)(?=<h[1-6]>|\Z)", structure or "", re.S):
        text = compact(re.sub(r"\s*\[#[^\]]*\]\s*$", "", text.strip()), 300)
        if level != "1" and 8 <= len(text) <= 200 and text.endswith(("?", "？")) and text.casefold() not in {q.casefold() for q in found}:
            found.append(text)
    return found


def website_tools(db, brand):
    """Use successful pages in the latest first-party crawl. Produce suggestions without any new requests."""
    from app.services.placements import belongs, current_evidence, host, safe_link
    from app.models import Placement
    from urllib.parse import urlsplit

    domain = next(iter(D.primary_domains(db, brand.id)), None)
    run = D.latest_crawl_run(db, domain.id) if domain else None
    if not run:
        return {"pages": [], "links": [], "audited": 0, "hubs": 0}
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
    by_path = {(p.path.rstrip("/") or "/"): p for p in pages}
    drafts = []

    def label(segment):
        return re.sub(r"[-_]+", " ", segment).strip().capitalize()

    for page in pages:
        signals = page.signals or {}
        # Without a completed markup check there is no evidence that anything is missing.
        if not signals.get("checked") or signals.get("unrendered"):
            continue
        types = signals.get("jsonld_types") or []
        # A type may be written as a full schema.org address or with a prefix.
        have = {re.split(r"[/#:]", str(t))[-1] for t in types}
        heading = compact(page.h1 or page.title or "", 190)
        parts = urlsplit(page.url)
        root = f"{parts.scheme}://{parts.netloc}"
        segments = [seg for seg in page.path.strip("/").split("/") if seg]
        folders = {seg.casefold() for seg in segments}
        found = []  # (markup, reason, facts the audit did not store)
        if not segments:
            obj = {"@context": "https://schema.org", "@type": "Organization", "name": brand.brand_name, "url": page.url}
            logo = safe_link(signals.get("logo_img"))
            adds_logo = bool(logo and belongs(logo, site) and not signals.get("logo_in_schema"))
            if logo and belongs(logo, site):
                obj["logo"] = logo
            if verified:
                obj["sameAs"] = sorted(set(verified))
            why = ("No Organization markup detected." if not {"Organization", "Corporation", "LocalBusiness"} & have else
                   "Adds your logo." if adds_logo else "Adds your verified profile links." if verified else None)
            found.append((obj, why, []))
            if "WebSite" not in have:
                found.append(({"@context": "https://schema.org", "@type": "WebSite", "name": brand.brand_name, "url": page.url},
                              "No WebSite markup detected.", []))
        else:
            trail = [("Home", root + "/")]
            # A crumb must lead to a page that exists. Skip folders the audit did not find.
            for depth in range(1, len(segments)):
                parent = by_path.get("/" + "/".join(segments[:depth]))
                if parent:
                    trail.append((compact(parent.h1 or parent.title or "", 110) or label(segments[depth - 1]), parent.url))
            trail.append((compact(heading, 110) or label(segments[-1]), page.url))
            obj = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": n, "name": name, "item": link} for n, (name, link) in enumerate(trail, 1)]}
            found.append((obj, None if "BreadcrumbList" in have else "No breadcrumb markup detected.", []))
            # The audit stores no price, publication date, author or answer text. Those stay out of the markup.
            if (segments[-1].casefold() in PRICING_PAGES and len(segments) <= 2
                    and not {"Product", "SoftwareApplication", "WebApplication", "MobileApplication", "Offer", "AggregateOffer"} & have):
                found.append(({"@context": "https://schema.org", "@type": "Product", "name": brand.brand_name, "url": page.url},
                              "No product or offer markup detected on this pricing page.", ["Price and currency for each plan"]))
            # An article sits inside an article folder. The folder page and its tag, author and numbered pages do not count.
            article = ({seg.casefold() for seg in segments[:-1]} & ARTICLE_FOLDERS and not folders & ARTICLE_INDEXES
                       and not segments[-1].isdigit())
            if article and heading and not {"Article", "BlogPosting", "NewsArticle", "TechArticle"} & have:
                obj = {"@context": "https://schema.org", "@type": "BlogPosting", "headline": compact(heading, 110),
                       "url": page.url, "mainEntityOfPage": page.url}
                if (page.meta_description or "").strip():
                    obj["description"] = compact(page.meta_description, 300)
                image = safe_link((page.og or {}).get("ogImage"))
                if image:
                    obj["image"] = image
                obj["publisher"] = {"@type": "Organization", "name": brand.brand_name}
                found.append((obj, "No article markup detected.", ["Publication date", "Author"]))
        # A list of question-titled posts is not an FAQ. The page must present itself as one.
        is_faq = folders & {"faq", "faqs"} or re.search(
            r"\b(faqs?|frequently asked|common questions|questions and answers)\b", page.headings_structure or "", re.I)
        questions = question_headings(page.headings_structure) if is_faq else []
        if len(questions) >= 3 and "FAQPage" not in have:
            found.append(({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": q} for q in questions[:20]]},
                f"No FAQ markup detected. {len(questions)} question headings found.",
                ["The answer shown on the page for each question"]))
        for obj, why, needs in found:
            if why:
                drafts.append({"url": page.url, "title": heading or page.path, "kind": obj["@type"], "why": why, "jsonld": obj,
                               "needs": needs, "found": types, "checked": True,
                               "logo_in_schema": bool(signals.get("logo_in_schema"))})
    drafts = sorted(drafts, key=lambda d: SCHEMA_ORDER.index(d["kind"]))[:SCHEMA_LIMIT]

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
    return {"observed_at": run.finished_at, "pages": drafts, "audited": len(pages), "hubs": len(hubs),
            "links": sorted(candidates, key=lambda item: -item["score"])[:15],
            "discovery": (run.stats or {}).get("discovery", {}).get("status")}
