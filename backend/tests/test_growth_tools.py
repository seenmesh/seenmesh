"""Regression tests for brand-scoped marketing tools. No network calls or real providers."""
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.analytics.ga4 import GoogleAnalytics4Adapter
from app.api.deps import Principal, get_principal
from app.api.routes import content, marketing
from app.core.db import get_db, get_engine
from app.core.safe_http import SafeResponse
from app.models import (AIAnswerObservation, AnalyticsEvent, Base, Brand, BrandMention, Competitor,
                        CompetitorObservation, ContentDraft, CrawlRun, Domain, PageSnapshot, Placement,
                        PlanItem, PromptDefinition, SubmissionTarget)
from app.intelligence import playbook
from app.services import content_studio, directory_sources as catalogs, placements as P
from app.services.marketing import Launch, Profile, brief
from app.services.marketing_results import compare_publication
from app.services.usage import BudgetExceeded


@pytest.fixture()
def db():
    if os.environ.get("RUN_DB_TESTS") != "1":
        pytest.skip("requires test PostgreSQL")
    engine = get_engine()
    Base.metadata.create_all(engine)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            with Session(bind=connection, expire_on_commit=False, autoflush=False, join_transaction_mode="create_savepoint") as session:
                yield session
        finally:
            transaction.rollback()


@pytest.fixture()
def site(db):
    brand = Brand(name="Star", brand_name="Star", slug=str(uuid4()), description="A travel planner")
    db.add(brand)
    db.flush()
    domain = Domain(brand_id=brand.id, hostname="star.test", base_url="https://star.test")
    db.add(domain)
    db.commit()
    return brand, domain


def form(**changed):
    return P.PlacementIn.model_validate({"site_url": "https://directory.test", "name": "Directory", "kind": "listing",
                                         "status": "submitted", "public_url": "https://directory.test/products/star"} | changed)


def page(html, path="/products/star", status=200):
    url = "https://directory.test" + path
    return SafeResponse(url, url, status, {"content-type": "text/html; charset=utf-8"}, html.encode())


HTML = '<title>Star - Reviews</title><a rel="ugc nofollow" href="https://www.star.test/pricing">Visit</a>'


def test_separate_product_identity_from_direct_link_and_owner_claim():
    brand = SimpleNamespace(brand_name="Star", brand_aliases=["Star Planner"])
    check = lambda response: P.inspect_page(form(), brand, "star.test", response)
    found = check(page(HTML))
    assert found["profile"] and found["linked"] and found["link"]["rel"] == ["nofollow", "ugc"]
    assert not check(page(HTML, "/categories/software"))["profile"]
    assert not check(page(HTML.replace("Star", "Starship")))["profile"]
    assert not check(page(HTML.replace("star.test", "star.test.attacker.org")))["linked"]
    assert not check(page("<h1>Star</h1>"))["profile"]
    text = check(page("<h1>Star</h1><p>Website · star.test</p>"))
    assert text["profile"] and not text["linked"]
    assert not check(page("<h1>Star</h1><script>star.test</script>"))["profile"]
    for refused in (page(HTML, status=403), page("", status=429), page("<title>Just a moment...</title>", status=503)):
        assert check(refused) == {"status": "blocked", "reason": "This site blocks automated checks. Confirm the profile yourself."}
    assert check(page(HTML, status=500))["status"] == check(page("Maintenance", status=503))["status"] == "unknown"
    assert check(page("", status=404))["status"] == "missing"
    assert "link" in P.inspect_page(form(kind="outreach"), brand, "star.test", page("", status=403))["reason"]
    assert P.inspect_page(form(kind="outreach"), brand, "star.test", page(HTML.replace("Star", "Other")))["linked"]


