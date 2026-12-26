"""Compute UTC run slots independently of worker polling delays."""
from calendar import monthrange
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

MINUTES = {"day": 1440, "week": 10080, "month": 43200}


def repeat_limits(limits: dict) -> dict[str, dict[str, int]]:
    """Keep fixed presets and each flexible task's fastest allowed rate."""
    if limits.get("schedule_mode") not in ("daily", "advanced"):
        return {}
    return {task: {unit: span // min(options) for unit, span in MINUTES.items()}
            for task, options in limits["schedule_intervals"].items() if options}


def nominal_interval(period: str, count: int) -> int:
    """Minute equivalent for legacy clients, plan limits and 30-day estimates."""
    if count < 1 or count * 15 > (28 * 1440 if period == "month" else MINUTES[period]):
        raise ValueError("Schedules must have at least 15 minutes between runs.")
    return MINUTES[period] // count


def _month_start(value: datetime) -> datetime:
    return value.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _month_length(value: datetime) -> timedelta:
    return timedelta(days=monthrange(value.year, value.month)[1])


def next_run(schedule, now: datetime) -> datetime:
    """Skip missed slots. Editing a cadence starts a new series at the time of the edit."""
    count, period = schedule.repeat_count, schedule.repeat_period
    if not count:
        return now + timedelta(minutes=schedule.interval_minutes)
    anchor = schedule.repeat_anchor.astimezone(UTC)
    now = now.astimezone(UTC)
    if getattr(schedule, "weekdays", None):
        zone = ZoneInfo(schedule.repeat_timezone)
        clock = anchor.astimezone(zone).time().replace(fold=0)
        today = now.astimezone(zone).date()
        for offset in range(8):
            day = today + timedelta(days=offset)
            if day.weekday() in schedule.weekdays:
                # Use the first occurrence in a fall-back hour and shift a missing spring hour forward.
                due = datetime.combine(day, clock, tzinfo=zone).astimezone(UTC)
                if due > now:
                    return due
        raise ValueError("Invalid weekday selection")
    if period != "month":
        span = timedelta(minutes=MINUTES[period])
        index = ((now - anchor) * count // span) + 1
        due = anchor + span * index / count
        return due if due > now else anchor + span * (index + 1) / count

    # Use a fixed day of month for one monthly run, clamped for shorter months.
    # For multiple runs, preserve the phase within a slot across month boundaries.
    start = _month_start(now)
    length = _month_length(start)
    if count == 1:
        due = anchor.replace(year=start.year, month=start.month, day=min(anchor.day, length.days))
        if due > now:
            return due
        start += length
        return anchor.replace(year=start.year, month=start.month, day=min(anchor.day, _month_length(start).days))

    anchor_length = _month_length(anchor)
    phase = ((anchor - _month_start(anchor)) * count % anchor_length) / anchor_length
    # Rounding to microseconds can put a boundary just inside the previous slot.
    for index in range((now - start) * count // length, count):
        due = start + length * ((index + phase) / count)
        if due > now:
            return due
    start += length
    return start + _month_length(start) * (phase / count)
