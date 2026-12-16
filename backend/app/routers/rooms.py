import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import json

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
    WebSocketException,
    status,
)
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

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
    WsTicketOut,
)
from app.services.room_service import (
    RoomServiceError,
    check_ws_heartbeat_and_expiry,
    close_room,
    control_room_timer,
    create_room,
    create_room_goal,
    delete_room_goal,
    get_room_detail,
    join_room_with_status,
    leave_room_with_snapshot,
    list_user_rooms,
    mark_ws_member_offline,
    mark_ws_member_online,
    update_member_status,
    update_room_goal,
    validate_room_ws_ticket_eligibility,
    verify_ws_handshake_access,
)
from app.services.room_ws_manager import room_ws_manager
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/rooms", tags=["Study Rooms"])

_MAX_WS_CLIENT_MESSAGE_BYTES = 4096


def _raise_room_http_error(exc: RoomServiceError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@contextmanager
def _open_short_lived_db(app_instance):
    """Open a short-lived SQLAlchemy Session honoring FastAPI dependency_overrides."""
    db_provider = app_instance.dependency_overrides.get(get_db, get_db)
    gen = db_provider()
    db = next(gen)
    try:
        yield db
    finally:
        gen.close()


def _ws_verify_access_db(
    app_instance,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> bool:
    with _open_short_lived_db(app_instance) as db:
        return verify_ws_handshake_access(db, user_id, room_id, now_utc)


def _ws_mark_online_db(
    app_instance,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> tuple[StudyRoomDetailOut | None, bool]:
    with _open_short_lived_db(app_instance) as db:
        return mark_ws_member_online(db, user_id, room_id, now_utc)


def _ws_get_snapshot_db(
    app_instance,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> StudyRoomDetailOut | None:
    with _open_short_lived_db(app_instance) as db:
        try:
            detail = get_room_detail(db, user_id, room_id, now_utc)
        except RoomServiceError:
            return None
        if detail.is_read_only:
            return None
        return detail


def _ws_mark_offline_db(
    app_instance,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> StudyRoomDetailOut | None:
    with _open_short_lived_db(app_instance) as db:
        return mark_ws_member_offline(db, user_id, room_id, now_utc)


def _ws_heartbeat_check_db(
    app_instance,
    user_id: int,
    room_id: int,
    now_utc: datetime,
) -> tuple[str, StudyRoomDetailOut | None]:
    with _open_short_lived_db(app_instance) as db:
        return check_ws_heartbeat_and_expiry(db, user_id, room_id, now_utc)


def _find_member_name(detail: StudyRoomDetailOut, user_id: int) -> str | None:
    for member in detail.members:
        if member.user_id == user_id:
            return member.display_name
    return None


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
async def join_study_room(
    payload: StudyRoomJoinRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Join an active, non-expired study room using an invitation code."""
    now_utc = datetime.now(timezone.utc)
    try:
        detail, membership_changed = await run_in_threadpool(
            join_room_with_status, db, current_user, payload.invite_code, now_utc
        )
    except RoomServiceError as exc:
        _raise_room_http_error(exc)

    if membership_changed:
        await room_ws_manager.broadcast_room_event(
            detail.id,
            "member_joined",
            detail,
            actor_user_id=current_user.id,
            actor_name=current_user.name,
        )
    return detail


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


@router.post("/{room_id}/ws-ticket", response_model=WsTicketOut)
def issue_study_room_ws_ticket(
    room_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Issue a short-lived single-use opaque ticket for connecting to room WebSocket."""
    now_utc = datetime.now(timezone.utc)
    try:
        validate_room_ws_ticket_eligibility(db, current_user.id, room_id, now_utc)
    except RoomServiceError as exc:
        _raise_room_http_error(exc)

    return room_ws_manager.issue_ws_ticket(
        user_id=current_user.id,
        room_id=room_id,
        now_utc=now_utc,
    )


@router.post("/{room_id}/leave", response_model=StudyRoomLeaveOut)
async def leave_study_room(
    room_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Leave an active room, transferring ownership or closing if last member."""
    now_utc = datetime.now(timezone.utc)
    try:
        leave_out, detail = await run_in_threadpool(
            leave_room_with_snapshot, db, current_user.id, room_id, now_utc
        )
    except RoomServiceError as exc:
        _raise_room_http_error(exc)

    await room_ws_manager.disconnect_user_in_room(
        room_id,
        current_user.id,
        code=4403,
        reason="You left this study room.",
    )
    if leave_out.room_closed:
        await room_ws_manager.broadcast_room_event(
            room_id,
            "room_closed",
            detail,
            actor_user_id=current_user.id,
            actor_name=current_user.name,
        )
        await room_ws_manager.close_room_connections(
            room_id,
            code=4410,
            reason="This study room is closed.",
        )
    else:
        await room_ws_manager.broadcast_room_event(
            room_id,
            "member_left",
            detail,
            actor_user_id=current_user.id,
            actor_name=current_user.name,
            extra={
                "new_owner_user_id": leave_out.new_owner_user_id,
                "new_owner_name": leave_out.new_owner_name,
            },
        )
    return leave_out


@router.post("/{room_id}/close", response_model=StudyRoomDetailOut)
async def close_study_room(
    room_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Close an active room (owner only), freezing the shared timer."""
    now_utc = datetime.now(timezone.utc)
    try:
        detail = await run_in_threadpool(
            close_room, db, current_user.id, room_id, now_utc
        )
    except RoomServiceError as exc:
        _raise_room_http_error(exc)

    await room_ws_manager.broadcast_room_event(
        room_id,
        "room_closed",
        detail,
        actor_user_id=current_user.id,
        actor_name=current_user.name,
    )
    await room_ws_manager.close_room_connections(
        room_id,
        code=4410,
        reason="This study room is closed.",
    )
    return detail


@router.patch("/{room_id}/status", response_model=StudyRoomDetailOut)
async def update_my_room_status(
    room_id: int,
    payload: MemberStatusUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update the current member's live study status (STUDYING, BREAK, AWAY)."""
    now_utc = datetime.now(timezone.utc)
    try:
        detail = await run_in_threadpool(
            update_member_status,
            db,
            current_user.id,
            room_id,
            payload.study_status,
            now_utc,
        )
    except RoomServiceError as exc:
        _raise_room_http_error(exc)

    await room_ws_manager.broadcast_room_event(
        room_id,
        "member_status_updated",
        detail,
        actor_user_id=current_user.id,
        actor_name=current_user.name,
    )
    return detail


@router.post("/{room_id}/timer", response_model=StudyRoomDetailOut)
async def control_study_room_timer(
    room_id: int,
    payload: RoomTimerControlRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Perform an authoritative shared timer transition inside an active room."""
    now_utc = datetime.now(timezone.utc)
    try:
        detail = await run_in_threadpool(
            control_room_timer, db, current_user.id, room_id, payload, now_utc
        )
    except RoomServiceError as exc:
        _raise_room_http_error(exc)

    await room_ws_manager.broadcast_room_event(
        room_id,
        "timer_updated",
        detail,
        actor_user_id=current_user.id,
        actor_name=current_user.name,
        extra={"timer_action": payload.action},
    )
    return detail


@router.post(
    "/{room_id}/goals",
    response_model=StudyRoomDetailOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_study_room_goal(
    room_id: int,
    payload: RoomGoalCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Add a shared study goal inside an active room."""
    now_utc = datetime.now(timezone.utc)
    try:
        detail = await run_in_threadpool(
            create_room_goal, db, current_user.id, room_id, payload, now_utc
        )
    except RoomServiceError as exc:
        _raise_room_http_error(exc)

    await room_ws_manager.broadcast_room_event(
        room_id,
        "goal_created",
        detail,
        actor_user_id=current_user.id,
        actor_name=current_user.name,
    )
    return detail


@router.patch("/{room_id}/goals/{goal_id}", response_model=StudyRoomDetailOut)
async def patch_study_room_goal(
    room_id: int,
    goal_id: int,
    payload: RoomGoalUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Toggle goal completion (any active member) or rename goal (creator/owner)."""
    now_utc = datetime.now(timezone.utc)
    try:
        detail = await run_in_threadpool(
            update_room_goal,
            db,
            current_user.id,
            room_id,
            goal_id,
            payload,
            now_utc,
        )
    except RoomServiceError as exc:
        _raise_room_http_error(exc)

    await room_ws_manager.broadcast_room_event(
        room_id,
        "goal_updated",
        detail,
        actor_user_id=current_user.id,
        actor_name=current_user.name,
    )
    return detail


@router.delete("/{room_id}/goals/{goal_id}", response_model=StudyRoomDetailOut)
async def remove_study_room_goal(
    room_id: int,
    goal_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a study room goal (creator or room owner only)."""
    now_utc = datetime.now(timezone.utc)
    try:
        detail = await run_in_threadpool(
            delete_room_goal, db, current_user.id, room_id, goal_id, now_utc
        )
    except RoomServiceError as exc:
        _raise_room_http_error(exc)

    await room_ws_manager.broadcast_room_event(
        room_id,
        "goal_deleted",
        detail,
        actor_user_id=current_user.id,
        actor_name=current_user.name,
        extra={"deleted_goal_id": goal_id},
    )
    return detail


@router.websocket("/{room_id}/ws")
async def study_room_websocket(websocket: WebSocket, room_id: int):
    """Authenticated live WebSocket channel for a collaborative study room."""
    now_utc = datetime.now(timezone.utc)
    raw_ticket = websocket.query_params.get("ticket")
    user_id = room_ws_manager.consume_ws_ticket(
        raw_ticket,
        room_id=room_id,
        now_utc=now_utc,
    )
    if user_id is None:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION)

    allowed = await run_in_threadpool(
        _ws_verify_access_db, websocket.app, user_id, room_id, now_utc
    )
    if not allowed:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION)

    await websocket.accept()
    is_first_tab = room_ws_manager.register_connection(room_id, user_id, websocket)

    try:
        connect_now = datetime.now(timezone.utc)
        if is_first_tab:
            snapshot, became_online = await run_in_threadpool(
                _ws_mark_online_db, websocket.app, user_id, room_id, connect_now
            )
        else:
            snapshot = await run_in_threadpool(
                _ws_get_snapshot_db, websocket.app, user_id, room_id, connect_now
            )
            became_online = False

        if snapshot is None:
            room_ws_manager.mark_intentional_close(websocket)
            await websocket.close(code=4410, reason="This study room is closed.")
            return

        actor_name = _find_member_name(snapshot, user_id)
        initial_payload = room_ws_manager.build_personalized_event(
            "room_snapshot",
            snapshot,
            recipient_user_id=user_id,
            actor_user_id=user_id,
            actor_name=actor_name,
        )
        await room_ws_manager.send_personal_event(websocket, initial_payload)

        if became_online:
            await room_ws_manager.broadcast_room_event(
                room_id,
                "presence_updated",
                snapshot,
                actor_user_id=user_id,
                actor_name=actor_name,
                exclude_websocket=websocket,
            )

        while True:
            try:
                raw_text = await asyncio.wait_for(
                    websocket.receive_text(),
                    timeout=room_ws_manager.heartbeat_timeout_seconds,
                )
            except asyncio.TimeoutError:
                timeout_now = datetime.now(timezone.utc)
                hb_status, detail = await run_in_threadpool(
                    _ws_heartbeat_check_db,
                    websocket.app,
                    user_id,
                    room_id,
                    timeout_now,
                )
                if hb_status == "CLOSED_OR_EXPIRED":
                    if detail is not None:
                        await room_ws_manager.broadcast_room_event(
                            room_id, "room_closed", detail
                        )
                    await room_ws_manager.close_room_connections(
                        room_id,
                        code=4410,
                        reason="This study room has closed or expired.",
                    )
                else:
                    await websocket.close(code=4400, reason="Heartbeat timeout.")
                break

            if len(raw_text.encode("utf-8")) > _MAX_WS_CLIENT_MESSAGE_BYTES:
                await room_ws_manager.send_personal_event(
                    websocket,
                    {
                        "type": "error",
                        "code": "MESSAGE_TOO_LARGE",
                        "message": "WebSocket message exceeds size limit.",
                    },
                )
                continue

            try:
                message = json.loads(raw_text)
            except ValueError:
                await room_ws_manager.send_personal_event(
                    websocket,
                    {
                        "type": "error",
                        "code": "INVALID_JSON",
                        "message": "WebSocket message must be valid JSON.",
                    },
                )
                continue

            if not isinstance(message, dict) or message.get("type") != "ping":
                await room_ws_manager.send_personal_event(
                    websocket,
                    {
                        "type": "error",
                        "code": "UNSUPPORTED_MESSAGE",
                        "message": "Only heartbeat ping messages are accepted over WebSocket.",
                    },
                )
                continue

            hb_now = datetime.now(timezone.utc)
            hb_status, detail = await run_in_threadpool(
                _ws_heartbeat_check_db,
                websocket.app,
                user_id,
                room_id,
                hb_now,
            )
            if hb_status == "REVOKED":
                room_ws_manager.mark_intentional_close(websocket)
                await websocket.close(code=4403, reason="Room membership ended.")
                break
            if hb_status == "CLOSED_OR_EXPIRED":
                if detail is not None:
                    await room_ws_manager.broadcast_room_event(
                        room_id, "room_closed", detail
                    )
                await room_ws_manager.close_room_connections(
                    room_id,
                    code=4410,
                    reason="This study room has closed or expired.",
                )
                break

            await room_ws_manager.send_personal_event(
                websocket,
                {
                    "type": "pong",
                    "server_now_utc": hb_now.isoformat(),
                },
            )
    except WebSocketDisconnect:
        pass
    finally:
        is_last_tab, skip_grace = room_ws_manager.unregister_connection(
            room_id, user_id, websocket
        )
        if is_last_tab and not skip_grace:
            app_ref = websocket.app

            async def _mark_offline_after_grace() -> None:
                offline_now = datetime.now(timezone.utc)
                offline_snapshot = await run_in_threadpool(
                    _ws_mark_offline_db, app_ref, user_id, room_id, offline_now
                )
                if offline_snapshot is not None:
                    await room_ws_manager.broadcast_room_event(
                        room_id,
                        "presence_updated",
                        offline_snapshot,
                        actor_user_id=user_id,
                        actor_name=_find_member_name(offline_snapshot, user_id),
                    )

            room_ws_manager.schedule_offline_grace(
                room_id, user_id, _mark_offline_after_grace
            )