def test_untrusted_publication_urls_and_impossible_states():
    for link in ["javascript:alert(1)", "http://localhost/x", "https://name:p@domain.test", "https://one.test\\@two.test"]:
        with pytest.raises(ValueError):
            content.DraftUpdate(published_url=link)
    with pytest.raises(ValidationError):
        form(public_url="https://directory.test.example.org/x")
    with pytest.raises(ValidationError):
        form(monitor=True, status="skipped")
    with pytest.raises(ValidationError):
        form(public_url=None, status="published")
    with pytest.raises(ValidationError):
        Profile(conversion_event="purchase/test")
    with pytest.raises(ValidationError):
        Profile(proof_urls="https://proof.test\nhttp://127.0.0.1")
    assert P.placement_key("listing", "https://www.directory.test/submit") == P.placement_key("listing", "https://directory.test")
    assert P.placement_key("listing", "https://github.com/org/a") != P.placement_key("listing", "https://github.com/org/b")


def test_tracker_is_untrusted_and_review_is_path_specific():
    rows = list(catalogs.supplemental("""Directory,Tier,URL,Category
Fazier,1,https://fazier.com/submit,Launch
Fazier Other,1,https://www.fazier.com,Launch
Micro,1,https://microlaunch.net/submit,Launch
New,2,https://firsto.co/new-path,Other
Unquoted, comma,1,https://mistake.test,Launch
Private,1,http://localhost/x,Launch
Ignored,7,https://grabon.in/,App
"""))
    assert len(rows) == 3
    assert rows[0]["pricing"] == "conditional" and "link" in rows[0]["pricing_note"]
    assert rows[1]["submission_url"].endswith("/premium")
    assert rows[2]["route"] == "research" and not rows[2]["submission_url"]


def test_review_only_changes_unique_text_and_does_not_trust_model():
    source = "Hello and hello. Try our new product. Buy. Buy."
    good = {"original": "Try our new product.", "replacement": "Try Star.", "reason": "Name the product."}
    changes = [good, good | {"original": "new product"}, good | {"original": "unseen text"},
               good | {"original": "Buy."}, 12, good | {"reason": []}]
    assert content_studio.actionable_edits(source, changes) == [good]
    assert content_studio.actionable_edits(source, "invalid") == []
    ctx = {"approved_profile": {"audience": "Travel planners"}, "source_text": source}
    for kind in ("page_copy", "copy_review", "lead_magnet"):
        messages = content_studio._prompt(kind, "landing_page", "Improve headings", ctx, None)
        assert source in messages[1]["content"] and "Travel planners" in messages[1]["content"]
        assert source not in messages[0]["content"]


def test_ga4_test_is_read_only_and_does_not_invent_zeros(monkeypatch):
    post = Mock()
    monkeypatch.setattr("app.adapters.analytics.ga4.httpx.post", post)
    client = Mock()
    post.return_value.status_code = 200
    post.return_value.json.return_value = {}
    report = GoogleAnalytics4Adapter.realtime_event(client, "properties/42", "sign_up")
    assert report["events"] is None and report["key_events"] is None
    assert post.call_args.args[0].endswith("/properties/42:runRealtimeReport")
    assert post.call_args.kwargs["json"]["dimensionFilter"]["filter"]["stringFilter"]["value"] == "sign_up"
    post.return_value.json.return_value = {"rows": [{"metricValues": [{"value": "3"}, {"value": "0"}]}]}
    report = GoogleAnalytics4Adapter.realtime_event(client, "42", "sign_up")
    assert report["events"] == 3 and report["key_events"] == 0


def test_directory_snapshot_protects_other_feeds_and_retires_safely(db):
    source = "fixture-" + str(uuid4())[:8]
    rows = [{"slug": source + str(i), "name": str(i), "website_url": f"https://listing{i}.test"} for i in range(10)]
    assert catalogs.apply_snapshot(db, source, rows) == 10
    record = db.scalar(select(SubmissionTarget).where(SubmissionTarget.slug == rows[0]["slug"]))
    record.embedding = [0.1]
    db.commit()
    with pytest.raises(ValueError):
        catalogs.apply_snapshot(db, source, rows[:1])
    assert catalogs.apply_snapshot(db, source, [rows[0] | {"name": "Changed"}, *rows[1:-1]]) == 9
    db.refresh(record)
    assert record.embedding is None and record.name == "Changed"
    assert db.scalar(select(SubmissionTarget.active).where(SubmissionTarget.slug == rows[-1]["slug"])) is False
    catalogs.apply_snapshot(db, "another-source", [rows[0]])
    db.refresh(record)
    assert record.name == "Changed"


