from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

SessionStatus = Literal["PLANNED", "COMPLETED", "MISSED", "SKIPPED"]
WarningType = Literal["OVERLOAD", "OVERDUE", "BUFFER_RELAXED"]


class ScheduleGenerateRequest(BaseModel):
    """Parameters controlling deterministic schedule generation/rebalancing."""

    semester_id: int | None = Field(default=None, gt=0)
    horizon_days: int | None = Field(default=None, ge=1, le=60)
    break_minutes: int | None = Field(default=None, ge=0, le=30)
    weekday_start_hour: int | None = Field(default=None, ge=0, le=23)
    weekend_start_hour: int | None = Field(default=None, ge=0, le=23)

    @model_validator(mode="after")
    def reject_null_schedule_options(self):
        for field_name in (
            "horizon_days",
            "break_minutes",
            "weekday_start_hour",
            "weekend_start_hour",
        ):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        return self


class SessionDaySegmentOut(BaseModel):
    """Per-day projection of a study session with exact UTC bounds and DST fold."""

    local_date: date
    segment_start_utc: datetime
    segment_end_utc: datetime
    start_local_iso: str
    end_local_iso: str
    start_fold: int
    end_fold: int
    start_label: str
    end_label: str
    duration_minutes: int
    is_continuation: bool
    continues_next_day: bool


class StudySessionOut(BaseModel):
    """Study session response combining UTC source-of-truth and local projections."""

    id: int
    course_id: int
    task_id: int | None
    title: str
    status: SessionStatus
    notes: str | None
    duration_minutes: int
    scheduled_start: datetime
    scheduled_end: datetime
    scheduled_date: date
    scheduled_timezone: str
    local_start_date: date
    local_start_time: str
    local_end_date: date
    local_end_time: str
    crosses_midnight: bool
    day_segments: list[SessionDaySegmentOut]
    course_code: str | None = None
    course_title: str | None = None
    course_color_hex: str | None = None
    created_at: datetime


class ScheduleWarningOut(BaseModel):
    warning_type: WarningType
    task_id: int
    task_title: str
    course_code: str
    due_date: datetime
    shortfall_minutes: int
    message: str


class UnscheduledTaskOut(BaseModel):
    task_id: int
    task_title: str
    course_code: str
    due_date: datetime
    unscheduled_minutes: int
    is_overdue: bool


class ScheduleSummaryOut(BaseModel):
    total_planned_minutes: int
    total_sessions_created: int
    horizon_start_date: date
    horizon_end_date: date
    timezone: str


class ScheduleGenerateResponse(BaseModel):
    sessions: list[StudySessionOut]
    warnings: list[ScheduleWarningOut]
    unscheduled_tasks: list[UnscheduledTaskOut]
    summary: ScheduleSummaryOut


class TodayScheduleResponse(BaseModel):
    date: date
    timezone: str
    daily_limit_minutes: int
    completed_minutes: int
    planned_minutes: int
    sessions: list[StudySessionOut]


class SessionUpdateRequest(BaseModel):
    status: SessionStatus | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_non_null_status(self):
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("status cannot be null.")
        return self
