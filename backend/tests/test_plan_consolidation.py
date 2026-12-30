import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.routes.plan import _locked_item, get_plan
from app.core.db import get_engine, session_scope
from app.intelligence import playbook
from app.intelligence.plan_catalog import plan_code
from app.models import Base, Brand, CrawlRun, Domain, PageSnapshot, PlanActivity, PlanItem
from app.services.page_signals import has_direct_contact
from app.services.plan_verification import direct_contact_page


@pytest.mark.parametrize("signals,expected", [
    ({"mailto": "mailto:support@site.test?subject=Help"}, True),
    ({"emails": ["hello@site.test"]}, True),
    ({"tel": "tel:+15551234567"}, True),
    ({"chat_link": "https://wa.me/123456789"}, True),
    ({"chat_link": "https://t.me/helpdesk"}, True),
    ({"chat_link": "https://tttt.me/someone"}, False),
    ({"chat_link": "https://blog.example/?to=wa.me/123456789"}, False),
    ({"mailto": "mailto:"}, False),
    ({"checked": False, "tel": "tel:555"}, False),
])
def test_one_valid_contact_method_is_enough(signals, expected):
    assert has_direct_contact({"checked": True, **signals}) is expected


def task(brand, key, source, **kwargs):
    return PlanItem(brand_id=brand.id, key=key, source=source, category="business",
                    section="business" if key.startswith("business:") else "fix",
                    title="Old title", why="Old description", **kwargs)


@pytest.fixture
def site():
    if os.environ.get("RUN_DB_TESTS") != "1":
        pytest.skip("requires test PostgreSQL")
    Base.metadata.create_all(get_engine())
    with session_scope() as db:
        brand = Brand(name="Contact", brand_name="Contact", slug=str(uuid4()))
        db.add(brand)
        db.flush()
        domain = Domain(brand_id=brand.id, hostname="site.test", base_url="https://site.test")
        db.add(domain)
        db.flush()
        run = CrawlRun(brand_id=brand.id, domain_id=domain.id, provider_key="siteone", html_pages=2,
                       finished_at=datetime.now(UTC) - timedelta(days=1))
        db.add(run)
        db.flush()
        for path in ("/", "/contact"):
            db.add(PageSnapshot(brand_id=brand.id, domain_id=domain.id, crawl_run_id=run.id,
                                url=domain.base_url + path, path=path, status_code=200, content_type="html",
                                signals={"checked": True, "emails": ["hello@site.test"] if path == "/contact" else []}))
        db.flush()
        yield db, brand, domain, run


def test_consolidation_preserves_manual_review_and_redirects_old_links(site):
    db, brand, domain, run = site
    journey = task(brand, playbook.JOURNEY_KEY, "business:loop", status="done", note="Reviewed",
                   suggestions={"completed_checks": ["offer"]})
    gaps = task(brand, "business:journey_gaps", "business:gaps", note="Keep this")
    contact = task(brand, f"fix:{domain.id}:contact_channel", "signal:contact")
    chat = task(brand, f"fix:{domain.id}:whatsapp", "signal:whatsapp", status="skipped")
    db.add_all([journey, gaps, contact, chat])
    db.flush()
    for _ in range(2):
        playbook.consolidate_plan_items(db, brand)
    plan = get_plan(brand=brand, db=db)
    assert plan["merged_items"] == {str(gaps.id): str(journey.id), str(chat.id): str(contact.id)}
    assert plan["summary"]["total"] == 2
    assert journey.status == "done" and journey.note == "Reviewed" and gaps.note == "Keep this"
    assert journey.suggestions["completed_checks"] == ["offer"] and journey.suggestions["coverage"]
    assert contact.status == "done" and "/contact" in contact.history[-1]["evidence"]
    assert contact.history[-1]["record_id"] == str(run.id)
    assert sorted(db.scalars(select(PlanActivity.event).where(PlanActivity.brand_id == brand.id))) == [
        "auto_resolved", "merged", "merged"]
    assert plan_code(gaps.key) == 204 and plan_code(chat.key) == 206
    with pytest.raises(HTTPException) as error:
        _locked_item(db, brand.id, gaps.id)
    assert error.value.status_code == 409


