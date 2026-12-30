"""Lighthouse (PageSpeed Insights) and CrUX measurements for important URLs."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select

from app.adapters.base import ProviderError, chosen
from app.adapters.performance.pagespeed import STRATEGIES
from app.models import Domain, PerformanceObservation, SearchObservation
from app.services.policy import get_policy, reserve
from app.services.providers import build_adapter, find_connection, get_adapter, record_usage
from app.tasks.context import TaskContext
from app.tasks.registry import task


def important_urls(ctx: TaskContext, domain: Domain, limit: int) -> list[str]:
    """Home page + top landing pages by clicks (GSC) if available."""
    urls = [domain.base_url]
    rows = ctx.db.execute(select(SearchObservation.page, func.sum(SearchObservation.clicks).label("c"))
                          .where(SearchObservation.domain_id == domain.id, SearchObservation.page != "")
                          .group_by(SearchObservation.page).order_by(func.sum(SearchObservation.clicks).desc()).limit(limit)).all()
    for page, _ in rows:
        if page not in urls:
            urls.append(page)
    return urls[:limit]


@task("measure_performance", "Run Lighthouse (via PageSpeed Insights) on key pages")
def measure_performance(ctx: TaskContext) -> dict[str, Any]:
    domain = ctx.db.get(Domain, uuid.UUID(ctx.params["domain_id"]))
    if domain is None:
        raise ValueError("Domain not found")
    limit = int(ctx.params.get("limit", 5))
    managed = get_policy(ctx.db) is not None
    if managed:
        limit = max(1, min(limit, 5))
    urls = ctx.params.get("urls") or important_urls(ctx, domain, limit)
    if managed:
        urls = urls[:limit]
    adapter, conn = get_adapter(ctx.db, ctx.brand_id, "pagespeed_insights")
    # A job can ask for one strategy or several. Otherwise the provider's setting decides.
    strategies = chosen(ctx.params.get("strategy"), STRATEGIES) or adapter.strategies()
    saved, errors = 0, []
    tests = [(url, strategy) for url in urls for strategy in strategies]
    for i, (url, strategy) in enumerate(tests):
        ctx.progress(int(95 * i / max(1, len(tests))), f"Measuring {url} ({strategy})")
        try:
            with reserve(ctx.db, "provider_requests", 1, brand_id=domain.brand_id, job_id=ctx.job.id, operation="runPagespeed"):
                result = adapter.collect({"url": url, "strategy": strategy})
        except ProviderError as exc:
            errors.append({"url": url, "strategy": strategy, "error": str(exc)})
            ctx.log(f"{url} ({strategy}): {exc}", "warning")
            continue
        artifact = ctx.save_artifact("pagespeed_insights", "lighthouse", result.raw, meta=result.meta)
        for obs in adapter.normalize(result):
            ctx.db.add(PerformanceObservation(brand_id=domain.brand_id, domain_id=domain.id, job_id=ctx.job.id,
                                              artifact_id=artifact.id, provider_key="pagespeed_insights", url=url,
                                              strategy=strategy, measurement_type=obs["measurement_type"],
                                              tool_version=obs.get("tool_version"), scores=obs["scores"],
                                              metrics=obs["metrics"], audits=obs["audits"]))
            saved += 1
        record_usage(ctx.db, brand_id=domain.brand_id, provider_key="pagespeed_insights", operation="runPagespeed",
                     job_id=ctx.job.id, connection_id=conn.id if conn else None)
        ctx.db.commit()
    field = _measure_field_data(ctx, domain)
    return {"urls": len(urls), "strategies": strategies, "observations": saved + field, "errors": errors}


# Stored under the same names Lighthouse uses, so a page's lab and field rows can be filtered together.
FORM_FACTOR_STRATEGY = {"PHONE": "mobile", "DESKTOP": "desktop", "TABLET": "tablet"}


def _measure_field_data(ctx: TaskContext, domain: Domain) -> int:
    """Site-wide field data from the Chrome UX Report, once per chosen form factor. Runs only when it is enabled."""
    conn = find_connection(ctx.db, ctx.brand_id, "crux")
    if conn is None:
        return 0
    adapter = build_adapter(conn)
    saved = 0
    for form_factor in adapter.form_factors():
        ctx.progress(97, f"Reading Chrome UX Report ({form_factor.lower()})")
        try:
            with reserve(ctx.db, "provider_requests", 1, brand_id=domain.brand_id, job_id=ctx.job.id, operation="queryRecord"):
                result = adapter.collect({"origin": domain.base_url, "form_factor": form_factor})
        except ProviderError as exc:
            # Most small sites have no field data. That is an answer, not a failed job.
            ctx.log(f"Chrome UX Report ({form_factor.lower()}): {exc}", "warning")
            continue
        obs = adapter.normalize(result)
        artifact = ctx.save_artifact("crux", "field_data", result.raw, meta=result.meta)
        ctx.db.add(PerformanceObservation(brand_id=domain.brand_id, domain_id=domain.id, job_id=ctx.job.id,
                                          artifact_id=artifact.id, provider_key="crux", url=obs["url"],
                                          strategy=FORM_FACTOR_STRATEGY[form_factor], measurement_type="field",
                                          tool_version=obs["tool_version"], scores=obs["scores"],
                                          metrics=obs["metrics"], audits=obs["audits"]))
        record_usage(ctx.db, brand_id=domain.brand_id, provider_key="crux", operation="queryRecord",
                     job_id=ctx.job.id, connection_id=conn.id)
        ctx.db.commit()
        saved += 1
    return saved
