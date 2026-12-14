from datetime import date, datetime, timezone

from sqlalchemy import Boolean, Date, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UTCDateTime


class Semester(Base):
    """Academic term (e.g., Fall 2026) owned by a single student."""

    __tablename__ = "semesters"
    __table_args__ = (
        UniqueConstraint("id", "user_id", name="uq_semesters_id_user_id"),
        Index(
            "uq_one_active_semester_per_user",
            "user_id",
            unique=True,
            sqlite_where=text("is_active = 1"),
        ),
        Index("ix_semesters_user_active", "user_id", "is_active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    user = relationship("User", back_populates="semesters")
    courses = relationship(
        "Course",
        back_populates="semester",
        cascade="all, delete-orphan",
        passive_deletes=True,
        overlaps="user",
    )
