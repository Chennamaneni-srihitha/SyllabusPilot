from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models.course import Course
from app.models.semester import Semester
from app.models.user import User
from app.schemas.academic import (
    CourseCreate,
    CourseDetailOut,
    CourseOut,
    CourseUpdate,
    TaskOut,
)
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/courses", tags=["Courses"])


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


def _get_owned_course(db: Session, user_id: int, course_id: int) -> Course:
    course = (
        db.query(Course)
        .options(selectinload(Course.topics), selectinload(Course.tasks))
        .filter(Course.id == course_id, Course.user_id == user_id)
        .first()
    )
    if course is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Course not found.",
        )
    return course


def _serialize_course_summary(course: Course) -> CourseOut:
    return CourseOut(
        id=course.id,
        semester_id=course.semester_id,
        code=course.code,
        title=course.title,
        color_hex=course.color_hex,
        credits=course.credits,
        difficulty_level=course.difficulty_level,
        created_at=course.created_at,
        task_count=len(course.tasks),
        completed_task_count=sum(1 for t in course.tasks if t.status == "COMPLETED"),
        topic_count=len(course.topics),
        completed_topic_count=sum(1 for topic in course.topics if topic.is_completed),
    )


def _serialize_course_detail(course: Course) -> CourseDetailOut:
    summary = _serialize_course_summary(course)
    tasks_out = [
        TaskOut(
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
            course_code=course.code,
            course_title=course.title,
            course_color_hex=course.color_hex,
        )
        for task in course.tasks
    ]
    return CourseDetailOut(
        **summary.model_dump(),
        topics=course.topics,
        tasks=tasks_out,
    )


@router.get("", response_model=list[CourseOut])
def list_courses(
    semester_id: int | None = Query(default=None, gt=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List courses owned by the authenticated student, optionally filtered by semester."""
    query = (
        db.query(Course)
        .options(selectinload(Course.topics), selectinload(Course.tasks))
        .filter(Course.user_id == current_user.id)
    )
    if semester_id is not None:
        query = query.filter(Course.semester_id == semester_id)

    courses = query.order_by(Course.code.asc(), Course.id.asc()).all()
    return [_serialize_course_summary(course) for course in courses]


@router.post("", response_model=CourseOut, status_code=status.HTTP_201_CREATED)
def create_course(
    payload: CourseCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a course inside an owned semester."""
    _get_owned_semester(db, current_user.id, payload.semester_id)

    course = Course(
        user_id=current_user.id,
        semester_id=payload.semester_id,
        code=payload.code,
        title=payload.title,
        color_hex=payload.color_hex,
        credits=payload.credits,
        difficulty_level=payload.difficulty_level,
    )
    db.add(course)
    db.commit()
    db.refresh(course)
    return _serialize_course_summary(course)


@router.get("/{course_id}", response_model=CourseDetailOut)
def get_course_detail(
    course_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetch a single owned course with its ordered topics and tasks."""
    course = _get_owned_course(db, current_user.id, course_id)
    return _serialize_course_detail(course)


@router.patch("/{course_id}", response_model=CourseOut)
def update_course(
    course_id: int,
    payload: CourseUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update a course while revalidating semester ownership if semester_id changed."""
    course = _get_owned_course(db, current_user.id, course_id)
    updates = payload.model_dump(exclude_unset=True)

    if "semester_id" in updates:
        _get_owned_semester(db, current_user.id, updates["semester_id"])

    for field, value in updates.items():
        setattr(course, field, value)

    db.add(course)
    db.commit()
    db.refresh(course)
    course = _get_owned_course(db, current_user.id, course_id)
    return _serialize_course_summary(course)


@router.delete("/{course_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_course(
    course_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete an owned course and cascade-delete its topics and tasks."""
    course = _get_owned_course(db, current_user.id, course_id)
    db.delete(course)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
