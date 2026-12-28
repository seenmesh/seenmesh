"""Independently refreshed catalogs. Only reviewed paths are offered as actions for new sources."""
import csv
import hashlib
import io
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import httpx
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from app.core.logging import get_logger
from app.models import SubmissionTarget as Target
from app.services.placements import host, placement_key, safe_link

log = get_logger("directory_sources")
PRIMARY = "awesome-submitlist"
SUPPLEMENT = "marketingskills"
TRACKER = ("https://raw.githubusercontent.com/coreyhaines31/marketingskills/main/"
           "skills/directory-submissions/references/submission-tracker-template.csv")
# These reviewed destinations are the only supplemental paths promoted past research.
# Review a change in the upstream host/path before allowing it to replace the action.
REVIEWED = {
    "launchingnext.com/submit": ("https://www.launchingnext.com/submit/", "submit", "free", "Expedited review is optional."),
    "fazier.com/submit": ("https://fazier.com/submit", "submit", "conditional", "Free placement requires a homepage or footer link."),
    "twelve.tools/submit": ("https://twelve.tools/submit", "pricing", "conditional", "Free placement requires a homepage or footer link."),
    "firsto.co/submit": ("https://firsto.co/submit", "login", None, "Sign in to check eligibility and terms."),
    "goodaitools.com/submit": ("https://goodaitools.com/submit", "login", None, "Sign in to check eligibility and terms."),
    "turbo0.com/submit": ("https://turbo0.com/submit", "login", None, "Sign in to check eligibility and terms."),
    "microlaunch.net/submit": ("https://microlaunch.net/premium", "pricing", None, "Check current fees before applying."),
    "newtools.site/submit": ("https://newtools.site/submit", "submit", None, "Confirm the terms of the first submission."),
    "dofollow.tools/submit": ("https://dofollow.tools/submit", "submit", None, "Confirm cost at the submission step."),
    "supertools.therundown.ai/submit": ("https://www.therundown.ai/submit", "visit", None, "Editorial review is separate from paid newsletter features."),
}
SKIP = {"getbyte.co", "grabon.in", "logicballs.com", "poweredbyai.app", "aipediahub.com",
        "theaisurf.com", "aitrendytools.com", "peerpush.net", "my.g2.com", "launchvault.com", "rundown.ai"}
TIER = {"1": "Product launches", "2": "Software and SaaS", "3": "AI tools", "4": "AI agents and MCP",
        "5": "No-code tools", "7": "Integrations"}


def supplemental(text):
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if not {"Directory", "Tier", "URL", "Category"}.issubset(reader.fieldnames or []):
        raise ValueError("Unexpected directory tracker header")
    seen = set()
    for entry in reader:
        # A malformed row (e.g. unquoted comma) cannot shift fields into the destination.
        if None in entry or None in entry.values() or entry["Tier"] not in TIER:
            continue
        url = safe_link(entry["URL"])
        name = entry["Directory"].strip()
        if not url or not url.startswith("https://") or not name or host(url) in SKIP:
            continue
        parts = urlsplit(url)
        path = host(url) + parts.path.rstrip("/")
        review = REVIEWED.get(path)
        action, route, price, note = review or (None, "research", None, "Unreviewed destination. Check eligibility and cost.")
        # Never turn a feed-supplied path or query into a Submit button.
        site = "https://" + (host(action) if action else host(url))
        if host(url) == "github.com" and parts.path.strip("/"):
            site += parts.path
        key = placement_key("listing", site)
        if key in seen:
            continue
        seen.add(key)
        yield {"slug": "ms-" + hashlib.sha256(key.encode()).hexdigest()[:24], "name": name[:300],
               "website_url": site, "submission_url": action, "route": route, "pricing": price, "pricing_note": note,
               "type": "directory", "audience": TIER[entry["Tier"]], "categories": [TIER[entry["Tier"]]]}


