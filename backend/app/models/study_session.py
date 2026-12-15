from datetime import date, datetime, timezone

from sqlalchemy import (
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UTCDateTime


class StudySession(Base):
    """Scheduled or historical study block linked to a course and optional task."""

    __tablename__ = "study_sessions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["course_id", "user_id"],
            ["courses.id", "courses.user_id"],
            ondelete="CASCADE",
            name="fk_sessions_course_user",
        ),
        Index("ix_sessions_user_start", "user_id", "scheduled_start"),
        Index("ix_sessions_user_task_status", "user_id", "task_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    course_id: Mapped[int] = mapped_column(Integer, nullable=False)
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("academic_tasks.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Creation-time local snapshot fields (audit/history only).
    scheduled_date: Mapped[date] = mapped_column(Date, nullable=False)
    scheduled_timezone: Mapped[str] = mapped_column(String(64), nullable=False)

    # Authoritative UTC interval timestamps.
    scheduled_start: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    scheduled_end: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PLANNED")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    user = relationship("User", back_populates="study_sessions")
    course = relationship(
        "Course",
        back_populates="study_sessions",
        overlaps="study_sessions,user",
    )
    task = relationship("AcademicTask", back_populates="study_sessions")
