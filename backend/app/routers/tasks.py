from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models.academic_task import AcademicTask
from app.models.course import Course
from app.models.syllabus_topic import SyllabusTopic
from app.models.user import User
from app.schemas.academic import TaskCreate, TaskOut, TaskStatus, TaskUpdate
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/tasks", tags=["Academic Tasks"])


def _validate_course_and_topic(
    db: Session,
    user_id: int,
    course_id: int,
    topic_id: int | None,
) -> Course:
    course = (
        db.query(Course)
        .filter(Course.id == course_id, Course.user_id == user_id)
        .first()
    )
    if course is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Course not found.",
        )

    if topic_id is not None:
        topic = (
            db.query(SyllabusTopic)
            .filter(SyllabusTopic.id == topic_id, SyllabusTopic.user_id == user_id)
            .first()
        )
        if topic is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Syllabus topic not found.",
            )
        if topic.course_id != course_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Topic does not belong to the selected course.",
            )

    return course


def _get_owned_task(db: Session, user_id: int, task_id: int) -> AcademicTask:
    task = (
        db.query(AcademicTask)
        .options(joinedload(AcademicTask.course))
        .filter(AcademicTask.id == task_id, AcademicTask.user_id == user_id)
        .first()
    )
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Task not found.",
        )
    return task


def _serialize_task(task: AcademicTask, course: Course | None = None) -> TaskOut:
    resolved_course = course or task.course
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
    )


@router.get("", response_model=list[TaskOut])
def list_tasks(
    semester_id: int | None = Query(default=None, gt=0),
    course_id: int | None = Query(default=None, gt=0),
    status_filter: TaskStatus | None = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List academic tasks for the authenticated student, ordered by due date."""
    query = (
        db.query(AcademicTask)
        .join(Course, AcademicTask.course_id == Course.id)
        .options(joinedload(AcademicTask.course))
        .filter(AcademicTask.user_id == current_user.id)
    )

    if semester_id is not None:
        query = query.filter(Course.semester_id == semester_id)
    if course_id is not None:
        query = query.filter(AcademicTask.course_id == course_id)
    if status_filter is not None:
        query = query.filter(AcademicTask.status == status_filter)

    tasks = query.order_by(AcademicTask.due_date.asc(), AcademicTask.id.asc()).all()
    return [_serialize_task(task) for task in tasks]


@router.post("", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
def create_task(
    payload: TaskCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a task inside an owned course (and optional matching topic)."""
    course = _validate_course_and_topic(
        db,
        current_user.id,
        payload.course_id,
        payload.topic_id,
    )

    task = AcademicTask(
        user_id=current_user.id,
        course_id=payload.course_id,
        topic_id=payload.topic_id,
        title=payload.title,
        task_type=payload.task_type,
        due_date=payload.due_date,
        estimated_minutes=payload.estimated_minutes,
        weight_percent=payload.weight_percent,
        difficulty_override=payload.difficulty_override,
        status=payload.status,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return _serialize_task(task, course=course)


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(
    task_id: int,
    payload: TaskUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update a task while revalidating merged course/topic ownership and consistency."""
    task = _get_owned_task(db, current_user.id, task_id)
    updates = payload.model_dump(exclude_unset=True)

    target_course_id = updates.get("course_id", task.course_id)
    target_topic_id = updates["topic_id"] if "topic_id" in updates else task.topic_id

    course = _validate_course_and_topic(
        db,
        current_user.id,
        target_course_id,
        target_topic_id,
    )

    for field, value in updates.items():
        setattr(task, field, value)

    db.add(task)
    db.commit()
    db.refresh(task)
    return _serialize_task(task, course=course)


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(
    task_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete an owned academic task."""
    task = _get_owned_task(db, current_user.id, task_id)
    db.delete(task)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
