"""Read-side analysis of sampled AI answers: who gets cited, what the assistant searched for and which prompts matter.

Everything here is derived from data other jobs already collected. Nothing calls a provider.
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.adapters.ai.common import search_queries_of
from app.core.artifacts import read_artifact
from app.core.logging import get_logger
from app.models import (AIAnswerObservation, Brand, Competitor, Domain, Keyword, KeywordMetric, PromptDefinition,
                        RankedKeyword, RawArtifact, SubmissionTarget)
from app.services import embeddings
from app.services.text_analysis import _pattern

log = get_logger("geo_insights")

# Shown in this order. A site gets the first type that fits.
SOURCE_TYPES = {
    "own": "Your site", "competitor": "Competitors", "media": "News and media", "blog": "Blogs and guides",
    "review": "Reviews and directories", "community": "Community", "reference": "Reference", "other": "Other sites",
}
COMMUNITY = {
    "reddit.com", "quora.com", "youtube.com", "youtu.be", "x.com", "twitter.com", "facebook.com", "instagram.com",
    "tiktok.com", "linkedin.com", "pinterest.com", "threads.net", "discord.com", "medium.com", "substack.com",
    "stackoverflow.com", "stackexchange.com", "news.ycombinator.com", "github.com", "gitlab.com", "dev.to",
    "hashnode.com", "indiehackers.com", "bsky.app", "mastodon.social", "tumblr.com", "twitch.tv", "vimeo.com",
    "fandom.com", "slashdot.org",
}
REVIEW = {
    "g2.com", "capterra.com", "getapp.com", "trustpilot.com", "trustradius.com", "softwareadvice.com",
    "sourceforge.net", "alternativeto.net", "slant.co", "producthunt.com", "saashub.com", "gartner.com",
    "crunchbase.com", "clutch.co", "glassdoor.com", "yelp.com", "tripadvisor.com", "bbb.org", "sitejabber.com",
    "stackshare.io", "theresanaiforthat.com", "futurepedia.io", "appsumo.com", "apps.apple.com", "play.google.com",
    "chromewebstore.google.com",
}
REFERENCE = {
    "wikipedia.org", "wikimedia.org", "wikidata.org", "britannica.com", "merriam-webster.com", "dictionary.com",
    "arxiv.org", "scholar.google.com", "w3.org", "developer.mozilla.org", "schema.org", "ietf.org", "statista.com",
    "ourworldindata.org", "support.google.com", "developers.google.com", "learn.microsoft.com", "researchgate.net",
    "sciencedirect.com", "springer.com", "nature.com", "ieee.org", "acm.org", "jstor.org",
}
PUBLISHERS = {
    "forbes.com", "techcrunch.com", "businessinsider.com", "nytimes.com", "theguardian.com", "bbc.co.uk", "bbc.com",
    "cnn.com", "wired.com", "theverge.com", "zdnet.com", "cnet.com", "pcmag.com", "techradar.com", "tomsguide.com",
    "engadget.com", "venturebeat.com", "arstechnica.com", "reuters.com", "bloomberg.com", "wsj.com", "ft.com",
    "washingtonpost.com", "inc.com", "entrepreneur.com", "fastcompany.com", "hbr.org", "searchengineland.com",
    "searchenginejournal.com", "seroundtable.com", "mashable.com", "lifewire.com", "makeuseof.com", "howtogeek.com",
    "nerdwallet.com", "usatoday.com", "time.com", "theatlantic.com", "economist.com",
}
# The catalog lists these for their business listings. As a cited source they are general sites.
GENERAL = {"bing.com", "google.com", "microsoft.com", "apple.com", "amazon.com", "yahoo.com", "baidu.com"}
PUBLIC_SUFFIXES = (".gov", ".edu", ".ac.uk", ".gov.uk", ".mil", ".int")
COMMUNITY_LABELS = {"community", "forum", "forums", "discuss"}
DOCS_LABELS = {"docs", "developer", "developers", "support", "help"}
ARTICLE_PATH = re.compile(r"/(blogs?|news|articles?|guides?|insights|resources|learn|magazine|stories|posts?|academy|"
                          r"press|library)(/|$)", re.I)
# The catalog's "citation" entries include encyclopaedias, search engines and news sites, so they are not used here.
LISTING_TYPES = ("directory", "marketplace", "product-launch-site")
SOURCE_NOTES = {
    "how": "Each cited site gets one type. Your domains and tracked competitors come first, then known community, "
           "reference, news, review and directory sites.",
    "blog": "A site on none of those lists counts as blogs and guides when most of its cited pages are articles, "
            "such as blog, news or guide pages. Many of these are other companies' blogs. The rest are other sites.",
    "caveat": "Types come from site lists and URL patterns, not from reading each page. Add a rival under "
              "Competitors to move it out of the other groups.",
}
# The searches a model ran are reported only by these APIs. Scraped surfaces return the finished answer.
SEARCH_REPORTERS = ("openai", "gemini")
DEMAND_MATCH = 0.70
DEMAND_STEPS = (50, 200, 1000, 10000)   # monthly searches at which the score moves from 1 up to 5


def _host(value: str) -> str:
    return (value or "").lower().strip().rstrip(".").removeprefix("www.")


def _within(host: str, hosts: set[str]) -> bool:
    """Whether the host or one of its parent domains is in the set. A bare suffix such as "com" never matches."""
    parts = host.split(".")
    return any(".".join(parts[i:]) in hosts for i in range(len(parts) - 1))


def source_type(host: str, urls: list[str], own: set[str], rivals: set[str], listings: set[str]) -> str:
    h = _host(host)
    first = h.split(".")[0]
    if _within(h, own):
        return "own"
    if _within(h, rivals):
        return "competitor"
    if _within(h, COMMUNITY) or first in COMMUNITY_LABELS:
        return "community"
    # Known sites are settled before the directory catalog, which also lists some publishers and reference sites.
    if _within(h, REFERENCE) or h.endswith(PUBLIC_SUFFIXES):
        return "reference"
    if _within(h, PUBLISHERS):
        return "media"
    if _within(h, REVIEW) or (h not in GENERAL and _within(h, listings)):
        return "review"
    if first in DOCS_LABELS:
        return "reference"
    articles = sum(1 for url in urls if ARTICLE_PATH.search(urlsplit(url).path or ""))
    return "blog" if first in {"blog", "news"} or (urls and articles * 2 >= len(urls)) else "other"


def _site_sets(db: Session, brand: Brand) -> tuple[set[str], set[str], set[str]]:
    own, rivals = set(), set()
    for domain in db.scalars(select(Domain).where(Domain.brand_id == brand.id)).all():
        (own if domain.role == "primary" else rivals).add(_host(domain.hostname))
    for competitor in db.scalars(select(Competitor).where(Competitor.brand_id == brand.id)).all():
        rivals.update(_host(a) for a in competitor.aliases or [] if "." in a and " " not in a and "/" not in a)
    listings = set()
    for url in db.scalars(select(SubmissionTarget.website_url).where(SubmissionTarget.type.in_(LISTING_TYPES),
                                                                     SubmissionTarget.active.is_(True))).all():
        try:
            listings.add(_host(urlsplit(url or "").hostname or ""))
        except ValueError:
            continue
    return own - {""}, rivals - {""} - own, listings - {""}


def sources(db: Session, brand: Brand, run_id: uuid.UUID) -> dict[str, Any]:
    """Cited sites for one run, each with its type and share of all citations."""
    obs = db.scalars(select(AIAnswerObservation).where(AIAnswerObservation.brand_id == brand.id,
                                                       AIAnswerObservation.run_id == run_id)).all()
    counts: dict[str, dict[str, Any]] = {}
    for o in obs:
        for c in o.citations or []:
            d = c.get("domain")
            if not d:
                continue
            entry = counts.setdefault(d, {"domain": d, "citations": 0, "answers": set(), "providers": set(),
                                          "sample_urls": [], "urls": set()})
            entry["citations"] += 1
            entry["answers"].add(str(o.id))
            entry["providers"].add(o.provider_key)
            url = c.get("url")
            if isinstance(url, str) and url.startswith(("https://", "http://")):
                if len(entry["urls"]) < 50:
                    entry["urls"].add(url)
                if len(entry["sample_urls"]) < 3 and url not in entry["sample_urls"]:
                    entry["sample_urls"].append(url)
    own, rivals, listings = _site_sets(db, brand)
    total = sum(v["citations"] for v in counts.values())
    rows, types = [], {key: {"type": key, "label": label, "citations": 0, "domains": 0} for key, label in SOURCE_TYPES.items()}
    for v in counts.values():
        kind = source_type(v["domain"], sorted(v.pop("urls")), own, rivals, listings)
        types[kind]["citations"] += v["citations"]
        types[kind]["domains"] += 1
        rows.append({**v, "answers": len(v["answers"]), "providers": sorted(v["providers"]), "type": kind,
                     "type_label": SOURCE_TYPES[kind], "share": round(v["citations"] / total, 4) if total else 0})
    rows.sort(key=lambda r: (-r["citations"], r["domain"]))
    return {"run_id": str(run_id), "total_answers": len(obs), "total_citations": total, "domains": rows[:100],
            "types": [{**t, "share": round(t["citations"] / total, 4) if total else 0} for t in types.values() if t["domains"]],
            "methodology": SOURCE_NOTES}


def _queries(db: Session, observations: list[AIAnswerObservation], limit: int = 300) -> dict[uuid.UUID, list[str]]:
    """Searches per answer. Answers stored before the column existed are read from the saved provider response."""
    out = {o.id: list(o.search_queries) for o in observations if o.search_queries is not None}
    old = [o for o in observations if o.search_queries is None and o.grounded and o.artifact_id
           and o.provider_key in SEARCH_REPORTERS][:limit]
    if old:
        paths = dict(db.execute(select(RawArtifact.id, RawArtifact.storage_path)
                                .where(RawArtifact.id.in_([o.artifact_id for o in old]))).all())
        for o in old:
            try:
                out[o.id] = search_queries_of(o.provider_key, json.loads(read_artifact(paths[o.artifact_id])))
            except (KeyError, OSError, ValueError) as exc:
                log.warning("fanout.unreadable", observation=str(o.id), error=str(exc)[:200])
    return out


def fanouts(db: Session, brand: Brand, run_id: uuid.UUID) -> dict[str, Any]:
    """The web searches assistants ran for this run's prompts, most frequent first."""
    obs = db.scalars(select(AIAnswerObservation).where(
        AIAnswerObservation.brand_id == brand.id, AIAnswerObservation.run_id == run_id,
        AIAnswerObservation.error.is_(None))).all()
    per_answer = _queries(db, obs)
    prompts = dict(db.execute(select(PromptDefinition.id, PromptDefinition.text)
                              .where(PromptDefinition.brand_id == brand.id)).all())
    tracked = {t.lower() for t in db.scalars(select(Keyword.text).where(Keyword.brand_id == brand.id)).all()}
    rows: dict[str, dict[str, Any]] = {}
    for o in obs:
        for query in per_answer.get(o.id) or []:
            row = rows.setdefault(query.lower(), {"query": query, "answers": 0, "prompts": {}, "providers": set(),
                                                  "brand_mentioned": 0, "own_domain_cited": 0})
            row["answers"] += 1
            row["prompts"].setdefault(str(o.prompt_id), prompts.get(o.prompt_id, ""))
            row["providers"].add(o.provider_key)
            row["brand_mentioned"] += bool(o.brand_mentioned)
            row["own_domain_cited"] += bool(o.own_domain_cited)
    ordered = sorted(rows.values(), key=lambda r: (-r["answers"], r["query"].lower()))[:200]
    return {
        "run_id": str(run_id), "answers": len(obs),
        "answers_with_searches": sum(1 for o in obs if per_answer.get(o.id)),
        "reporting_answers": sum(1 for o in obs if o.provider_key in SEARCH_REPORTERS and o.grounded),
        "queries": [{**r, "providers": sorted(r["providers"]), "tracked": r["query"].lower() in tracked,
                     "prompts": [{"id": k, "text": v} for k, v in list(r["prompts"].items())[:5]],
                     "prompt_count": len(r["prompts"])} for r in ordered],
        "methodology": {
            "what": "Before answering, an assistant with web search turns your prompt into one or more searches. "
                    "Pages that rank for those searches are the ones it reads and cites.",
            "coverage": "Only OpenAI web search and Gemini Google Search report the searches they ran. Google AI "
                        "Overview, AI Mode, the Gemini app and Copilot return the finished answer only.",
        },
    }


