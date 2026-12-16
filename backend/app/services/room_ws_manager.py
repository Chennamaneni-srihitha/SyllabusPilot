import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import secrets
import threading
from typing import Any, Awaitable, Callable

from fastapi import WebSocket

from app.schemas.room import StudyRoomDetailOut, WsTicketOut


@dataclass
class _WsTicketEntry:
    user_id: int
    room_id: int
    expires_at: datetime


class RoomConnectionManager:
    """In-memory WebSocket connection hub and single-use ticket manager for Study Rooms.

    Designed for SyllabusPilot's single-worker SQLite WAL deployment (--workers 1).
    Maintains no long-lived DB connections and executes synchronous dict/set updates
    without yielding across await points so multi-loop pytest runs remain safe.
    """

    def __init__(
        self,
        *,
        ticket_ttl_seconds: int = 30,
        disconnect_grace_seconds: float = 5.0,
        heartbeat_timeout_seconds: float = 70.0,
    ) -> None:
        self.ticket_ttl_seconds = ticket_ttl_seconds
        self.disconnect_grace_seconds = disconnect_grace_seconds
        self.heartbeat_timeout_seconds = heartbeat_timeout_seconds

        self._ticket_lock = threading.Lock()
        self._tickets: dict[str, _WsTicketEntry] = {}

        # room_id -> user_id -> active WebSockets
        self._rooms: dict[int, dict[int, set[WebSocket]]] = {}
        self._grace_tasks: dict[tuple[int, int], asyncio.Task[Any]] = {}
        self._intentional_closes: set[WebSocket] = set()

    def _sweep_expired_tickets_locked(self, now_utc: datetime) -> None:
        expired_keys = [
            key
            for key, entry in self._tickets.items()
            if now_utc >= entry.expires_at
        ]
        for key in expired_keys:
            self._tickets.pop(key, None)

    def issue_ws_ticket(
        self,
        *,
        user_id: int,
        room_id: int,
        now_utc: datetime | None = None,
        ttl_seconds: int | None = None,
    ) -> WsTicketOut:
        """Create a short-lived single-use opaque WebSocket ticket bound to user & room."""
        effective_now = now_utc or datetime.now(timezone.utc)
        effective_ttl = ttl_seconds if ttl_seconds is not None else self.ticket_ttl_seconds
        token = secrets.token_urlsafe(32)
        expires_at = effective_now + timedelta(seconds=effective_ttl)

        with self._ticket_lock:
            self._sweep_expired_tickets_locked(effective_now)
            self._tickets[token] = _WsTicketEntry(
                user_id=user_id,
                room_id=room_id,
                expires_at=expires_at,
            )

        return WsTicketOut(ticket=token, expires_in_seconds=effective_ttl)

    def consume_ws_ticket(
        self,
        raw_ticket: str | None,
        *,
        room_id: int,
        now_utc: datetime | None = None,
    ) -> int | None:
        """Atomically consume a single-use ticket and return user_id if valid for room_id."""
        if not raw_ticket:
            return None

        effective_now = now_utc or datetime.now(timezone.utc)
        with self._ticket_lock:
            self._sweep_expired_tickets_locked(effective_now)
            entry = self._tickets.pop(raw_ticket, None)

        if entry is None:
            return None
        if entry.room_id != room_id or effective_now >= entry.expires_at:
            return None
        return entry.user_id

    def is_user_connected(self, room_id: int, user_id: int) -> bool:
        """Return True if the user currently has at least one open socket in the room."""
        return bool(self._rooms.get(room_id, {}).get(user_id))

    def active_socket_count(self, room_id: int, user_id: int | None = None) -> int:
        """Return total open sockets in a room (or for a specific user in that room)."""
        room_users = self._rooms.get(room_id, {})
        if user_id is not None:
            return len(room_users.get(user_id, ()))
        return sum(len(sockets) for sockets in room_users.values())

    def register_connection(
        self,
        room_id: int,
        user_id: int,
        websocket: WebSocket,
    ) -> bool:
        """Register an accepted socket and return True if this is the user's first tab."""
        grace_key = (room_id, user_id)
        pending_task = self._grace_tasks.pop(grace_key, None)
        if pending_task is not None and not pending_task.done():
            pending_task.cancel()

        room_users = self._rooms.setdefault(room_id, {})
        user_sockets = room_users.setdefault(user_id, set())
        is_first_tab = len(user_sockets) == 0
        user_sockets.add(websocket)
        return is_first_tab

    def unregister_connection(
        self,
        room_id: int,
        user_id: int,
        websocket: WebSocket,
    ) -> tuple[bool, bool]:
        """Remove a closed socket and return (is_last_tab, skip_grace)."""
        skip_grace = websocket in self._intentional_closes
        self._intentional_closes.discard(websocket)

        room_users = self._rooms.get(room_id)
        if not room_users:
            return True, skip_grace

        user_sockets = room_users.get(user_id)
        if user_sockets is not None:
            user_sockets.discard(websocket)
            if not user_sockets:
                room_users.pop(user_id, None)

        if not room_users:
            self._rooms.pop(room_id, None)

        is_last_tab = not self.is_user_connected(room_id, user_id)
        return is_last_tab, skip_grace

    def schedule_offline_grace(
        self,
        room_id: int,
        user_id: int,
        on_offline: Callable[[], Awaitable[None]],
    ) -> None:
        """Wait for disconnect_grace_seconds, then run on_offline if still disconnected."""
        grace_key = (room_id, user_id)
        existing = self._grace_tasks.pop(grace_key, None)
        if existing is not None and not existing.done():
            existing.cancel()

        async def _grace_worker() -> None:
            try:
                if self.disconnect_grace_seconds > 0:
                    await asyncio.sleep(self.disconnect_grace_seconds)
                if self.is_user_connected(room_id, user_id):
                    return
                await on_offline()
            except asyncio.CancelledError:
                return
            finally:
                current = self._grace_tasks.get(grace_key)
                if current is asyncio.current_task():
                    self._grace_tasks.pop(grace_key, None)

        self._grace_tasks[grace_key] = asyncio.create_task(_grace_worker())

    @staticmethod
    def build_personalized_event(
        event_type: str,
        room_detail: StudyRoomDetailOut,
        *,
        recipient_user_id: int,
        actor_user_id: int | None = None,
        actor_name: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Serialize a room event with recipient-specific `my_role`."""
        personalized_role = (
            "OWNER" if recipient_user_id == room_detail.owner_user_id else "MEMBER"
        )
        personalized_room = (
            room_detail
            if room_detail.my_role == personalized_role
            else room_detail.model_copy(update={"my_role": personalized_role})
        )
        payload: dict[str, Any] = {
            "type": event_type,
            "room_id": room_detail.id,
            "state_version": room_detail.state_version,
            "server_now_utc": room_detail.server_now_utc.isoformat(),
            "actor_user_id": actor_user_id,
            "actor_name": actor_name,
            "room": personalized_room.model_dump(mode="json"),
        }
        if extra:
            payload.update(extra)
        return payload

    async def send_personal_event(
        self,
        websocket: WebSocket,
        payload: dict[str, Any],
    ) -> bool:
        """Send JSON to a single socket, returning False if send failed."""
        try:
            await websocket.send_json(payload)
            return True
        except Exception:
            return False

    async def broadcast_room_event(
        self,
        room_id: int,
        event_type: str,
        room_detail: StudyRoomDetailOut,
        *,
        actor_user_id: int | None = None,
        actor_name: str | None = None,
        exclude_websocket: WebSocket | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """Broadcast a fresh room snapshot event to every connected socket in room_id."""
        room_users = self._rooms.get(room_id)
        if not room_users:
            return

        targets: list[tuple[int, WebSocket]] = [
            (uid, ws)
            for uid, sockets in list(room_users.items())
            for ws in list(sockets)
            if ws is not exclude_websocket
        ]
        if not targets:
            return

        for recipient_user_id, ws in targets:
            event_payload = self.build_personalized_event(
                event_type,
                room_detail,
                recipient_user_id=recipient_user_id,
                actor_user_id=actor_user_id,
                actor_name=actor_name,
                extra=extra,
            )
            ok = await self.send_personal_event(ws, event_payload)
            if not ok:
                # Socket send failed; prune safely without disturbing other recipients.
                self.unregister_connection(room_id, recipient_user_id, ws)

    async def disconnect_user_in_room(
        self,
        room_id: int,
        user_id: int,
        *,
        code: int = 4403,
        reason: str = "Room membership ended.",
    ) -> None:
        """Immediately close all sockets belonging to user_id in room_id."""
        grace_key = (room_id, user_id)
        pending = self._grace_tasks.pop(grace_key, None)
        if pending is not None and not pending.done():
            pending.cancel()

        room_users = self._rooms.get(room_id)
        if not room_users:
            return

        sockets = list(room_users.pop(user_id, set()))
        if not room_users:
            self._rooms.pop(room_id, None)

        for ws in sockets:
            self._intentional_closes.add(ws)
            try:
                await ws.close(code=code, reason=reason)
            except Exception:
                pass

    async def close_room_connections(
        self,
        room_id: int,
        *,
        code: int = 4410,
        reason: str = "This study room is closed.",
    ) -> None:
        """Close all open WebSocket connections for a closed or expired room."""
        for key in [k for k in self._grace_tasks if k[0] == room_id]:
            task = self._grace_tasks.pop(key, None)
            if task is not None and not task.done():
                task.cancel()

        room_users = self._rooms.pop(room_id, None)
        if not room_users:
            return

        sockets = [ws for user_sockets in room_users.values() for ws in list(user_sockets)]
        for ws in sockets:
            self._intentional_closes.add(ws)
            try:
                await ws.close(code=code, reason=reason)
            except Exception:
                pass

    def mark_intentional_close(self, websocket: WebSocket) -> None:
        """Mark a socket as intentionally closed by the server to skip grace handling."""
        self._intentional_closes.add(websocket)

    def reset_runtime_state(self) -> None:
        """Clear in-memory tickets, sockets, and pending grace tasks (startup/tests)."""
        with self._ticket_lock:
            self._tickets.clear()
        for task in list(self._grace_tasks.values()):
            if not task.done():
                task.cancel()
        self._grace_tasks.clear()
        self._rooms.clear()
        self._intentional_closes.clear()


room_ws_manager = RoomConnectionManager()