def test_brand_boundaries_profile_approval_and_launch(db, site, monkeypatch):
    brand, domain = site
    now = datetime.now(UTC)
    run = CrawlRun(brand_id=brand.id, domain_id=domain.id, provider_key="siteone", finished_at=now)
    db.add(run)
    db.flush()
    db.add(PageSnapshot(brand_id=brand.id, domain_id=domain.id, crawl_run_id=run.id, url=domain.base_url,
                        path="/", h1="Start a trip", status_code=200, meta_description="Plan travel"))
    db.commit()
    draft = marketing.profile(brand, db)
    assert draft["suggestions"] == {"markets": "US", "tagline": "Start a trip", "benefits": "Plan travel"}
    # An unapproved kit quotes the owner's homepage before the short description in Brand settings.
    assert draft["kit"]["Tagline"] == "Start a trip" and draft["kit"]["Short description"] == "Plan travel"
    assert draft["kit_source"] == "website"
    assert not brief(brand)
    assert "setup:marketing_profile" in {d.key for d in playbook.setup_items(db, brand)}
    task = PlanItem(brand_id=brand.id, key="setup:marketing_profile", title="Complete your marketing profile", why="Facts",
                    category="setup", section="setup", source="playbook", seq=108)
    db.add(task)
    db.commit()
    app = FastAPI()
    app.include_router(marketing.router)
    app.include_router(content.router)
    app.dependency_overrides[get_db] = lambda: db
    p = Principal(user=SimpleNamespace(id=uuid4(), email="owner@example.test", is_admin=False))
    app.dependency_overrides[get_principal] = lambda: p
    base = f"/brands/{brand.id}/marketing"
    body = {"audience": "Teams", "conversion_event": "sign_up", "tagline": "Plan trips"}
    with TestClient(app) as client:
        monkeypatch.setattr("app.api.deps.member_role", lambda *_: "viewer")
        assert client.get(base + "/profile").status_code == 200
        assert client.put(base + "/profile", json=body).status_code == 403
        assert client.put(base + "/placements", json=form().model_dump(mode="json")).status_code == 403
        assert client.post(base + "/event").status_code == 403
        monkeypatch.setattr("app.api.deps.member_role", lambda *_: "editor")
        assert client.put(base + "/profile", json=body).status_code == 403
        assert task.status == "todo"
        assert client.get(base + "/launch").json() is None
        schedule = client.put(base + "/launch", json={"name": "Release", "day": "2027-01-15"}).json()
        assert schedule["steps"][0]["due"] == "2027-01-01"
        assert client.get(base + "/results").json()["publications"][0]["id"] == "launch"
        assert client.delete(base + "/launch").status_code == 204
        monkeypatch.setattr("app.api.deps.member_role", lambda *_: "owner")
        response = client.put(base + "/profile", json=body)
        assert response.json()["kit"]["Tagline"] == "Plan trips" and response.json()["kit_source"] == "profile"
        assert brief(brand) == {"audience": "Teams", "tagline": "Plan trips"}
        assert task.status == "done" and task.history[-1]["evidence"] == "The marketing profile was approved."
        assert "setup:marketing_profile" not in {d.key for d in playbook.setup_items(db, brand)}
        assert client.post(base + "/event").status_code == 422
        assert client.get(base + "/results").json()["conversions"] is None
        assert client.get(base + "/research").json() == {"groups": [], "questions": []}
        assert client.get(base + "/placements").json()["placements"] == []
        assert client.get(base + "/competitors").json() == []


