"""Directory applications and publisher outreach. A domain citation is a lead, never a verification."""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from urllib.parse import urljoin, urlsplit
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from selectolax.parser import HTMLParser
from sqlalchemy import func, or_, select

from app.core.safe_http import safe_get, validate_url
from app.intelligence import data as D
from app.models import (AIAnswerObservation, Brand, BrandMention, Domain, Placement, PlanItem,
                        PromptDefinition, ReferringDomain)
from app.services.notify import notify_brand
from app.services.plan_activity import record_activity
from app.services.policy import reserve
from app.services.usage import BudgetExceeded


def host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower().rstrip(".").removeprefix("www.")
    except ValueError:
        return ""


def public_url(value: str) -> str:
    value = value.strip()
    if len(value) > 2000 or "\\" in value or re.search(r"[\s\x00-\x1f\x7f]", value):
        raise ValueError("Use a public URL without whitespace or backslashes.")
    return validate_url(value)


def safe_link(value: str | None) -> str | None:
    try:
        return public_url(value) if isinstance(value, str) else None
    except ValueError:
        return None


def belongs(url: str, domain: str) -> bool:
    return bool(domain and (host(url) == domain or host(url).endswith("." + domain)))


def placement_key(kind: str, url: str) -> str:
    domain = host(url)
    path = urlsplit(url).path.strip("/").casefold()
    # Two GitHub lists or Reddit communities are different destinations.
    if (domain in ("github.com", "reddit.com", "linkedin.com") or kind == "outreach") and path:
        identity = path if kind == "outreach" else "/".join(path.split("/")[:2])
        return f"{kind}:{domain}/" + hashlib.sha256(identity.encode()).hexdigest()[:20]
    return f"{kind}:{domain}"


class PlacementIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["listing", "outreach"]
    name: str = Field(min_length=1, max_length=300)
    site_url: str = Field(max_length=2000)
    status: Literal["planned", "submitted", "published", "rejected", "skipped"]
    claimed: bool = False
    monitor: bool = False
    public_url: str | None = None
    submitted_on: date | None = None
    published_on: date | None = None
    cost: str = Field("", max_length=80)
    requirements: str = Field("", max_length=1000)
    note: str = Field("", max_length=1000)

    @field_validator("public_url", "site_url")
    @classmethod
    def valid_link(cls, val):
        return public_url(val) if val is not None else None

    @model_validator(mode="after")
    def valid_state(self):
        if self.public_url and not belongs(self.public_url, host(self.site_url)):
            raise ValueError("Paste the public page on this destination’s website.")
        if self.status == "published" and not self.public_url:
            raise ValueError("Published placements need a public URL.")
        if self.monitor and (not self.public_url or self.status in ("skipped", "rejected")):
            raise ValueError("Weekly checks require an active placement with a public URL.")
        if self.submitted_on and self.published_on and self.submitted_on > self.published_on:
            raise ValueError("Publication must follow submission.")
        if any(day and day > datetime.now(UTC).date() + timedelta(days=1) for day in (self.submitted_on, self.published_on)):
            raise ValueError("Use the actual submission and publication dates.")
        return self


def identity(brand, domain: str) -> str:
    names = sorted({n.strip().casefold() for n in [brand.brand_name, *(brand.brand_aliases or [])] if n.strip()})
    return hashlib.sha256(("\n".join([domain, *names])).encode()).hexdigest()


def current_evidence(record, brand, domain: str) -> dict:
    ev = record.evidence or {}
    if ev and ev.get("identity") != identity(brand, domain):
        return {"status": "review", "reason": "The brand changed. Re-check the public page."}
    return ev


def confirmed(record, brand, domain: str) -> bool:
    """A read page proves the profile. Where the site refuses the check, the owner's published claim stands."""
    ev = current_evidence(record, brand, domain)
    return ev.get("profile") is True or bool(
        record.kind == "listing" and record.status == "published" and record.public_url and record.claimed
        and ev.get("status") == "blocked")


def verified_listing_hosts(db, brand, domain: str) -> set[str]:
    domain = domain.lower().removeprefix("www.")
    rows = db.scalars(select(Placement).where(Placement.brand_id == brand.id, Placement.kind == "listing",
                                              Placement.status == "published"))
    return {host(r.site_url) for r in rows if confirmed(r, brand, domain)}


def _refused(response) -> bool:
    if response.status_code in (401, 403, 429):
        return True
    return response.status_code == 503 and bool(response.headers.get("cf-mitigated") or re.search(
        r"just a moment|captcha|verify you are human|unusual traffic", response.text[:20000], re.I))


