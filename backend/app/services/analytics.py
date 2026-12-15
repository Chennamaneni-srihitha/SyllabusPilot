from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import and_, case, func
from sqlalchemy.orm import Session

from app.models.academic_task import AcademicTask
from app.models.course import Course
from app.models.study_session import StudySession
from app.schemas.academic import TaskOut

_SQLITE_IN_CHUNK_SIZE = 500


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