def test_verified_links_are_brand_local_and_monitors_are_optional(db, site, monkeypatch):
    brand, domain = site
    other = Brand(name="Other", brand_name="Other", slug=str(uuid4()))
    db.add(other)
    db.commit()
    row = P.save_placement(db, brand, form(), "owner")
    assert P.save_placement(db, brand, form(claimed=True), "owner").id == row.id
    with pytest.raises(P.DuplicatePlacement):
        P.save_placement(db, brand, form(), "owner", create_only=True)
    assert not P.verified_listing_hosts(db, brand, domain.hostname)
    assert not P.placements(db, other)
    with pytest.raises(HTTPException) as err:
        marketing._placement(db, other, row.id)
    assert err.value.status_code == 404
    fetch = Mock(return_value=page(HTML))
    monkeypatch.setattr(P, "safe_get", fetch)
    assert P.scheduled_checks(db, brand.id, uuid4()) == 0
    assert not fetch.called
    P.save_placement(db, brand, form(monitor=True), "owner")
    assert P.scheduled_checks(db, brand.id, uuid4()) == 1
    assert P.scheduled_checks(db, brand.id, uuid4()) == 0
    assert row.status == "published" and not row.claimed and row.published_on is None
    assert P.verified_listing_hosts(db, brand, domain.hostname) == {"directory.test"}
    assert not P.verified_listing_hosts(db, other, domain.hostname)
    brand.brand_name = "Renamed"
    assert not P.verified_listing_hosts(db, brand, domain.hostname)
    P.save_placement(db, brand, form(public_url="https://directory.test/products/new"), "owner")
    assert not row.evidence and not row.checked_at
    monkeypatch.setattr(P, "reserve", Mock(side_effect=BudgetExceeded("no credits")))
    with pytest.raises(BudgetExceeded):
        P.check_placement(db, brand, row, domain.hostname, "owner")
    assert fetch.call_count == 1


def test_research_sources_and_comparison_context(db, site):
    brand, domain = site
    competitor = Competitor(brand_id=brand.id, name="Orbit")
    db.add(competitor)
    db.flush()
    for n in range(3):
        db.add(BrandMention(brand_id=brand.id, provider_key="example", source_id=str(n),
                            source_url="https://news.test/" + str(n % 2), title="How to plan a trip?",
                            entity_type="brand", entity_name="Star", intent="question", topics=["Trips"]))
    db.add(CompetitorObservation(brand_id=brand.id, competitor_id=competitor.id, url="https://orbit.test/pricing",
                                 status_code=200, changed=True, diff_summary={"added": ["Travel planner"], "prices_added": ["$20"]}))
    db.commit()
    for n in range(3):
        db.add(BrandMention(brand_id=brand.id, provider_key="example", source_id="rival" + str(n), competitor_id=competitor.id,
                            source_url="https://forum.test/" + str(n), title="Orbit is too expensive",
                            entity_type="competitor", entity_name="Orbit", intent="complaint", topics=["Pricing"]))
    db.add(BrandMention(brand_id=brand.id, provider_key="example", source_id="noise", title="Orbit launch", is_relevant=False,
                        entity_type="competitor", entity_name="Orbit", topics=["News"]))
    rival = Domain(brand_id=brand.id, competitor_id=competitor.id, role="competitor", hostname="www.orbit.test", base_url="https://orbit.test")
    prompt = PromptDefinition(brand_id=brand.id, text="Best planner")
    db.add_all([rival, prompt])
    db.flush()
    db.add(AIAnswerObservation(brand_id=brand.id, prompt_id=prompt.id, run_id=uuid4(), observed_at=datetime.now(UTC),
        provider_key="example", model="a", language="en", country="US", answer_text="A", brand_mentioned=False,
        own_domain_cited=False, citations=[
            {"url": "https://orbit.test/pricing"}, {"url": "https://blog.orbit.test/post"}, {"url": "https://news.test/review"},
            {"url": "https://star.test/"}, {"url": "https://notorbit.test/list"}]))
    db.commit()
    groups = marketing.research(brand, db)["groups"]
    assert [(g["about"], g["topic"], g["intent"], g["count"]) for g in groups] == [
        ("brand", "Trips", "question", 2), ("competitors", "Pricing", "complaint", 3)]
    assert groups[1]["examples"][0]["entity"] == "Orbit" and groups[0]["examples"][0]["entity"] == "Star"
    # A competitor's own website is never a link prospect.
    assert sorted(lead["name"] for lead in marketing.placements(brand, db)["opportunities"]) == ["news.test", "notorbit.test"]
    topic = "Star vs Orbit"
    page = {"title": topic, "outline": ["Pricing", "Who each tool helps"], "url_suggestion": "/compare/orbit"}
    context = content_studio.topic_context(db, brand, topic, PlanItem(suggestions={"pages_to_write": [page]}))["context"]
    assert context["outline"] == page["outline"] and context["comparison"]["path"] == "/compare/orbit"
    assert context["comparison"]["observations"][0]["prices_added"] == ["$20"]
    assert "comparison" not in content_studio.topic_context(db, brand, "Unrelated", None)["context"]


