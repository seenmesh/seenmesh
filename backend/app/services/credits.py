"""Translate metered operations into the account's shared credit units.

Rates and ledger amounts are integer tenths. The public API alone uses decimal
credits. Raw metrics remain separate for operations and abuse prevention.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select

from app.models import UsageEntry
from app.services.usage import BudgetExceeded

CREDIT_METRIC = "credit_tenths"
INCLUDED = {
    "credential_check", "connection_check", "provider_check", "provider_test", "oauth_connect",
    "property_discovery", "model_discovery", "render", "embedding_batch", "analysis_followup", "chat_followup",
}


@dataclass(frozen=True)
class CreditRate:
    category: str
    tenths: int
    minimum: int = 0

    def cost(self, units: int) -> int:
        return max(self.minimum, units * self.tenths) if units else 0


def rate_for(limits: dict, metric: str, operation: str | None) -> CreditRate | None:
    if "credits" not in limits or metric in ("jobs", "storage_bytes") or operation in INCLUDED:
        return None
    category = metric
    if metric == "ai_calls" and (operation or "").startswith("content:"):
        category = "content"
    if metric == "crawl_urls" and operation == "watched_page":
        category = "provider_requests"
    rates = limits["credit_rates_tenths"]
    return CreditRate(category, rates[category], 10 if operation == "crawl" else 0)


def credit_totals(db, policy) -> tuple[int, int]:
    used, held = db.execute(select(
        func.sum(UsageEntry.actual),
        func.sum(UsageEntry.reserved).filter(UsageEntry.actual.is_(None)),
    ).where(
        UsageEntry.account_id == policy.account_id, UsageEntry.metric == CREDIT_METRIC,
        UsageEntry.created_at >= policy.starts_at, UsageEntry.created_at < policy.ends_at,
    )).one()
    return int(used or 0), int(held or 0)


def affordable_units(db, policy, rate: CreditRate, amount: int, *, up_to: bool) -> int:
    spent, held = credit_totals(db, policy)
    remaining = max(0, policy.limits["credits"] * 10 - spent - held)
    requested = rate.cost(amount)
    if requested <= remaining:
        return amount
    if up_to and remaining >= max(rate.minimum, rate.tenths):
        return remaining // rate.tenths
    raise BudgetExceeded(
        f"Not enough credits. {remaining / 10:,g} available, {requested / 10:,g} needed. "
        f"Current period ends {policy.ends_at:%Y-%m-%d %H:%M UTC}."
    )
