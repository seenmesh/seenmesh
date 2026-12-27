"""Positive website-audit evidence for security headers and on-site discovery."""
from __future__ import annotations

from urllib.parse import urlsplit
from xml.etree import ElementTree

from app.core.safe_http import safe_get

_REQUIRED = {"strict-transport-security", "content-security-policy", "x-frame-options",
             "x-content-type-options", "referrer-policy", "permissions-policy"}
_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
_MAX_FILES = 5


def security_headers(rows: list[dict], html_pages: int) -> dict:
    """Use the actual SiteOne table. A missing report or partial check cannot prove a fix."""
    covered = set()
    if not html_pages:
        return {"status": "unknown"}
    for row in rows:
        try:
            if int(row["critical"]) > 0 or int(row["warning"]) > 0:
                return {"status": "failed"}
            if int(row["ok"]) + int(row["notice"]) == html_pages:
                covered.add(str(row.get("header") or row.get("analysisName")).lower())
        except (KeyError, ValueError, TypeError):
            return {"status": "unknown"}
    if not _REQUIRED.issubset(covered):
        return {"status": "unknown"}
    return {"status": "passed", "pages": html_pages}


def _locations(base: str, files: list[str]) -> set[str] | None:
    """Only fetch bounded, same-origin documents advertised by robots.txt or a sitemap index."""
    origin = urlsplit(base)[:2]
    pending = list(dict.fromkeys(files))
    visited, urls = set(), set()
    while pending:
        if len(visited) + len(pending) > _MAX_FILES:
            return None
        url = pending.pop()
        if url in visited or urlsplit(url)[:2] != origin or "#" in url:
            return None
        visited.add(url)
        response = safe_get(url, max_redirects=0, timeout=8, max_bytes=2_000_000)
        if response.status_code != 200:
            return None
        text = response.content.decode("utf-8-sig")
        if "<!DOCTYPE" in text or "\x00" in text:
            return None
        root = ElementTree.fromstring(text)
        index = root.tag == _NS + "sitemapindex"
        if not len(root) or (not index and root.tag != _NS + "urlset"):
            return None
        for node in root:
            if node.tag != _NS + ("sitemap" if index else "url") or len(node.findall(_NS + "loc")) != 1:
                return None
            loc = node.findtext(_NS + "loc").strip()
            if urlsplit(loc)[:2] != origin or "#" in loc or loc in urls:
                return None
            if index:
                pending.append(loc)
            else:
                urls.add(loc)
    return urls


def discovery(base: str, robots: dict, pages, links: dict[str, set[str]]) -> dict:
    """Verify internal reachability and sitemap coverage. Google indexing is a separate measurement."""
    if not robots.get("checked"):
        return {"status": "unknown"}
    if not robots.get("sitemaps"):
        return {"status": "failed"}
    try:
        urls = _locations(base, robots["sitemaps"])
    except Exception:  # Bad XML, blocked hosts or timeouts must not fail a website audit.
        return {"status": "unknown"}
    if not urls:
        return {"status": "unknown"}
    indexable = set()
    home = base.rstrip("/") + "/"
    for page in pages:
        if page.content_type != "html" or page.status_code != 200:
            continue
        if page.robots_index is None or page.denied_by_robots_txt is None:
            return {"status": "unknown"}
        if not page.robots_index or page.denied_by_robots_txt or (page.canonical and page.canonical != page.url):
            if page.url in urls:
                return {"status": "failed"}
            continue
        indexable.add(page.url)
    if home not in indexable or home not in links:
        return {"status": "unknown"}
    if not indexable.issubset(urls):
        return {"status": "failed"}
    # A partial crawl or a sitemap-only URL is insufficient. Follow observed anchors from the homepage.
    reached, pending = set(), [home]
    while pending:
        url = pending.pop()
        if url not in reached:
            reached.add(url)
            pending.extend((links.get(url, set()) & indexable) - reached)
    if reached != urls:
        return {"status": "unknown"}
    return {"status": "passed", "pages": len(urls)}