def test_referral_measurement_matches_cohorts_and_distinguishes_unknown_from_zero(db, site):
    brand, domain = site
    day = datetime.now(UTC).date() - timedelta(days=15)
    placement = P.save_placement(db, brand, form(status="published", published_on=day), "owner")
    prompt = PromptDefinition(brand_id=brand.id, text="Best planner")
    db.add(prompt)
    db.flush()
    for delta, model in ((-1, "a"), (0, "a"), (1, "a"), (2, "b")):
        at = datetime.combine(day + timedelta(days=delta), datetime.min.time(), UTC)
        db.add(AIAnswerObservation(brand_id=brand.id, prompt_id=prompt.id, run_id=uuid4(), observed_at=at, provider_key="example",
                                   model=model, language="en", country="US", answer_text="A", brand_mentioned=delta > 0,
                                   own_domain_cited=delta > 0))
        db.add(AnalyticsEvent(brand_id=brand.id, domain_id=domain.id, provider_key="csv_import",
                              date=at.date(), landing_page="/", source="directory.test" if delta >= 0 else "other.test",
                              sessions=1, conversions=0))
    db.commit()
    report = compare_publication(db, brand, str(placement.id))
    assert report["days"] == 12 and report["before"] is None and report["after"]["sessions"] == 2
    assert report["after"]["conversions"] == 0
    assert report["ai"]["groups"] == 1 and report["ai"]["after"]["samples"] == 1
    assert report["ai"]["after"]["citations"] == 1 and report["ai"]["before"]["citations"] == 0
    assert compare_publication(db, brand, str(uuid4())) is None
    marketing.save_launch(Launch(name="Release", day=day), brand, db)
    assert compare_publication(db, brand, str(placement.id))["overlaps"] == 1
    assert compare_publication(db, brand, "launch")["before"]["sessions"] == 1
    draft = ContentDraft(brand_id=brand.id, title="Page", topic="Trip", kind="article", body="Text", status="published",
                         published_at=datetime.combine(day, datetime.min.time(), UTC), published_url="https://star.test/")
    db.add(draft)
    db.commit()
    assert compare_publication(db, brand, str(draft.id))["after"]["sessions"] == 2


