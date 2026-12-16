from datetime import datetime, timedelta, timezone
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from starlette.websockets import WebSocketDisconnect

from app.database import _build_engine, get_db, init_db
from app.main import app
from app.models.study_room import StudyRoom, StudyRoomMember
from app.services.room_service import reset_all_room_presence_on_startup
from app.services.room_ws_manager import room_ws_manager


@pytest.fixture()
def ws_client(tmp_path):
    """Provide a TestClient and SessionLocal backed by a file-based WAL SQLite DB."""
    db_file = tmp_path / "test_rooms_ws.db"
    test_engine = _build_engine(f"sqlite:///{db_file}")
    init_db(test_engine)

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    prev_grace = room_ws_manager.disconnect_grace_seconds
    prev_heartbeat = room_ws_manager.heartbeat_timeout_seconds
    room_ws_manager.reset_runtime_state()
    room_ws_manager.disconnect_grace_seconds = 0.05
    room_ws_manager.heartbeat_timeout_seconds = 5.0

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as client:
        yield client, TestingSessionLocal

    room_ws_manager.reset_runtime_state()
    room_ws_manager.disconnect_grace_seconds = prev_grace
    room_ws_manager.heartbeat_timeout_seconds = prev_heartbeat
    app.dependency_overrides.clear()
    test_engine.dispose()


def _register_and_header(client: TestClient, name: str, email: str) -> tuple[dict, dict]:
    resp = client.post(
        "/api/auth/register",
        json={"name": name, "email": email, "password": "Password123!"},
    )
    assert resp.status_code == 201
    data = resp.json()
    return data["user"], {"Authorization": f"Bearer {data['access_token']}"}


def _create_room(client: TestClient, headers: dict, **overrides) -> dict:
    payload = {
        "name": "CS 201 Live Study Room",
        "description": "Real-time focus room",
        "default_timer_minutes": 25,
        **overrides,
    }
    resp = client.post("/api/rooms", headers=headers, json=payload)
    assert resp.status_code == 201
    return resp.json()


