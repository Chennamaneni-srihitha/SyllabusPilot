from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.database import get_db, immediate_transaction
from app.models.academic_task import AcademicTask
from app.models.course import Course
from app.models.semester import Semester
from app.models.study_session import StudySession
from app.models.user import User
from app.schemas.schedule import (
    ScheduleGenerateRequest,
    ScheduleGenerateResponse,
    ScheduleSummaryOut,
    ScheduleWarningOut,
    SessionDaySegmentOut,
    SessionStatus,
    SessionUpdateRequest,
    StudySessionOut,
    TodayScheduleResponse,
    UnscheduledTaskOut,
)
from app.services.ics_exporter import (
    IcsSessionInput,
    IcsTaskInput,
    build_calendar_ics,
)
from app.services.scheduler import (
    PreservedSessionInput,
    SchedulerTaskInput,
    compute_day_segments,
    generate_schedule,
    local_to_utc_safe,
    resolve_user_timezone,
)
from app.utils.security import get_current_user

router = APIRouter(tags=["Study Schedule"])


def _serialize_session(
    session: StudySession,
    user_tz: ZoneInfo,
    course: Course | None = None,
) -> StudySessionOut:
    resolved_course = course or session.course
    start_utc = session.scheduled_start.astimezone(timezone.utc)
    end_utc = session.scheduled_end.astimezone(timezone.utc)
    start_local = start_utc.astimezone(user_tz)
    end_local = end_utc.astimezone(user_tz)

    segments = compute_day_segments(start_utc, end_utc, user_tz)
    inclusive_end_date = (end_utc - timedelta(microseconds=1)).astimezone(user_tz).date()
    crosses_midnight = inclusive_end_date > start_local.date()

    return StudySessionOut(
        id=session.id,
        course_id=session.course_id,
        task_id=session.task_id,
        title=session.title,
        status=session.status,
        notes=session.notes,
        duration_minutes=session.duration_minutes,
        scheduled_start=start_utc,
        scheduled_end=end_utc,
        scheduled_date=session.scheduled_date,
        scheduled_timezone=session.scheduled_timezone,
        local_start_date=start_local.date(),
        local_start_time=start_local.strftime("%H:%M"),
        local_end_date=end_local.date(),
        local_end_time=end_local.strftime("%H:%M"),
        crosses_midnight=crosses_midnight,
        day_segments=[
            SessionDaySegmentOut(
                local_date=seg.local_date,
                segment_start_utc=seg.segment_start_utc,
                segment_end_utc=seg.segment_end_utc,
                start_local_iso=seg.start_local_iso,
                end_local_iso=seg.end_local_iso,
                start_fold=seg.start_fold,
                end_fold=seg.end_fold,
                start_label=seg.start_label,
                end_label=seg.end_label,
                duration_minutes=seg.duration_minutes,
                is_continuation=seg.is_continuation,
                continues_next_day=seg.continues_next_day,
            )
            for seg in segments
        ],
        course_code=resolved_course.code if resolved_course else None,
        course_title=resolved_course.title if resolved_course else None,
        course_color_hex=resolved_course.color_hex if resolved_course else None,
        created_at=session.created_at,
    )


def _get_owned_session(db: Session, user_id: int, session_id: int) -> StudySession:
    session = (
        db.query(StudySession)
        .options(joinedload(StudySession.course))
        .filter(StudySession.id == session_id, StudySession.user_id == user_id)
        .first()
    )
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Study session not found.",
        )
    return session


