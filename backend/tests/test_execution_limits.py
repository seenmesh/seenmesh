"""Execution guards apply at the point of use, including calls made outside normal job admission."""
from contextlib import closing, nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest

from app.adapters.ai.common import ChatTurn, ToolCall
from app.adapters.base import ProviderError
from app.adapters.crawling import siteone
from app.adapters.search_data.serpapi import SerpApiSearchDataAdapter
from app.intelligence import analyst, brand_chat
from app.services import providers
from app.services.usage import BudgetExceeded
from app.tasks import context, crawl, geo, search_data


def test_geo_rejects_full_prompt_model_product_before_any_call(monkeypatch):
    ctx = MagicMock(params={})
    brand = ctx.db.get.return_value
    prompts = [SimpleNamespace(samples_per_run=n) for n in (2, 3)]
    ctx.db.scalars.side_effect = [Mock(all=Mock(return_value=rows)) for rows in (prompts, [], [])]
    conn = SimpleNamespace(id=uuid4(), provider_key="openai", visibility_models=["first", "second"])
    adapter = Mock()
    monkeypatch.setattr(geo, "list_connections_for", lambda *_: [conn])
    monkeypatch.setattr(geo, "can_sample", lambda *_: True)
    monkeypatch.setattr(geo, "build_adapter", lambda *_: adapter)
    reserve = Mock(side_effect=BudgetExceeded("Only nine checks left"))
    monkeypatch.setattr(geo, "reserve", reserve)
    with pytest.raises(BudgetExceeded, match="nine"):
        geo.run_ai_visibility(ctx)
    reserve.assert_called_once_with(ctx.db, "checks", 10, brand_id=brand.id, job_id=ctx.job.id,
                                    operation="ai_visibility_sample")
    adapter.collect.assert_not_called()


@pytest.mark.parametrize("reason", ["cancel", "budget"])
def test_geo_releases_only_unsubmitted_work(monkeypatch, reason):
    ctx, brand, checks = MagicMock(), Mock(), Mock()
    monkeypatch.setattr(geo, "reserve", Mock(return_value=nullcontext(checks)))
    budget = Mock(side_effect=[None, BudgetExceeded("token ceiling")])
    monkeypatch.setattr(geo, "check_budget", budget)
    call = Mock(side_effect=lambda n: n)
    with closing(geo._sample_calls(ctx, brand, iter(range(7)), 7, 2, call)) as results:
        assert next(results) == 0
        if reason == "budget":
            assert next(results) == 1
            with pytest.raises(BudgetExceeded, match="token ceiling"):
                next(results)
    assert 1 <= call.call_count <= 2
    if reason == "budget":
        assert call.call_count == 2
    checks.settle.assert_called_once_with(call.call_count)


def test_crawl_limits_include_saved_defaults_and_explicit_overrides(monkeypatch):
    ctx = MagicMock(params={"workers": 80, "max_reqs_per_sec": 99})
    domain = SimpleNamespace(base_url="https://example.com/")
    config = {"max_urls": 500, "ignore_robots_txt": True, "timeout": 600}
    assert crawl._crawl_request(ctx, domain, config) == {"url": domain.base_url, **ctx.params}
    monkeypatch.setattr(crawl, "get_policy", lambda db: SimpleNamespace(limits={"max_crawl_urls": 250}))
    for params in ({}, {"max_urls": 0}, {"max_urls": 9000, "ignore_robots_txt": True}):
        request = crawl._crawl_request(MagicMock(params=params), domain, config)
        assert request["max_urls"] == 250
        assert request["workers"] <= 3 and request["max_reqs_per_sec"] <= 5
        assert request["timeout"] <= 20 and request["max_runtime_seconds"] == 900
        assert request["ignore_robots_txt"] is False
    assert crawl._crawl_request(MagicMock(params={"max_urls": 20}), domain, config)["max_urls"] == 20


def test_silent_siteone_process_has_a_deadline_and_cleans_up(tmp_path, monkeypatch):
    import time
    executable = tmp_path / "silent-crawler"
    executable.write_text("#!/bin/sh\nsleep 10\n")
    executable.chmod(0o700)
    monkeypatch.setattr(siteone, "resolve_public_ip", lambda host: None)
    monkeypatch.setattr(siteone.tempfile, "tempdir", str(tmp_path))
    adapter = siteone.SiteOneCrawlerAdapter()
    monkeypatch.setattr(adapter, "_bin", lambda: str(executable))
    start = time.monotonic()
    with pytest.raises(ProviderError, match="maximum runtime"):
        adapter.collect({"url": "https://example.com/", "max_runtime_seconds": 0.15})
    assert time.monotonic() - start < 5
    assert list(tmp_path.iterdir()) == [executable]