def _get_ticket(client: TestClient, headers: dict, room_id: int) -> str:
    resp = client.post(f"/api/rooms/{room_id}/ws-ticket", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["expires_in_seconds"] == 30
    assert body["ticket"]
    return body["ticket"]


def test_ws_ticket_issuance_and_single_use_rules(ws_client):
    client, SessionLocal = ws_client
    user_a, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    user_b, headers_b = _register_and_header(client, "Bob", "b@college.edu")

    room_a = _create_room(client, headers_a, name="Room A")
    room_b = _create_room(client, headers_b, name="Room B", expires_in_hours=1)

    # Unauthenticated & non-member rejected.
    assert client.post(f"/api/rooms/{room_a['id']}/ws-ticket").status_code == 401
    assert (
        client.post(f"/api/rooms/{room_a['id']}/ws-ticket", headers=headers_b).status_code
        == 404
    )

    # Ticket is single-use and bound to exact room_id.
    ticket = _get_ticket(client, headers_a, room_a["id"])
    assert room_ws_manager.consume_ws_ticket(ticket, room_id=room_b["id"]) is None
    # Consuming with wrong room already burned or didn't match; issue fresh one for valid consume.
    ticket2 = _get_ticket(client, headers_a, room_a["id"])
    assert room_ws_manager.consume_ws_ticket(ticket2, room_id=room_a["id"]) == user_a["id"]
    assert room_ws_manager.consume_ws_ticket(ticket2, room_id=room_a["id"]) is None

    # Expired ticket cannot be consumed.
    expired_ticket = room_ws_manager.issue_ws_ticket(
        user_id=user_a["id"],
        room_id=room_a["id"],
        now_utc=datetime.now(timezone.utc) - timedelta(seconds=60),
        ttl_seconds=30,
    )
    assert (
        room_ws_manager.consume_ws_ticket(expired_ticket.ticket, room_id=room_a["id"])
        is None
    )

    # Expired or closed room rejects ticket issuance with 409.
    with SessionLocal() as db:
        r_b = db.query(StudyRoom).filter(StudyRoom.id == room_b["id"]).first()
        r_b.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        db.commit()

    assert (
        client.post(f"/api/rooms/{room_b['id']}/ws-ticket", headers=headers_b).status_code
        == 409
    )

    assert client.post(f"/api/rooms/{room_a['id']}/close", headers=headers_a).status_code == 200
    assert (
        client.post(f"/api/rooms/{room_a['id']}/ws-ticket", headers=headers_a).status_code
        == 409
    )


def test_rejected_ws_handshakes_never_receive_snapshot_or_events(ws_client):
    client, _ = ws_client
    _, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    _, headers_b = _register_and_header(client, "Bob", "b@college.edu")

    room_a = _create_room(client, headers_a, name="Room A")
    room_b = _create_room(client, headers_b, name="Room B")
    client.post(
        "/api/rooms/join",
        headers=headers_b,
        json={"invite_code": room_a["invite_code"]},
    )

    # Missing ticket rejected before accept.
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/rooms/{room_a['id']}/ws") as ws:
            ws.receive_json()

    # Unknown ticket rejected before accept.
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(
            f"/api/rooms/{room_a['id']}/ws?ticket=not-a-valid-ticket"
        ) as ws:
            ws.receive_json()

    # Wrong room_id for ticket rejected before accept.
    ticket_for_b = _get_ticket(client, headers_b, room_b["id"])
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(
            f"/api/rooms/{room_a['id']}/ws?ticket={ticket_for_b}"
        ) as ws:
            ws.receive_json()

    # Ticket issued before leaving must be rejected if member leaves before WS connect.
    bob_ticket = _get_ticket(client, headers_b, room_a["id"])
    assert client.post(f"/api/rooms/{room_a['id']}/leave", headers=headers_b).status_code == 200
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(
            f"/api/rooms/{room_a['id']}/ws?ticket={bob_ticket}"
        ) as ws:
            ws.receive_json()


def test_ws_snapshot_live_broadcasts_and_recipient_my_role(ws_client):
    client, _ = ws_client
    _, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    user_b, headers_b = _register_and_header(client, "Bob", "b@college.edu")
    user_c, headers_c = _register_and_header(client, "Charlie", "c@college.edu")

    room = _create_room(client, headers_a)
    room_id = room["id"]
    invite_code = room["invite_code"]
    assert (
        client.post("/api/rooms/join", headers=headers_b, json={"invite_code": invite_code})
        .status_code
        == 200
    )

    ticket_a = _get_ticket(client, headers_a, room_id)
    ticket_b = _get_ticket(client, headers_b, room_id)

    with client.websocket_connect(f"/api/rooms/{room_id}/ws?ticket={ticket_a}") as ws_a:
        snap_a = ws_a.receive_json()
        assert snap_a["type"] == "room_snapshot"
        assert snap_a["room"]["my_role"] == "OWNER"
        assert "a@college.edu" not in str(snap_a)

        with client.websocket_connect(f"/api/rooms/{room_id}/ws?ticket={ticket_b}") as ws_b:
            snap_b = ws_b.receive_json()
            assert snap_b["type"] == "room_snapshot"
            assert snap_b["room"]["my_role"] == "MEMBER"

            # Alice receives presence_updated showing Bob online.
            pres = ws_a.receive_json()
            assert pres["type"] == "presence_updated"
            assert pres["actor_user_id"] == user_b["id"]
            assert pres["room"]["my_role"] == "OWNER"
            members_a = {m["user_id"]: m for m in pres["room"]["members"]}
            assert members_a[user_b["id"]]["is_connected"] is True

            # Bob updates status -> Alice & Bob both receive member_status_updated with own my_role.
            assert (
                client.patch(
                    f"/api/rooms/{room_id}/status",
                    headers=headers_b,
                    json={"study_status": "BREAK"},
                ).status_code
                == 200
            )
            ev_a = ws_a.receive_json()
            ev_b = ws_b.receive_json()
            assert ev_a["type"] == "member_status_updated"
            assert ev_a["room"]["my_role"] == "OWNER"
            assert ev_b["room"]["my_role"] == "MEMBER"
            assert {m["user_id"]: m for m in ev_a["room"]["members"]}[user_b["id"]][
                "study_status"
            ] == "BREAK"

            # Timer start -> live timer_updated broadcast.
            assert (
                client.post(
                    f"/api/rooms/{room_id}/timer",
                    headers=headers_b,
                    json={"action": "start"},
                ).status_code
                == 200
            )
            t_a = ws_a.receive_json()
            t_b = ws_b.receive_json()
            assert t_a["type"] == "timer_updated"
            assert t_a["room"]["timer"]["status"] == "RUNNING"
            assert t_b["room"]["timer"]["status"] == "RUNNING"

            # Goals CRUD -> goal_created, goal_updated, goal_deleted broadcasts.
            g_resp = client.post(
                f"/api/rooms/{room_id}/goals",
                headers=headers_a,
                json={"title": "Complete Week 5 notes"},
            )
            goal_id = g_resp.json()["goals"][0]["id"]
            assert ws_a.receive_json()["type"] == "goal_created"
            assert ws_b.receive_json()["type"] == "goal_created"

            assert (
                client.patch(
                    f"/api/rooms/{room_id}/goals/{goal_id}",
                    headers=headers_b,
                    json={"is_completed": True},
                ).status_code
                == 200
            )
            g_upd_a = ws_a.receive_json()
            g_upd_b = ws_b.receive_json()
            assert g_upd_a["type"] == "goal_updated"
            assert g_upd_b["room"]["progress"]["goal_completion_pct"] == 100

            assert (
                client.delete(
                    f"/api/rooms/{room_id}/goals/{goal_id}",
                    headers=headers_a,
                ).status_code
                == 200
            )
            g_del_a = ws_a.receive_json()
            assert g_del_a["type"] == "goal_deleted"
            assert g_del_a["deleted_goal_id"] == goal_id
            assert ws_b.receive_json()["type"] == "goal_deleted"

            # Charlie joins -> Alice and Bob receive member_joined.
            assert (
                client.post(
                    "/api/rooms/join",
                    headers=headers_c,
                    json={"invite_code": invite_code},
                ).status_code
                == 200
            )
            joined_ev = ws_b.receive_json()
            assert joined_ev["type"] == "member_joined"
            assert joined_ev["actor_user_id"] == user_c["id"]
            assert len(joined_ev["room"]["members"]) == 3
            assert ws_a.receive_json()["type"] == "member_joined"


def test_multi_tab_connections_grace_period_and_reconnect_cancellation(ws_client):
    client, _ = ws_client
    user_a, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    _, headers_b = _register_and_header(client, "Bob", "b@college.edu")

    room = _create_room(client, headers_a)
    room_id = room["id"]
    client.post(
        "/api/rooms/join",
        headers=headers_b,
        json={"invite_code": room["invite_code"]},
    )

    ticket_b = _get_ticket(client, headers_b, room_id)
    with client.websocket_connect(f"/api/rooms/{room_id}/ws?ticket={ticket_b}") as ws_b:
        assert ws_b.receive_json()["type"] == "room_snapshot"

        ticket_a1 = _get_ticket(client, headers_a, room_id)
        ticket_a2 = _get_ticket(client, headers_a, room_id)

        with client.websocket_connect(f"/api/rooms/{room_id}/ws?ticket={ticket_a1}") as ws_a1:
            assert ws_a1.receive_json()["type"] == "room_snapshot"
            online_ev = ws_b.receive_json()
            assert online_ev["type"] == "presence_updated"
            v_online = online_ev["state_version"]

            # Tab 2 opens for Alice: receives snapshot, NO duplicate presence_updated for Bob.
            with client.websocket_connect(
                f"/api/rooms/{room_id}/ws?ticket={ticket_a2}"
            ) as ws_a2:
                snap_a2 = ws_a2.receive_json()
                assert snap_a2["type"] == "room_snapshot"
                assert snap_a2["state_version"] == v_online
                assert room_ws_manager.active_socket_count(room_id, user_a["id"]) == 2

            # Tab 2 closed while Tab 1 stays open: grace window passes, Alice stays online.
            time.sleep(0.15)
            assert room_ws_manager.active_socket_count(room_id, user_a["id"]) == 1
            detail_mid = client.get(f"/api/rooms/{room_id}", headers=headers_b).json()
            members_mid = {m["user_id"]: m for m in detail_mid["members"]}
            assert members_mid[user_a["id"]]["is_connected"] is True

        # Tab 1 (final tab) closed -> after grace expiry, Bob receives offline AWAY update.
        offline_ev = ws_b.receive_json()
        assert offline_ev["type"] == "presence_updated"
        assert offline_ev["actor_user_id"] == user_a["id"]
        members_off = {m["user_id"]: m for m in offline_ev["room"]["members"]}
        assert members_off[user_a["id"]]["is_connected"] is False
        assert members_off[user_a["id"]]["study_status"] == "AWAY"

        # Now verify rapid reconnect cancels pending offline transition cleanly.
        room_ws_manager.disconnect_grace_seconds = 0.25
        t_rec1 = _get_ticket(client, headers_a, room_id)
        with client.websocket_connect(f"/api/rooms/{room_id}/ws?ticket={t_rec1}") as ws_rec1:
            assert ws_rec1.receive_json()["type"] == "room_snapshot"
            assert ws_b.receive_json()["type"] == "presence_updated"

        # Immediately reconnect within 0.25s grace window.
        t_rec2 = _get_ticket(client, headers_a, room_id)
        with client.websocket_connect(f"/api/rooms/{room_id}/ws?ticket={t_rec2}") as ws_rec2:
            assert ws_rec2.receive_json()["type"] == "room_snapshot"
            time.sleep(0.35)
            detail_still_online = client.get(
                f"/api/rooms/{room_id}", headers=headers_b
            ).json()
            members_still = {m["user_id"]: m for m in detail_still_online["members"]}
            assert members_still[user_a["id"]]["is_connected"] is True


def test_leave_and_close_disconnect_sockets_and_transfer_owner_role(ws_client):
    client, SessionLocal = ws_client
    _, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    user_b, headers_b = _register_and_header(client, "Bob", "b@college.edu")
    _, headers_c = _register_and_header(client, "Charlie", "c@college.edu")

    room = _create_room(client, headers_a)
    room_id = room["id"]
    client.post("/api/rooms/join", headers=headers_b, json={"invite_code": room["invite_code"]})
    client.post("/api/rooms/join", headers=headers_c, json={"invite_code": room["invite_code"]})

    t_a = _get_ticket(client, headers_a, room_id)
    t_b = _get_ticket(client, headers_b, room_id)
    t_c = _get_ticket(client, headers_c, room_id)

    with client.websocket_connect(f"/api/rooms/{room_id}/ws?ticket={t_a}") as ws_a:
        ws_a.receive_json()
        with client.websocket_connect(f"/api/rooms/{room_id}/ws?ticket={t_b}") as ws_b:
            ws_b.receive_json()
            ws_a.receive_json()
            with client.websocket_connect(f"/api/rooms/{room_id}/ws?ticket={t_c}") as ws_c:
                ws_c.receive_json()
                ws_a.receive_json()
                ws_b.receive_json()

                # Alice (owner) leaves: Alice's socket closes (4403), Bob gets my_role=OWNER.
                leave_resp = client.post(f"/api/rooms/{room_id}/leave", headers=headers_a)
                assert leave_resp.status_code == 200
                assert leave_resp.json()["new_owner_user_id"] == user_b["id"]

                with pytest.raises(WebSocketDisconnect) as exc_a:
                    ws_a.receive_json()
                assert exc_a.value.code == 4403

                left_b = ws_b.receive_json()
                left_c = ws_c.receive_json()
                assert left_b["type"] == "member_left"
                assert left_b["new_owner_user_id"] == user_b["id"]
                assert left_b["room"]["my_role"] == "OWNER"
                assert left_c["room"]["my_role"] == "MEMBER"

                # New owner Bob closes room: both receive room_closed & sockets close (4410).
                assert client.post(f"/api/rooms/{room_id}/close", headers=headers_b).status_code == 200

                closed_b = ws_b.receive_json()
                closed_c = ws_c.receive_json()
                assert closed_b["type"] == "room_closed"
                assert closed_b["room"]["status"] == "CLOSED"
                assert closed_b["room"]["invite_code"] is None
                assert all(
                    m["is_connected"] is False for m in closed_b["room"]["members"]
                )
                assert closed_c["type"] == "room_closed"

                with pytest.raises(WebSocketDisconnect) as exc_b:
                    ws_b.receive_json()
                with pytest.raises(WebSocketDisconnect) as exc_c:
                    ws_c.receive_json()
                assert exc_b.value.code == 4410
                assert exc_c.value.code == 4410

    closed_detail = client.get(f"/api/rooms/{room_id}", headers=headers_b).json()
    assert all(m["is_connected"] is False for m in closed_detail["members"])
    with SessionLocal() as db:
        connected_count = (
            db.query(StudyRoomMember)
            .filter(
                StudyRoomMember.room_id == room_id,
                StudyRoomMember.is_connected.is_(True),
            )
            .count()
        )
        assert connected_count == 0


def test_heartbeat_pong_anti_injection_and_live_expiry_close(ws_client):
    client, SessionLocal = ws_client
    _, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    _, headers_b = _register_and_header(client, "Bob", "b@college.edu")

    room = _create_room(client, headers_a, expires_in_hours=1)
    room_id = room["id"]
    client.post("/api/rooms/join", headers=headers_b, json={"invite_code": room["invite_code"]})

    t_a = _get_ticket(client, headers_a, room_id)
    t_b = _get_ticket(client, headers_b, room_id)

    with client.websocket_connect(f"/api/rooms/{room_id}/ws?ticket={t_a}") as ws_a:
        ws_a.receive_json()
        with client.websocket_connect(f"/api/rooms/{room_id}/ws?ticket={t_b}") as ws_b:
            ws_b.receive_json()
            ws_a.receive_json()

            # Valid ping -> pong.
            ws_a.send_json({"type": "ping"})
            pong = ws_a.receive_json()
            assert pong["type"] == "pong"
            assert "server_now_utc" in pong

            # Spoofed event injection & malformed JSON -> error ONLY to sender, state untouched.
            ws_a.send_json({"type": "timer_updated", "status": "COMPLETED"})
            err1 = ws_a.receive_json()
            assert err1["type"] == "error"
            assert err1["code"] == "UNSUPPORTED_MESSAGE"

            ws_a.send_text("not-valid-json{")
            err2 = ws_a.receive_json()
            assert err2["type"] == "error"
            assert err2["code"] == "INVALID_JSON"

            detail = client.get(f"/api/rooms/{room_id}", headers=headers_b).json()
            assert detail["timer"]["status"] == "IDLE"

            # Room expires while sockets remain open -> heartbeat enforces expiry & closes (4410).
            with SessionLocal() as db:
                db_room = db.query(StudyRoom).filter(StudyRoom.id == room_id).first()
                db_room.expires_at = datetime.now(timezone.utc) - timedelta(seconds=2)
                db.commit()

            ws_a.send_json({"type": "ping"})
            exp_a = ws_a.receive_json()
            exp_b = ws_b.receive_json()
            assert exp_a["type"] == "room_closed"
            assert exp_a["room"]["is_expired"] is True
            assert exp_a["room"]["is_read_only"] is True
            assert exp_a["room"]["invite_code"] is None
            assert all(m["is_connected"] is False for m in exp_a["room"]["members"])
            assert exp_b["type"] == "room_closed"

            with pytest.raises(WebSocketDisconnect) as exc_a:
                ws_a.receive_json()
            with pytest.raises(WebSocketDisconnect) as exc_b:
                ws_b.receive_json()
            assert exc_a.value.code == 4410
            assert exc_b.value.code == 4410

    with SessionLocal() as db:
        connected_count = (
            db.query(StudyRoomMember)
            .filter(
                StudyRoomMember.room_id == room_id,
                StudyRoomMember.is_connected.is_(True),
            )
            .count()
        )
        assert connected_count == 0


def test_startup_resets_stale_presence_flags(ws_client):
    client, SessionLocal = ws_client
    user_a, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    room = _create_room(client, headers_a)

    with SessionLocal() as db:
        member = (
            db.query(StudyRoomMember)
            .filter(
                StudyRoomMember.room_id == room["id"],
                StudyRoomMember.user_id == user_a["id"],
            )
            .first()
        )
        member.is_connected = True
        member.study_status = "STUDYING"
        db.commit()

    with SessionLocal() as db:
        cleared = reset_all_room_presence_on_startup(db, datetime.now(timezone.utc))
        assert cleared == 1

    with SessionLocal() as db:
        member_after = (
            db.query(StudyRoomMember)
            .filter(
                StudyRoomMember.room_id == room["id"],
                StudyRoomMember.user_id == user_a["id"],
            )
            .first()
        )
        assert member_after.is_connected is False
        assert member_after.study_status == "AWAY"


def test_heartbeat_timeout_closes_stale_socket_and_updates_presence(ws_client):
    client, _ = ws_client
    user_a, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    _, headers_b = _register_and_header(client, "Bob", "b@college.edu")

    room = _create_room(client, headers_a)
    room_id = room["id"]
    client.post("/api/rooms/join", headers=headers_b, json={"invite_code": room["invite_code"]})

    t_b = _get_ticket(client, headers_b, room_id)
    room_ws_manager.heartbeat_timeout_seconds = 0.08

    with client.websocket_connect(f"/api/rooms/{room_id}/ws?ticket={t_b}") as ws_b:
        assert ws_b.receive_json()["type"] == "room_snapshot"
        with pytest.raises(WebSocketDisconnect) as exc:
            ws_b.receive_json()
        assert exc.value.code == 4400

    # After grace window, Bob transitions offline and AWAY cleanly.
    time.sleep(0.12)
    detail = client.get(f"/api/rooms/{room_id}", headers=headers_a).json()
    bob_member = next(m for m in detail["members"] if m["user_id"] != user_a["id"])
    assert bob_member["is_connected"] is False
    assert bob_member["study_status"] == "AWAY"


def test_idempotent_duplicate_join_does_not_broadcast_member_joined(ws_client):
    client, _ = ws_client
    _, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    user_b, headers_b = _register_and_header(client, "Bob", "b@college.edu")

    room = _create_room(client, headers_a)
    room_id = room["id"]
    invite_code = room["invite_code"]
    t_a = _get_ticket(client, headers_a, room_id)

    with client.websocket_connect(f"/api/rooms/{room_id}/ws?ticket={t_a}") as ws_a:
        snap = ws_a.receive_json()
        assert snap["type"] == "room_snapshot"

        # Initial join emits member_joined.
        j1 = client.post(
            "/api/rooms/join", headers=headers_b, json={"invite_code": invite_code}
        )
        assert j1.status_code == 200
        ev1 = ws_a.receive_json()
        assert ev1["type"] == "member_joined"
        assert ev1["actor_user_id"] == user_b["id"]
        v_after_join = ev1["state_version"]

        # Duplicate idempotent join must NOT bump state_version or emit member_joined.
        j2 = client.post(
            "/api/rooms/join", headers=headers_b, json={"invite_code": invite_code}
        )
        assert j2.status_code == 200
        assert j2.json()["state_version"] == v_after_join

        # Next mutation proves no extra member_joined frame was buffered before it.
        assert (
            client.patch(
                f"/api/rooms/{room_id}/status",
                headers=headers_b,
                json={"study_status": "BREAK"},
            ).status_code
            == 200
        )
        next_ev = ws_a.receive_json()
        assert next_ev["type"] == "member_status_updated"

        # Leaving and genuinely rejoining DOES emit member_joined again.
        assert client.post(f"/api/rooms/{room_id}/leave", headers=headers_b).status_code == 200
        assert ws_a.receive_json()["type"] == "member_left"

        j3 = client.post(
            "/api/rooms/join", headers=headers_b, json={"invite_code": invite_code}
        )
        assert j3.status_code == 200
        ev_rejoin = ws_a.receive_json()
        assert ev_rejoin["type"] == "member_joined"
        assert ev_rejoin["actor_user_id"] == user_b["id"]
