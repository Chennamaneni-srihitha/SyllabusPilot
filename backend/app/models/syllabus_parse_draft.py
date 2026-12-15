from datetime import datetime, timezone
import uuid

from sqlalchemy import ForeignKey, ForeignKeyConstraint, Index, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UTCDateTime


class SyllabusParseDraft(Base):
    """Server-side temporary parse draft binding an extracted PDF to user & course."""

    __tablename__ = "syllabus_parse_drafts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["course_id", "user_id"],
            ["courses.id", "courses.user_id"],
            ondelete="CASCADE",
            name="fk_parse_drafts_course_user",
        ),
        UniqueConstraint("id", "user_id", name="uq_parse_drafts_id_user"),
        Index("ix_parse_drafts_user_course_status", "user_id", "course_id", "status"),
        Index("ix_parse_drafts_expires_at", "expires_at"),
    )

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    course_id: Mapped[int] = mapped_column(Integer, nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_hash_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    extraction_method: Mapped[str] = mapped_column(String(32), nullable=False, default="pypdf")
    detected_course_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    extracted_payload_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    user = relationship(
        "User",
        back_populates="syllabus_parse_drafts",
        overlaps="course,syllabus_parse_drafts",
    )
    course = relationship(
        "Course",
        back_populates="syllabus_parse_drafts",
        overlaps="syllabus_parse_drafts,user",
    )