def _number(value):
    try:
        n = int(value)
        return n if 0 <= n < 2**31 else None
    except (TypeError, ValueError, OverflowError):
        return None


def normalize(source, rows):
    batch = {}
    now = datetime.now(UTC)
    for r in rows:
        slug = str(r.get("slug") or "").strip()
        if not slug or len(slug) > 200 or (source == PRIMARY and re.fullmatch(r"ms-[0-9a-f]{24}", slug)) or slug in batch:
            continue
        def url(field):
            link = safe_link(r.get(field))
            return link if link and len(link) <= 1000 else None
        site, action = url("website_url"), url("submission_url")
        if not site and not action:
            continue
        route = r.get("route") if source == SUPPLEMENT else None
        if route is None:
            route = "submit" if action and urlsplit(action).path.strip("/") else "visit"
        batch[slug] = dict(slug=slug, catalog=source, synced_at=now, active=True, route=route,
                           name=(r.get("name") or slug)[:300], type=(r.get("type") or "unknown")[:40],
                           website_url=site or action, submission_url=action, logo_url=url("logo_url"),
                           description=r.get("description"), audience=r.get("audience"), eligibility=r.get("eligibility"),
                           pricing=(r.get("pricing") or "")[:40] or None, pricing_note=r.get("pricing_note"),
                           link_type=(r.get("link_type") or "")[:40] or None, domain_rating=_number(r.get("domain_rating")),
                           monthly_traffic=_number(r.get("monthly_traffic")), categories=r.get("categories") or [],
                           subreddit=r.get("subreddit"))
    return batch


def apply_snapshot(db, source, rows):
    batch = normalize(source, rows)
    old = set(db.scalars(select(Target.slug).where(Target.catalog == source, Target.active.is_(True))))
    # Fail closed on an empty, truncated or unexpectedly replaced upstream snapshot.
    if not batch or (old and len(old - batch.keys()) > len(old) * 0.15):
        raise ValueError("Directory snapshot is incomplete or has excessive churn")
    data = list(batch.values())
    for i in range(0, len(data), 400):
        stmt = insert(Target).values(data[i:i+400])
        changed = or_(*(getattr(Target, k).is_distinct_from(stmt.excluded[k])
                        for k in ("name", "audience", "description", "categories")))
        attrs = {k: stmt.excluded[k] for k in data[0] if k not in ("slug", "catalog")}
        attrs["embedding"] = case((changed, None), else_=Target.embedding)
        db.execute(stmt.on_conflict_do_update(
            index_elements=["tenant_id", "slug"] if db.info.get("tenant_id") else ["slug"],
            set_=attrs, where=Target.catalog == source))
    if removed := old - batch.keys():
        db.execute(update(Target).where(Target.catalog == source, Target.slug.in_(removed)).values(active=False))
    db.commit()
    return len(batch)


def refresh(db, primary_url, force=False):
    counts = {}
    for source, url in ((PRIMARY, primary_url), (SUPPLEMENT, TRACKER)):
        last = db.scalar(select(func.max(Target.synced_at)).where(Target.catalog == source))
        if last and not force and datetime.now(UTC) - last < timedelta(days=25):
            continue
        try:
            response = httpx.get(url, timeout=60, follow_redirects=True)
            response.raise_for_status()
            if source == PRIMARY:
                body = response.json()
                rows = body["destinations"]
                if body.get("count", len(rows)) != len(rows):
                    raise ValueError("Incomplete primary catalog")
            else:
                rows = list(supplemental(response.text))
                if len(rows) < 50:
                    raise ValueError("Incomplete supplemental catalog")
            counts[source] = apply_snapshot(db, source, rows)
        except (ValueError, KeyError, TypeError, AttributeError, csv.Error, httpx.HTTPError, SQLAlchemyError) as exc:
            db.rollback()
            log.warning("directory.refresh_failed", catalog=source, reason=type(exc).__name__)
            counts[source] = 0
    return counts