def inspect_page(record, brand, domain: str, response) -> dict:
    """Check the product identity independently of a direct link. A blocked page stays unconfirmed."""
    if response.status_code in (404, 410):
        return {"status": "missing", "reason": "This public URL could not be found."}
    if _refused(response):
        # A refusal says nothing about the page. It never confirms or withdraws a placement by itself.
        return {"status": "blocked", "reason": "This site blocks automated checks. " + (
            "Confirm the profile yourself." if record.kind == "listing" else "Open the page to confirm the link.")}
    final = response.final_url
    if response.status_code != 200 or not belongs(final, host(record.site_url)):
        return {"status": "unknown", "reason": "Could not confirm a public page on this site."}
    if not (response.headers.get("content-type") or "").lower().startswith(("text/html", "application/xhtml+xml")):
        return {"status": "unknown", "reason": "The response was not a web page."}
    tree = HTMLParser(response.text)
    links = []
    base = tree.css_first("base[href]")
    base_url = urljoin(final, base.attributes.get("href") or "") if base else final
    for a in tree.css("a[href]"):
        href = a.attributes.get("href") or ""
        try:
            target = safe_link(urljoin(base_url, href))
        except ValueError:
            continue
        if target and belongs(target, domain):
            rel = sorted(set((a.attributes.get("rel") or "").lower().split()) & {"nofollow", "sponsored", "ugc"})
            links.append({"href": target, "rel": rel})
    result = {"final_url": final, "linked": bool(links), "link": links[0] if links else None}
    if record.kind == "outreach":
        return {**result, "status": "verified" if links else "review",
                "reason": "Direct backlink confirmed." if links else "No direct link found in the public HTML."}
    path = urlsplit(final).path.strip("/").casefold()
    names = [s.strip() for s in [brand.brand_name, *(brand.brand_aliases or [])] if s.strip()]
    headings = [n.text(separator=" ", strip=True) for n in tree.css("title,h1")]
    matched = any(re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I)
                  for text in headings for name in names)
    generic = not path or path.split("/")[0] in {
        "category", "categories", "directory", "search", "login", "sign-in", "signup", "pricing", "compare", "alternatives"}
    # Some directories display the official domain as text and send clicks through a tracking redirect.
    for node in tree.css("script,style,noscript,template"):
        node.decompose()
    visible = tree.body.text(separator=" ", strip=True) if tree.body else ""
    shown = domain and re.search(r"(?<![\w.@-])(?:www\.)?" + re.escape(domain) + r"(?![\w.-])", visible, re.I)
    profile = bool(matched and (links or shown) and not generic)
    return {**result, "profile": profile, "status": "verified" if profile else "review",
            "reason": "Brand heading and official link confirmed." if profile and links else
                      "Profile confirmed by its heading and visible website address. No direct link found." if profile else
                      "Look for a product page with the brand in its heading and the official website listed."}


def log_change(db, row, actor, event):
    key = "business:listings" if row.kind == "listing" else "routine:backlinks"
    item = db.scalar(select(PlanItem).where(PlanItem.brand_id == row.brand_id, PlanItem.key == key))
    if item:
        record_activity(db, item, event, actor, details={"destination": row.name, "status": row.status,
                        "check": (row.evidence or {}).get("status")})


class DuplicatePlacement(ValueError):
    pass


def save_placement(db, brand, body: PlacementIn, actor, *, create_only=False, expected_id: UUID | None = None):
    key = placement_key(body.kind, body.site_url)
    # Serialize two first saves of the same destination without changing its ID.
    db.scalar(select(Brand.id).where(Brand.id == brand.id).with_for_update())
    row = db.scalar(select(Placement).where(Placement.brand_id == brand.id, Placement.key == key).with_for_update())
    if expected_id and (not row or expected_id != row.id):
        raise DuplicatePlacement("The placement changed. Refresh your list and try again.")
    if row and create_only:
        raise DuplicatePlacement("Already tracked. Edit the existing placement or enter another article URL.")
    if row is None:
        row = Placement(brand_id=brand.id, key=key)
        db.add(row)
    if row.public_url != body.public_url or row.site_url != body.site_url or body.status in ("skipped", "rejected"):
        row.evidence, row.checked_at = {}, None
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    if row.status == "submitted" and not row.submitted_on:
        row.submitted_on = datetime.now(UTC).date()
    log_change(db, row, actor, "placement_updated")
    db.commit()
    return row


