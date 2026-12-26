from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.config import get_settings
from app.services.recurrence import nominal_interval
from app.services.usage import public_job_error


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class JobOut(ORMModel):
    id: uuid.UUID
    brand_id: uuid.UUID | None
    task_type: str
    params: dict[str, Any]
    status: str
    priority: int
    progress: int
    progress_message: str | None
    attempts: int
    max_attempts: int
    scheduled_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    heartbeat_at: datetime | None
    worker_id: str | None
    cancel_requested: bool
    error: str | None
    result: dict[str, Any] | None
    triggered_by: str
    created_at: datetime
    run_id: uuid.UUID | None = None
    run_label: str | None = None

    @model_validator(mode="after")
    def restrict_details(self):
        if get_settings().require_account_policy:
            self.params = {k: v for k, v in self.params.items() if k == "domain_id"}
            self.result = self.worker_id = self.heartbeat_at = self.progress_message = None
            self.error = public_job_error(self.error)
        return self


class JobRunOut(BaseModel):
    """One pipeline: the jobs enqueued together by a single action, rolled up for the Jobs list."""
    run_id: uuid.UUID
    label: str
    status: str
    triggered_by: str
    total: int
    counts: dict[str, int]
    progress: int
    task_types: list[str]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    duration_seconds: float | None


class JobLogOut(ORMModel):
    id: int
    ts: datetime
    level: str
    message: str


class EnqueueIn(BaseModel):
    task_type: str
    params: dict[str, Any] = Field(default_factory=dict)
    priority: int = 100


class ScheduleIn(BaseModel):
    task_type: str
    params: dict[str, Any] = Field(default_factory=dict)
    interval_minutes: int = Field(ge=15, le=43200)
    repeat_count: int | None = Field(default=None, ge=1, strict=True)
    repeat_period: Literal["day", "week", "month"] | None = None
    weekdays: list[int] | None = Field(default=None, min_length=1, max_length=7)
    repeat_timezone: str | None = Field(default=None, max_length=64)
    label: str | None = None
    is_enabled: bool = True

    @model_validator(mode="after")
    def validate_repeat(self):
        if (self.repeat_count is None) != (self.repeat_period is None):
            raise ValueError("A repeat needs both a count and a period.")
        if self.repeat_count and self.interval_minutes != nominal_interval(self.repeat_period, self.repeat_count):
            raise ValueError("Interval does not match the requested frequency.")
        if self.weekdays is not None:
            if (self.repeat_period != "week" or len(self.weekdays) != self.repeat_count
                    or len(set(self.weekdays)) != len(self.weekdays) or not set(self.weekdays) <= set(range(7))):
                raise ValueError("Choose distinct weekdays matching the weekly count.")
            self.weekdays.sort()
            try:
                ZoneInfo(self.repeat_timezone or "UTC")
            except (ValueError, ZoneInfoNotFoundError) as exc:
                raise ValueError("Choose a valid schedule time zone.") from exc
            self.repeat_timezone = self.repeat_timezone or "UTC"
        elif self.repeat_timezone is not None:
            raise ValueError("Time zones apply to weekday schedules.")
        return self


class ScheduleOut(ORMModel):
    id: uuid.UUID
    brand_id: uuid.UUID
    task_type: str
    params: dict[str, Any]
    interval_minutes: int
    repeat_count: int | None = None
    repeat_period: str | None = None
    weekdays: list[int] | None = None
    repeat_timezone: str | None = None
    is_enabled: bool
    next_run_at: datetime
    last_enqueued_at: datetime | None
    label: str | None
    estimated_checks: int | None = None

    @model_validator(mode="after")
    def restrict_details(self):
        if get_settings().require_account_policy:
            self.params = {k: v for k, v in self.params.items() if k == "domain_id"}
        return self