def test_website_drafts_use_checked_content_and_respect_observed_links(db, site):
    brand, domain = site
    run = CrawlRun(brand_id=brand.id, domain_id=domain.id, provider_key="siteone",
                   finished_at=datetime.now(UTC), stats={"discovery": {"status": "unknown"}})
    db.add(run)
    db.flush()
    for path, title, anchors in (("/", "Trip planner", ["/trips"]), ("/trips", "Travel trips", []),
                                  ("/guides", "Travel guides", []), ("/noindex", "Travel secrets", [])):
        db.add(PageSnapshot(brand_id=brand.id, domain_id=domain.id, crawl_run_id=run.id, url=domain.base_url + path,
            content_type="html", status_code=200, path=path, h1=title, robots_index=path != "/noindex",
            signals={"checked": True, "link_paths": anchors, "logo_img": "https://external.test/logo"}))
    db.commit()
    result = marketing.website(brand, db)
    assert [p["kind"] for p in result["pages"]] == ["Organization", "WebSite", "BreadcrumbList", "BreadcrumbList"]
    assert result["discovery"] == "unknown"
    assert result["pages"][0]["jsonld"] == {"@context": "https://schema.org", "@type": "Organization", "name": "Star",
                                             "url": "https://star.test/"}
    assert result["audited"] == 3 and result["pages"][0]["why"] == "No Organization markup detected."
    assert result["pages"][2]["jsonld"]["@type"] == "BreadcrumbList"
    assert {link["shared"][0] for link in result["links"]} == {"travel"}
    assert all(link["from"] != "https://star.test/" for link in result["links"])


def test_listing_decisions_survive_feed_changes_and_legacy_citations(db, site, monkeypatch):
    from app.api.routes.plan import get_plan
    from app.services import destinations
    brand, domain = site
    item = PlanItem(brand_id=brand.id, key="business:listings", title="Claim", why="Reviews",
                    category="business", section="business", source="business:listings", seq=401,
                    suggestions={"listings": [], "already_present": ["g2.com"]})
    db.add(item)
    db.add(SubmissionTarget(name="Test Directory", slug=str(uuid4()), type="directory",
                            website_url="https://g2.com", audience="travel planner", domain_rating=80))
    db.commit()
    monkeypatch.setattr(destinations, "embeddings_available", lambda *_: False)
    suggestions = get_plan(brand, None, db)["business"][0]["suggestions"]
    assert suggestions["already_present"] == []
    assert "g2.com" in {x["domain"] for x in suggestions["listings"]}
    assert destinations.recommend_for_brand(db, brand, q="Test Directory")["destinations"]
    P.save_placement(db, brand, form(site_url="https://g2.com", public_url=None, status="skipped"), "owner")
    recommended = destinations.recommend_for_brand(db, brand, limit=5000)["destinations"]
    assert "Test Directory" not in {d["name"] for d in recommended}
    assert destinations.recommend_for_brand(db, brand, q="Test Directory")["destinations"]
    assert db.scalar(select(Placement).where(Placement.brand_id == brand.id)).status == "skipped"


def test_draft_and_job_mutations_are_limited_to_current_brand(db, site):
    from app.models import CollectionJob
    brand, _ = site
    other = Brand(name="Other", brand_name="Other", slug=str(uuid4()))
    draft = ContentDraft(brand_id=brand.id, kind="copy_review", topic="Homepage", body="Full text",
                         assets={"edits": [{"original": "Full", "replacement": "New", "reason": "Explain"}]})
    job = CollectionJob(brand_id=brand.id, task_type="generate_content", params={"notes": "private"})
    db.add_all([other, draft, job])
    db.commit()
    for fn, record in ((content.writing_progress, job), (content._locked_draft, draft)):
        with pytest.raises(HTTPException) as exc:
            if fn == content.writing_progress:
                fn(record.id, other, db)
            else:
                fn(db, other.id, record.id)
        assert exc.value.status_code == 404
    assert set(content.writing_progress(job.id, brand, db)) == {"status", "error"}
    changed = content.update_draft(draft.id, content.DraftUpdate(body="New text", dismissed_edits=[0, 2, -1]),
                                   brand, db, Principal(is_system=True))
    assert changed["body"] == "New text" and changed["assets"]["dismissed_edits"] == [0]
    assert changed["status"] == "draft"
    published = content.update_draft(draft.id, content.DraftUpdate(status="published",
        published_url="https://star.test/home", published_on="2025-02-01"), brand, db, Principal(is_system=True))
    assert published["published_at"].date().isoformat() == "2025-02-01"


