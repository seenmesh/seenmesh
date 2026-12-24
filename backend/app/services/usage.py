"""Provider usage rollups and the per-brand AI token budget guardrail."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Brand, ProviderUsage


def month_start(today: date | None = None) -> datetime:
    t = today or date.today()
    return datetime(t.year, t.month, 1, tzinfo=UTC)


def monthly_tokens(db: Session, brand_id: uuid.UUID) -> int:
    v = db.scalar(select(func.coalesce(func.sum(ProviderUsage.tokens_in + ProviderUsage.tokens_out), 0))
                  .where(ProviderUsage.brand_id == brand_id, ProviderUsage.created_at >= month_start()))
    return int(v or 0)


def token_budget(brand: Brand) -> int:
    """0 means unlimited. Per-brand setting overrides the deployment default."""
    econ = (brand.settings or {}).get("budget") or {}
    v = econ.get("monthly_token_budget")
    return int(v) if v is not None else get_settings().default_monthly_token_budget


class BudgetExceeded(RuntimeError):
    pass


def public_job_error(error: str | None) -> str | None:
    """Keep provider errors, URLs and worker internals out of managed responses."""
    if not error or not get_settings().require_account_policy:
        return error
    if error.startswith("BudgetExceeded: "):
        return error.removeprefix("BudgetExceeded: ")
    if error.startswith("ProviderNotConfigured:"):
        return "Connect and verify the required provider before retrying."
    if error == "Cancelled by user":
        return error
    return "This task could not finish. Check your connections and retry, or contact support."


def check_budget(db: Session, brand: Brand) -> None:
    """Raise BudgetExceeded when this month's AI token use is at or over the brand budget."""
    if get_settings().require_account_policy:
        from app.services.policy import require_active
        require_active(db, brand.id)
    if get_settings().shared_cloud:
        limit = db.scalar(text("SELECT monthly_token_limit FROM organizations WHERE cloud_id=seenmesh_tenant()"))
        if limit:
            used = db.scalar(select(func.sum(ProviderUsage.tokens_in + ProviderUsage.tokens_out))
                             .where(ProviderUsage.created_at >= month_start()))
            if (used or 0) >= limit:
                raise BudgetExceeded("Organization monthly token budget reached")
    budget = token_budget(brand)
    if budget <= 0:
        return
    used = monthly_tokens(db, brand.id)
    if used >= budget:
        raise BudgetExceeded(
            f"This brand has used {used:,} of its {budget:,} monthly AI token budget. Raise it under Settings "
            "or wait for next month. (Set the budget to 0 for unlimited.)")


def usage_summary(db: Session, brand_id: uuid.UUID, brand: Brand, months: int = 6) -> dict[str, Any]:
    by_provider = db.execute(
        select(ProviderUsage.provider_key, func.coalesce(func.sum(ProviderUsage.tokens_in + ProviderUsage.tokens_out), 0),
               func.coalesce(func.sum(ProviderUsage.units), 0), func.count())
        .where(ProviderUsage.brand_id == brand_id, ProviderUsage.created_at >= month_start())
        .group_by(ProviderUsage.provider_key)).all()
    monthly = db.execute(
        select(func.date_trunc("month", ProviderUsage.created_at).label("m"),
               func.coalesce(func.sum(ProviderUsage.tokens_in + ProviderUsage.tokens_out), 0))
        .where(ProviderUsage.brand_id == brand_id)
        .group_by("m").order_by("m")).all()
    by_op = db.execute(
        select(ProviderUsage.operation, func.coalesce(func.sum(ProviderUsage.tokens_in + ProviderUsage.tokens_out), 0))
        .where(ProviderUsage.brand_id == brand_id, ProviderUsage.created_at >= month_start())
        .group_by(ProviderUsage.operation).order_by(func.sum(ProviderUsage.tokens_in + ProviderUsage.tokens_out).desc())).all()
    budget = token_budget(brand)
    used = monthly_tokens(db, brand_id)
    return {
        "month": month_start().date().isoformat(),
        "tokens_this_month": used,
        "budget": budget,
        "budget_used_pct": round(used / budget, 3) if budget else None,
        "by_provider": [{"provider_key": p, "tokens": int(t), "units": float(u), "calls": int(c)} for p, t, u, c in by_provider],
        "by_operation": [{"operation": o, "tokens": int(t)} for o, t in by_op][:15],
        "monthly_tokens": [{"month": m.date().isoformat(), "tokens": int(t)} for m, t in monthly[-months:]],
    }

