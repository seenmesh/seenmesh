"""Make a new brand productive without manual setup: seed sensible recurring schedules."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Domain, Schedule
from app.services.recurrence import next_run

# (task_type, interval_minutes, needs a primary domain?). These are the cadence the roadmap recommends.
DEFAULT_SCHEDULES = [
    ("sync_search_console", 1440, True),      # daily
    ("sync_bing_webmaster", 1440, True),      # daily, on a par with Search Console rather than manual-only
    ("sync_analytics", 1440, True),           # daily
    ("crawl_domain", 10080, True),            # weekly
    ("measure_performance", 10080, True),     # weekly
    ("watch_competitor_pages", 10080, False), # weekly
    ("monitor_brand_mentions", 1440, False),  # daily
    ("run_ai_visibility", 10080, False),      # weekly
    ("suggest_keywords", 10080, False),       # weekly; the first run bootstraps the keyword list from the website
    ("suggest_competitors", 10080, False),    # weekly; AI-answer citations name rivals the user has not
    ("suggest_prompts", 10080, False),        # weekly; People Also Ask keeps the prompt list current
    ("build_growth_plan", 10080, False),      # weekly (after the week's data lands)
    ("snapshot_scorecard", 1440, False),      # daily, so the scorecard trend lines fill in
    ("measure_outcomes", 1440, False),        # daily, so action results refresh as new data lands
]


def seed_default_schedules(db: Session, brand_id: uuid.UUID) -> int:
    """Create the standard recurring jobs for a brand. Idempotent per (task_type, domain)."""
    from app.services.policy import require_active
    policy = require_active(db, brand_id)
    existing = {(s.task_type, (s.params or {}).get("domain_id")) for s in
                db.scalars(select(Schedule).where(Schedule.brand_id == brand_id)).all()}
    domains = db.scalars(select(Domain).where(Domain.brand_id == brand_id, Domain.role == "primary",
                                              Domain.is_active.is_(True))).all()
    now = datetime.now(UTC)
    made = 0
    for i, (task, interval, per_domain) in enumerate(DEFAULT_SCHEDULES):
        if policy:
            intervals = policy.limits["schedule_intervals"].get(task)
            if not intervals:
                continue
            if interval not in intervals:
                interval = max(intervals)
        targets = domains if per_domain else [None]
        for d in targets:
            did = str(d.id) if d else None
            if (task, did) in existing:
                continue
            schedule = Schedule(brand_id=brand_id, task_type=task, params={"domain_id": did} if did else {},
                            interval_minutes=interval,
                            is_enabled=policy is None or task in policy.limits["auto_start_tasks"],
                            # Stagger first runs so a new brand does not fire everything at once.
                            next_run_at=now + timedelta(minutes=interval if policy and task == "crawl_domain" else 2 * (i + 1)),
                            label=f"{task} (auto)")
            if interval in (1440, 10080):
                schedule.weekdays = list(range(7)) if interval == 1440 else [0]
                schedule.repeat_period, schedule.repeat_count = "week", len(schedule.weekdays)
                schedule.repeat_anchor, schedule.repeat_timezone = schedule.next_run_at, "UTC"
                if interval == 10080:
                    schedule.next_run_at = next_run(schedule, now)
            db.add(schedule)
            made += 1
    return made