def check_placement(db, brand, row, domain, actor, job_id=None):
    if not domain or not row.public_url or row.status in ("skipped", "rejected") or belongs(row.public_url, domain):
        raise ValueError("Use an active placement on an external website and set the brand website first.")
    with reserve(db, "crawl_urls", 1, brand_id=brand.id, job_id=job_id, operation="placement_check"):
        try:
            response = safe_get(row.public_url, timeout=6, max_bytes=2_000_000, max_redirects=3)
            evidence = inspect_page(row, brand, domain, response)
        except (httpx.HTTPError, OSError, ValueError, UnicodeError):
            evidence = {"status": "unknown", "reason": "The public page could not be read. Try again later."}
    previous = current_evidence(row, brand, domain)
    row.checked_at = datetime.now(UTC)
    # A refused or failed read is no evidence either way. Keep the last confirmed result and note the attempt.
    if evidence["status"] in ("blocked", "unknown") and previous.get("status") == "verified":
        evidence = {**{k: v for k, v in previous.items() if k != "identity"}, "retry": evidence["reason"]}
    row.evidence = {**evidence, "identity": identity(brand, domain)}
    if evidence["status"] == "verified":
        row.status = "published"
        # A check confirms that the page exists now. Only an owner-entered date can anchor a comparison.
    if job_id and previous.get("status") == "verified" and (
            evidence["status"] in ("missing", "review") or (previous.get("linked") and evidence.get("linked") is False)):
        notify_brand(db, brand.id, title="Review a previously verified placement", kind="opportunity", email=False,
                     body=f"{row.name} · {evidence['reason']} Review the public URL in its Growth Plan task.",
                     link=f"/plan?code={401 if row.kind == 'listing' else 400}", dedupe_key=f"placement:{row.id}:review")
    log_change(db, row, actor, "placement_checked")
    db.commit()
    return evidence


def scheduled_checks(db, brand_id, job_id):
    brand = db.get(Brand, brand_id)
    domain = primary_host(db, brand_id)
    if not brand or not domain:
        return 0
    count = 0
    for _ in range(3):
        row = db.scalar(select(Placement).where(
            Placement.brand_id == brand_id, Placement.monitor.is_(True), Placement.status.notin_(("skipped", "rejected")),
            Placement.public_url.is_not(None),
            or_(Placement.checked_at.is_(None), Placement.checked_at < datetime.now(UTC) - timedelta(days=7)),
        ).order_by(Placement.checked_at.asc().nulls_first(), Placement.created_at).limit(1).with_for_update(skip_locked=True))
        if row is None:
            break
        try:
            check_placement(db, brand, row, domain, "system", job_id)
        except BudgetExceeded:
            db.rollback()
            break
        except ValueError:
            row.monitor = False
            db.commit()
        else:
            count += 1
    return count


def primary_host(db, brand_id):
    hostname = db.scalar(select(Domain.hostname).where(Domain.brand_id == brand_id,
                         Domain.role == "primary", Domain.is_active.is_(True)))
    return (hostname or "").lower().removeprefix("www.")


def citation_counts(db, brand_id):
    latest = D.latest_runs(db, brand_id, 1)
    counts = Counter()
    if latest:
        for citations in db.scalars(select(AIAnswerObservation.citations).where(
            AIAnswerObservation.brand_id == brand_id, AIAnswerObservation.run_id == latest[0],
            AIAnswerObservation.error.is_(None)
        )):
            counts.update({domain for c in citations or [] if (domain := host(c.get("url") or "") or
                           (c.get("domain") or "").lower().removeprefix("www."))})
    return counts


def referring_hosts(db, brand_id):
    latest = db.scalar(select(func.max(ReferringDomain.observed_on)).where(ReferringDomain.brand_id == brand_id))
    if not latest:
        return set()
    return {d.lower().removeprefix("www.") for d in db.scalars(select(ReferringDomain.referring_domain).where(
        ReferringDomain.brand_id == brand_id, ReferringDomain.observed_on == latest, ReferringDomain.backlinks > 0
    ))}


def placements(db, brand):
    domain = primary_host(db, brand.id)
    records = db.scalars(select(Placement).where(Placement.brand_id == brand.id).order_by(Placement.updated_at.desc())).all()
    return [{"id": r.id, "key": r.key, "kind": r.kind, "name": r.name, "site_url": r.site_url, "status": r.status,
             "public_url": r.public_url, "submitted_on": r.submitted_on, "published_on": r.published_on,
             "claimed": r.claimed, "monitor": r.monitor, "cost": r.cost, "requirements": r.requirements,
             "note": r.note, "checked_at": r.checked_at, "confirmed": confirmed(r, brand, domain),
             "evidence": current_evidence(r, brand, domain)} for r in records]