def test_storage_checks_serialized_bytes_before_writing(monkeypatch):
    ctx = context.TaskContext(MagicMock(), Mock(), Mock(id=uuid4(), brand_id=uuid4()))
    write = Mock()
    reserve = Mock(side_effect=BudgetExceeded("storage full"))
    monkeypatch.setattr(context, "store_bytes", write)
    monkeypatch.setattr(context, "reserve", reserve)
    with pytest.raises(BudgetExceeded, match="storage full"):
        ctx.save_artifact("provider", "signals", {"title": "café"})
    assert reserve.call_args.args == (ctx.db, "storage_bytes", len('{"title": "café"}'.encode()))
    write.assert_not_called()


def test_analyst_records_each_turn_and_stops_when_next_one_exceeds_quota(monkeypatch):
    db, adapter = MagicMock(), MagicMock()
    brand = SimpleNamespace(id=uuid4(), brand_name="Demo", description="", settings={})
    conn = SimpleNamespace(id=uuid4(), provider_key="openai")
    adapter.chat.return_value = ChatTurn(None, [ToolCall("1", "get_plan", {})], {"prompt_tokens": 9}, {})
    monkeypatch.setattr(analyst, "pick_analyst_connection", lambda *_: conn)
    monkeypatch.setattr(analyst, "build_adapter", lambda *_: adapter)
    monkeypatch.setattr(analyst, "ToolRunner", MagicMock())
    reserve = Mock(side_effect=[nullcontext(), BudgetExceeded("no more turns")])
    monkeypatch.setattr(analyst, "reserve", reserve)
    with pytest.raises(BudgetExceeded, match="no more turns"):
        analyst.run_analysis(db, brand)
    assert reserve.call_count == 2 and reserve.call_args.args == (db, "ai_calls", 1)
    assert adapter.chat.call_count == 1
    assert db.add.call_args.args[0].tokens_in == 9
    assert db.commit.call_count == 1


def test_brand_chat_checks_before_a_streamed_followup(monkeypatch):
    db, adapter = MagicMock(), MagicMock()
    brand = SimpleNamespace(id=uuid4(), brand_name="Demo", settings={})
    conn = SimpleNamespace(id=uuid4(), provider_key="openai")
    adapter.chat.return_value = ChatTurn(None, [ToolCall("1", "get_plan", {})], {}, {})
    monkeypatch.setattr(brand_chat, "chat_connection_and_adapter", lambda *_: (conn, adapter))
    monkeypatch.setattr(brand_chat.ChatReports, "tool_get_plan", lambda self: {"open_items": []})
    reserve = Mock(side_effect=[nullcontext(), BudgetExceeded("no more turns")])
    monkeypatch.setattr(brand_chat, "reserve", reserve)
    with pytest.raises(BudgetExceeded, match="no more turns"):
        list(brand_chat.question_events(db, brand, "What next?", [], streaming=True))
    assert reserve.call_count == 2
    assert adapter.chat.call_count == 1
    adapter.stream_chat.assert_not_called()


def test_shared_workers_ignore_environment_provider_keys_and_retain_oauth(monkeypatch):
    settings = SimpleNamespace(shared_cloud=True, openai_api_key="operator", google_oauth_client_id="client",
                               google_oauth_client_secret="secret")
    monkeypatch.setattr(providers, "get_settings", lambda: settings)
    assert providers.env_credentials("openai") == {}
    assert providers.google_client_credentials()["client_id"] == "client"
    conn = SimpleNamespace(provider_key="openai", account_id=None, config={}, credentials_encrypted=None)
    with pytest.raises(providers.ProviderNotConfigured, match="your own"):
        providers.build_adapter(conn)
    monkeypatch.setattr(providers, "connection_credentials", lambda _: {"api_key": "tenant"})
    assert providers.build_adapter(conn).credentials["api_key"] == "tenant"
    settings.shared_cloud = False
    assert providers.env_credentials("openai") == {"api_key": "operator"}


