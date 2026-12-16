from datetime import datetime, timedelta, timezone
import re
import secrets

from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session, joinedload

from app.database import immediate_transaction
from app.models.study_room import (
    StudyRoom,
    StudyRoomGoal,
    StudyRoomMember,
    StudyRoomRound,
)
from app.models.user import User
from app.schemas.room import (
    MemberStudyStatus,
    RoomGoalCreateRequest,
    RoomGoalOut,
    RoomGoalUpdateRequest,
    RoomMemberOut,
    RoomProgressOut,
    RoomTimerControlRequest,
    RoomTimerOut,
    StudyRoomCreateRequest,
    StudyRoomDetailOut,
    StudyRoomLeaveOut,
    StudyRoomSummaryOut,
)

_INVITE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_INVITE_LENGTH = 8
_MAX_INVITE_GENERATION_ATTEMPTS = 10


class RoomServiceError(Exception):
    """Base domain exception for collaborative study room operations."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


class RoomNotFoundError(RoomServiceError):
    def __init__(self, message: str = "Study room not found."):
        super().__init__(404, message)


class RoomInvalidInviteError(RoomServiceError):
    def __init__(self, message: str = "Invalid invitation code."):
        super().__init__(404, message)


class RoomGoneError(RoomServiceError):
    def __init__(self, message: str):
        super().__init__(410, message)


class RoomPermissionError(RoomServiceError):
    def __init__(self, message: str = "You do not have permission to perform this action."):
        super().__init__(403, message)


class RoomStateConflictError(RoomServiceError):
    def __init__(self, message: str):
        super().__init__(409, message)


def normalize_invite_code(raw_code: str) -> str:
    """Normalize user-supplied invitation codes to canonical uppercase form."""
    return re.sub(r"[\s-]+", "", raw_code).upper()


def _generate_unique_invite_code(db: Session) -> str:
    """Generate a unique cryptographic invitation code."""
    for _ in range(_MAX_INVITE_GENERATION_ATTEMPTS):
        candidate = "".join(
            secrets.choice(_INVITE_ALPHABET) for _ in range(_INVITE_LENGTH)
        )
        exists = (
            db.query(StudyRoom.id)
            .filter(StudyRoom.invite_code == candidate)
            .first()
        )
        if exists is None:
            return candidate
    raise RuntimeError("Unable to generate a unique study room invitation code.")


def is_room_expired(room: StudyRoom, now_utc: datetime) -> bool:
    """Return True when the room has an expiration timestamp at or before now_utc."""
    return room.expires_at is not None and now_utc >= room.expires_at


def is_room_read_only(room: StudyRoom, now_utc: datetime) -> bool:
    """Return True when a room is closed or expired and cannot be joined or mutated."""
    return room.status == "CLOSED" or is_room_expired(room, now_utc)


def _effective_timer_eval_time(room: StudyRoom, now_utc: datetime) -> datetime:
    """Clamp elapsed calculation so closed/expired rooms never tick past closure/expiry."""
    effective_now = now_utc
    if room.status == "CLOSED" and room.closed_at is not None:
        effective_now = min(effective_now, room.closed_at)
    if room.expires_at is not None:
        effective_now = min(effective_now, room.expires_at)
    return effective_now


def _compute_clamped_elapsed_seconds(room: StudyRoom, now_utc: datetime) -> int:
    """Compute server-authoritative elapsed seconds clamped to duration_seconds."""
    eval_now = _effective_timer_eval_time(room, now_utc)
    if room.timer_status == "RUNNING" and room.timer_started_at is not None:
        segment_seconds = max(0, int((eval_now - room.timer_started_at).total_seconds()))
        raw_elapsed = room.timer_accumulated_seconds + segment_seconds
    else:
        raw_elapsed = room.timer_accumulated_seconds

    return min(room.timer_duration_seconds, max(0, raw_elapsed))


def _freeze_running_timer_if_needed(room: StudyRoom, now_utc: datetime) -> None:
    """Freeze a running timer when a room is closed."""
    if room.timer_status == "RUNNING":
        room.timer_accumulated_seconds = _compute_clamped_elapsed_seconds(room, now_utc)
        room.timer_started_at = None
        room.timer_status = "PAUSED"


def _compute_timer_out(
    db: Session,
    room: StudyRoom,
    now_utc: datetime,
) -> RoomTimerOut:
    elapsed_seconds = _compute_clamped_elapsed_seconds(room, now_utc)
    remaining_seconds = max(0, room.timer_duration_seconds - elapsed_seconds)

    updated_by_name: str | None = None
    if room.timer_updated_by_id is not None:
        updated_user = (
            db.query(User.name)
            .filter(User.id == room.timer_updated_by_id)
            .first()
        )
        updated_by_name = updated_user[0] if updated_user else None

    return RoomTimerOut(
        status=room.timer_status,
        duration_seconds=room.timer_duration_seconds,
        accumulated_seconds=room.timer_accumulated_seconds,
        elapsed_seconds=elapsed_seconds,
        remaining_seconds=remaining_seconds,
        started_at=room.timer_started_at,
        server_now_utc=now_utc,
        updated_by_user_id=room.timer_updated_by_id,
        updated_by_name=updated_by_name,
    )


def _serialize_room_detail(
    db: Session,
    room: StudyRoom,
    viewer_member: StudyRoomMember,
    now_utc: datetime,
) -> StudyRoomDetailOut:
    expired = is_room_expired(room, now_utc)
    read_only = is_room_read_only(room, now_utc)

    active_members = (
        db.query(StudyRoomMember)
        .options(joinedload(StudyRoomMember.user))
        .filter(
            StudyRoomMember.room_id == room.id,
            StudyRoomMember.left_at.is_(None),
        )
        .order_by(StudyRoomMember.joined_at.asc(), StudyRoomMember.id.asc())
        .all()
    )

    members_out = [
        RoomMemberOut(
            id=member.id,
            user_id=member.user_id,
            display_name=member.user.name if member.user else "Student",
            role=member.role,
            study_status=member.study_status,
            is_connected=False if read_only else member.is_connected,
            last_seen_at=member.last_seen_at,
            joined_at=member.joined_at,
        )
        for member in active_members
    ]

    goals = (
        db.query(StudyRoomGoal)
        .options(
            joinedload(StudyRoomGoal.created_by),
            joinedload(StudyRoomGoal.completed_by),
        )
        .filter(StudyRoomGoal.room_id == room.id)
        .order_by(StudyRoomGoal.created_at.asc(), StudyRoomGoal.id.asc())
        .all()
    )

    goals_out = [
        RoomGoalOut(
            id=goal.id,
            room_id=goal.room_id,
            title=goal.title,
            is_completed=goal.is_completed,
            created_by_user_id=goal.created_by_user_id,
            created_by_name=goal.created_by.name if goal.created_by else None,
            completed_by_user_id=goal.completed_by_user_id,
            completed_by_name=goal.completed_by.name if goal.completed_by else None,
            completed_at=goal.completed_at,
            created_at=goal.created_at,
        )
        for goal in goals
    ]

    total_goals = len(goals_out)
    completed_goals = sum(1 for goal in goals_out if goal.is_completed)
    remaining_goals = total_goals - completed_goals
    goal_completion_pct = (
        round((completed_goals / total_goals) * 100) if total_goals > 0 else 0
    )

    round_stats = (
        db.query(
            func.count(StudyRoomRound.id),
            func.coalesce(func.sum(StudyRoomRound.elapsed_seconds), 0),
        )
        .filter(StudyRoomRound.room_id == room.id)
        .one()
    )
    completed_rounds = int(round_stats[0] or 0)
    total_focused_seconds = int(round_stats[1] or 0)
    total_focused_minutes = total_focused_seconds // 60

    progress_out = RoomProgressOut(
        total_goals=total_goals,
        completed_goals=completed_goals,
        remaining_goals=remaining_goals,
        goal_completion_pct=goal_completion_pct,
        completed_rounds=completed_rounds,
        total_focused_seconds=total_focused_seconds,
        total_focused_minutes=total_focused_minutes,
    )

    return StudyRoomDetailOut(
        id=room.id,
        name=room.name,
        description=room.description,
        status=room.status,
        is_expired=expired,
        is_read_only=read_only,
        my_role=viewer_member.role,
        has_left=viewer_member.left_at is not None,
        owner_user_id=room.owner_id,
        invite_code=None if read_only else room.invite_code,
        state_version=room.state_version,
        server_now_utc=now_utc,
        expires_at=room.expires_at,
        closed_at=room.closed_at,
        created_at=room.created_at,
        timer=_compute_timer_out(db, room, now_utc),
        progress=progress_out,
        members=members_out,
        goals=goals_out,
    )


def _get_room_and_member_for_read(
    db: Session,
    user_id: int,
    room_id: int,
) -> tuple[StudyRoom, StudyRoomMember]:
    """Load room and viewer membership for read access.

    Active members can view ACTIVE, expired, and CLOSED rooms.
    Former members (`left_at` set) can view previously joined rooms ONLY when CLOSED.
    """
    row = (
        db.query(StudyRoom, StudyRoomMember)
        .join(StudyRoomMember, StudyRoomMember.room_id == StudyRoom.id)
        .filter(
            StudyRoom.id == room_id,
            StudyRoomMember.user_id == user_id,
        )
        .first()
    )
    if row is None:
        raise RoomNotFoundError()

    room, member = row
    if member.left_at is not None and room.status != "CLOSED":
        raise RoomNotFoundError()

    return room, member


def _get_mutable_room_and_active_member(
    db: Session,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> tuple[StudyRoom, StudyRoomMember]:
    """Load room and active membership for a mutating operation."""
    row = (
        db.query(StudyRoom, StudyRoomMember)
        .join(StudyRoomMember, StudyRoomMember.room_id == StudyRoom.id)
        .filter(
            StudyRoom.id == room_id,
            StudyRoomMember.user_id == user_id,
        )
        .first()
    )
    if row is None:
        raise RoomNotFoundError()

    room, member = row
    if member.left_at is not None:
        if room.status == "CLOSED":
            raise RoomStateConflictError("This study room is closed.")
        raise RoomNotFoundError()

    if room.status == "CLOSED":
        raise RoomStateConflictError("This study room is closed.")
    if is_room_expired(room, now_utc):
        raise RoomStateConflictError("This study room has expired and is read-only.")

    return room, member


def list_user_rooms(
    db: Session,
    user_id: int,
    now_utc: datetime,
) -> list[StudyRoomSummaryOut]:
    """List rooms where the user is an active member, plus closed rooms they belonged to."""
    rows = (
        db.query(StudyRoom, StudyRoomMember)
        .join(StudyRoomMember, StudyRoomMember.room_id == StudyRoom.id)
        .options(joinedload(StudyRoom.owner))
        .filter(
            StudyRoomMember.user_id == user_id,
            or_(
                StudyRoomMember.left_at.is_(None),
                StudyRoom.status == "CLOSED",
            ),
        )
        .order_by(StudyRoom.created_at.desc(), StudyRoom.id.desc())
        .all()
    )
    if not rows:
        return []

    room_ids = [room.id for room, _ in rows]

    member_counts = dict(
        db.query(StudyRoomMember.room_id, func.count(StudyRoomMember.id))
        .filter(
            StudyRoomMember.room_id.in_(room_ids),
            StudyRoomMember.left_at.is_(None),
        )
        .group_by(StudyRoomMember.room_id)
        .all()
    )

    goal_rows = (
        db.query(
            StudyRoomGoal.room_id,
            func.count(StudyRoomGoal.id),
            func.coalesce(
                func.sum(case((StudyRoomGoal.is_completed.is_(True), 1), else_=0)),
                0,
            ),
        )
        .filter(StudyRoomGoal.room_id.in_(room_ids))
        .group_by(StudyRoomGoal.room_id)
        .all()
    )
    goal_stats = {
        r_id: (int(total or 0), int(done or 0)) for r_id, total, done in goal_rows
    }

    round_counts = dict(
        db.query(StudyRoomRound.room_id, func.count(StudyRoomRound.id))
        .filter(StudyRoomRound.room_id.in_(room_ids))
        .group_by(StudyRoomRound.room_id)
        .all()
    )

    summaries: list[StudyRoomSummaryOut] = []
    for room, member in rows:
        expired = is_room_expired(room, now_utc)
        read_only = is_room_read_only(room, now_utc)
        total_goals, done_goals = goal_stats.get(room.id, (0, 0))
        goal_pct = round((done_goals / total_goals) * 100) if total_goals > 0 else 0

        summaries.append(
            StudyRoomSummaryOut(
                id=room.id,
                name=room.name,
                description=room.description,
                status=room.status,
                is_expired=expired,
                is_read_only=read_only,
                my_role=member.role,
                has_left=member.left_at is not None,
                owner_user_id=room.owner_id,
                owner_name=room.owner.name if room.owner else "Student",
                invite_code=None if read_only else room.invite_code,
                active_member_count=int(member_counts.get(room.id, 0)),
                goal_completion_pct=goal_pct,
                completed_rounds=int(round_counts.get(room.id, 0)),
                expires_at=room.expires_at,
                closed_at=room.closed_at,
                created_at=room.created_at,
            )
        )

    return summaries


def create_room(
    db: Session,
    user: User,
    payload: StudyRoomCreateRequest,
    now_utc: datetime,
) -> StudyRoomDetailOut:
    """Create a new study room and register the creator as its OWNER."""
    expires_at = (
        now_utc + timedelta(hours=payload.expires_in_hours)
        if payload.expires_in_hours is not None
        else None
    )

    with immediate_transaction(db) as tx_db:
        invite_code = _generate_unique_invite_code(tx_db)
        room = StudyRoom(
            name=payload.name,
            description=payload.description,
            invite_code=invite_code,
            owner_id=user.id,
            status="ACTIVE",
            expires_at=expires_at,
            timer_status="IDLE",
            timer_duration_seconds=payload.default_timer_minutes * 60,
            timer_accumulated_seconds=0,
            timer_started_at=None,
            timer_updated_by_id=user.id,
            state_version=1,
            created_at=now_utc,
        )
        tx_db.add(room)
        tx_db.flush()

        owner_member = StudyRoomMember(
            room_id=room.id,
            user_id=user.id,
            role="OWNER",
            study_status="STUDYING",
            is_connected=False,
            last_seen_at=now_utc,
            joined_at=now_utc,
            left_at=None,
        )
        tx_db.add(owner_member)
        tx_db.flush()

        return _serialize_room_detail(tx_db, room, owner_member, now_utc)


def join_room_with_status(
    db: Session,
    user: User,
    raw_invite_code: str,
    now_utc: datetime,
) -> tuple[StudyRoomDetailOut, bool]:
    """Join an active room and return (detail, membership_changed)."""
    normalized_code = normalize_invite_code(raw_invite_code)

    with immediate_transaction(db) as tx_db:
        room = (
            tx_db.query(StudyRoom)
            .filter(StudyRoom.invite_code == normalized_code)
            .first()
        )
        if room is None:
            raise RoomInvalidInviteError("Invalid invitation code.")

        if room.status == "CLOSED":
            raise RoomGoneError("This study room has been closed.")
        if is_room_expired(room, now_utc):
            raise RoomGoneError("This invitation code has expired.")

        member = (
            tx_db.query(StudyRoomMember)
            .filter(
                StudyRoomMember.room_id == room.id,
                StudyRoomMember.user_id == user.id,
            )
            .first()
        )

        membership_changed = False
        if member is None:
            member = StudyRoomMember(
                room_id=room.id,
                user_id=user.id,
                role="MEMBER",
                study_status="STUDYING",
                is_connected=False,
                last_seen_at=now_utc,
                joined_at=now_utc,
                left_at=None,
            )
            tx_db.add(member)
            room.state_version += 1
            membership_changed = True
            tx_db.flush()
        elif member.left_at is not None:
            # Former members (including former owners) always rejoin strictly as MEMBER.
            member.left_at = None
            member.role = "MEMBER"
            member.study_status = "STUDYING"
            member.is_connected = False
            member.joined_at = now_utc
            member.last_seen_at = now_utc
            room.state_version += 1
            membership_changed = True
            tx_db.flush()

        return _serialize_room_detail(tx_db, room, member, now_utc), membership_changed


def join_room_by_invite(
    db: Session,
    user: User,
    raw_invite_code: str,
    now_utc: datetime,
) -> StudyRoomDetailOut:
    """Join an active, non-expired room by invitation code without creating duplicates."""
    detail, _ = join_room_with_status(db, user, raw_invite_code, now_utc)
    return detail


def get_room_detail(
    db: Session,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> StudyRoomDetailOut:
    """Fetch the full room snapshot for an authorized member."""
    room, member = _get_room_and_member_for_read(db, user_id, room_id)
    return _serialize_room_detail(db, room, member, now_utc)


def update_member_status(
    db: Session,
    user_id: int,
    room_id: int,
    study_status: MemberStudyStatus,
    now_utc: datetime,
) -> StudyRoomDetailOut:
    """Update the active member's study status inside an active room."""
    with immediate_transaction(db) as tx_db:
        room, member = _get_mutable_room_and_active_member(
            tx_db, user_id, room_id, now_utc
        )
        member.study_status = study_status
        member.last_seen_at = now_utc
        room.state_version += 1
        tx_db.flush()
        return _serialize_room_detail(tx_db, room, member, now_utc)


