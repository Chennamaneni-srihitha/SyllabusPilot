from datetime import datetime, timezone

from sqlalchemy import ForeignKey, ForeignKeyConstraint, Index, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UTCDateTime


class SyllabusImport(Base):
    """Audit and idempotency record for an approved syllabus topic import."""

    __tablename__ = "syllabus_imports"
    __table_args__ = (
        ForeignKeyConstraint(
            ["course_id", "user_id"],
            ["courses.id", "courses.user_id"],
            ondelete="CASCADE",
            name="fk_syllabus_imports_course_user",
        ),
        UniqueConstraint(
            "user_id",
            "course_id",
            "client_request_id",
            name="uq_syllabus_imports_idempotency",
        ),
        Index(
            "ix_syllabus_imports_user_course_hash",
            "user_id",
            "course_id",
            "file_hash_sha256",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    course_id: Mapped[int] = mapped_column(Integer, nullable=False)
    parse_id: Mapped[str | None] = mapped_column(
        ForeignKey("syllabus_parse_drafts.id", ondelete="SET NULL"),
        nullable=True,
    )
    client_request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_fingerprint_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    response_snapshot_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_hash_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    import_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    imported_topic_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_topic_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    user = relationship(
        "User",
        back_populates="syllabus_imports",
        overlaps="course,syllabus_imports",
    )
    course = relationship(
        "Course",
        back_populates="syllabus_imports",
        overlaps="syllabus_imports,user",
    )
    parse_draft = relationship("SyllabusParseDraft", passive_deletes=True)
    topics = relationship(
        "SyllabusTopic",
        back_populates="syllabus_import",
        passive_deletes=True,
    )
