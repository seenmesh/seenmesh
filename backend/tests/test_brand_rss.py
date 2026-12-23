import os
from types import SimpleNamespace
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.adapters.base import CollectResult
from app.adapters.brand.rss import RSSAdapter
from app.api.routes import brands, integrations
from app.schemas.brand import BrandRSS, BrandUpdate
from app.schemas.integrations import ConnectionIn, ConnectionUpdate
from app.services.brand_rss import brand_feed_urls
from app.services import job_catalog
from app.tasks import brand

FEED = "https://example.org/news"
OLD = "https://example.org/legacy"


def make_brand(**settings):
    return SimpleNamespace(id=1, account_id=2, brand_name="A & B", brand_aliases=["A Plus", "a plus"],
                           settings=settings)


@pytest.mark.parametrize("url", ["file:///tmp/data", "http://127.0.0.1/rss", "https://me:pw@example.org",
                                 "https://news.example.org/a b", "https://example.org:abc/rss"])
def test_reject_invalid_feeds(url):
    with pytest.raises(ValidationError, match="Feed 2"):
        BrandRSS(feeds=[FEED, url])


def test_settings_preserve_other_fields_and_require_explicit_legacy_import():
    db = MagicMock()
    admin = SimpleNamespace(is_admin=True)
    owner = SimpleNamespace(is_admin=False)
    item = make_brand(budget={"monthly_token_budget": 750})
    db.scalars.side_effect = [[], [{"feeds": f" {OLD}\n{OLD}"}], [], []]
    assert brands.get_brand_rss(item, db, owner)["legacy_feeds"] == []
    options = brands.get_brand_rss(item, db, admin)
    assert options["legacy_feeds"] == [OLD]
    assert options["feeds"] == [] and not options["google_news"]
    assert brand_feed_urls(item, []) == []
    brands.set_brand_rss(BrandRSS(feeds=["", f" {FEED} ", FEED]), item, db)
    assert item.settings["budget"]["monthly_token_budget"] == 750
    brands.update_brand(BrandUpdate(settings={"digest_enabled": False}), item, db)
    assert item.settings["rss"]["feeds"] == [FEED]
    assert brands.get_brand_rss(item, db, admin)["legacy_feeds"] == []
    with pytest.raises(HTTPException, match="brand RSS"):
        brands.update_brand(BrandUpdate(settings={"rss": {"feeds": [OLD]}}), item, db)
    brands.set_brand_rss(BrandRSS(), item, db)
    assert not brand_feed_urls(item, [])


def test_news_is_opt_in_and_tracks_current_names_without_duplicates():
    item = make_brand(rss={"feeds": [FEED]})
    rival = SimpleNamespace(name="New Co", aliases=['"Other"', "A Plus"])
    assert brand_feed_urls(item, [rival]) == [FEED]
    item.settings["rss"]["google_news"] = True
    urls = brand_feed_urls(item, [rival])
    assert urls[0] == FEED
    assert all(url.startswith("https://news.google.com/rss/search?") for url in urls[1:])
    assert [parse_qs(urlsplit(url).query)["q"][0] for url in urls[1:]] == [
        '"A & B"', '"A Plus"', '"New Co"', '"Other"']
    rival.name = "Renamed"
    assert "Renamed" in brand_feed_urls(item, [rival])[3]


def test_provider_preferences_cannot_set_or_collect_legacy_urls():
    db = MagicMock()
    conn = SimpleNamespace(id=1, provider_key="rss", config={"feeds": OLD})
    db.scalars.return_value.all.return_value = []
    with pytest.raises(HTTPException, match="brand settings"):
        integrations._create_connection(ConnectionIn(provider_key="rss", config={"feeds": FEED}), db)
    with pytest.raises(HTTPException, match="brand settings"):
        integrations._update_connection(conn, ConnectionUpdate(config={"feeds": FEED}), db)
    integrations._update_connection(conn, ConnectionUpdate(config={"max_article_fetches": 3}), db)
    assert conn.config == {"feeds": OLD, "max_article_fetches": 3}
    adapter = RSSAdapter(config=conn.config)
    assert {f.key for f in adapter.config_fields} == {"fetch_full_text", "max_article_fetches"}
    assert adapter.estimate_usage({}).requests == 0
    assert adapter.collect({}).meta["feeds"] == []
    assert adapter.estimate_usage({"feeds": [FEED]}).requests == 4