def control_room_timer(
    db: Session,
    user_id: int,
    room_id: int,
    payload: RoomTimerControlRequest,
    now_utc: datetime,
) -> StudyRoomDetailOut:
    """Apply an authoritative shared timer transition inside a write-locked transaction."""
    with immediate_transaction(db) as tx_db:
        room, member = _get_mutable_room_and_active_member(
            tx_db, user_id, room_id, now_utc
        )

        action = payload.action
        if action == "configure":
            if room.timer_status not in ("IDLE", "COMPLETED"):
                raise RoomStateConflictError(
                    "Reset the shared timer before changing its duration."
                )
            room.timer_duration_seconds = int(payload.duration_minutes) * 60
            room.timer_accumulated_seconds = 0
            room.timer_started_at = None
            room.timer_status = "IDLE"

        elif action == "start":
            if room.timer_status == "RUNNING":
                raise RoomStateConflictError("Shared timer is already running.")
            if room.timer_status == "PAUSED":
                raise RoomStateConflictError(
                    "Shared timer is paused. Resume or reset it instead."
                )
            room.timer_accumulated_seconds = 0
            room.timer_started_at = now_utc
            room.timer_status = "RUNNING"

        elif action == "pause":
            if room.timer_status != "RUNNING":
                raise RoomStateConflictError("Only a running timer can be paused.")
            room.timer_accumulated_seconds = _compute_clamped_elapsed_seconds(
                room, now_utc
            )
            room.timer_started_at = None
            room.timer_status = "PAUSED"

        elif action == "resume":
            if room.timer_status != "PAUSED":
                raise RoomStateConflictError("Only a paused timer can be resumed.")
            if room.timer_accumulated_seconds >= room.timer_duration_seconds:
                raise RoomStateConflictError(
                    "Shared timer has already reached target duration. Complete or reset it."
                )
            room.timer_started_at = now_utc
            room.timer_status = "RUNNING"

        elif action == "reset":
            room.timer_status = "IDLE"
            room.timer_accumulated_seconds = 0
            room.timer_started_at = None

        elif action == "complete":
            if room.timer_status == "COMPLETED":
                raise RoomStateConflictError(
                    "This study round has already been completed."
                )
            if room.timer_status not in ("RUNNING", "PAUSED"):
                raise RoomStateConflictError(
                    "Start the shared timer before completing a study round."
                )

            actual_elapsed_seconds = _compute_clamped_elapsed_seconds(room, now_utc)
            tx_db.add(
                StudyRoomRound(
                    room_id=room.id,
                    logged_by_user_id=user_id,
                    planned_duration_minutes=room.timer_duration_seconds // 60,
                    elapsed_seconds=actual_elapsed_seconds,
                    completed_at=now_utc,
                )
            )
            room.timer_accumulated_seconds = actual_elapsed_seconds
            room.timer_started_at = None
            room.timer_status = "COMPLETED"

        room.timer_updated_by_id = user_id
        member.last_seen_at = now_utc
        room.state_version += 1
        tx_db.flush()

        return _serialize_room_detail(tx_db, room, member, now_utc)


