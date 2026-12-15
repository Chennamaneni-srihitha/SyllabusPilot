from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import math
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.academic_task import AcademicTask
from app.models.course import Course
from app.models.semester import Semester
from app.models.study_session import StudySession
from app.models.user import User
from app.schemas.academic import TASK_TYPE_VALUES, TaskOut
from app.schemas.analytics import (
    CourseAnalyticsOut,
    DayLoadOut,
    HealthStatus,
    StreakMetricsOut,
    StudyAnalyticsResponse,
    TaskCoverageSummaryOut,
    TaskTypeRollupOut,
    WeeklyBucketOut,
    WorkloadAlertOut,
    WorkloadHealthResponse,
)
from app.services.scheduler import (
    PreservedSessionInput,
    ScheduleResult,
    SchedulerTaskInput,
    compute_day_segments,
    generate_schedule,
    local_to_utc_safe,
    resolve_user_timezone,
)

_SQLITE_IN_CHUNK_SIZE = 500
_UNSCHEDULED_CRITICAL_HOURS = 72
_APPROACHING_DEADLINE_DAYS = 7
_RECENT_MISSED_LOOKBACK_DAYS = 14

_SEVERITY_RANK = {"critical": 0, "warning": 1, "info": 2}
_CATEGORY_RANK = {
    "OVERDUE_TASK": 0,
    "FEASIBILITY_OVERLOAD": 1,
    "OVERLOADED_DAY": 2,
    "UNSCHEDULED_TASK": 3,
    "APPROACHING_DEADLINE_GAP": 4,
    "EXAM_BUFFER_AT_RISK": 5,
    "UNREBALANCED_SESSIONS": 6,
    "TIMEZONE_MISMATCH": 7,
    "UNMARKED_PAST_SESSIONS": 8,
}


class SemesterNotFoundError(LookupError):
    """Raised when an explicit semester_id does not exist or belong to the user."""


@dataclass(frozen=True)
class TaskCoverageRollup:
    """Aggregated study-session minutes for a single academic task."""

    completed_minutes: int = 0
    planned_minutes: int = 0


def _ensure_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None or dt.utcoffset() is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_task_coverage_map(
    db: Session,
    user_id: int,
    task_ids: Sequence[int] | None = None,
    *,
    now_utc: datetime | None = None,
) -> dict[int, TaskCoverageRollup]:
    """Fetch completed and upcoming planned minutes per task in minimal GROUP BY queries."""
    if task_ids is not None and len(task_ids) == 0:
        return {}

    resolved_now = _ensure_utc(now_utc)
    completed_sum = func.coalesce(
        func.sum(
            case(
                (StudySession.status == "COMPLETED", StudySession.duration_minutes),
                else_=0,
            )
        ),
        0,
    ).label("completed_minutes")
    planned_sum = func.coalesce(
        func.sum(
            case(
                (
                    and_(
                        StudySession.status == "PLANNED",
                        StudySession.scheduled_end > resolved_now,
                    ),
                    StudySession.duration_minutes,
                ),
                else_=0,
            )
        ),
        0,
    ).label("planned_minutes")

    def _run_grouped_query(chunk_ids: list[int] | None) -> list:
        query = db.query(
            StudySession.task_id,
            completed_sum,
            planned_sum,
        ).filter(
            StudySession.user_id == user_id,
            StudySession.task_id.is_not(None),
        )
        if chunk_ids is not None:
            query = query.filter(StudySession.task_id.in_(chunk_ids))
        return query.group_by(StudySession.task_id).all()

    rows: list = []
    if task_ids is None:
        rows = _run_grouped_query(None)
    else:
        unique_ids = sorted(set(task_ids))
        for start in range(0, len(unique_ids), _SQLITE_IN_CHUNK_SIZE):
            chunk = unique_ids[start : start + _SQLITE_IN_CHUNK_SIZE]
            rows.extend(_run_grouped_query(chunk))

    return {
        row.task_id: TaskCoverageRollup(
            completed_minutes=int(row.completed_minutes or 0),
            planned_minutes=int(row.planned_minutes or 0),
        )
        for row in rows
        if row.task_id is not None
    }


def compute_task_coverage_fields(
    *,
    estimated_minutes: int,
    status: str,
    rollup: TaskCoverageRollup | None = None,
) -> tuple[int, int, int, float]:
    """Return (completed_minutes, planned_minutes, remaining_minutes, coverage_percent)."""
    completed = max(0, rollup.completed_minutes) if rollup else 0
    planned = max(0, rollup.planned_minutes) if rollup else 0

    if status == "COMPLETED":
        return completed, planned, 0, 100.0

    # Planned sessions are not yet completed, so they never reduce remaining work.
    remaining = max(0, estimated_minutes - completed)
    if estimated_minutes <= 0:
        coverage_pct = 100.0
    else:
        coverage_pct = min(
            100.0,
            round(((completed + planned) / estimated_minutes) * 100.0, 1),
        )

    return completed, planned, remaining, coverage_pct


def build_task_out(
    task: AcademicTask,
    *,
    course: Course | None = None,
    coverage: TaskCoverageRollup | None = None,
) -> TaskOut:
    """Serialize an AcademicTask into TaskOut with derived study-coverage metrics."""
    resolved_course = course or task.course
    completed_min, planned_min, remaining_min, coverage_pct = (
        compute_task_coverage_fields(
            estimated_minutes=task.estimated_minutes,
            status=task.status,
            rollup=coverage,
        )
    )

    return TaskOut(
        id=task.id,
        course_id=task.course_id,
        topic_id=task.topic_id,
        title=task.title,
        task_type=task.task_type,
        due_date=task.due_date,
        estimated_minutes=task.estimated_minutes,
        weight_percent=task.weight_percent,
        difficulty_override=task.difficulty_override,
        status=task.status,
        created_at=task.created_at,
        course_code=resolved_course.code if resolved_course else None,
        course_title=resolved_course.title if resolved_course else None,
        course_color_hex=resolved_course.color_hex if resolved_course else None,
        completed_minutes=completed_min,
        planned_minutes=planned_min,
        remaining_minutes=remaining_min,
        coverage_percent=coverage_pct,
    )