def test_directory_embedding_backfill_never_includes_research(db, monkeypatch):
    from app.services import destinations as d
    source = "fixture-" + str(uuid4())[:8]
    eligible = SubmissionTarget(slug=source, name="Sundial", audience="Travel", type="directory", categories=["Planning"])
    deferred = SubmissionTarget(slug=source + "-2", name="Research only", type="directory", route="research")
    db.add_all([eligible, deferred])
    db.commit()
    captured = []

    def embed(db, texts):
        captured.extend(texts)
        return [[0.2, 0.8] for _ in texts]

    monkeypatch.setattr(d, "embeddings_available", lambda *_: True)
    monkeypatch.setattr(d, "embed_texts", embed)
    assert d.backfill_embeddings(db, limit=10000)["embedded"] > 0
    assert "Sundial Travel Planning" in captured and "Research only" not in captured
    assert eligible.embedding == [0.2, 0.8] and deferred.embedding is None


def test_blocked_sites_accept_a_claimed_published_profile(db, site, monkeypatch):
    brand, domain = site
    notify = Mock()
    monkeypatch.setattr(P, "notify_brand", notify)
    monkeypatch.setattr(P, "safe_get", Mock(return_value=page(HTML)))
    row = P.save_placement(db, brand, form(monitor=True), "owner")
    assert P.check_placement(db, brand, row, domain.hostname, "system", uuid4())["status"] == "verified"
    assert P.placements(db, brand)[0]["confirmed"]
    monkeypatch.setattr(P, "safe_get", Mock(return_value=page("Forbidden", status=403)))
    # A refused request is no evidence of a lost link. The last confirmed result stands and nobody is alerted.
    kept = P.check_placement(db, brand, row, domain.hostname, "system", uuid4())
    assert kept["status"] == "verified" and kept["profile"] and kept["retry"].startswith("This site blocks")
    assert row.status == "published" and not notify.called
    assert P.verified_listing_hosts(db, brand, domain.hostname) == {"directory.test"}
    # A profile that was never read successfully needs the owner's claim.
    P.save_placement(db, brand, form(public_url="https://directory.test/products/moved", monitor=True), "owner")
    assert not row.evidence
    assert P.check_placement(db, brand, row, domain.hostname, "system", uuid4())["status"] == "blocked"
    assert not P.verified_listing_hosts(db, brand, domain.hostname) and not notify.called
    P.save_placement(db, brand, form(public_url="https://directory.test/products/moved", status="published", claimed=True, monitor=True), "owner")
    assert row.evidence["status"] == "blocked"
    assert P.verified_listing_hosts(db, brand, domain.hostname) == {"directory.test"}
    assert P.placements(db, brand)[0]["confirmed"] and not P.placements(db, brand)[0]["evidence"].get("profile")
    submitted = P.save_placement(db, brand, form(status="submitted", claimed=True), "owner")
    assert submitted.id == row.id and not P.verified_listing_hosts(db, brand, domain.hostname)
    outreach = P.save_placement(db, brand, P.PlacementIn(kind="outreach", name="Post", site_url="https://blog.test/a",
                                public_url="https://blog.test/a", status="published"), "owner")
    assert P.check_placement(db, brand, outreach, domain.hostname, "owner")["status"] == "blocked"
    assert not P.confirmed(outreach, brand, domain.hostname)
    brand.brand_name = "Renamed"
    P.save_placement(db, brand, form(status="published", claimed=True), "owner")
    assert not P.verified_listing_hosts(db, brand, domain.hostname)


