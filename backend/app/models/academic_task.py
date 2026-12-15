from datetime import datetime, timezone

from sqlalchemy import Float, ForeignKey, ForeignKeyConstraint, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UTCDateTime


class AcademicTask(Base):
    """Graded or ungraded deliverable (assignment, exam, quiz, project, reading)."""

    __tablename__ = "academic_tasks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["course_id", "user_id"],
            ["courses.id", "courses.user_id"],
            ondelete="CASCADE",
            name="fk_tasks_course_user",
        ),
        Index("ix_tasks_course_due", "course_id", "due_date"),
        Index("ix_tasks_user_status_due", "user_id", "status", "due_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    course_id: Mapped[int] = mapped_column(Integer, nullable=False)
    topic_id: Mapped[int | None] = mapped_column(
        ForeignKey("syllabus_topics.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    task_type: Mapped[str] = mapped_column(String(20), nullable=False, default="ASSIGNMENT")
    due_date: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    estimated_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    weight_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    difficulty_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="TODO")
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    course = relationship("Course", back_populates="tasks")
    topic = relationship("SyllabusTopic", back_populates="tasks")
    study_sessions = relationship(
        "StudySession",
        back_populates="task",
        passive_deletes=True,
    )
