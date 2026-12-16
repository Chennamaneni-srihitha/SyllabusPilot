from datetime import datetime
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

RoomStatus = Literal["ACTIVE", "CLOSED"]
RoomMemberRole = Literal["OWNER", "MEMBER"]
MemberStudyStatus = Literal["STUDYING", "BREAK", "AWAY"]
RoomTimerStatus = Literal["IDLE", "RUNNING", "PAUSED", "COMPLETED"]
RoomTimerAction = Literal["start", "pause", "resume", "reset", "complete", "configure"]


class StudyRoomCreateRequest(BaseModel):
    """Input payload for creating a collaborative study room."""

    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    expires_in_hours: int | None = Field(default=None, ge=1, le=168)
    default_timer_minutes: int = Field(default=25, ge=1, le=240)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Room name cannot be blank.")
        return cleaned

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class StudyRoomJoinRequest(BaseModel):
    """Input payload for joining a private room using an invitation code."""

    invite_code: str = Field(min_length=1, max_length=32)

    @field_validator("invite_code")
    @classmethod
    def normalize_invite_code(cls, value: str) -> str:
        cleaned = re.sub(r"[\s-]+", "", value).upper()
        if len(cleaned) < 4:
            raise ValueError("Invitation code must contain at least 4 characters.")
        return cleaned


class MemberStatusUpdateRequest(BaseModel):
    """Input payload for updating a member's live study status inside a room."""

    study_status: MemberStudyStatus


class RoomTimerControlRequest(BaseModel):
    """Input payload for authoritative shared room timer transitions."""

    action: RoomTimerAction
    duration_minutes: int | None = Field(default=None, ge=1, le=240)

    @model_validator(mode="after")
    def validate_timer_action(self):
        if "duration_minutes" in self.model_fields_set and self.duration_minutes is None:
            raise ValueError("duration_minutes cannot be null.")
        if self.action == "configure" and self.duration_minutes is None:
            raise ValueError("duration_minutes is required when configuring timer duration.")
        return self


class RoomGoalCreateRequest(BaseModel):
    """Input payload for adding a shared goal inside a study room."""

    title: str = Field(min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Goal title cannot be blank.")
        return cleaned


class RoomGoalUpdateRequest(BaseModel):
    """Input payload for updating a room goal's title or completion status."""

    title: str | None = Field(default=None, max_length=200)
    is_completed: bool | None = None

    @model_validator(mode="after")
    def validate_updates(self):
        if "title" in self.model_fields_set:
            if self.title is None:
                raise ValueError("title cannot be null.")
            cleaned = self.title.strip()
            if not cleaned:
                raise ValueError("Goal title cannot be blank.")
            self.title = cleaned

        if "is_completed" in self.model_fields_set and self.is_completed is None:
            raise ValueError("is_completed cannot be null.")

        if not ({"title", "is_completed"} & set(self.model_fields_set)):
            raise ValueError("At least one field must be provided to update a goal.")

        return self


class RoomMemberOut(BaseModel):
    """Privacy-safe member view (exposes display name and room status only)."""

    id: int
    user_id: int
    display_name: str
    role: RoomMemberRole
    study_status: MemberStudyStatus
    is_connected: bool
    last_seen_at: datetime
    joined_at: datetime


class RoomGoalOut(BaseModel):
    """Shared goal status inside a collaborative study room."""

    id: int
    room_id: int
    title: str
    is_completed: bool
    created_by_user_id: int | None
    created_by_name: str | None
    completed_by_user_id: int | None
    completed_by_name: str | None
    completed_at: datetime | None
    created_at: datetime


class RoomTimerOut(BaseModel):
    """Server-authoritative shared timer state and live UTC projection."""

    status: RoomTimerStatus
    duration_seconds: int
    accumulated_seconds: int
    elapsed_seconds: int
    remaining_seconds: int
    started_at: datetime | None
    server_now_utc: datetime
    updated_by_user_id: int | None
    updated_by_name: str | None


class RoomProgressOut(BaseModel):
    """Aggregate goal completion and completed round metrics for a room."""

    total_goals: int
    completed_goals: int
    remaining_goals: int
    goal_completion_pct: int
    completed_rounds: int
    total_focused_seconds: int
    total_focused_minutes: int


class StudyRoomSummaryOut(BaseModel):
    """Room card summary returned in a student's room list."""

    id: int
    name: str
    description: str | None
    status: RoomStatus
    is_expired: bool
    is_read_only: bool
    my_role: RoomMemberRole
    has_left: bool
    owner_user_id: int
    owner_name: str
    invite_code: str | None
    active_member_count: int
    goal_completion_pct: int
    completed_rounds: int
    expires_at: datetime | None
    closed_at: datetime | None
    created_at: datetime


class StudyRoomDetailOut(BaseModel):
    """Full synchronized snapshot of a collaborative study room."""

    id: int
    name: str
    description: str | None
    status: RoomStatus
    is_expired: bool
    is_read_only: bool
    my_role: RoomMemberRole
    has_left: bool
    owner_user_id: int
    invite_code: str | None
    state_version: int
    server_now_utc: datetime
    expires_at: datetime | None
    closed_at: datetime | None
    created_at: datetime
    timer: RoomTimerOut
    progress: RoomProgressOut
    members: list[RoomMemberOut]
    goals: list[RoomGoalOut]


class StudyRoomLeaveOut(BaseModel):
    """Result summary returned when a member leaves a study room."""

    room_id: int
    left_at: datetime
    room_closed: bool
    new_owner_user_id: int | None
    new_owner_name: str | None
    message: str


class WsTicketOut(BaseModel):
    """Short-lived single-use opaque ticket for authenticated WebSocket handshakes."""

    ticket: str
    expires_in_seconds: int
