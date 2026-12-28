"""Structured data suggestions use only what the website audit stored. Missing facts are listed, never filled in."""
import json
import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.core.db import get_engine
from app.models import Base, Brand, CrawlRun, Domain, PageSnapshot
from app.services.marketing import SCHEMA_LIMIT, question_headings, website_tools

FAQ = ("<h1> Pricing <h2> Plans <h2> FAQ <h3> When am I billed? <h3> Do you offer volume discounts? [#discounts] "
       "<h3> Can I cancel at any time? <h3> When am I billed? <h3> Products")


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


def audit(db, pages):
    """pages: path -> (h1, signals, extra columns). Returns the suggestions by (kind, path)."""
    brand = Brand(name="Star", brand_name="Star", slug=str(uuid4()), description="A travel planner")
    db.add(brand)
    db.flush()
    domain = Domain(brand_id=brand.id, hostname="star.test", base_url="https://star.test")
    db.add(domain)
    db.flush()
    run = CrawlRun(brand_id=brand.id, domain_id=domain.id, provider_key="siteone", finished_at=datetime.now(UTC))
    db.add(run)
    db.flush()
    for path, (h1, signals, extra) in pages.items():
        db.add(PageSnapshot(brand_id=brand.id, domain_id=domain.id, crawl_run_id=run.id, url=domain.base_url + path,
                            content_type="html", status_code=200, path=path, h1=h1, signals=signals, **extra))
    db.commit()
    result = website_tools(db, brand)
    return result, {(p["kind"], p["url"].removeprefix("https://star.test")): p for p in result["pages"]}


def checked(*types):
    return {"checked": True, "jsonld_types": list(types)}


def test_question_headings_ignore_titles_quotes_and_repeats():
    assert question_headings(FAQ) == ["When am I billed?", "Do you offer volume discounts?", "Can I cancel at any time?"]
    quoted = '<h1> Is this a title? <h2> Three questions worth asking <h3> 1. "What does success look like?" <h3> Why?'
    assert question_headings(quoted) == [] and question_headings(None) == []


def test_homepage_gets_website_markup_only_when_missing(db):
    _, found = audit(db, {"/": ("Trip planner", checked("Organization"), {})})
    assert list(found) == [("WebSite", "/")]
    site = found[("WebSite", "/")]
    assert site["jsonld"] == {"@context": "https://schema.org", "@type": "WebSite", "name": "Star", "url": "https://star.test/"}
    assert site["why"] == "No WebSite markup detected." and site["needs"] == [] and site["found"] == ["Organization"]
    _, found = audit(db, {"/": ("Trip planner", checked("Organization", "https://schema.org/WebSite"), {})})
    assert found == {}


def test_articles_get_blog_markup_without_an_invented_date_or_author(db):
    image = "https://cdn.star.test/paris.webp"
    result, found = audit(db, {
        "/blog": ("Blog", checked("BreadcrumbList"), {}),
        "/blog/paris-in-spring": ("Paris in spring", checked("BreadcrumbList"),
                                  {"meta_description": "  What to see in April.  ", "og": {"ogImage": image, "ogTitle": "Paris"}}),
        "/en/news/rome": ("Rome", checked("BreadcrumbList"), {"og": {"ogImage": "javascript:alert(1)"}}),
        "/blog/venice": ("Venice", checked("BreadcrumbList", "Article"), {}),
        "/blog/lisbon": ("Lisbon", checked("BreadcrumbList", "schema:NewsArticle"), {}),
        "/blog/tag/europe": ("Europe", checked("BreadcrumbList"), {}),
        "/blog/page/2": ("Blog", checked("BreadcrumbList"), {}),
        "/blog/untitled": ("", checked("BreadcrumbList"), {}),
        "/blog/berlin": ("Berlin", {"checked": True, "unrendered": True}, {}),
        "/blog/oslo": ("Oslo", {}, {}),
        "/guides/madrid": ("Madrid", checked("BreadcrumbList"), {}),
    })
    assert sorted(found) == [("BlogPosting", "/blog/paris-in-spring"), ("BlogPosting", "/en/news/rome")]
    post = found[("BlogPosting", "/blog/paris-in-spring")]
    assert post["jsonld"] == {
        "@context": "https://schema.org", "@type": "BlogPosting", "headline": "Paris in spring",
        "url": "https://star.test/blog/paris-in-spring", "mainEntityOfPage": "https://star.test/blog/paris-in-spring",
        "description": "What to see in April.", "image": image, "publisher": {"@type": "Organization", "name": "Star"}}
    assert post["why"] == "No article markup detected." and post["needs"] == ["Publication date", "Author"]
    rome = found[("BlogPosting", "/en/news/rome")]["jsonld"]
    assert "image" not in rome and "description" not in rome
    assert not {"datePublished", "dateModified", "author"} & set(post["jsonld"]) and result["audited"] == 11


