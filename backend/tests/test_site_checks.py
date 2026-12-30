import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.api.routes.plan import _out
from app.core.db import get_engine, session_scope
from app.intelligence import playbook
from app.models import ActionRecord, Base, Brand, CollectionJob, CrawlRun, Domain, PlanItem
from app.services import site_checks
from app.services.page_signals import extract_signals
from app.services.plan_verification import verify_plan_completions


BASE = "https://site.test/"
ROBOTS = {"checked": True, "sitemaps": [BASE + "sitemap.xml"]}
NS = "http://www.sitemaps.org/schemas/sitemap/0.9"


def test_headers_require_complete_positive_report():
    rows = [dict(header=h, ok="2", notice="0", warning="0", critical="0") for h in (
        "Strict-Transport-Security", "Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options",
        "Referrer-Policy", "Permissions-Policy")]
    rows[2].update(ok="0", notice="2")  # SiteOne gives SAMEORIGIN an informational notice.
    assert site_checks.security_headers(rows, 2) == {"status": "passed", "pages": 2}
    for partial in [[], rows[1:], [{}]]:
        assert site_checks.security_headers(partial, 2)["status"] == "unknown"
    assert site_checks.security_headers(rows, 3)["status"] == "unknown"
    for field in ("warning", "critical"):
        assert site_checks.security_headers([*rows, dict(rows[0], **{field: 1})], 2)["status"] == "failed"


def xml(*paths):
    entries = "".join(f"<url><loc>{BASE}{path}</loc></url>" for path in paths)
    return f'<urlset xmlns="{NS}">{entries}</urlset>'.encode()


def page(path):
    return SimpleNamespace(url=BASE + path, content_type="html", status_code=200, robots_index=True,
                           denied_by_robots_txt=False, canonical=BASE + path)


def test_discovery_requires_reachable_indexable_pages_and_a_real_sitemap(monkeypatch):
    pages = [page(""), page("docs"), page("help")]
    links = {BASE: set(), BASE + "docs": {BASE + "help"}}
    extract_signals('<a href="/docs#more">Docs</a><a href="https://other.test/">Elsewhere</a>', BASE, links=links[BASE])
    assert links[BASE] == {BASE + "docs"}
    documents = {BASE + "sitemap.xml": xml("", "docs", "help")}
    def fetch(url, **kwargs):
        assert kwargs["max_redirects"] == 0 and kwargs["max_bytes"] <= 2_000_000
        return SimpleNamespace(status_code=200, content=documents[url])
    monkeypatch.setattr(site_checks, "safe_get", fetch)
    check = lambda: site_checks.discovery(BASE, ROBOTS, pages, links)
    assert check() == {"status": "passed", "pages": 3}
    assert site_checks.discovery(BASE, ROBOTS, pages, {BASE: set()})["status"] == "unknown"
    for key, value in [("robots_index", False), ("denied_by_robots_txt", True), ("canonical", BASE),
                       ("status_code", 301), ("robots_index", None)]:
        pages[1] = page("docs")
        setattr(pages[1], key, value)
        assert check()["status"] != "passed"
    pages[1] = page("docs")
    for bad in (xml(""), xml("", "docs", "help", "help"), xml("", "docs", "help", "missing"),
                b"<html>oops</html>", b"<urlset", b"<!DOCTYPE x>" + xml("", "docs", "help")):
        documents[BASE + "sitemap.xml"] = bad
        assert check()["status"] != "passed"
    documents[BASE + "sitemap.xml"] = f'<sitemapindex xmlns="{NS}"><sitemap><loc>{BASE}child.xml</loc></sitemap></sitemapindex>'.encode()
    documents[BASE + "child.xml"] = xml("", "docs", "help")
    assert check()["status"] == "passed"
    documents[BASE + "child.xml"] = documents[BASE + "sitemap.xml"]
    assert check()["status"] == "unknown"