def create_room_goal(
    db: Session,
    user_id: int,
    room_id: int,
    payload: RoomGoalCreateRequest,
    now_utc: datetime,
) -> StudyRoomDetailOut:
    """Create a shared goal inside an active room."""
    with immediate_transaction(db) as tx_db:
        room, member = _get_mutable_room_and_active_member(
            tx_db, user_id, room_id, now_utc
        )
        goal = StudyRoomGoal(
            room_id=room.id,
            created_by_user_id=user_id,
            title=payload.title,
            is_completed=False,
            completed_by_user_id=None,
            completed_at=None,
            created_at=now_utc,
        )
        tx_db.add(goal)
        member.last_seen_at = now_utc
        room.state_version += 1
        tx_db.flush()
        return _serialize_room_detail(tx_db, room, member, now_utc)


def update_room_goal(
    db: Session,
    user_id: int,
    room_id: int,
    goal_id: int,
    payload: RoomGoalUpdateRequest,
    now_utc: datetime,
) -> StudyRoomDetailOut:
    """Update completion state (any active member) or title (creator or owner)."""
    with immediate_transaction(db) as tx_db:
        room, member = _get_mutable_room_and_active_member(
            tx_db, user_id, room_id, now_utc
        )
        goal = (
            tx_db.query(StudyRoomGoal)
            .filter(
                StudyRoomGoal.id == goal_id,
                StudyRoomGoal.room_id == room.id,
            )
            .first()
        )
        if goal is None:
            raise RoomNotFoundError("Study room goal not found.")

        updates = payload.model_dump(exclude_unset=True)
        if "title" in updates:
            if goal.created_by_user_id != user_id and room.owner_id != user_id:
                raise RoomPermissionError(
                    "Only the goal creator or room owner can rename this goal."
                )
            goal.title = updates["title"]

        if "is_completed" in updates:
            target_completed = bool(updates["is_completed"])
            goal.is_completed = target_completed
            if target_completed:
                goal.completed_by_user_id = user_id
                goal.completed_at = now_utc
            else:
                goal.completed_by_user_id = None
                goal.completed_at = None

        member.last_seen_at = now_utc
        room.state_version += 1
        tx_db.flush()
        return _serialize_room_detail(tx_db, room, member, now_utc)