def test_structured_data_drafts_only_add_missing_markup(db, site, monkeypatch):
    brand, domain = site
    run = CrawlRun(brand_id=brand.id, domain_id=domain.id, provider_key="siteone", finished_at=datetime.now(UTC))
    db.add(run)
    db.flush()
    logo = "https://star.test/logo.png"
    for path, title, signals in (
            ("/", "Trip planner", {"checked": True, "jsonld_types": ["FAQPage", "Organization"], "logo_img": logo, "logo_in_schema": True}),
            ("/guides", "Travel guides", {"checked": True, "jsonld_types": ["BreadcrumbList"]}),
            ("/guides/europe/paris-in-spring", "", {"checked": True, "jsonld_types": ["Article"]}),
            ("/pricing", "Pricing", {"checked": True, "unrendered": True}), ("/about", "About", {})):
        db.add(PageSnapshot(brand_id=brand.id, domain_id=domain.id, crawl_run_id=run.id, url=domain.base_url + path,
                            content_type="html", status_code=200, path=path, h1=title, signals=signals))
    db.commit()
    result = marketing.website(brand, db)
    assert result["audited"] == 5 and [(p["kind"], p["url"]) for p in result["pages"]] == [
        ("WebSite", "https://star.test/"), ("BreadcrumbList", "https://star.test/guides/europe/paris-in-spring")]
    crumb = result["pages"][1]
    assert crumb["kind"] == "BreadcrumbList" and crumb["why"] == "No breadcrumb markup detected." and crumb["found"] == ["Article"]
    # /guides/europe was not audited, so the trail does not point at it.
    assert [(c["position"], c["name"], c["item"]) for c in crumb["jsonld"]["itemListElement"]] == [
        (1, "Home", "https://star.test/"), (2, "Travel guides", "https://star.test/guides"),
        (3, "Paris in spring", "https://star.test/guides/europe/paris-in-spring")]
    home = db.scalar(select(PageSnapshot).where(PageSnapshot.crawl_run_id == run.id, PageSnapshot.path == "/"))
    home.signals = home.signals | {"logo_in_schema": False}
    listing = P.save_placement(db, brand, form(status="published", claimed=True), "owner")
    monkeypatch.setattr(P, "safe_get", Mock(return_value=page("", status=403)))
    P.check_placement(db, brand, listing, domain.hostname, "owner")
    db.commit()
    first = marketing.website(brand, db)["pages"][0]
    # An owner-confirmed profile on a blocking site clears the task but is never published as sameAs.
    assert P.confirmed(listing, brand, domain.hostname) and first["why"] == "Adds your logo."
    assert first["jsonld"]["logo"] == logo and "sameAs" not in first["jsonld"]
    monkeypatch.setattr(P, "safe_get", Mock(return_value=page(HTML)))
    P.check_placement(db, brand, listing, domain.hostname, "owner")
    home.signals = home.signals | {"logo_in_schema": True}
    db.commit()
    first = marketing.website(brand, db)["pages"][0]
    assert first["why"] == "Adds your verified profile links." and first["jsonld"]["sameAs"] == ["https://directory.test/products/star"]
    assert marketing.website(Brand(id=uuid4(), brand_name="None"), db) == {"pages": [], "links": [], "audited": 0, "hubs": 0}


def test_results_list_published_work_that_cannot_be_compared(db, site):
    brand, _ = site
    P.save_placement(db, brand, form(status="published"), "owner")
    P.save_placement(db, brand, form(site_url="https://dated.test", public_url="https://dated.test/star", status="published",
                                     published_on=datetime.now(UTC).date()), "owner")
    db.add_all([ContentDraft(brand_id=brand.id, title="No link", topic="Trip", kind="article", body="Text", status="published",
                             published_at=datetime.now(UTC)),
                ContentDraft(brand_id=brand.id, title="Linked", topic="Trip", kind="article", body="Text", status="published",
                             published_at=datetime.now(UTC), published_url="https://star.test/trip"),
                ContentDraft(brand_id=brand.id, title="Unpublished", topic="Trip", kind="article", body="Text")])
    db.commit()
    summary = marketing.results(brand, db)
    assert sorted(summary["undated"], key=lambda r: r["kind"]) == [
        {"name": "No link", "kind": "draft", "missing": "url"}, {"name": "Directory", "kind": "placement", "missing": "date"}]
    assert {p["name"] for p in summary["publications"]} == {"Directory", "Linked"}
