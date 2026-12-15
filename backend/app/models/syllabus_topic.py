from sqlalchemy import Boolean, ForeignKey, ForeignKeyConstraint, Index, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class SyllabusTopic(Base):
    """Weekly lecture or chapter topic inside a course syllabus."""

    __tablename__ = "syllabus_topics"
    __table_args__ = (
        ForeignKeyConstraint(
            ["course_id", "user_id"],
            ["courses.id", "courses.user_id"],
            ondelete="CASCADE",
            name="fk_topics_course_user",
        ),
        Index("ix_topics_course_order", "course_id", "order_index"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    course_id: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    chapter_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    subtopics: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    week_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_reference: Mapped[str | None] = mapped_column(String(40), nullable=True)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    import_id: Mapped[int | None] = mapped_column(
        ForeignKey("syllabus_imports.id", ondelete="SET NULL"),
        nullable=True,
    )

    course = relationship("Course", back_populates="topics")
    syllabus_import = relationship("SyllabusImport", back_populates="topics")
    # Deleting a topic sets AcademicTask.topic_id to NULL rather than deleting tasks.
    tasks = relationship("AcademicTask", back_populates="topic", passive_deletes=True)