def delete_room_goal(
    db: Session,
    user_id: int,
    room_id: int,
    goal_id: int,
    now_utc: datetime,
) -> StudyRoomDetailOut:
    """Delete a room goal (permitted only for the goal creator or the room owner)."""
    with immediate_transaction(db) as tx_db:
        room, member = _get_mutable_room_and_active_member(
            tx_db, user_id, room_id, now_utc
        )
        goal = (
            tx_db.query(StudyRoomGoal)
            .filter(
                StudyRoomGoal.id == goal_id,
                StudyRoomGoal.room_id == room.id,
            )
            .first()
        )
        if goal is None:
            raise RoomNotFoundError("Study room goal not found.")

        if goal.created_by_user_id != user_id and room.owner_id != user_id:
            raise RoomPermissionError(
                "Only the goal creator or room owner can delete this goal."
            )

        tx_db.delete(goal)
        member.last_seen_at = now_utc
        room.state_version += 1
        tx_db.flush()
        return _serialize_room_detail(tx_db, room, member, now_utc)


def _execute_leave_room(
    tx_db: Session,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> tuple[StudyRoomLeaveOut, StudyRoomDetailOut]:
    room, member = _get_mutable_room_and_active_member(
        tx_db, user_id, room_id, now_utc
    )

    was_owner = room.owner_id == user_id or member.role == "OWNER"
    member.left_at = now_utc
    member.is_connected = False
    member.last_seen_at = now_utc
    member.role = "MEMBER"

    room_closed = False
    new_owner_user_id: int | None = None
    new_owner_name: str | None = None

    if was_owner:
        next_owner_member = (
            tx_db.query(StudyRoomMember)
            .options(joinedload(StudyRoomMember.user))
            .filter(
                StudyRoomMember.room_id == room.id,
                StudyRoomMember.left_at.is_(None),
                StudyRoomMember.user_id != user_id,
            )
            .order_by(
                StudyRoomMember.joined_at.asc(),
                StudyRoomMember.id.asc(),
            )
            .first()
        )
        if next_owner_member is not None:
            next_owner_member.role = "OWNER"
            room.owner_id = next_owner_member.user_id
            new_owner_user_id = next_owner_member.user_id
            new_owner_name = (
                next_owner_member.user.name if next_owner_member.user else "Student"
            )
            message = (
                f"You left the study room. Ownership transferred to {new_owner_name}."
            )
        else:
            _freeze_running_timer_if_needed(room, now_utc)
            room.status = "CLOSED"
            room.closed_at = now_utc
            room_closed = True
            message = "You left the room. Since no members remained, the room was closed."
    else:
        message = "You left the study room."

    room.state_version += 1
    tx_db.flush()

    leave_out = StudyRoomLeaveOut(
        room_id=room.id,
        left_at=now_utc,
        room_closed=room_closed,
        new_owner_user_id=new_owner_user_id,
        new_owner_name=new_owner_name,
        message=message,
    )
    detail_out = _serialize_room_detail(tx_db, room, member, now_utc)
    return leave_out, detail_out


def leave_room_with_snapshot(
    db: Session,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> tuple[StudyRoomLeaveOut, StudyRoomDetailOut]:
    """Leave an active room and return both the leave summary and updated room snapshot."""
    with immediate_transaction(db) as tx_db:
        return _execute_leave_room(tx_db, user_id, room_id, now_utc)


def leave_room(
    db: Session,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> StudyRoomLeaveOut:
    """Leave an active room, transferring ownership or auto-closing if last member."""
    leave_out, _ = leave_room_with_snapshot(db, user_id, room_id, now_utc)
    return leave_out


def close_room(
    db: Session,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> StudyRoomDetailOut:
    """Close an active room (owner-only), freezing any running shared timer."""
    with immediate_transaction(db) as tx_db:
        row = (
            tx_db.query(StudyRoom, StudyRoomMember)
            .join(StudyRoomMember, StudyRoomMember.room_id == StudyRoom.id)
            .filter(
                StudyRoom.id == room_id,
                StudyRoomMember.user_id == user_id,
            )
            .first()
        )
        if row is None:
            raise RoomNotFoundError()

        room, member = row
        if member.left_at is not None:
            if room.status == "CLOSED":
                raise RoomStateConflictError("This study room is closed.")
            raise RoomNotFoundError()

        if room.owner_id != user_id:
            raise RoomPermissionError("Only the room owner can close this study room.")

        if room.status == "CLOSED":
            raise RoomStateConflictError("This study room is already closed.")
        if is_room_expired(room, now_utc):
            raise RoomStateConflictError("This study room has already expired.")

        _freeze_running_timer_if_needed(room, now_utc)
        room.status = "CLOSED"
        room.closed_at = now_utc
        member.last_seen_at = now_utc
        room.state_version += 1
        tx_db.query(StudyRoomMember).filter(
            StudyRoomMember.room_id == room.id,
            StudyRoomMember.is_connected.is_(True),
        ).update({"is_connected": False}, synchronize_session="fetch")
        tx_db.flush()

        return _serialize_room_detail(tx_db, room, member, now_utc)


def validate_room_ws_ticket_eligibility(
    db: Session,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> None:
    """Verify the user is an active member of an active, non-expired room."""
    _get_mutable_room_and_active_member(db, user_id, room_id, now_utc)


def verify_ws_handshake_access(
    db: Session,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> bool:
    """Return True if user exists and holds active membership in an active room."""
    row = (
        db.query(StudyRoom, StudyRoomMember, User)
        .join(StudyRoomMember, StudyRoomMember.room_id == StudyRoom.id)
        .join(User, User.id == StudyRoomMember.user_id)
        .filter(
            StudyRoom.id == room_id,
            StudyRoomMember.user_id == user_id,
            StudyRoomMember.left_at.is_(None),
        )
        .first()
    )
    if row is None:
        return False

    room, _, _ = row
    return not is_room_read_only(room, now_utc)


def mark_ws_member_online(
    db: Session,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> tuple[StudyRoomDetailOut | None, bool]:
    """Mark an active member connected via WebSocket and return (snapshot, became_online)."""
    with immediate_transaction(db) as tx_db:
        row = (
            tx_db.query(StudyRoom, StudyRoomMember)
            .join(StudyRoomMember, StudyRoomMember.room_id == StudyRoom.id)
            .filter(
                StudyRoom.id == room_id,
                StudyRoomMember.user_id == user_id,
                StudyRoomMember.left_at.is_(None),
            )
            .first()
        )
        if row is None:
            return None, False

        room, member = row
        if is_room_read_only(room, now_utc):
            return None, False

        became_online = not member.is_connected
        member.last_seen_at = now_utc
        if became_online:
            member.is_connected = True
            if member.study_status == "AWAY":
                member.study_status = "STUDYING"
            room.state_version += 1
        tx_db.flush()

        return _serialize_room_detail(tx_db, room, member, now_utc), became_online


def mark_ws_member_offline(
    db: Session,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> StudyRoomDetailOut | None:
    """Mark a disconnected active member offline and AWAY after grace timeout."""
    with immediate_transaction(db) as tx_db:
        row = (
            tx_db.query(StudyRoom, StudyRoomMember)
            .join(StudyRoomMember, StudyRoomMember.room_id == StudyRoom.id)
            .filter(
                StudyRoom.id == room_id,
                StudyRoomMember.user_id == user_id,
                StudyRoomMember.left_at.is_(None),
            )
            .first()
        )
        if row is None:
            return None

        room, member = row
        if is_room_read_only(room, now_utc):
            return None

        if not member.is_connected and member.study_status == "AWAY":
            return None

        member.is_connected = False
        member.study_status = "AWAY"
        member.last_seen_at = now_utc
        room.state_version += 1
        tx_db.flush()

        return _serialize_room_detail(tx_db, room, member, now_utc)


def check_ws_heartbeat_and_expiry(
    db: Session,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> tuple[str, StudyRoomDetailOut | None]:
    """Validate active room/membership on heartbeat and detect live room expiry."""
    row = (
        db.query(StudyRoom, StudyRoomMember)
        .join(StudyRoomMember, StudyRoomMember.room_id == StudyRoom.id)
        .filter(
            StudyRoom.id == room_id,
            StudyRoomMember.user_id == user_id,
        )
        .first()
    )
    if row is None:
        return "REVOKED", None

    room, member = row
    if member.left_at is not None:
        return "REVOKED", None

    if is_room_read_only(room, now_utc):
        with immediate_transaction(db) as tx_db:
            tx_row = (
                tx_db.query(StudyRoom, StudyRoomMember)
                .join(StudyRoomMember, StudyRoomMember.room_id == StudyRoom.id)
                .filter(
                    StudyRoom.id == room_id,
                    StudyRoomMember.user_id == user_id,
                    StudyRoomMember.left_at.is_(None),
                )
                .first()
            )
            if tx_row is None:
                return "REVOKED", None

            tx_room, tx_member = tx_row
            cleared_count = (
                tx_db.query(StudyRoomMember)
                .filter(
                    StudyRoomMember.room_id == tx_room.id,
                    StudyRoomMember.is_connected.is_(True),
                )
                .update({"is_connected": False}, synchronize_session="fetch")
            )
            if cleared_count:
                tx_room.state_version += 1
            tx_db.flush()
            return "CLOSED_OR_EXPIRED", _serialize_room_detail(
                tx_db, tx_room, tx_member, now_utc
            )

    # Throttle last_seen_at writes during frequent pings to reduce SQLite lock churn.
    if (now_utc - member.last_seen_at).total_seconds() >= 30:
        with immediate_transaction(db) as tx_db:
            tx_member = (
                tx_db.query(StudyRoomMember)
                .filter(
                    StudyRoomMember.id == member.id,
                    StudyRoomMember.left_at.is_(None),
                )
                .first()
            )
            if tx_member is not None:
                tx_member.last_seen_at = now_utc
                tx_db.flush()

    return "OK", None


def reset_all_room_presence_on_startup(db: Session, now_utc: datetime) -> int:
    """Clear stale online flags after server restart or crash."""
    with immediate_transaction(db) as tx_db:
        updated = (
            tx_db.query(StudyRoomMember)
            .filter(StudyRoomMember.is_connected.is_(True))
            .update(
                {
                    "is_connected": False,
                    "study_status": "AWAY",
                    "last_seen_at": now_utc,
                },
                synchronize_session=False,
            )
        )
        return int(updated or 0)
