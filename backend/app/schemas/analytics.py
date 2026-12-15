from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

HealthStatus = Literal["healthy", "caution", "overloaded"]
AlertSeverity = Literal["critical", "warning", "info"]
AlertCategory = Literal[
    "OVERDUE_TASK",
    "FEASIBILITY_OVERLOAD",
    "OVERLOADED_DAY",
    "UNSCHEDULED_TASK",
    "APPROACHING_DEADLINE_GAP",
    "EXAM_BUFFER_AT_RISK",
    "UNREBALANCED_SESSIONS",
    "TIMEZONE_MISMATCH",
    "UNMARKED_PAST_SESSIONS",
]


class WorkloadAlertOut(BaseModel):
    """Deduplicated live workload health alert with optional entity reference."""

    category: AlertCategory
    severity: AlertSeverity
    title: str
    message: str
    course_id: int | None = None
    task_id: int | None = None
    local_date: date | None = None
    shortfall_minutes: int = 0
    suggested_action: str


class DayLoadOut(BaseModel):
    """Daily study-capacity evaluation for a single local calendar date."""

    local_date: date
    daily_limit_minutes: int
    completed_minutes: int
    planned_minutes: int
    total_minutes: int
    over_by_minutes: int
    utilization_percent: float
    is_overloaded: bool


class WorkloadHealthResponse(BaseModel):
    """Combined saved-schedule diagnostics and dry-run feasibility health report."""

    status: HealthStatus
    health_score: int = Field(ge=0, le=100)
    has_academic_work: bool
    timezone: str
    horizon_days: int
    scope_semester_id: int | None = None
    scope_semester_name: str | None = None
    needs_rebalance: bool
    has_timezone_mismatch: bool
    overloaded_days_count: int
    overdue_tasks_count: int
    unscheduled_tasks_count: int
    unmarked_past_sessions_count: int
    total_shortfall_minutes: int
    alerts: list[WorkloadAlertOut]
    overloaded_days: list[DayLoadOut]
    suggestions: list[str]


class WeeklyBucketOut(BaseModel):
    """Monday-to-Sunday study-time and due-date task cohort rollup."""

    week_start: date
    week_end: date
    label: str
    completed_minutes: int
    planned_minutes: int
    stale_planned_minutes: int
    missed_minutes: int
    skipped_minutes: int
    adherence_percent: float
    tasks_due_total: int
    tasks_due_completed: int
    tasks_due_pending: int


class StreakMetricsOut(BaseModel):
    """User-wide study streaks across all completed sessions and window consistency."""

    current_streak_days: int
    longest_streak_days: int
    active_days_in_window: int
    days_elapsed_in_window: int
    consistency_percent: float


class TaskCoverageSummaryOut(BaseModel):
    """Overall task completion and study-coverage summary for the selected scope."""

    total_tasks: int
    todo_tasks: int
    in_progress_tasks: int
    completed_tasks: int
    pending_tasks: int
    overdue_tasks: int
    due_soon_tasks: int
    completion_percent: float
    total_estimated_minutes: int
    completed_minutes: int
    planned_minutes: int
    remaining_minutes: int


class TaskTypeRollupOut(BaseModel):
    """Task completion and study-coverage rollup grouped by task_type."""

    task_type: str
    total_tasks: int
    completed_tasks: int
    pending_tasks: int
    overdue_tasks: int
    estimated_minutes: int
    completed_minutes: int
    planned_minutes: int
    completion_percent: float


class CourseAnalyticsOut(BaseModel):
    """Per-course study distribution and task/topic progress."""

    course_id: int
    code: str
    title: str
    color_hex: str
    completed_minutes: int
    planned_minutes: int
    missed_minutes: int
    total_active_minutes: int
    share_percent: float
    task_count: int
    completed_task_count: int
    overdue_task_count: int
    topic_count: int
    completed_topic_count: int


class StudyAnalyticsResponse(BaseModel):
    """Windowed study analytics, user-wide streaks, and course/task breakdowns."""

    has_academic_work: bool
    timezone: str
    weeks: int
    window_start_date: date
    window_end_date: date
    scope_semester_id: int | None = None
    scope_semester_name: str | None = None
    completed_minutes: int
    planned_minutes: int
    stale_planned_minutes: int
    missed_minutes: int
    skipped_minutes: int
    adherence_percent: float
    streak: StreakMetricsOut
    task_summary: TaskCoverageSummaryOut
    task_type_breakdown: list[TaskTypeRollupOut]
    weekly_activity: list[WeeklyBucketOut]
    course_distribution: list[CourseAnalyticsOut]