def resolve_semester_scope(
    db: Session,
    user_id: int,
    semester_id: int | None = None,
) -> tuple[int | None, str | None]:
    """Resolve explicit semester_id (404 if unowned) or default to the active semester."""
    if semester_id is not None:
        sem = (
            db.query(Semester)
            .filter(Semester.id == semester_id, Semester.user_id == user_id)
            .first()
        )
        if sem is None:
            raise SemesterNotFoundError("Semester not found.")
        return sem.id, sem.name

    active = (
        db.query(Semester)
        .filter(Semester.user_id == user_id, Semester.is_active.is_(True))
        .first()
    )
    if active is None:
        return None, None
    return active.id, active.name


def evaluate_workload_dry_run(
    *,
    user: User,
    open_tasks: Sequence[AcademicTask],
    user_sessions: Sequence[StudySession],
    now_utc: datetime,
    canonical_tz: str,
) -> ScheduleResult:
    """Run deterministic generate_schedule in memory without writing to the database."""
    scheduler_tasks = [
        SchedulerTaskInput(
            task_id=t.id,
            course_id=t.course_id,
            course_code=t.course.code,
            course_title=t.course.title,
            course_color_hex=t.course.color_hex,
            course_difficulty=t.course.difficulty_level,
            title=t.title,
            task_type=t.task_type,
            due_date=t.due_date,
            estimated_minutes=t.estimated_minutes,
            weight_percent=t.weight_percent,
            difficulty_override=t.difficulty_override,
            status=t.status,
        )
        for t in open_tasks
    ]

    preserved_inputs = [
        PreservedSessionInput(
            session_id=s.id,
            course_id=s.course_id,
            task_id=s.task_id,
            scheduled_start=s.scheduled_start,
            scheduled_end=s.scheduled_end,
            duration_minutes=s.duration_minutes,
            status=s.status,
        )
        for s in user_sessions
    ]

    return generate_schedule(
        reference_now_utc=now_utc,
        timezone_name=canonical_tz,
        weekday_max_minutes=user.weekday_max_minutes,
        weekend_max_minutes=user.weekend_max_minutes,
        default_session_minutes=user.default_session_minutes,
        tasks=scheduler_tasks,
        preserved_sessions=preserved_inputs,
        horizon_days=user.default_horizon_days,
        break_minutes=user.default_break_minutes,
        weekday_start_hour=user.weekday_start_hour,
        weekend_start_hour=user.weekend_start_hour,
    )


def _compute_horizon_day_loads(
    *,
    user: User,
    user_sessions: Sequence[StudySession],
    resolved_now: datetime,
    user_tz: ZoneInfo,
) -> tuple[list[DayLoadOut], list[DayLoadOut]]:
    """Inspect today and future horizon days only (never historical days before today)."""
    today_local = resolved_now.astimezone(user_tz).date()
    horizon_days = user.default_horizon_days
    end_date = today_local + timedelta(days=horizon_days - 1)

    horizon_start_utc = local_to_utc_safe(today_local, time(0, 0), user_tz)
    horizon_end_utc = local_to_utc_safe(
        today_local + timedelta(days=horizon_days), time(0, 0), user_tz
    )

    completed_by_day: dict[date, int] = {}
    planned_by_day: dict[date, int] = {}

    for session in user_sessions:
        s_start = _ensure_utc(session.scheduled_start)
        s_end = _ensure_utc(session.scheduled_end)
        if s_end <= horizon_start_utc or s_start >= horizon_end_utc:
            continue

        if session.status == "COMPLETED":
            for seg in compute_day_segments(s_start, s_end, user_tz):
                if today_local <= seg.local_date <= end_date:
                    completed_by_day[seg.local_date] = (
                        completed_by_day.get(seg.local_date, 0) + seg.duration_minutes
                    )
        elif session.status == "PLANNED" and s_end > resolved_now:
            # Slice only the remaining future portion so elapsed unmarked minutes
            # do not falsely inflate remaining capacity load for today.
            future_start = max(s_start, resolved_now)
            for seg in compute_day_segments(future_start, s_end, user_tz):
                if today_local <= seg.local_date <= end_date:
                    planned_by_day[seg.local_date] = (
                        planned_by_day.get(seg.local_date, 0) + seg.duration_minutes
                    )

    all_days: list[DayLoadOut] = []
    overloaded_days: list[DayLoadOut] = []
    for offset in range(horizon_days):
        day_date = today_local + timedelta(days=offset)
        daily_limit = (
            user.weekend_max_minutes
            if day_date.weekday() >= 5
            else user.weekday_max_minutes
        )
        comp_min = completed_by_day.get(day_date, 0)
        plan_min = planned_by_day.get(day_date, 0)
        total_min = comp_min + plan_min
        over_by = max(0, total_min - daily_limit)
        util_pct = (
            round((total_min / daily_limit) * 100.0, 1) if daily_limit > 0 else 0.0
        )
        item = DayLoadOut(
            local_date=day_date,
            daily_limit_minutes=daily_limit,
            completed_minutes=comp_min,
            planned_minutes=plan_min,
            total_minutes=total_min,
            over_by_minutes=over_by,
            utilization_percent=util_pct,
            is_overloaded=over_by > 0,
        )
        all_days.append(item)
        if over_by > 0:
            overloaded_days.append(item)

    return all_days, overloaded_days


