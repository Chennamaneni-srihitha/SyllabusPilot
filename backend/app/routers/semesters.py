from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.database import get_db, immediate_transaction
from app.models.semester import Semester
from app.models.user import User
from app.schemas.academic import SemesterCreate, SemesterOut, SemesterUpdate
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/semesters", tags=["Semesters"])


def _get_owned_semester(db: Session, user_id: int, semester_id: int) -> Semester:
    semester = (
        db.query(Semester)
        .filter(Semester.id == semester_id, Semester.user_id == user_id)
        .first()
    )
    if semester is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Semester not found.",
        )
    return semester


@router.get("", response_model=list[SemesterOut])
def list_semesters(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List all semesters belonging to the authenticated student."""
    return (
        db.query(Semester)
        .filter(Semester.user_id == current_user.id)
        .order_by(Semester.is_active.desc(), Semester.start_date.desc(), Semester.id.desc())
        .all()
    )


@router.post("", response_model=SemesterOut, status_code=status.HTTP_201_CREATED)
def create_semester(
    payload: SemesterCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a semester; safely deactivates prior active semesters if is_active=True."""
    user_id = current_user.id

    if payload.is_active:
        with immediate_transaction(db) as tx_db:
            tx_db.query(Semester).filter(
                Semester.user_id == user_id,
                Semester.is_active.is_(True),
            ).update({"is_active": False}, synchronize_session=False)

            semester = Semester(
                user_id=user_id,
                name=payload.name,
                start_date=payload.start_date,
                end_date=payload.end_date,
                is_active=True,
            )
            tx_db.add(semester)
            tx_db.flush()
            tx_db.refresh(semester)
            return semester

    semester = Semester(
        user_id=user_id,
        name=payload.name,
        start_date=payload.start_date,
        end_date=payload.end_date,
        is_active=False,
    )
    db.add(semester)
    db.commit()
    db.refresh(semester)
    return semester


@router.patch("/{semester_id}", response_model=SemesterOut)
def update_semester(
    semester_id: int,
    payload: SemesterUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update semester details or safely activate this semester atomically."""
    user_id = current_user.id
    updates = payload.model_dump(exclude_unset=True)

    if updates.get("is_active") is True:
        # Acquire BEGIN IMMEDIATE before ANY query/write in the activation transaction.
        with immediate_transaction(db) as tx_db:
            semester = _get_owned_semester(tx_db, user_id, semester_id)

            effective_start = updates.get("start_date", semester.start_date)
            effective_end = updates.get("end_date", semester.end_date)
            if effective_end <= effective_start:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="end_date must be after start_date.",
                )

            tx_db.query(Semester).filter(
                Semester.user_id == user_id,
                Semester.is_active.is_(True),
                Semester.id != semester_id,
            ).update({"is_active": False}, synchronize_session=False)

            for field, value in updates.items():
                setattr(semester, field, value)

            tx_db.add(semester)
            tx_db.flush()
            tx_db.refresh(semester)
            return semester

    semester = _get_owned_semester(db, user_id, semester_id)
    effective_start = updates.get("start_date", semester.start_date)
    effective_end = updates.get("end_date", semester.end_date)
    if effective_end <= effective_start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="end_date must be after start_date.",
        )

    for field, value in updates.items():
        setattr(semester, field, value)

    db.add(semester)
    db.commit()
    db.refresh(semester)
    return semester


@router.delete("/{semester_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_semester(
    semester_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a semester and cascade-delete all of its courses, topics, and tasks."""
    semester = _get_owned_semester(db, current_user.id, semester_id)
    db.delete(semester)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