def is_branded(text: str, brand: Brand) -> bool:
    """Whether a prompt names the brand. A branded prompt measures reputation, a non-branded one measures discovery."""
    pattern = _pattern([brand.brand_name or "", *(brand.brand_aliases or [])])
    return bool(pattern and pattern.search(text or ""))


def demand_score(volume: int) -> int:
    return 1 + sum(volume >= step for step in DEMAND_STEPS)


def _volumes(db: Session, brand_id: uuid.UUID) -> dict[str, int]:
    """Monthly searches per keyword text, from tracked keywords and from keywords any tracked site ranks for."""
    ranked = db.execute(select(func.lower(RankedKeyword.keyword), func.max(RankedKeyword.search_volume).label("volume"))
                        .where(RankedKeyword.brand_id == brand_id, RankedKeyword.search_volume.isnot(None))
                        .group_by(func.lower(RankedKeyword.keyword)).order_by(desc("volume")).limit(3000)).all()
    out = {text: int(volume) for text, volume in ranked}
    seen: set[str] = set()
    for text, volume in db.execute(select(func.lower(Keyword.text), KeywordMetric.search_volume)
                                   .join(KeywordMetric, KeywordMetric.keyword_id == Keyword.id)
                                   .where(Keyword.brand_id == brand_id, KeywordMetric.search_volume.isnot(None))
                                   .order_by(desc(KeywordMetric.observed_on), desc(KeywordMetric.collected_at))).all():
        if text not in seen:      # the newest reading for a tracked keyword wins over a ranked-keyword figure
            seen.add(text)
            out[text] = int(volume)
    return out


def demand(db: Session, brand: Brand, prompts: list[PromptDefinition]) -> dict[uuid.UUID, dict[str, Any]]:
    """A 1 to 5 demand estimate per prompt, from the search volume of the closest keyword. Missing when none is close."""
    volumes = _volumes(db, brand.id)
    if not prompts or not volumes:
        return {}
    keys = list(volumes)
    vectors = embeddings.embed_local([p.text for p in prompts] + keys)
    if vectors is None:
        return {}
    import numpy as np
    matrix = np.asarray(vectors, dtype=float)
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True) + 1e-9
    scores = matrix[:len(prompts)] @ matrix[len(prompts):].T
    out = {}
    for i, prompt in enumerate(prompts):
        best = int(scores[i].argmax())
        if scores[i][best] >= DEMAND_MATCH:
            volume = volumes[keys[best]]
            out[prompt.id] = {"score": demand_score(volume), "volume": volume, "keyword": keys[best]}
    return out