@pytest.mark.parametrize("configured", [False, True])
def test_monitor_uses_only_brand_feeds_once_and_settles_actual_usage(monkeypatch, configured):
    connections = [SimpleNamespace(id=i, provider_key="rss") for i in [1, 2]] if configured else []
    adapter = RSSAdapter(config={"feeds": OLD, "max_article_fetches": 3})
    adapter.collect = MagicMock(return_value=CollectResult(
        raw={"items": []}, meta={"feeds": [FEED], "articles_fetched": 2}))
    monkeypatch.setattr(brand, "list_connections_for", lambda *_: connections)
    monkeypatch.setattr(brand, "build_adapter", lambda conn: adapter)
    monkeypatch.setattr(brand, "build_connectionless_adapter", lambda *a, **kwargs: adapter)
    monkeypatch.setattr(brand, "get_policy", lambda *_: object())
    reserve, record = MagicMock(), MagicMock()
    monkeypatch.setattr(brand, "reserve", reserve)
    monkeypatch.setattr(brand, "record_usage", record)
    ctx = MagicMock(params={"provider_keys": ["rss"]})
    ctx.db.scalars.return_value.all.return_value = []
    ctx.db.get.return_value = make_brand()
    assert brand.monitor_brand_mentions(ctx)["sources"] == []
    reserve.assert_not_called()
    ctx.db.get.return_value = make_brand(rss={"feeds": [FEED]})
    assert brand.monitor_brand_mentions(ctx)["sources"] == ["rss"]
    assert adapter.collect.call_count == 1 and adapter.collect.call_args.args[0]["feeds"] == [FEED]
    assert reserve.call_args.args[2] == 4
    reserve.return_value.__enter__.return_value.settle.assert_called_once_with(3)
    assert record.call_args.kwargs["units"] == 3
    assert record.call_args.kwargs["connection_id"] == (1 if configured else None)
    ctx.params = {"provider_keys": ["other"]}
    assert brand.monitor_brand_mentions(ctx)["sources"] == []


def test_catalog_checks_brand_feeds_instead_of_shared_article_preferences(monkeypatch):
    db = MagicMock()
    db.scalar.return_value = 0
    monkeypatch.setattr(job_catalog, "list_connections_for", lambda *args: (
        [SimpleNamespace(provider_key="rss")] if args[-1] == "brand" else []))
    monkeypatch.setattr(job_catalog, "search_data_connections", lambda *args: [])
    monkeypatch.setattr(job_catalog, "backlinks_provider", lambda *args: None)
    for rss, expected in [({}, False), ({"feeds": [FEED]}, True), ({"google_news": True}, True)]:
        catalog = job_catalog.build_catalog(db, make_brand(rss=rss))
        assert any(job["task_type"] == "monitor_brand_mentions" for job in catalog) is expected


@pytest.mark.skipif(os.getenv("RUN_DB_TESTS") != "1", reason="requires migrated PostgreSQL")
def test_persisted_feeds_are_isolated_and_omitted_from_brand_summaries():
    from uuid import uuid4

    from sqlalchemy.orm import Session

    from app.api.deps import Principal
    from app.core.db import get_engine
    from app.models import Brand, ProviderConnection
    from app.schemas.brand import BrandOut

    with get_engine().connect() as sql:
        transaction = sql.begin()
        try:
            with Session(sql, join_transaction_mode="create_savepoint", expire_on_commit=False) as db:
                account = db.info["account_id"] = uuid4()
                admin = Principal(is_system=True, account_id=account)
                first, second = [Brand(name=name, brand_name=name, slug=uuid4().hex, account_id=account)
                                 for name in ("First", "Second")]
                legacy = ProviderConnection(account_id=account, provider_key="rss", category="brand",
                                            display_name="RSS", config={"feeds": OLD})
                db.add_all([first, second, legacy])
                db.flush()
                assert brands.get_brand_rss(first, db, admin)["legacy_feeds"] == [OLD]
                assert "feeds" not in integrations._out(legacy).config
                brands.set_brand_rss(BrandRSS(feeds=[FEED]), first, db)
                db.expire_all()
                assert brands.get_brand_rss(first, db, admin)["feeds"] == [FEED]
                assert brands.get_brand_rss(second, db, admin)["feeds"] == []
                assert "rss" not in BrandOut.model_validate(first).settings
                assert brand_feed_urls(first, []) == [FEED]
                assert brand_feed_urls(second, []) == []
        finally:
            transaction.rollback()