def test_missing_or_untrusted_sitemaps_cannot_pass(monkeypatch):
    calls = []
    monkeypatch.setattr(site_checks, "safe_get", lambda url, **kwargs: calls.append(url))
    for robots in ({}, {"checked": True, "sitemaps": []}, {"checked": True, "sitemaps": ["https://other.test/map"]}):
        assert site_checks.discovery(BASE, robots, [page("")], {BASE: set()})["status"] != "passed"
    assert not calls


@pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="requires test PostgreSQL")
def test_audit_verifies_both_tasks_and_survives_plan_regeneration():
    Base.metadata.create_all(get_engine())
    now = datetime.now(UTC)
    with session_scope() as db:
        brand = Brand(name="Test", brand_name="Test", slug=str(uuid4()))
        db.add(brand)
        db.flush()
        domain = Domain(brand_id=brand.id, hostname="site.test", base_url=BASE)
        job = CollectionJob(brand_id=brand.id, task_type="crawl_domain", status="running")
        db.add_all([domain, job])
        db.flush()
        def task(key, source, status):
            return PlanItem(brand_id=brand.id, key=key, section=key.split(":")[0], category="website", title=key,
                            source=source, why="Test", status=status, note="Keep", last_seen_at=now - timedelta(days=1))
        headers = task(f"fix:{domain.id}:security_header", "crawl:security_header", "in_progress")
        discovery = task("strategy:discovery", "strategy", "todo")
        discovery.target_keywords = ["topic"]
        passed = {"status": "passed", "pages": 2}
        run = CrawlRun(brand_id=brand.id, domain_id=domain.id, job_id=job.id, provider_key="siteone",
                       html_pages=2, finished_at=now, stats={"security_headers": passed, "discovery": passed})
        db.add_all([headers, discovery, run])
        db.commit()
        for item in (headers, discovery):
            assert _out(item)["verification_source"] == "Website audit" and _out(item)["result_mode"] == "auto"
            assert not playbook.recheck_item(db, brand, item)["verified"]  # job still running
        playbook.stage_journey_coverage(db, domain, run)
        assert headers.status == discovery.status == "done"
        db.rollback()
        assert headers.status == "in_progress" and discovery.status == "todo"
        job.status = "succeeded"
        db.flush()
        assert playbook.recheck_item(db, brand, headers)["verified"]
        assert playbook.recheck_item(db, brand, discovery)["verified"]
        db.commit()
        playbook.sync_plan(db, brand)
        assert not verify_plan_completions(db, brand.id, [headers, discovery])
        for item in (headers, discovery):
            assert item.status == "done" and item.note == "Keep"
            assert [e["record_id"] for e in item.history if e.get("verified")] == [str(run.id)]
        actions = db.scalars(select(ActionRecord).where(ActionRecord.plan_item_id == discovery.id)).all()
        assert len(actions) == 1 and actions[0].status == "done"
        run.finished_at = datetime.now(UTC) + timedelta(minutes=1)
        run.stats = {"discovery": {"status": "failed"}, "security_headers": {"status": "unknown"}}
        db.flush()
        playbook.stage_journey_coverage(db, domain, run)
        assert discovery.status == "todo" and headers.status == "done"
        headers.status, headers.resolved_at = "skipped", None
        discovery.origin = "ai"
        run.stats = {"security_headers": passed, "discovery": passed}
        db.flush()
        playbook.stage_journey_coverage(db, domain, run)
        assert headers.status == "skipped" and discovery.status == "todo"


def test_analytics_tag_loaded_by_a_first_party_script_is_recognised():
    page = "<html><head><script defer src='/static/site-analytics.js' data-stream='G-AB12CD34EF'></script></head><body>{}</body></html>"
    assert extract_signals(page.format("Hello"), "https://example.com/")["analytics"] == ["google_analytics"]
    for other in ("<div class='g-recaptcha'></div>", "Order G-AB12CD34EF shipped"):
        plain = "<html><head></head><body>" + other + "</body></html>"
        assert extract_signals(plain, "https://example.com/")["analytics"] == []