def competitor_hosts(db, brand_id) -> set[str]:
    return {h.lower().removeprefix("www.") for h in db.scalars(select(Domain.hostname).where(
        Domain.brand_id == brand_id, Domain.competitor_id.is_not(None))) if h}


# A post or video cannot be edited to carry a link. Replying there belongs to the mentions task.
SOCIAL_HOSTS = ("youtube.com", "youtu.be", "linkedin.com", "x.com", "twitter.com", "bsky.app", "reddit.com",
                "news.ycombinator.com", "tiktok.com", "facebook.com", "instagram.com", "threads.net", "threads.com",
                "mastodon.social", "t.me", "discord.com", "pinterest.com", "news.google.com")


def link_requests(db, brand, own: str, linked: set[str], rivals: set[str], tracked: set[str]) -> list[dict]:
    """Articles that name the brand on sites with no known backlink. The page itself is unread, so a link there
    is unconfirmed until the owner tracks it and runs a check."""
    m = BrandMention
    since = datetime.now(UTC) - timedelta(days=180)
    sites: dict[str, dict] = {}
    for row in db.scalars(select(m).where(
            m.brand_id == brand.id, m.entity_type == "brand", m.is_relevant.is_(True), m.source_url.is_not(None),
            m.collected_at >= since).order_by(func.coalesce(m.published_at, m.collected_at).desc()).limit(500)):
        page = safe_link(row.source_url)
        name = host(page) if page else ""
        if (not name or name in linked or name in tracked or belongs(page, own)
                or any(belongs(page, site) for site in (*SOCIAL_HOSTS, *rivals))):
            continue
        seen = sites.setdefault(name, {"name": name, "site_url": "https://" + name, "url": page,
                                       "title": " ".join((row.title or row.content_excerpt or "").split())[:200],
                                       "at": row.published_at or row.collected_at, "mentions": 0})
        seen["mentions"] += 1
    return sorted(sites.values(), key=lambda site: (-site["mentions"], site["name"]))[:15]


def outreach_context(db, brand, url: str) -> dict:
    """What the latest AI run and collected mentions show about one site. Used to ground an outreach draft."""
    site = host(url)
    own = primary_host(db, brand.id)
    if not site or belongs(url, own):
        raise ValueError("Choose an external website to contact.")
    facts: dict = {"site": site, "already_links_to_brand": site in referring_hosts(db, brand.id)}
    latest = D.latest_runs(db, brand.id, 1)
    cited: dict[str, dict] = {}
    answers = named = 0
    if latest:
        o = AIAnswerObservation
        for citations, mentioned, prompt in db.execute(
                select(o.citations, o.brand_mentioned, PromptDefinition.text)
                .join(PromptDefinition, PromptDefinition.id == o.prompt_id)
                .where(o.brand_id == brand.id, o.run_id == latest[0], o.error.is_(None))):
            pages = [c for c in citations or [] if isinstance(c, dict)
                     and (host(c.get("url") or "") or (c.get("domain") or "").lower().removeprefix("www.")) == site]
            if not pages:
                continue
            answers += 1
            named += bool(mentioned)
            for c in pages:
                link = safe_link(c.get("url"))
                if link and len(cited) < 4:
                    cited.setdefault(link, {"url": link, "title": " ".join(str(c.get("title") or "").split())[:160],
                                            "asked": " ".join(prompt.split())[:200]})
    if answers:
        facts["ai_answers_citing_site"] = answers
        facts["of_which_name_the_brand"] = named
        facts["cited_pages"] = list(cited.values())
    m = BrandMention
    mention = db.scalars(select(m).where(
        m.brand_id == brand.id, m.entity_type == "brand", m.is_relevant.is_(True), m.source_url.is_not(None))
        .order_by(func.coalesce(m.published_at, m.collected_at).desc()).limit(500))
    match = next((row for row in mention if row.source_url == url), None) if urlsplit(url).path.strip("/") else None
    if match:
        facts["existing_mention"] = {"url": match.source_url, "title": " ".join((match.title or "").split())[:200],
                                     "excerpt": " ".join((match.content_excerpt or "").split())[:400]}
    return facts