def test_question_headings_get_a_faq_template_without_answers(db):
    _, found = audit(db, {
        "/help": ("Help", checked("BreadcrumbList"), {"headings_structure": FAQ}),
        "/support": ("Support", checked("BreadcrumbList", "FAQPage"), {"headings_structure": FAQ}),
        "/about": ("About", checked("BreadcrumbList"), {"headings_structure": "<h1> About <h2> Why us? <h2> Who are we?"}),
        # Question-titled posts on a listing page are not an FAQ.
        "/blog": ("Blog", checked("BreadcrumbList"), {"headings_structure": "<h1> Blog <h2> What is a trip planner? "
                  "<h2> How do group trips work? <h2> When should you book flights?"}),
        "/": ("Trip planner", checked("Organization", "WebSite"), {"headings_structure": FAQ}),
    })
    assert sorted(found) == [("FAQPage", "/"), ("FAQPage", "/help")]
    faq = found[("FAQPage", "/help")]
    assert faq["jsonld"] == {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": "When am I billed?"}, {"@type": "Question", "name": "Do you offer volume discounts?"},
        {"@type": "Question", "name": "Can I cancel at any time?"}]}
    assert faq["why"] == "No FAQ markup detected. 3 question headings found."
    assert faq["needs"] == ["The answer shown on the page for each question"]
    assert "acceptedAnswer" not in json.dumps(faq["jsonld"])


def test_pricing_page_gets_a_product_template_without_a_price(db):
    _, found = audit(db, {
        "/pricing": ("Simple pricing", checked("BreadcrumbList"), {"meta_description": "Plans from $0 to $199 a month."}),
        "/en/plans": ("Plans", checked("BreadcrumbList", "SoftwareApplication"), {}),
        "/de/pricing": ("Preise", checked("BreadcrumbList", "Offer"), {}),
        "/docs/api/pricing": ("Pricing API", checked("BreadcrumbList"), {}),
    })
    assert list(found) == [("Product", "/pricing")]
    product = found[("Product", "/pricing")]
    assert product["jsonld"] == {"@context": "https://schema.org", "@type": "Product", "name": "Star", "url": "https://star.test/pricing"}
    assert product["why"] == "No product or offer markup detected on this pricing page."
    assert product["needs"] == ["Price and currency for each plan"]
    assert not any(key in json.dumps(product["jsonld"]) for key in ("offers", "price", "199", "aggregateRating"))


def test_suggestions_are_ordered_by_value_and_capped(db):
    pages = {"/": ("Trip planner", checked(), {"headings_structure": FAQ}),
             "/pricing": ("Pricing", checked(), {}), "/blog/paris": ("Paris", checked(), {})}
    pages |= {f"/city/{n:03}": (f"City {n}", checked(), {}) for n in range(SCHEMA_LIMIT + 20)}
    result, _ = audit(db, pages)
    kinds = [p["kind"] for p in result["pages"]]
    assert len(kinds) == SCHEMA_LIMIT and result["audited"] == len(pages)
    assert kinds[:5] == ["Organization", "Product", "FAQPage", "BlogPosting", "WebSite"] and set(kinds[5:]) == {"BreadcrumbList"}
    assert all(isinstance(p["needs"], list) for p in result["pages"])
    assert len({(p["kind"], p["url"]) for p in result["pages"]}) == SCHEMA_LIMIT