@router.post("/api/schedule/generate", response_model=ScheduleGenerateResponse)
def generate_study_schedule(
    payload: ScheduleGenerateRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Deterministically generate/rebalance future PLANNED study sessions."""
    req = payload or ScheduleGenerateRequest()
    user_id = current_user.id
    weekday_max = current_user.weekday_max_minutes
    weekend_max = current_user.weekend_max_minutes
    default_session_min = current_user.default_session_minutes
    horizon_days = (
        req.horizon_days
        if req.horizon_days is not None
        else current_user.default_horizon_days
    )
    break_minutes = (
        req.break_minutes
        if req.break_minutes is not None
        else current_user.default_break_minutes
    )
    weekday_start_hour = (
        req.weekday_start_hour
        if req.weekday_start_hour is not None
        else current_user.weekday_start_hour
    )
    weekend_start_hour = (
        req.weekend_start_hour
        if req.weekend_start_hour is not None
        else current_user.weekend_start_hour
    )
    canonical_tz, user_tz = resolve_user_timezone(current_user.timezone)

    reference_now_utc = datetime.now(timezone.utc)

    with immediate_transaction(db) as tx_db:
        target_semester_id = req.semester_id
        if target_semester_id is not None:
            owned_sem = (
                tx_db.query(Semester)
                .filter(Semester.id == target_semester_id, Semester.user_id == user_id)
                .first()
            )
            if owned_sem is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Semester not found.",
                )
        else:
            active_sem = (
                tx_db.query(Semester)
                .filter(Semester.user_id == user_id, Semester.is_active.is_(True))
                .first()
            )
            if active_sem is not None:
                target_semester_id = active_sem.id

        # Preserve all PLANNED sessions earlier than reference_now_utc and all
        # COMPLETED / MISSED / SKIPPED sessions; replace only future PLANNED sessions.
        tx_db.query(StudySession).filter(
            StudySession.user_id == user_id,
            StudySession.status == "PLANNED",
            StudySession.scheduled_start >= reference_now_utc,
        ).delete(synchronize_session=False)

        preserved_rows = (
            tx_db.query(StudySession)
            .filter(StudySession.user_id == user_id)
            .all()
        )

        task_query = (
            tx_db.query(AcademicTask)
            .join(Course, AcademicTask.course_id == Course.id)
            .options(joinedload(AcademicTask.course))
            .filter(
                AcademicTask.user_id == user_id,
                AcademicTask.status != "COMPLETED",
            )
        )
        if target_semester_id is not None:
            task_query = task_query.filter(Course.semester_id == target_semester_id)

        task_rows = task_query.all()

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
            for t in task_rows
        ]
        course_lookup = {t.course_id: t.course for t in task_rows}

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
            for s in preserved_rows
        ]

        result = generate_schedule(
            reference_now_utc=reference_now_utc,
            timezone_name=canonical_tz,
            weekday_max_minutes=weekday_max,
            weekend_max_minutes=weekend_max,
            default_session_minutes=default_session_min,
            tasks=scheduler_tasks,
            preserved_sessions=preserved_inputs,
            horizon_days=horizon_days,
            break_minutes=break_minutes,
            weekday_start_hour=weekday_start_hour,
            weekend_start_hour=weekend_start_hour,
        )

        created_rows: list[StudySession] = []
        for block in result.planned_blocks:
            row = StudySession(
                user_id=user_id,
                course_id=block.course_id,
                task_id=block.task_id,
                scheduled_date=block.scheduled_date,
                scheduled_timezone=block.scheduled_timezone,
                scheduled_start=block.scheduled_start,
                scheduled_end=block.scheduled_end,
                duration_minutes=block.duration_minutes,
                title=block.title,
                status=block.status,
            )
            tx_db.add(row)
            created_rows.append(row)

        tx_db.flush()
        for row in created_rows:
            tx_db.refresh(row)

        serialized_sessions = [
            _serialize_session(
                row,
                user_tz,
                course=course_lookup.get(row.course_id),
            )
            for row in created_rows
        ]

    return ScheduleGenerateResponse(
        sessions=serialized_sessions,
        warnings=[
            ScheduleWarningOut(
                warning_type=w.warning_type,
                task_id=w.task_id,
                task_title=w.task_title,
                course_code=w.course_code,
                due_date=w.due_date,
                shortfall_minutes=w.shortfall_minutes,
                message=w.message,
            )
            for w in result.warnings
        ],
        unscheduled_tasks=[
            UnscheduledTaskOut(
                task_id=u.task_id,
                task_title=u.task_title,
                course_code=u.course_code,
                due_date=u.due_date,
                unscheduled_minutes=u.unscheduled_minutes,
                is_overdue=u.is_overdue,
            )
            for u in result.unscheduled_tasks
        ],
        summary=ScheduleSummaryOut(
            total_planned_minutes=result.total_planned_minutes,
            total_sessions_created=result.total_sessions_created,
            horizon_start_date=result.horizon_start_date,
            horizon_end_date=result.horizon_end_date,
            timezone=result.timezone_name,
        ),
    )


@router.get("/api/schedule/export.ics")
def export_schedule_ics(
    include_planned: bool = Query(default=True),
    include_completed: bool = Query(default=False),
    include_tasks: bool = Query(default=False),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    course_id: int | None = Query(default=None, gt=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Export owned study sessions and optional task deadlines as RFC 5545 .ics."""
    if not (include_planned or include_completed or include_tasks):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Select at least one item type to export "
                "(include_planned, include_completed, or include_tasks)."
            ),
        )

    if start_date is not None and end_date is not None and end_date < start_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="end_date must be on or after start_date.",
        )

    if course_id is not None:
        owned_course = (
            db.query(Course)
            .filter(Course.id == course_id, Course.user_id == current_user.id)
            .first()
        )
        if owned_course is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Course not found.",
            )

    canonical_tz, user_tz = resolve_user_timezone(current_user.timezone)
    now_utc = datetime.now(timezone.utc)
    has_explicit_date_range = (start_date is not None) or (end_date is not None)

    range_start_utc = (
        local_to_utc_safe(start_date, time(0, 0), user_tz)
        if start_date is not None
        else None
    )
    range_end_utc = (
        local_to_utc_safe(end_date + timedelta(days=1), time(0, 0), user_tz)
        if end_date is not None
        else None
    )

    session_inputs: list[IcsSessionInput] = []
    if include_planned or include_completed:
        session_query = (
            db.query(StudySession)
            .options(joinedload(StudySession.course), joinedload(StudySession.task))
            .filter(StudySession.user_id == current_user.id)
        )
        if course_id is not None:
            session_query = session_query.filter(StudySession.course_id == course_id)

        status_clauses = []
        if include_planned:
            if has_explicit_date_range:
                status_clauses.append(StudySession.status == "PLANNED")
            else:
                status_clauses.append(
                    and_(
                        StudySession.status == "PLANNED",
                        StudySession.scheduled_end > now_utc,
                    )
                )
        if include_completed:
            status_clauses.append(StudySession.status == "COMPLETED")

        session_query = session_query.filter(or_(*status_clauses))

        if range_start_utc is not None:
            session_query = session_query.filter(
                StudySession.scheduled_end > range_start_utc
            )
        if range_end_utc is not None:
            session_query = session_query.filter(
                StudySession.scheduled_start < range_end_utc
            )

        session_rows = (
            session_query.order_by(
                StudySession.scheduled_start.asc(), StudySession.id.asc()
            ).all()
        )
        session_inputs = [
            IcsSessionInput(
                session_id=s.id,
                user_id=s.user_id,
                course_code=s.course.code if s.course else "",
                course_title=s.course.title if s.course else "",
                title=s.title,
                status=s.status,
                scheduled_start=s.scheduled_start,
                scheduled_end=s.scheduled_end,
                duration_minutes=s.duration_minutes,
                task_title=s.task.title if s.task else None,
                notes=s.notes,
                created_at=s.created_at,
            )
            for s in session_rows
        ]

    task_inputs: list[IcsTaskInput] = []
    if include_tasks:
        task_query = (
            db.query(AcademicTask)
            .options(joinedload(AcademicTask.course))
            .filter(
                AcademicTask.user_id == current_user.id,
                AcademicTask.status != "COMPLETED",
            )
        )
        if course_id is not None:
            task_query = task_query.filter(AcademicTask.course_id == course_id)
        if range_start_utc is not None:
            task_query = task_query.filter(AcademicTask.due_date >= range_start_utc)
        if range_end_utc is not None:
            task_query = task_query.filter(AcademicTask.due_date < range_end_utc)

        task_rows = (
            task_query.order_by(AcademicTask.due_date.asc(), AcademicTask.id.asc()).all()
        )
        task_inputs = [
            IcsTaskInput(
                task_id=t.id,
                user_id=t.user_id,
                course_code=t.course.code if t.course else "",
                course_title=t.course.title if t.course else "",
                title=t.title,
                task_type=t.task_type,
                status=t.status,
                due_date=t.due_date,
                estimated_minutes=t.estimated_minutes,
                weight_percent=t.weight_percent,
                created_at=t.created_at,
            )
            for t in task_rows
        ]

    ics_text = build_calendar_ics(
        sessions=session_inputs,
        tasks=task_inputs,
        timezone_name=canonical_tz,
        app_instance_id=settings.app_instance_id,
        generated_at_utc=now_utc,
    )

    return Response(
        content=ics_text.encode("utf-8"),
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="syllabuspilot-schedule.ics"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/api/schedule", response_model=list[StudySessionOut])
def list_schedule_sessions(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    course_id: int | None = Query(default=None, gt=0),
    status_filter: SessionStatus | None = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List study sessions overlapping [start_date, end_date] in the user's current timezone."""
    _, user_tz = resolve_user_timezone(current_user.timezone)
    today_local = datetime.now(timezone.utc).astimezone(user_tz).date()

    effective_start = start_date or today_local
    effective_end = end_date or (effective_start + timedelta(days=6))
    if effective_end < effective_start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="end_date must be on or after start_date.",
        )

    range_start_utc = local_to_utc_safe(effective_start, time(0, 0), user_tz)
    range_end_utc = local_to_utc_safe(
        effective_end + timedelta(days=1), time(0, 0), user_tz
    )

    query = (
        db.query(StudySession)
        .options(joinedload(StudySession.course))
        .filter(
            StudySession.user_id == current_user.id,
            StudySession.scheduled_start < range_end_utc,
            StudySession.scheduled_end > range_start_utc,
        )
    )
    if course_id is not None:
        query = query.filter(StudySession.course_id == course_id)
    if status_filter is not None:
        query = query.filter(StudySession.status == status_filter)

    rows = query.order_by(StudySession.scheduled_start.asc(), StudySession.id.asc()).all()
    return [_serialize_session(row, user_tz) for row in rows]


@router.get("/api/schedule/today", response_model=TodayScheduleResponse)
def get_today_schedule(
    target_date: date | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return sessions overlapping today (or `target_date`) in the user's current timezone."""
    canonical_tz, user_tz = resolve_user_timezone(current_user.timezone)
    local_day = target_date or datetime.now(timezone.utc).astimezone(user_tz).date()

    day_start_utc = local_to_utc_safe(local_day, time(0, 0), user_tz)
    day_end_utc = local_to_utc_safe(local_day + timedelta(days=1), time(0, 0), user_tz)

    rows = (
        db.query(StudySession)
        .options(joinedload(StudySession.course))
        .filter(
            StudySession.user_id == current_user.id,
            StudySession.scheduled_start < day_end_utc,
            StudySession.scheduled_end > day_start_utc,
        )
        .order_by(StudySession.scheduled_start.asc(), StudySession.id.asc())
        .all()
    )

    serialized = [_serialize_session(row, user_tz) for row in rows]
    daily_limit = (
        current_user.weekend_max_minutes
        if local_day.weekday() >= 5
        else current_user.weekday_max_minutes
    )

    completed_minutes = 0
    planned_minutes = 0
    for item in serialized:
        day_mins = sum(
            seg.duration_minutes
            for seg in item.day_segments
            if seg.local_date == local_day
        )
        if item.status == "COMPLETED":
            completed_minutes += day_mins
        elif item.status == "PLANNED":
            planned_minutes += day_mins

    return TodayScheduleResponse(
        date=local_day,
        timezone=canonical_tz,
        daily_limit_minutes=daily_limit,
        completed_minutes=completed_minutes,
        planned_minutes=planned_minutes,
        sessions=serialized,
    )


@router.patch("/api/sessions/{session_id}", response_model=StudySessionOut)
def update_study_session(
    session_id: int,
    payload: SessionUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update status or notes for an owned study session."""
    session = _get_owned_session(db, current_user.id, session_id)
    updates = payload.model_dump(exclude_unset=True)

    for field, value in updates.items():
        setattr(session, field, value)

    db.add(session)
    db.commit()
    db.refresh(session)

    _, user_tz = resolve_user_timezone(current_user.timezone)
    return _serialize_session(session, user_tz)


@router.delete("/api/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_study_session(
    session_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete an owned study session."""
    session = _get_owned_session(db, current_user.id, session_id)
    db.delete(session)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
