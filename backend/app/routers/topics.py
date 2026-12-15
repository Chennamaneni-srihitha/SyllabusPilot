from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.course import Course
from app.models.syllabus_topic import SyllabusTopic
from app.models.user import User
from app.schemas.academic import TopicCreate, TopicOut, TopicUpdate
from app.utils.security import get_current_user

router = APIRouter(tags=["Syllabus Topics"])


def _get_owned_course(db: Session, user_id: int, course_id: int) -> Course:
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
    return course


def _get_owned_topic(db: Session, user_id: int, topic_id: int) -> SyllabusTopic:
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
    return topic


@router.get("/api/courses/{course_id}/topics", response_model=list[TopicOut])
def list_course_topics(
    course_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List syllabus topics for an owned course."""
    _get_owned_course(db, current_user.id, course_id)
    return (
        db.query(SyllabusTopic)
        .filter(
            SyllabusTopic.course_id == course_id,
            SyllabusTopic.user_id == current_user.id,
        )
        .order_by(SyllabusTopic.order_index.asc(), SyllabusTopic.id.asc())
        .all()
    )


@router.post(
    "/api/courses/{course_id}/topics",
    response_model=TopicOut,
    status_code=status.HTTP_201_CREATED,
)
def create_course_topic(
    course_id: int,
    payload: TopicCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Add a syllabus topic/chapter to an owned course."""
    _get_owned_course(db, current_user.id, course_id)

    topic = SyllabusTopic(
        user_id=current_user.id,
        course_id=course_id,
        unit_name=payload.unit_name,
        chapter_name=payload.chapter_name,
        title=payload.title,
        subtopics=payload.subtopics,
        week_number=payload.week_number,
        page_reference=payload.page_reference,
        order_index=payload.order_index,
        is_completed=payload.is_completed,
    )
    db.add(topic)
    db.commit()
    db.refresh(topic)
    return topic


@router.patch("/api/topics/{topic_id}", response_model=TopicOut)
def update_topic(
    topic_id: int,
    payload: TopicUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update an owned syllabus topic or toggle completion."""
    topic = _get_owned_topic(db, current_user.id, topic_id)
    updates = payload.model_dump(exclude_unset=True)

    for field, value in updates.items():
        setattr(topic, field, value)

    db.add(topic)
    db.commit()
    db.refresh(topic)
    return topic


@router.delete("/api/topics/{topic_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_topic(
    topic_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a topic while preserving linked AcademicTasks via ON DELETE SET NULL."""
    topic = _get_owned_topic(db, current_user.id, topic_id)
    db.delete(topic)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
