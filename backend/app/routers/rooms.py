from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.schemas.room import (
    MemberStatusUpdateRequest,
    RoomGoalCreateRequest,
    RoomGoalUpdateRequest,
    RoomTimerControlRequest,
    StudyRoomCreateRequest,
    StudyRoomDetailOut,
    StudyRoomJoinRequest,
    StudyRoomLeaveOut,
    StudyRoomSummaryOut,
)
from app.services.room_service import (
    RoomServiceError,
    close_room,
    control_room_timer,
    create_room,
    create_room_goal,
    delete_room_goal,
    get_room_detail,
    join_room_by_invite,
    leave_room,
    list_user_rooms,
    update_member_status,
    update_room_goal,
)
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/rooms", tags=["Study Rooms"])


def _raise_room_http_error(exc: RoomServiceError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("", response_model=list[StudyRoomSummaryOut])
def get_my_study_rooms(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List active rooms and previously joined closed rooms for the current student."""
    now_utc = datetime.now(timezone.utc)
    return list_user_rooms(db, current_user.id, now_utc)


@router.post("", response_model=StudyRoomDetailOut, status_code=status.HTTP_201_CREATED)
def create_study_room(
    payload: StudyRoomCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a new private collaborative study room owned by the current student."""
    now_utc = datetime.now(timezone.utc)
    return create_room(db, current_user, payload, now_utc)


@router.post("/join", response_model=StudyRoomDetailOut)
def join_study_room(
    payload: StudyRoomJoinRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Join an active, non-expired study room using an invitation code."""
    now_utc = datetime.now(timezone.utc)
    try:
        return join_room_by_invite(db, current_user, payload.invite_code, now_utc)
    except RoomServiceError as exc:
        _raise_room_http_error(exc)


@router.get("/{room_id}", response_model=StudyRoomDetailOut)
def get_study_room_detail(
    room_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return full synchronized study room state for an authorized member."""
    now_utc = datetime.now(timezone.utc)
    try:
        return get_room_detail(db, current_user.id, room_id, now_utc)
    except RoomServiceError as exc:
        _raise_room_http_error(exc)


@router.post("/{room_id}/leave", response_model=StudyRoomLeaveOut)
def leave_study_room(
    room_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Leave an active room, transferring ownership or closing if last member."""
    now_utc = datetime.now(timezone.utc)
    try:
        return leave_room(db, current_user.id, room_id, now_utc)
    except RoomServiceError as exc:
        _raise_room_http_error(exc)


@router.post("/{room_id}/close", response_model=StudyRoomDetailOut)
def close_study_room(
    room_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Close an active room (owner only), freezing the shared timer."""
    now_utc = datetime.now(timezone.utc)
    try:
        return close_room(db, current_user.id, room_id, now_utc)
    except RoomServiceError as exc:
        _raise_room_http_error(exc)


@router.patch("/{room_id}/status", response_model=StudyRoomDetailOut)
def update_my_room_status(
    room_id: int,
    payload: MemberStatusUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update the current member's live study status (STUDYING, BREAK, AWAY)."""
    now_utc = datetime.now(timezone.utc)
    try:
        return update_member_status(
            db, current_user.id, room_id, payload.study_status, now_utc
        )
    except RoomServiceError as exc:
        _raise_room_http_error(exc)


@router.post("/{room_id}/timer", response_model=StudyRoomDetailOut)
def control_study_room_timer(
    room_id: int,
    payload: RoomTimerControlRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Perform an authoritative shared timer transition inside an active room."""
    now_utc = datetime.now(timezone.utc)
    try:
        return control_room_timer(db, current_user.id, room_id, payload, now_utc)
    except RoomServiceError as exc:
        _raise_room_http_error(exc)


@router.post(
    "/{room_id}/goals",
    response_model=StudyRoomDetailOut,
    status_code=status.HTTP_201_CREATED,
)
def add_study_room_goal(
    room_id: int,
    payload: RoomGoalCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Add a shared study goal inside an active room."""
    now_utc = datetime.now(timezone.utc)
    try:
        return create_room_goal(db, current_user.id, room_id, payload, now_utc)
    except RoomServiceError as exc:
        _raise_room_http_error(exc)


@router.patch("/{room_id}/goals/{goal_id}", response_model=StudyRoomDetailOut)
def patch_study_room_goal(
    room_id: int,
    goal_id: int,
    payload: RoomGoalUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Toggle goal completion (any active member) or rename goal (creator/owner)."""
    now_utc = datetime.now(timezone.utc)
    try:
        return update_room_goal(
            db, current_user.id, room_id, goal_id, payload, now_utc
        )
    except RoomServiceError as exc:
        _raise_room_http_error(exc)


@router.delete("/{room_id}/goals/{goal_id}", response_model=StudyRoomDetailOut)
def remove_study_room_goal(
    room_id: int,
    goal_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a study room goal (creator or room owner only)."""
    now_utc = datetime.now(timezone.utc)
    try:
        return delete_room_goal(db, current_user.id, room_id, goal_id, now_utc)
    except RoomServiceError as exc:
        _raise_room_http_error(exc)