def test_managed_search_never_auto_retries_on_another_paid_provider(monkeypatch):
    ctx = MagicMock()
    monkeypatch.setattr(search_data, "get_policy", lambda _: object())
    monkeypatch.setattr(search_data, "_providers", lambda *_: [("first", "a", None), ("second", "b", None)])
    call = Mock(side_effect=ProviderError("vendor quota exhausted"))
    with pytest.raises(ProviderError, match="vendor quota"):
        search_data._collect_fallback(ctx, uuid4(), "keyword_metrics", call)
    call.assert_called_once_with("a")


def test_serp_reserves_possible_overview_only_for_eligible_requests():
    adapter = SerpApiSearchDataAdapter()
    assert adapter.estimate_usage({"keyword": "phrase"}).requests == 2
    assert adapter.estimate_usage({"seed": "phrase"}).requests == 1
    adapter.config["ai_overview"] = False
    assert adapter.estimate_usage({"keyword": "phrase"}).requests == 1


def test_crawl_uses_remaining_capacity_and_settles_report_before_artifact_failure(monkeypatch):
    ctx = MagicMock(params={"domain_id": str(uuid4())})
    ctx.brand_id, ctx.job.id = uuid4(), uuid4()
    ctx.db.get.return_value = SimpleNamespace(brand_id=ctx.brand_id, base_url="https://example.com/", id=uuid4())
    ctx.save_artifact.side_effect = BudgetExceeded("storage full")
    adapter = MagicMock(config={"max_urls": 500})
    adapter.normalize.return_value.total_urls = 17
    monkeypatch.setattr(crawl, "get_adapter", lambda *_: (adapter, None))
    monkeypatch.setattr(crawl, "get_policy", lambda _: SimpleNamespace(limits={"max_crawl_urls": 250}))
    urls = Mock(amount=35)
    reserve = Mock(return_value=nullcontext(urls))
    monkeypatch.setattr(crawl, "reserve", reserve)
    with pytest.raises(BudgetExceeded, match="storage full"):
        crawl.crawl_domain(ctx)
    assert reserve.call_args.args == (ctx.db, "crawl_urls", 250)
    assert reserve.call_args.kwargs["up_to"]
    assert adapter.collect.call_args.args[0]["max_urls"] == 35
    assert ctx.db.add.call_args.args[0].config["max_urls"] == 35
    urls.settle.assert_called_once_with(17)


def test_shared_background_indexing_cannot_use_remote_embeddings(monkeypatch):
    from app.services import embeddings

    settings = SimpleNamespace(shared_cloud=True, embedding_provider="openai")
    monkeypatch.setattr(embeddings, "get_settings", lambda: settings)
    assert embeddings.active_provider() == "local"
    settings.shared_cloud = False
    assert embeddings.active_provider() == "openai"


def test_search_console_quota_exhaustion_stops_retrying(monkeypatch):
    from datetime import date
    from app.adapters.search_performance import gsc

    adapter = gsc.GoogleSearchConsoleAdapter()
    monkeypatch.setattr(adapter, "_headers", lambda: {})
    response = Mock(status_code=429, text="Quota")
    response.json.return_value = {"error": {"message": "Quota"}}
    post = Mock(side_effect=[response] * 3)
    monkeypatch.setattr(gsc.httpx, "post", post)
    monkeypatch.setattr(gsc.time, "sleep", lambda *_: None)
    with pytest.raises(ProviderError, match="429"):
        adapter.collect({"property_uri": "https://example.com/", "start_date": date.today(), "end_date": date.today()})
    assert post.call_count == 3


def test_renderer_limits_count_failed_attempts_and_allow_zero(monkeypatch):
    from app.adapters.crawling.serpapi_extract import SerpApiExtractAdapter
    from app.services import page_inspect

    assert SerpApiExtractAdapter(config={"max_pages_per_job": 0}).page_budget == 0
    shell = '<html><body><div id="root"></div><script src="/bundle.js"></script></body></html>'
    response = SimpleNamespace(text=shell, final_url="https://example.com/", status_code=200,
                               headers={"content-type": "text/html"})
    monkeypatch.setattr(page_inspect, "safe_get", Mock(return_value=response))
    renderer = Mock(side_effect=ProviderError("Timed out"))
    result = page_inspect.inspect_pages(["https://example.com/1", "https://example.com/2"],
                                        "missing_h1", renderer, render_budget=1)
    renderer.assert_called_once()
    assert result["pages_skipped_unrendered"] == 1
