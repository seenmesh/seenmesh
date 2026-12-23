"""Build RSS requests from the current brand and its competitors at collection time."""
from __future__ import annotations

from collections.abc import Iterable
from urllib.parse import urlencode

from app.models import Brand, Competitor


def google_news_terms(brand: Brand, competitors: Iterable[Competitor]) -> list[str]:
    names = [brand.brand_name, *(brand.brand_aliases or [])]
    for competitor in competitors:
        names.extend([competitor.name, *(competitor.aliases or [])])
    terms = {}
    for name in names:
        term = " ".join(name.replace('"', "").split())
        if term:
            terms.setdefault(term.casefold(), term)
    return list(terms.values())


def rss_enabled(brand: Brand) -> bool:
    rss = (brand.settings or {}).get("rss") or {}
    return bool(rss.get("feeds") or rss.get("google_news"))


def brand_feed_urls(brand: Brand, competitors: Iterable[Competitor]) -> list[str]:
    rss = (brand.settings or {}).get("rss") or {}
    urls = list(rss.get("feeds") or [])
    if rss.get("google_news"):
        for term in google_news_terms(brand, competitors):
            urls.append("https://news.google.com/rss/search?" + urlencode({"q": f'"{term}"'}))
    return list(dict.fromkeys(urls))
