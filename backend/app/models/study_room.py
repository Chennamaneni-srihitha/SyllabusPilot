from datetime import datetime, timezone

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UTCDateTime


class StudyRoom(Base):
    """Collaborative study room with invitation code, shared timer, and goals."""

    __tablename__ = "study_rooms"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    invite_code: Mapped[str] = mapped_column(
        String(16),
        unique=True,
        index=True,
        nullable=False,
    )
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    # Server-authoritative shared timer state.
    timer_status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="IDLE",
    )
    timer_duration_seconds: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1500,
    )
    timer_accumulated_seconds: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    timer_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    timer_updated_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    state_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    owner = relationship(
        "User",
        foreign_keys=[owner_id],
        back_populates="owned_study_rooms",
    )
    timer_updated_by = relationship("User", foreign_keys=[timer_updated_by_id])
    members = relationship(
        "StudyRoomMember",
        back_populates="room",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    goals = relationship(
        "StudyRoomGoal",
        back_populates="room",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    rounds = relationship(
        "StudyRoomRound",
        back_populates="room",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class StudyRoomMember(Base):
    """Unique membership link between a student and a collaborative study room."""

    __tablename__ = "study_room_members"
    __table_args__ = (
        UniqueConstraint("room_id", "user_id", name="uq_study_room_members_room_user"),
        Index("ix_study_room_members_user_left", "user_id", "left_at"),
        Index(
            "ix_study_room_members_room_left_joined",
            "room_id",
            "left_at",
            "joined_at",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    room_id: Mapped[int] = mapped_column(
        ForeignKey("study_rooms.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="MEMBER")
    study_status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="STUDYING",
    )
    is_connected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_seen_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    joined_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    left_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    room = relationship("StudyRoom", back_populates="members")
    user = relationship("User", back_populates="study_room_memberships")


class StudyRoomGoal(Base):
    """Shared study goal inside a collaborative study room."""

    __tablename__ = "study_room_goals"
    __table_args__ = (
        Index("ix_study_room_goals_room_created", "room_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    room_id: Mapped[int] = mapped_column(
        ForeignKey("study_rooms.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    is_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    completed_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    room = relationship("StudyRoom", back_populates="goals")
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    completed_by = relationship("User", foreign_keys=[completed_by_user_id])


class StudyRoomRound(Base):
    """Completed shared timer round logged inside a collaborative study room."""

    __tablename__ = "study_room_rounds"
    __table_args__ = (
        Index("ix_study_room_rounds_room_completed", "room_id", "completed_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    room_id: Mapped[int] = mapped_column(
        ForeignKey("study_rooms.id", ondelete="CASCADE"),
        nullable=False,
    )
    logged_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    planned_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    elapsed_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    completed_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    room = relationship("StudyRoom", back_populates="rounds")
    logged_by = relationship("User", foreign_keys=[logged_by_user_id])