def test_lone_legacy_tasks_keep_their_ids_and_decisions(site):
    db, brand, domain, run = site
    chat = task(brand, f"fix:{domain.id}:whatsapp", "signal:whatsapp", status="done", note="Verified")
    gaps = task(brand, "business:journey_gaps", "business:gaps", status="skipped")
    db.add_all([chat, gaps])
    db.flush()
    old_ids = {chat.id, gaps.id}
    playbook.consolidate_plan_items(db, brand)
    assert {chat.id, gaps.id} == old_ids
    assert plan_code(chat.key) == 205 and chat.status == "done" and chat.note == "Verified"
    assert plan_code(gaps.key) == 203 and gaps.status == "skipped"
    assert chat.source == "signal:contact" and "WhatsApp" not in chat.title


def test_new_plans_and_fresh_audit_use_the_same_evidence(site):
    db, brand, domain, run = site
    page = direct_contact_page(db, domain, run)
    assert page.path == "/contact"
    assert not {205, 206} & {plan_code(d.key) for d in playbook.fix_items(db, brand)}
    codes = {plan_code(d.key) for d in playbook.business_items(db, brand)}
    assert 203 in codes and 204 not in codes
    page.url = "https://other.test/contact"
    db.flush()
    assert direct_contact_page(db, domain, run) is None
    page.url = "https://site.test/contact"
    page.status_code = 404
    db.flush()
    drafts = [d for d in playbook.fix_items(db, brand) if plan_code(d.key) in (205, 206)]
    assert [plan_code(d.key) for d in drafts] == [205]
    contact = task(brand, drafts[0].key, drafts[0].source, last_seen_at=run.finished_at - timedelta(days=1))
    db.add(contact)
    db.commit()
    playbook.stage_journey_coverage(db, domain, run)
    assert contact.status == "todo"
    page.status_code = 200
    db.flush()
    playbook.stage_journey_coverage(db, domain, run)
    assert contact.status == "done"
    db.rollback()
    assert contact.status == "todo"


def test_a_finished_audit_closes_the_tasks_it_confirms(site):
    db, brand, domain, run = site
    home = db.scalar(select(PageSnapshot).where(PageSnapshot.crawl_run_id == run.id, PageSnapshot.path == "/"))
    tracking = task(brand, f"fix:{domain.id}:tracking", "signal:analytics", origin="rule", cadence="once",
                    suggestions={"page": home.url}, last_seen_at=run.finished_at - timedelta(days=1))
    db.add(tracking)
    db.commit()
    # The audit still finds no tag, so the task stays open.
    playbook.stage_journey_coverage(db, domain, run)
    assert tracking.status == "todo"
    home.signals = {**home.signals, "analytics": ["google_analytics"]}
    db.flush()
    playbook.stage_journey_coverage(db, domain, run)
    assert tracking.status == "done" and tracking.resolved_at
    db.rollback()


def test_a_conversion_confirmed_in_realtime_stays_closed_until_daily_reports_arrive(site):
    from datetime import date

    from app.models import AnalyticsEvent
    from app.services.plan_verification import confirm_conversion_event

    db, brand, domain, run = site
    db.add(AnalyticsEvent(brand_id=brand.id, domain_id=domain.id, provider_key="google_analytics_4",
                          date=date.today() - timedelta(days=2), landing_page="https://site.test/", sessions=60))
    db.flush()
    key = f"fix:{domain.id}:no_conversion_event"
    draft = next(d for d in playbook.fix_items(db, brand) if d.key == key)
    item = task(brand, key, draft.source, origin="rule", cadence="once")
    db.add(item)
    db.flush()
    confirm_conversion_event(db, item, "sign_up", 1.0, datetime.now(UTC))
    db.flush()
    assert item.status == "done" and "1 key event named sign_up" in item.history[-1]["evidence"]
    assert key not in {d.key for d in playbook.fix_items(db, brand)}
    item.resolved_at = datetime.now(UTC) - timedelta(days=playbook.CONVERSION_IMPORT_DAYS + 1)
    db.flush()
    assert key in {d.key for d in playbook.fix_items(db, brand)}
    db.rollback()
