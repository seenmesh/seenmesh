from collections import Counter
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.common import ScheduleIn
from app.services.recurrence import next_run, nominal_interval


def schedule(anchor, count, period):
    return SimpleNamespace(repeat_anchor=anchor, repeat_count=count, repeat_period=period,
                           interval_minutes=nominal_interval(period, count))


def test_daily_weekly_and_delayed_polls():
    start = datetime(2026, 12, 26, 8, 15, tzinfo=UTC)
    twice = schedule(start, 2, "day")
    assert next_run(twice, start) == start + timedelta(hours=12)
    assert next_run(twice, start + timedelta(hours=12, seconds=20)) == start + timedelta(days=1)
    assert next_run(twice, start + timedelta(days=70, minutes=2)) == start + timedelta(days=70, hours=12)
    assert next_run(schedule(start, 1, "week"), start) == start + timedelta(weeks=1)
    odd = schedule(start, 11, "week")
    now = start
    for _ in range(11):
        due = next_run(odd, now)
        assert due > now
        now = due
    assert now == start + timedelta(weeks=1)
    assert next_run(SimpleNamespace(repeat_count=None, repeat_period=None, interval_minutes=180), start) == start + timedelta(hours=3)


@pytest.mark.parametrize("anchor_day", [1, 15, 31])
@pytest.mark.parametrize("count", [1, 5, 17])
def test_exact_count_in_full_utc_months_including_february(anchor_day, count):
    start = datetime(2026, 12, anchor_day, 0, 0, tzinfo=UTC)
    item = schedule(start, count, "month")
    totals = Counter()
    now = start
    while now.year < 2029:
        due = next_run(item, now)
        assert due > now
        totals[(due.year, due.month)] += 1
        now = due
    for year in (2027, 2028):
        assert [totals[(year, month)] for month in range(1, 13)] == [count] * 12
    if count == 1 and anchor_day == 31:
        assert next_run(item, datetime(2028, 2, 1, tzinfo=UTC)).day == 29
    assert next_run(item, start + timedelta(days=87)) > start + timedelta(days=87)


@pytest.mark.parametrize("kwargs", [
    {"repeat_count": 2}, {"repeat_period": "month"},
    {"repeat_count": 0, "repeat_period": "day"}, {"repeat_count": 2.5, "repeat_period": "week"},
    {"repeat_count": 2, "repeat_period": "day"}, {"repeat_count": 97, "repeat_period": "day"},
    {"repeat_count": 1, "repeat_period": "year"},
])
def test_invalid_repeats_and_misreported_intervals(kwargs):
    with pytest.raises(ValidationError):
        ScheduleIn(task_type="snapshot_scorecard", interval_minutes=1440, **kwargs)


def test_weekdays_keep_local_time_and_skip_overdue_slots():
    start = datetime(2026, 12, 25, 20, 12, tzinfo=UTC)  # 00:12 Saturday in Dubai
    item = schedule(start, 2, "week")
    item.weekdays, item.repeat_timezone = [0, 2], "Asia/Dubai"
    monday = datetime(2026, 12, 27, 20, 12, tzinfo=UTC)
    assert next_run(item, start) == monday
    assert next_run(item, monday + timedelta(seconds=46)) == monday + timedelta(days=2)
    assert next_run(item, monday + timedelta(days=17)) == monday + timedelta(days=21)
    item.weekdays = list(range(7))
    assert next_run(item, start) == start + timedelta(days=1)


def test_weekday_clock_survives_spring_and_fall_dst_changes():
    start = datetime(2026, 3, 7, 7, 30, tzinfo=UTC)
    item = schedule(start, 1, "week")
    item.weekdays, item.repeat_timezone = [6], "America/New_York"
    assert next_run(item, start) == datetime(2026, 3, 8, 7, 30, tzinfo=UTC)
    assert next_run(item, start + timedelta(days=2)) == datetime(2026, 3, 15, 6, 30, tzinfo=UTC)
    item.repeat_anchor = datetime(2026, 10, 31, 5, 30, tzinfo=UTC)
    first = next_run(item, item.repeat_anchor)
    assert first == datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    assert next_run(item, first) == datetime(2026, 11, 8, 6, 30, tzinfo=UTC)


@pytest.mark.parametrize("weekdays,zone", [([], "UTC"), ([1, 1], "UTC"), ([2, 7], "UTC"),
                                          ([1], "UTC"), ([0, 1], "Invalid/Zone")])
def test_invalid_weekdays(weekdays, zone):
    with pytest.raises(ValidationError):
        ScheduleIn(task_type="snapshot_scorecard", interval_minutes=5040, repeat_count=2,
                   repeat_period="week", weekdays=weekdays, repeat_timezone=zone)
