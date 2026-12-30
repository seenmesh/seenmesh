"""Lighthouse and Chrome UX Report settings accept several devices, and the job measures each one."""
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.adapters.base import CollectResult, ProviderError, chosen
from app.adapters.performance.crux import CruxAdapter
from app.adapters.performance.pagespeed import PageSpeedInsightsAdapter
from app.api.routes.integrations import validate_fields
from app.tasks import performance


def test_settings_default_to_both_and_accept_the_old_single_value():
    assert PageSpeedInsightsAdapter().strategies() == ["mobile", "desktop"]
    assert PageSpeedInsightsAdapter(config={"strategy": "desktop"}).strategies() == ["desktop"]
    assert PageSpeedInsightsAdapter(config={"strategy": []}).strategies() == ["mobile"]
    assert CruxAdapter().form_factors() == ["PHONE", "DESKTOP"]
    assert CruxAdapter(config={"form_factor": "TABLET"}).form_factors() == ["TABLET"]
    assert CruxAdapter(config={"form_factor": ["TABLET", "PHONE"]}).form_factors() == ["PHONE", "TABLET"]
    assert chosen(None, ["a"]) == [] and chosen(["b", "x", "a"], ["a", "b"]) == ["a", "b"]


def test_only_listed_values_can_be_saved():
    validate_fields(PageSpeedInsightsAdapter, {"strategy": ["desktop", "mobile"]})
    validate_fields(CruxAdapter, {"form_factor": ["TABLET"]})
    for bad in ("mobile", [], ["mobile", "mobile"], ["watch"], [1]):
        with pytest.raises(HTTPException):
            validate_fields(PageSpeedInsightsAdapter, {"strategy": bad})


class Lighthouse:
    config = {"strategy": ["mobile", "desktop"]}
    strategies = PageSpeedInsightsAdapter.strategies

    def collect(self, request):
        if request == {"url": "https://test.example/slow", "strategy": "desktop"}:
            raise ProviderError("timed out")
        return CollectResult(raw={}, meta=request)

    def normalize(self, result):
        return [{"measurement_type": "lab", "tool_version": "13", "scores": {}, "metrics": {}, "audits": []}]


class FieldData:
    def form_factors(self):
        return ["PHONE", "DESKTOP", "TABLET"]

    def collect(self, request):
        if request["form_factor"] == "TABLET":
            raise ProviderError("CrUX has no data for this origin/URL (not enough traffic)")
        return CollectResult(raw={}, meta={"origin": request["origin"].rstrip("/"), "formFactor": request["form_factor"]})

    normalize = CruxAdapter.normalize


def run(monkeypatch, params, field_data=True):
    domain = SimpleNamespace(id=uuid.uuid4(), brand_id=uuid.uuid4(), base_url="https://test.example/")
    saved, logs = [], []

    @contextmanager
    def reserve(*_, **__):
        yield

    monkeypatch.setattr(performance, "get_policy", lambda db: None)
    monkeypatch.setattr(performance, "reserve", reserve)
    monkeypatch.setattr(performance, "record_usage", lambda *_, **__: None)
    monkeypatch.setattr(performance, "get_adapter", lambda *_: (Lighthouse(), None))
    monkeypatch.setattr(performance, "find_connection", lambda *_: SimpleNamespace(id=uuid.uuid4()) if field_data else None)
    monkeypatch.setattr(performance, "build_adapter", lambda conn: FieldData())
    ctx = SimpleNamespace(
        params={"domain_id": str(domain.id), "urls": ["https://test.example/", "https://test.example/slow"], **params},
        db=SimpleNamespace(get=lambda *_: domain, add=saved.append, commit=lambda: None),
        brand_id=domain.brand_id, job=SimpleNamespace(id=uuid.uuid4()), progress=lambda *_: None,
        log=lambda message, level="info": logs.append(message),
        save_artifact=lambda *_, **__: SimpleNamespace(id=uuid.uuid4()))
    result = performance.measure_performance(ctx)
    return result, [(o.provider_key, o.url, o.strategy, o.measurement_type) for o in saved], logs


def test_each_page_is_measured_per_strategy_and_field_data_per_form_factor(monkeypatch):
    result, rows, logs = run(monkeypatch, {})
    assert rows == [("pagespeed_insights", "https://test.example/", "mobile", "lab"),
                    ("pagespeed_insights", "https://test.example/", "desktop", "lab"),
                    ("pagespeed_insights", "https://test.example/slow", "mobile", "lab"),
                    ("crux", "https://test.example", "mobile", "field"), ("crux", "https://test.example", "desktop", "field")]
    assert result["strategies"] == ["mobile", "desktop"] and result["observations"] == 5
    assert result["errors"] == [{"url": "https://test.example/slow", "strategy": "desktop", "error": "timed out"}]
    assert any("tablet" in line and "no data" in line for line in logs)


def test_a_job_can_ask_for_one_strategy_and_field_data_is_optional(monkeypatch):
    result, rows, _ = run(monkeypatch, {"strategy": "desktop"}, field_data=False)
    assert [row[2] for row in rows] == ["desktop"] and result["errors"] and result["strategies"] == ["desktop"]
