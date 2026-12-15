from datetime import datetime, timezone

from sqlalchemy import (
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UTCDateTime


class Course(Base):
    """College course belonging to a specific semester and student."""

    __tablename__ = "courses"
    __table_args__ = (
        UniqueConstraint("id", "user_id", name="uq_courses_id_user_id"),
        ForeignKeyConstraint(
            ["semester_id", "user_id"],
            ["semesters.id", "semesters.user_id"],
            ondelete="CASCADE",
            name="fk_courses_semester_user",
        ),
        Index("ix_courses_user_semester", "user_id", "semester_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    semester_id: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    color_hex: Mapped[str] = mapped_column(String(7), nullable=False, default="#2563eb")
    credits: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    difficulty_level: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    user = relationship("User", back_populates="courses", overlaps="semester")
    semester = relationship("Semester", back_populates="courses", overlaps="courses,user")
    topics = relationship(
        "SyllabusTopic",
        back_populates="course",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SyllabusTopic.order_index",
    )
    tasks = relationship(
        "AcademicTask",
        back_populates="course",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="AcademicTask.due_date",
    )
    study_sessions = relationship(
        "StudySession",
        back_populates="course",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="StudySession.scheduled_start",
        overlaps="study_sessions,user",
    )
    syllabus_parse_drafts = relationship(
        "SyllabusParseDraft",
        back_populates="course",
        cascade="all, delete-orphan",
        passive_deletes=True,
        overlaps="syllabus_parse_drafts,user",
    )
    syllabus_imports = relationship(
        "SyllabusImport",
        back_populates="course",
        cascade="all, delete-orphan",
        passive_deletes=True,
        overlaps="syllabus_imports,user",
    )