def _compute_health_score(
    alerts: Sequence[WorkloadAlertOut],
    overloaded_days: Sequence[DayLoadOut],
) -> int:
    """Compute a transparent, capped 0-100 workload health score from active alerts."""
    overdue_count = 0
    feasibility_alerts: list[WorkloadAlertOut] = []
    unsched_critical = 0
    unsched_warning = 0
    gap_count = 0
    buffer_count = 0
    has_unrebalanced = False
    has_tz_mismatch = False

    for alert in alerts:
        if alert.category == "OVERDUE_TASK":
            overdue_count += 1
        elif alert.category == "FEASIBILITY_OVERLOAD":
            feasibility_alerts.append(alert)
        elif alert.category == "UNSCHEDULED_TASK":
            if alert.severity == "critical":
                unsched_critical += 1
            else:
                unsched_warning += 1
        elif alert.category == "APPROACHING_DEADLINE_GAP":
            gap_count += 1
        elif alert.category == "EXAM_BUFFER_AT_RISK":
            buffer_count += 1
        elif alert.category == "UNREBALANCED_SESSIONS":
            has_unrebalanced = True
        elif alert.category == "TIMEZONE_MISMATCH":
            has_tz_mismatch = True

    overdue_penalty = min(36, overdue_count * 18)

    feasibility_shortfall = sum(a.shortfall_minutes for a in feasibility_alerts)
    feasibility_task_pen = min(20, len(feasibility_alerts) * 10)
    feasibility_shortfall_pen = (
        min(20, math.ceil(feasibility_shortfall / 30) * 2)
        if feasibility_shortfall > 0
        else 0
    )
    feasibility_penalty = min(40, feasibility_task_pen + feasibility_shortfall_pen)

    day_penalty = min(
        24,
        sum(min(12, 8 + (day.over_by_minutes // 30)) for day in overloaded_days),
    )
    unscheduled_penalty = min(24, (unsched_critical * 12) + (unsched_warning * 6))
    gap_penalty = min(18, gap_count * 6)
    buffer_penalty = min(15, buffer_count * 5)
    rebalance_penalty = 6 if has_unrebalanced else 0
    tz_penalty = 5 if has_tz_mismatch else 0

    total_penalty = (
        overdue_penalty
        + feasibility_penalty
        + day_penalty
        + unscheduled_penalty
        + gap_penalty
        + buffer_penalty
        + rebalance_penalty
        + tz_penalty
    )
    return max(0, 100 - total_penalty)


def _derive_health_status(alerts: Sequence[WorkloadAlertOut]) -> HealthStatus:
    if any(alert.severity == "critical" for alert in alerts):
        return "overloaded"
    if any(alert.severity == "warning" for alert in alerts):
        return "caution"
    return "healthy"


def compute_workload_health(
    db: Session,
    user: User,
    *,
    semester_id: int | None = None,
    now_utc: datetime | None = None,
) -> WorkloadHealthResponse:
    """Evaluate live workload health across saved schedule state and dry-run feasibility."""
    resolved_now = _ensure_utc(now_utc)
    canonical_tz, user_tz = resolve_user_timezone(user.timezone)
    scope_semester_id, scope_semester_name = resolve_semester_scope(
        db, user.id, semester_id
    )

    course_query = db.query(Course).filter(Course.user_id == user.id)
    if scope_semester_id is not None:
        course_query = course_query.filter(Course.semester_id == scope_semester_id)
    scoped_courses = course_query.all()

    task_query = (
        db.query(AcademicTask)
        .join(Course, AcademicTask.course_id == Course.id)
        .options(joinedload(AcademicTask.course))
        .filter(AcademicTask.user_id == user.id)
    )
    if scope_semester_id is not None:
        task_query = task_query.filter(Course.semester_id == scope_semester_id)
    scoped_tasks = task_query.order_by(
        AcademicTask.due_date.asc(), AcademicTask.id.asc()
    ).all()

    all_user_sessions = (
        db.query(StudySession)
        .options(joinedload(StudySession.course))
        .filter(StudySession.user_id == user.id)
        .all()
    )
    scoped_course_ids = {c.id for c in scoped_courses}
    scoped_sessions = (
        [s for s in all_user_sessions if s.course_id in scoped_course_ids]
        if scope_semester_id is not None
        else all_user_sessions
    )

    has_academic_work = bool(scoped_courses or scoped_tasks or scoped_sessions)
    if not has_academic_work:
        return WorkloadHealthResponse(
            status="healthy",
            health_score=100,
            has_academic_work=False,
            timezone=canonical_tz,
            horizon_days=user.default_horizon_days,
            scope_semester_id=scope_semester_id,
            scope_semester_name=scope_semester_name,
            needs_rebalance=False,
            has_timezone_mismatch=False,
            overloaded_days_count=0,
            overdue_tasks_count=0,
            unscheduled_tasks_count=0,
            unmarked_past_sessions_count=0,
            total_shortfall_minutes=0,
            alerts=[],
            overloaded_days=[],
            suggestions=[
                "Create a course and add assignments or exams to track workload health."
            ],
        )

    open_tasks = [t for t in scoped_tasks if t.status != "COMPLETED"]
    coverage_map = get_task_coverage_map(
        db,
        user.id,
        [t.id for t in open_tasks],
        now_utc=resolved_now,
    )

    dry_run = evaluate_workload_dry_run(
        user=user,
        open_tasks=open_tasks,
        user_sessions=all_user_sessions,
        now_utc=resolved_now,
        canonical_tz=canonical_tz,
    )
    unscheduled_by_task = {
        u.task_id: u.unscheduled_minutes for u in dry_run.unscheduled_tasks
    }
    buffer_relaxed_task_ids = {
        w.task_id for w in dry_run.warnings if w.warning_type == "BUFFER_RELAXED"
    }

    _, overloaded_days = _compute_horizon_day_loads(
        user=user,
        user_sessions=all_user_sessions,
        resolved_now=resolved_now,
        user_tz=user_tz,
    )

    alerts: list[WorkloadAlertOut] = []
    seen_keys: set[tuple[str, str, str]] = set()
    sort_anchors: dict[int, tuple[int, int, str, int]] = {}

    def _add_alert(alert: WorkloadAlertOut, sort_date_key: str = "9999-12-31") -> None:
        entity_key = (
            alert.category,
            "task" if alert.task_id is not None else ("day" if alert.local_date else "global"),
            str(alert.task_id or alert.local_date or "summary"),
        )
        if entity_key in seen_keys:
            return
        seen_keys.add(entity_key)
        sort_anchors[id(alert)] = (
            _SEVERITY_RANK[alert.severity],
            _CATEGORY_RANK[alert.category],
            sort_date_key,
            alert.task_id or 0,
        )
        alerts.append(alert)

    overdue_tasks_count = 0
    flagged_primary_task_ids: set[int] = set()
    urgent_cutoff = resolved_now + timedelta(hours=_UNSCHEDULED_CRITICAL_HOURS)
    approaching_cutoff = resolved_now + timedelta(days=_APPROACHING_DEADLINE_DAYS)

    # Task-level deduplicated diagnostics (completed tasks are never overdue or flagged).
    for task in open_tasks:
        rollup = coverage_map.get(task.id)
        completed_min, planned_min, remaining_min, _ = compute_task_coverage_fields(
            estimated_minutes=task.estimated_minutes,
            status=task.status,
            rollup=rollup,
        )
        due_utc = _ensure_utc(task.due_date)
        due_local_str = due_utc.astimezone(user_tz).date().isoformat()
        course_label = task.course.code if task.course else "Course"
        dry_shortfall = unscheduled_by_task.get(task.id, 0)

        if due_utc < resolved_now:
            overdue_tasks_count += 1
            flagged_primary_task_ids.add(task.id)
            _add_alert(
                WorkloadAlertOut(
                    category="OVERDUE_TASK",
                    severity="critical",
                    title=f"Overdue: {course_label} — {task.title}",
                    message=(
                        f"{course_label}: {task.title} passed its deadline on "
                        f"{due_local_str} with {remaining_min} min remaining."
                    ),
                    course_id=task.course_id,
                    task_id=task.id,
                    shortfall_minutes=dry_shortfall,
                    suggested_action="Complete catch-up study sessions or mark this task Completed.",
                ),
                sort_date_key=due_local_str,
            )
            continue

        if dry_shortfall > 0:
            flagged_primary_task_ids.add(task.id)
            _add_alert(
                WorkloadAlertOut(
                    category="FEASIBILITY_OVERLOAD",
                    severity="critical",
                    title=f"Capacity Shortfall: {course_label} — {task.title}",
                    message=(
                        f"Current daily limits leave {dry_shortfall} min unschedulable "
                        f"before {course_label}: {task.title} is due ({due_local_str})."
                    ),
                    course_id=task.course_id,
                    task_id=task.id,
                    shortfall_minutes=dry_shortfall,
                    suggested_action="Increase daily study limits in Preferences or adjust task estimates.",
                ),
                sort_date_key=due_local_str,
            )
            continue

        if remaining_min > 0 and completed_min + planned_min == 0:
            severity = "critical" if due_utc <= urgent_cutoff else "warning"
            _add_alert(
                WorkloadAlertOut(
                    category="UNSCHEDULED_TASK",
                    severity=severity,
                    title=f"Unscheduled Task: {course_label} — {task.title}",
                    message=(
                        f"{course_label}: {task.title} ({remaining_min} min remaining, "
                        f"due {due_local_str}) has no scheduled study sessions."
                    ),
                    course_id=task.course_id,
                    task_id=task.id,
                    shortfall_minutes=remaining_min,
                    suggested_action="Click Generate / Rebalance Plan to schedule study blocks.",
                ),
                sort_date_key=due_local_str,
            )
        elif remaining_min > 0 and due_utc <= approaching_cutoff and planned_min < remaining_min:
            gap_minutes = remaining_min - planned_min
            _add_alert(
                WorkloadAlertOut(
                    category="APPROACHING_DEADLINE_GAP",
                    severity="warning",
                    title=f"Approaching Deadline Gap: {course_label} — {task.title}",
                    message=(
                        f"{course_label}: {task.title} is due {due_local_str}, with "
                        f"{gap_minutes} of {remaining_min} remaining min not yet planned."
                    ),
                    course_id=task.course_id,
                    task_id=task.id,
                    shortfall_minutes=gap_minutes,
                    suggested_action="Click Generate / Rebalance Plan to fill remaining study time.",
                ),
                sort_date_key=due_local_str,
            )

        if task.id in buffer_relaxed_task_ids and task.id not in flagged_primary_task_ids:
            _add_alert(
                WorkloadAlertOut(
                    category="EXAM_BUFFER_AT_RISK",
                    severity="warning",
                    title=f"Exam Buffer Tight: {course_label} — {task.title}",
                    message=(
                        f"Your 1-day exam prep buffer for {course_label}: {task.title} "
                        f"had to be relaxed into exam-day pre-deadline hours."
                    ),
                    course_id=task.course_id,
                    task_id=task.id,
                    suggested_action="Increase daily capacity or start earlier to preserve your exam buffer.",
                ),
                sort_date_key=due_local_str,
            )

    for day_load in overloaded_days:
        _add_alert(
            WorkloadAlertOut(
                category="OVERLOADED_DAY",
                severity="critical",
                title=f"Overloaded Day ({day_load.local_date.isoformat()})",
                message=(
                    f"{day_load.local_date.isoformat()} has {day_load.total_minutes} min "
                    f"against a {day_load.daily_limit_minutes} min daily limit "
                    f"(+{day_load.over_by_minutes} min over)."
                ),
                local_date=day_load.local_date,
                shortfall_minutes=day_load.over_by_minutes,
                suggested_action="Rebalance your plan or increase your daily limit in Preferences.",
            ),
            sort_date_key=day_load.local_date.isoformat(),
        )

    # Canonical timezone mismatch check across active future PLANNED sessions in scope.
    tz_mismatch_count = sum(
        1
        for s in scoped_sessions
        if s.status == "PLANNED"
        and _ensure_utc(s.scheduled_end) > resolved_now
        and resolve_user_timezone(s.scheduled_timezone)[0] != canonical_tz
    )
    has_timezone_mismatch = tz_mismatch_count > 0
    if has_timezone_mismatch:
        _add_alert(
            WorkloadAlertOut(
                category="TIMEZONE_MISMATCH",
                severity="warning",
                title="Timezone Changed Since Last Plan",
                message=(
                    f"{tz_mismatch_count} upcoming study block(s) were generated in a "
                    f"different timezone than your saved {canonical_tz} preference."
                ),
                suggested_action="Rebalance your study plan to align blocks to your current timezone.",
            )
        )

    # Recent MISSED/SKIPPED sessions linked to open tasks with unplanned work.
    recent_cutoff = resolved_now - timedelta(days=_RECENT_MISSED_LOOKBACK_DAYS)
    open_tasks_with_gap = {
        t.id
        for t in open_tasks
        if compute_task_coverage_fields(
            estimated_minutes=t.estimated_minutes,
            status=t.status,
            rollup=coverage_map.get(t.id),
        )[2]
        > (coverage_map[t.id].planned_minutes if t.id in coverage_map else 0)
    }
    unrebalanced_missed_count = sum(
        1
        for s in scoped_sessions
        if s.status in ("MISSED", "SKIPPED")
        and _ensure_utc(s.scheduled_end) >= recent_cutoff
        and (s.task_id in open_tasks_with_gap or (s.task_id is None and bool(open_tasks_with_gap)))
    )
    if unrebalanced_missed_count > 0:
        _add_alert(
            WorkloadAlertOut(
                category="UNREBALANCED_SESSIONS",
                severity="warning",
                title="Missed or Skipped Sessions Need Rebalancing",
                message=(
                    f"{unrebalanced_missed_count} recent missed/skipped block(s) leave "
                    f"upcoming task time unscheduled."
                ),
                suggested_action="Run Generate / Rebalance Plan to reschedule remaining task time.",
            )
        )

    # Fully elapsed unmarked PLANNED sessions (info reminder only).
    unmarked_past_sessions_count = sum(
        1
        for s in scoped_sessions
        if s.status == "PLANNED" and _ensure_utc(s.scheduled_end) <= resolved_now
    )
    if unmarked_past_sessions_count > 0:
        _add_alert(
            WorkloadAlertOut(
                category="UNMARKED_PAST_SESSIONS",
                severity="info",
                title="Past Study Sessions Awaiting Status Update",
                message=(
                    f"{unmarked_past_sessions_count} past planned block(s) have ended "
                    f"and are still marked Planned."
                ),
                suggested_action="Mark finished blocks as Completed, Missed, or Skipped.",
            )
        )

    alerts.sort(key=lambda a: sort_anchors[id(a)])

    current_planned_open = sum(
        coverage_map[t.id].planned_minutes if t.id in coverage_map else 0
        for t in open_tasks
    )
    rebalance_categories = {
        "UNSCHEDULED_TASK",
        "APPROACHING_DEADLINE_GAP",
        "UNREBALANCED_SESSIONS",
        "TIMEZONE_MISMATCH",
        "OVERLOADED_DAY",
    }
    needs_rebalance = (
        any(a.category in rebalance_categories for a in alerts)
        or current_planned_open < dry_run.total_planned_minutes
    )

    total_shortfall_minutes = sum(
        u.unscheduled_minutes for u in dry_run.unscheduled_tasks
    )
    health_score = _compute_health_score(alerts, overloaded_days)
    status = _derive_health_status(alerts)

    suggestions: list[str] = []
    if overdue_tasks_count > 0:
        suggestions.append(
            "Focus on overdue deliverables first or mark already finished tasks as Completed."
        )
    if total_shortfall_minutes > 0:
        suggestions.append(
            f"{total_shortfall_minutes} min of study work cannot fit before deadlines under current limits. Increase daily study limits in Preferences or adjust estimates."
        )
    if needs_rebalance:
        suggestions.append(
            "Click Generate / Rebalance Plan on Study Plan to place unscheduled work and realign blocks."
        )
    if unmarked_past_sessions_count > 0:
        suggestions.append(
            f"Update {unmarked_past_sessions_count} past planned block(s) to Completed, Missed, or Skipped to keep analytics accurate."
        )
    if not suggestions:
        suggestions.append(
            "Your study workload is well-balanced within your daily study limits."
        )

    return WorkloadHealthResponse(
        status=status,
        health_score=health_score,
        has_academic_work=True,
        timezone=canonical_tz,
        horizon_days=user.default_horizon_days,
        scope_semester_id=scope_semester_id,
        scope_semester_name=scope_semester_name,
        needs_rebalance=needs_rebalance,
        has_timezone_mismatch=has_timezone_mismatch,
        overloaded_days_count=len(overloaded_days),
        overdue_tasks_count=overdue_tasks_count,
        unscheduled_tasks_count=len(dry_run.unscheduled_tasks),
        unmarked_past_sessions_count=unmarked_past_sessions_count,
        total_shortfall_minutes=total_shortfall_minutes,
        alerts=alerts,
        overloaded_days=overloaded_days,
        suggestions=suggestions,
    )


def _compute_adherence_percent(
    *,
    completed_minutes: int,
    missed_minutes: int,
    skipped_minutes: int,
    stale_planned_minutes: int,
) -> float:
    resolved_past = (
        completed_minutes + missed_minutes + skipped_minutes + stale_planned_minutes
    )
    if resolved_past <= 0:
        return 0.0
    return round((completed_minutes / resolved_past) * 100.0, 1)


def _compute_user_streaks(
    *,
    completed_intervals: Sequence[tuple[datetime, datetime]],
    today_local: date,
    window_start_date: date,
    user_tz: ZoneInfo,
) -> StreakMetricsOut:
    """Calculate user-wide study streaks across ALL semesters and window consistency."""
    completed_dates: set[date] = set()
    for raw_start, raw_end in completed_intervals:
        s_start = _ensure_utc(raw_start)
        s_end = _ensure_utc(raw_end)
        for seg in compute_day_segments(s_start, s_end, user_tz):
            if seg.duration_minutes > 0:
                completed_dates.add(seg.local_date)

    # Ignore any future-dated completed anomalies beyond today_local for current streak.
    if today_local in completed_dates:
        anchor = today_local
    elif (today_local - timedelta(days=1)) in completed_dates:
        anchor = today_local - timedelta(days=1)
    else:
        anchor = None

    current_streak = 0
    if anchor is not None:
        cursor = anchor
        while cursor in completed_dates:
            current_streak += 1
            cursor = cursor - timedelta(days=1)

    longest_streak = 0
    if completed_dates:
        sorted_dates = sorted(completed_dates)
        run = 1
        longest_streak = 1
        for prev_d, curr_d in zip(sorted_dates, sorted_dates[1:]):
            if curr_d == prev_d + timedelta(days=1):
                run += 1
                if run > longest_streak:
                    longest_streak = run
            else:
                run = 1

    active_days_in_window = sum(
        1 for d in completed_dates if window_start_date <= d <= today_local
    )
    days_elapsed_in_window = max(1, (today_local - window_start_date).days + 1)
    consistency_pct = round(
        (active_days_in_window / days_elapsed_in_window) * 100.0, 1
    )

    return StreakMetricsOut(
        current_streak_days=current_streak,
        longest_streak_days=longest_streak,
        active_days_in_window=active_days_in_window,
        days_elapsed_in_window=days_elapsed_in_window,
        consistency_percent=consistency_pct,
    )


def compute_study_analytics(
    db: Session,
    user: User,
    *,
    weeks: int = 6,
    semester_id: int | None = None,
    now_utc: datetime | None = None,
) -> StudyAnalyticsResponse:
    """Compute windowed weekly analytics, adherence, course distribution, task rollups, and user-wide streaks."""
    resolved_now = _ensure_utc(now_utc)
    canonical_tz, user_tz = resolve_user_timezone(user.timezone)
    scope_semester_id, scope_semester_name = resolve_semester_scope(
        db, user.id, semester_id
    )

    today_local = resolved_now.astimezone(user_tz).date()
    current_week_start = today_local - timedelta(days=today_local.weekday())
    window_start_date = current_week_start - timedelta(weeks=weeks - 1)
    window_end_date = current_week_start + timedelta(days=6)

    window_start_utc = local_to_utc_safe(window_start_date, time(0, 0), user_tz)
    window_end_utc = local_to_utc_safe(
        window_end_date + timedelta(days=1), time(0, 0), user_tz
    )

    course_query = (
        db.query(Course)
        .options(selectinload(Course.topics))
        .filter(Course.user_id == user.id)
    )
    if scope_semester_id is not None:
        course_query = course_query.filter(Course.semester_id == scope_semester_id)
    scoped_courses = course_query.order_by(Course.code.asc(), Course.id.asc()).all()

    task_query = (
        db.query(AcademicTask)
        .join(Course, AcademicTask.course_id == Course.id)
        .filter(AcademicTask.user_id == user.id)
    )
    if scope_semester_id is not None:
        task_query = task_query.filter(Course.semester_id == scope_semester_id)
    scoped_tasks = task_query.order_by(
        AcademicTask.due_date.asc(), AcademicTask.id.asc()
    ).all()

    coverage_map = get_task_coverage_map(
        db,
        user.id,
        [t.id for t in scoped_tasks],
        now_utc=resolved_now,
    )

    session_query = (
        db.query(StudySession)
        .join(Course, StudySession.course_id == Course.id)
        .filter(
            StudySession.user_id == user.id,
            StudySession.scheduled_start < window_end_utc,
            StudySession.scheduled_end > window_start_utc,
        )
    )
    if scope_semester_id is not None:
        session_query = session_query.filter(Course.semester_id == scope_semester_id)
    window_sessions = session_query.all()

    # Streaks span ALL completed sessions across every semester for this user.
    completed_streak_intervals = (
        db.query(StudySession.scheduled_start, StudySession.scheduled_end)
        .filter(
            StudySession.user_id == user.id,
            StudySession.status == "COMPLETED",
        )
        .all()
    )
    streak = _compute_user_streaks(
        completed_intervals=completed_streak_intervals,
        today_local=today_local,
        window_start_date=window_start_date,
        user_tz=user_tz,
    )

    # Pre-initialize Monday-Sunday buckets oldest -> newest.
    weekly_stats: list[dict[str, int]] = [
        {
            "completed_minutes": 0,
            "planned_minutes": 0,
            "stale_planned_minutes": 0,
            "missed_minutes": 0,
            "skipped_minutes": 0,
            "tasks_due_total": 0,
            "tasks_due_completed": 0,
        }
        for _ in range(weeks)
    ]

    course_minutes: dict[int, dict[str, int]] = {
        c.id: {"completed": 0, "planned": 0, "missed": 0} for c in scoped_courses
    }

    def _credit_segment(
        *,
        local_day: date,
        minutes: int,
        bucket_key: str,
        course_id: int,
    ) -> None:
        if not (window_start_date <= local_day <= window_end_date) or minutes <= 0:
            return
        week_idx = (local_day - window_start_date).days // 7
        if 0 <= week_idx < weeks:
            weekly_stats[week_idx][bucket_key] += minutes

        c_entry = course_minutes.get(course_id)
        if c_entry is not None:
            if bucket_key == "completed_minutes":
                c_entry["completed"] += minutes
            elif bucket_key == "planned_minutes":
                c_entry["planned"] += minutes
            elif bucket_key == "missed_minutes":
                c_entry["missed"] += minutes

    for session in window_sessions:
        s_start = _ensure_utc(session.scheduled_start)
        s_end = _ensure_utc(session.scheduled_end)

        if session.status == "COMPLETED":
            for seg in compute_day_segments(s_start, s_end, user_tz):
                _credit_segment(
                    local_day=seg.local_date,
                    minutes=seg.duration_minutes,
                    bucket_key="completed_minutes",
                    course_id=session.course_id,
                )
        elif session.status == "MISSED":
            for seg in compute_day_segments(s_start, s_end, user_tz):
                _credit_segment(
                    local_day=seg.local_date,
                    minutes=seg.duration_minutes,
                    bucket_key="missed_minutes",
                    course_id=session.course_id,
                )
        elif session.status == "SKIPPED":
            for seg in compute_day_segments(s_start, s_end, user_tz):
                _credit_segment(
                    local_day=seg.local_date,
                    minutes=seg.duration_minutes,
                    bucket_key="skipped_minutes",
                    course_id=session.course_id,
                )
        elif session.status == "PLANNED":
            # Split around resolved_now into disjoint elapsed vs. future intervals
            # so in-progress sessions never double-count elapsed time as upcoming.
            elapsed_end = min(s_end, resolved_now)
            if elapsed_end > s_start:
                for seg in compute_day_segments(s_start, elapsed_end, user_tz):
                    _credit_segment(
                        local_day=seg.local_date,
                        minutes=seg.duration_minutes,
                        bucket_key="stale_planned_minutes",
                        course_id=session.course_id,
                    )

            future_start = max(s_start, resolved_now)
            if s_end > future_start:
                for seg in compute_day_segments(future_start, s_end, user_tz):
                    _credit_segment(
                        local_day=seg.local_date,
                        minutes=seg.duration_minutes,
                        bucket_key="planned_minutes",
                        course_id=session.course_id,
                    )

    # Task completion summary, course task counts, due-cohort weekly buckets, and task types.
    todo_tasks = 0
    in_progress_tasks = 0
    completed_tasks = 0
    overdue_tasks = 0
    due_soon_tasks = 0
    total_estimated = 0
    total_task_completed_min = 0
    total_task_planned_min = 0
    total_task_remaining_min = 0
    due_soon_cutoff = resolved_now + timedelta(days=_APPROACHING_DEADLINE_DAYS)

    course_task_counts: dict[int, dict[str, int]] = {
        c.id: {"total": 0, "completed": 0, "overdue": 0} for c in scoped_courses
    }
    type_accumulators: dict[str, dict[str, int]] = {
        task_type: {
            "total": 0,
            "completed": 0,
            "overdue": 0,
            "estimated": 0,
            "completed_min": 0,
            "planned_min": 0,
        }
        for task_type in TASK_TYPE_VALUES
    }

    for task in scoped_tasks:
        rollup = coverage_map.get(task.id)
        comp_min, plan_min, rem_min, _ = compute_task_coverage_fields(
            estimated_minutes=task.estimated_minutes,
            status=task.status,
            rollup=rollup,
        )
        due_utc = _ensure_utc(task.due_date)
        is_completed = task.status == "COMPLETED"
        is_overdue = (not is_completed) and (due_utc < resolved_now)
        is_due_soon = (not is_completed) and (resolved_now <= due_utc <= due_soon_cutoff)

        if task.status == "TODO":
            todo_tasks += 1
        elif task.status == "IN_PROGRESS":
            in_progress_tasks += 1
        elif is_completed:
            completed_tasks += 1

        if is_overdue:
            overdue_tasks += 1
        if is_due_soon:
            due_soon_tasks += 1

        total_estimated += task.estimated_minutes
        total_task_completed_min += comp_min
        total_task_planned_min += plan_min
        total_task_remaining_min += rem_min

        ct = course_task_counts.get(task.course_id)
        if ct is not None:
            ct["total"] += 1
            if is_completed:
                ct["completed"] += 1
            if is_overdue:
                ct["overdue"] += 1

        ta = type_accumulators.setdefault(
            task.task_type,
            {
                "total": 0,
                "completed": 0,
                "overdue": 0,
                "estimated": 0,
                "completed_min": 0,
                "planned_min": 0,
            },
        )
        ta["total"] += 1
        if is_completed:
            ta["completed"] += 1
        if is_overdue:
            ta["overdue"] += 1
        ta["estimated"] += task.estimated_minutes
        ta["completed_min"] += comp_min
        ta["planned_min"] += plan_min

        due_local_day = due_utc.astimezone(user_tz).date()
        if window_start_date <= due_local_day <= window_end_date:
            week_idx = (due_local_day - window_start_date).days // 7
            if 0 <= week_idx < weeks:
                weekly_stats[week_idx]["tasks_due_total"] += 1
                if is_completed:
                    weekly_stats[week_idx]["tasks_due_completed"] += 1

    weekly_activity: list[WeeklyBucketOut] = []
    for idx, stats in enumerate(weekly_stats):
        w_start = window_start_date + timedelta(weeks=idx)
        w_end = w_start + timedelta(days=6)
        due_total = stats["tasks_due_total"]
        due_comp = stats["tasks_due_completed"]
        weekly_activity.append(
            WeeklyBucketOut(
                week_start=w_start,
                week_end=w_end,
                label=f"{w_start.strftime('%b')} {w_start.day}",
                completed_minutes=stats["completed_minutes"],
                planned_minutes=stats["planned_minutes"],
                stale_planned_minutes=stats["stale_planned_minutes"],
                missed_minutes=stats["missed_minutes"],
                skipped_minutes=stats["skipped_minutes"],
                adherence_percent=_compute_adherence_percent(
                    completed_minutes=stats["completed_minutes"],
                    missed_minutes=stats["missed_minutes"],
                    skipped_minutes=stats["skipped_minutes"],
                    stale_planned_minutes=stats["stale_planned_minutes"],
                ),
                tasks_due_total=due_total,
                tasks_due_completed=due_comp,
                tasks_due_pending=due_total - due_comp,
            )
        )

    total_window_completed = sum(w.completed_minutes for w in weekly_activity)
    total_window_planned = sum(w.planned_minutes for w in weekly_activity)
    total_window_stale = sum(w.stale_planned_minutes for w in weekly_activity)
    total_window_missed = sum(w.missed_minutes for w in weekly_activity)
    total_window_skipped = sum(w.skipped_minutes for w in weekly_activity)

    total_active_across_courses = sum(
        entry["completed"] + entry["planned"] for entry in course_minutes.values()
    )
    course_distribution: list[CourseAnalyticsOut] = []
    for course in scoped_courses:
        cm = course_minutes[course.id]
        ct = course_task_counts[course.id]
        active_min = cm["completed"] + cm["planned"]
        share_pct = (
            round((active_min / total_active_across_courses) * 100.0, 1)
            if total_active_across_courses > 0
            else 0.0
        )
        course_distribution.append(
            CourseAnalyticsOut(
                course_id=course.id,
                code=course.code,
                title=course.title,
                color_hex=course.color_hex,
                completed_minutes=cm["completed"],
                planned_minutes=cm["planned"],
                missed_minutes=cm["missed"],
                total_active_minutes=active_min,
                share_percent=share_pct,
                task_count=ct["total"],
                completed_task_count=ct["completed"],
                overdue_task_count=ct["overdue"],
                topic_count=len(course.topics),
                completed_topic_count=sum(
                    1 for topic in course.topics if topic.is_completed
                ),
            )
        )

    total_tasks = len(scoped_tasks)
    pending_tasks = total_tasks - completed_tasks
    task_summary = TaskCoverageSummaryOut(
        total_tasks=total_tasks,
        todo_tasks=todo_tasks,
        in_progress_tasks=in_progress_tasks,
        completed_tasks=completed_tasks,
        pending_tasks=pending_tasks,
        overdue_tasks=overdue_tasks,
        due_soon_tasks=due_soon_tasks,
        completion_percent=(
            round((completed_tasks / total_tasks) * 100.0, 1) if total_tasks > 0 else 0.0
        ),
        total_estimated_minutes=total_estimated,
        completed_minutes=total_task_completed_min,
        planned_minutes=total_task_planned_min,
        remaining_minutes=total_task_remaining_min,
    )

    task_type_breakdown = [
        TaskTypeRollupOut(
            task_type=task_type,
            total_tasks=acc["total"],
            completed_tasks=acc["completed"],
            pending_tasks=acc["total"] - acc["completed"],
            overdue_tasks=acc["overdue"],
            estimated_minutes=acc["estimated"],
            completed_minutes=acc["completed_min"],
            planned_minutes=acc["planned_min"],
            completion_percent=(
                round((acc["completed"] / acc["total"]) * 100.0, 1)
                if acc["total"] > 0
                else 0.0
            ),
        )
        for task_type, acc in type_accumulators.items()
        if acc["total"] > 0
    ]

    has_academic_work = bool(scoped_courses or scoped_tasks or window_sessions)

    return StudyAnalyticsResponse(
        has_academic_work=has_academic_work,
        timezone=canonical_tz,
        weeks=weeks,
        window_start_date=window_start_date,
        window_end_date=window_end_date,
        scope_semester_id=scope_semester_id,
        scope_semester_name=scope_semester_name,
        completed_minutes=total_window_completed,
        planned_minutes=total_window_planned,
        stale_planned_minutes=total_window_stale,
        missed_minutes=total_window_missed,
        skipped_minutes=total_window_skipped,
        adherence_percent=_compute_adherence_percent(
            completed_minutes=total_window_completed,
            missed_minutes=total_window_missed,
            skipped_minutes=total_window_skipped,
            stale_planned_minutes=total_window_stale,
        ),
        streak=streak,
        task_summary=task_summary,
        task_type_breakdown=task_type_breakdown,
        weekly_activity=weekly_activity,
        course_distribution=course_distribution,
    )
