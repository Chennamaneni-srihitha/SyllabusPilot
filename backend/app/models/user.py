from datetime import datetime, timezone

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class User(Base):
    """Student account and study availability preferences."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    hashed_password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True, index=True, nullable=True)
    auth_provider: Mapped[str] = mapped_column(String(20), nullable=False, default="local")

    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    weekday_max_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=180)
    weekend_max_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=240)
    default_session_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    weekday_start_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=18)
    weekend_start_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    default_break_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    default_horizon_days: Mapped[int] = mapped_column(Integer, nullable=False, default=21)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    semesters = relationship(
        "Semester",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    courses = relationship(
        "Course",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
        overlaps="courses,semester",
    )
    study_sessions = relationship(
        "StudySession",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
        overlaps="course,study_sessions",
    )
    syllabus_parse_drafts = relationship(
        "SyllabusParseDraft",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
        overlaps="course,syllabus_parse_drafts",
    )
    syllabus_imports = relationship(
        "SyllabusImport",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
        overlaps="course,syllabus_imports",
    )
    owned_study_rooms = relationship(
        "StudyRoom",
        foreign_keys="StudyRoom.owner_id",
        back_populates="owner",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    study_room_memberships = relationship(
        "StudyRoomMember",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
