from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.schemas.analytics import StudyAnalyticsResponse, WorkloadHealthResponse
from app.services.analytics import (
    SemesterNotFoundError,
    compute_study_analytics,
    compute_workload_health,
)
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/analytics", tags=["Analytics & Workload Health"])


@router.get("/workload-health", response_model=WorkloadHealthResponse)
def get_workload_health(
    semester_id: int | None = Query(default=None, gt=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return live saved-schedule diagnostics and read-only dry-run feasibility health."""
    now_utc = datetime.now(timezone.utc)
    try:
        return compute_workload_health(
            db,
            current_user,
            semester_id=semester_id,
            now_utc=now_utc,
        )
    except SemesterNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get("/summary", response_model=StudyAnalyticsResponse)
def get_analytics_summary(
    weeks: int = Query(default=6, ge=1, le=26),
    semester_id: int | None = Query(default=None, gt=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return windowed weekly study analytics, course distribution, task rollups, and streaks."""
    now_utc = datetime.now(timezone.utc)
    try:
        return compute_study_analytics(
            db,
            current_user,
            weeks=weeks,
            semester_id=semester_id,
            now_utc=now_utc,
        )
    except SemesterNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
