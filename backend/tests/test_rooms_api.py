from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.database import _build_engine, get_db, init_db
from app.main import app
from app.models.study_room import StudyRoom, StudyRoomMember, StudyRoomRound
from app.schemas.room import RoomTimerControlRequest
from app.services.room_service import RoomStateConflictError, control_room_timer


@pytest.fixture()
def rooms_client(tmp_path):
    """Provide a TestClient and SessionLocal backed by a file-based WAL SQLite DB."""
    db_file = tmp_path / "test_rooms.db"
    test_engine = _build_engine(f"sqlite:///{db_file}")
    init_db(test_engine)

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as client:
        yield client, TestingSessionLocal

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
        "name": "CS 201 Midterm Sprint",
        "description": "Group focus session for trees and graphs",
        "default_timer_minutes": 25,
        **overrides,
    }
    resp = client.post("/api/rooms", headers=headers, json=payload)
    assert resp.status_code == 201
    return resp.json()


def test_create_join_list_and_privacy_isolation(rooms_client):
    client, _ = rooms_client

    assert client.get("/api/rooms").status_code == 401

    user_a, headers_a = _register_and_header(client, "Alice Owner", "alice@college.edu")
    user_b, headers_b = _register_and_header(client, "Bob Member", "bob@college.edu")
    _, headers_c = _register_and_header(client, "Charlie Outsider", "charlie@college.edu")

    room = _create_room(client, headers_a)
    invite_code = room["invite_code"]
    assert invite_code and len(invite_code) == 8
    assert room["my_role"] == "OWNER"
    assert room["status"] == "ACTIVE"
    assert room["is_read_only"] is False
    assert room["timer"]["status"] == "IDLE"
    assert room["timer"]["duration_seconds"] == 1500
    assert len(room["members"]) == 1

    # Join using mixed case, whitespace, and hyphen formatting.
    formatted_code = f"  {invite_code[:4].lower()}-{invite_code[4:].lower()}  "
    join_resp = client.post(
        "/api/rooms/join",
        headers=headers_b,
        json={"invite_code": formatted_code},
    )
    assert join_resp.status_code == 200
    joined_room = join_resp.json()
    assert joined_room["my_role"] == "MEMBER"
    assert len(joined_room["members"]) == 2
    assert {m["user_id"] for m in joined_room["members"]} == {user_a["id"], user_b["id"]}

    # Privacy check: member emails, passwords, timezones, and personal fields must never appear.
    raw_detail_text = join_resp.text
    assert "alice@college.edu" not in raw_detail_text
    assert "bob@college.edu" not in raw_detail_text
    assert "hashed_password" not in raw_detail_text
    assert "timezone" not in raw_detail_text

    list_b = client.get("/api/rooms", headers=headers_b)
    assert list_b.status_code == 200
    assert len(list_b.json()) == 1
    assert "alice@college.edu" not in list_b.text

    # Non-member cannot enumerate or access a private room.
    assert client.get("/api/rooms", headers=headers_c).json() == []
    assert client.get(f"/api/rooms/{room['id']}", headers=headers_c).status_code == 404
    assert (
        client.patch(
            f"/api/rooms/{room['id']}/status",
            headers=headers_c,
            json={"study_status": "BREAK"},
        ).status_code
        == 404
    )


def test_join_errors_duplicate_prevention_and_rejoin(rooms_client):
    client, SessionLocal = rooms_client
    _, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    user_b, headers_b = _register_and_header(client, "Bob", "b@college.edu")

    room = _create_room(client, headers_a)
    invite_code = room["invite_code"]

    bad_join = client.post(
        "/api/rooms/join",
        headers=headers_b,
        json={"invite_code": "ZZZZ9999"},
    )
    assert bad_join.status_code == 404
    assert "invalid invitation code" in bad_join.json()["detail"].lower()

    # Join twice idempotently: should never insert duplicate StudyRoomMember rows.
    first = client.post("/api/rooms/join", headers=headers_b, json={"invite_code": invite_code})
    second = client.post("/api/rooms/join", headers=headers_b, json={"invite_code": invite_code})
    assert first.status_code == 200
    assert second.status_code == 200
    assert len(second.json()["members"]) == 2

    with SessionLocal() as db:
        count = (
            db.query(StudyRoomMember)
            .filter(
                StudyRoomMember.room_id == room["id"],
                StudyRoomMember.user_id == user_b["id"],
            )
            .count()
        )
        assert count == 1

    # Bob leaves: active room disappears from his list and returns 404 on direct GET.
    leave_resp = client.post(f"/api/rooms/{room['id']}/leave", headers=headers_b)
    assert leave_resp.status_code == 200
    assert leave_resp.json()["room_closed"] is False
    assert client.get("/api/rooms", headers=headers_b).json() == []
    assert client.get(f"/api/rooms/{room['id']}", headers=headers_b).status_code == 404

    # Bob rejoins via invite code: reactivates cleanly without creating a second row.
    rejoin = client.post("/api/rooms/join", headers=headers_b, json={"invite_code": invite_code})
    assert rejoin.status_code == 200
    assert rejoin.json()["my_role"] == "MEMBER"
    assert len(rejoin.json()["members"]) == 2

    with SessionLocal() as db:
        count_after = (
            db.query(StudyRoomMember)
            .filter(
                StudyRoomMember.room_id == room["id"],
                StudyRoomMember.user_id == user_b["id"],
            )
            .count()
        )
        assert count_after == 1


def test_expired_room_is_read_only_hides_invite_and_blocks_join_and_mutations(rooms_client):
    client, SessionLocal = rooms_client
    _, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    _, headers_b = _register_and_header(client, "Bob", "b@college.edu")
    _, headers_c = _register_and_header(client, "Charlie", "c@college.edu")

    room = _create_room(client, headers_a, expires_in_hours=1)
    invite_code = room["invite_code"]
    assert client.post(
        "/api/rooms/join", headers=headers_b, json={"invite_code": invite_code}
    ).status_code == 200

    # Expire the room in the DB.
    with SessionLocal() as db:
        db_room = db.query(StudyRoom).filter(StudyRoom.id == room["id"]).first()
        db_room.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()

    # Existing members see read-only snapshot with invite_code hidden.
    detail_b = client.get(f"/api/rooms/{room['id']}", headers=headers_b)
    assert detail_b.status_code == 200
    assert detail_b.json()["is_expired"] is True
    assert detail_b.json()["is_read_only"] is True
    assert detail_b.json()["invite_code"] is None

    list_a = client.get("/api/rooms", headers=headers_a)
    assert list_a.status_code == 200
    assert list_a.json()[0]["is_expired"] is True
    assert list_a.json()[0]["is_read_only"] is True
    assert list_a.json()[0]["invite_code"] is None

    # Joining an expired room fails with 410 Gone.
    join_expired = client.post(
        "/api/rooms/join", headers=headers_c, json={"invite_code": invite_code}
    )
    assert join_expired.status_code == 410
    assert "expired" in join_expired.json()["detail"].lower()

    # All mutations on an expired room return 409 Conflict.
    assert (
        client.patch(
            f"/api/rooms/{room['id']}/status",
            headers=headers_b,
            json={"study_status": "BREAK"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/rooms/{room['id']}/timer",
            headers=headers_a,
            json={"action": "start"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/rooms/{room['id']}/goals",
            headers=headers_a,
            json={"title": "Late goal"},
        ).status_code
        == 409
    )
    assert client.post(f"/api/rooms/{room['id']}/leave", headers=headers_b).status_code == 409
    assert client.post(f"/api/rooms/{room['id']}/close", headers=headers_a).status_code == 409


def test_owner_departure_transfer_former_owner_rejoin_and_closed_visibility(rooms_client):
    client, _ = rooms_client
    user_a, headers_a = _register_and_header(client, "Alice", "a@college.edu")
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
    assert (
        client.post("/api/rooms/join", headers=headers_c, json={"invite_code": invite_code})
        .status_code
        == 200
    )

    # Owner Alice leaves: Bob (earliest joiner) automatically becomes OWNER.
    leave_a = client.post(f"/api/rooms/{room_id}/leave", headers=headers_a)
    assert leave_a.status_code == 200
    assert leave_a.json()["room_closed"] is False
    assert leave_a.json()["new_owner_user_id"] == user_b["id"]

    # Former owner Alice must not see the active room after leaving.
    assert client.get("/api/rooms", headers=headers_a).json() == []
    assert client.get(f"/api/rooms/{room_id}", headers=headers_a).status_code == 404

    detail_b = client.get(f"/api/rooms/{room_id}", headers=headers_b).json()
    assert detail_b["owner_user_id"] == user_b["id"]
    assert detail_b["my_role"] == "OWNER"

    # Former owner Alice rejoins: must return strictly as MEMBER (no automatic owner restore).
    rejoin_a = client.post(
        "/api/rooms/join", headers=headers_a, json={"invite_code": invite_code}
    )
    assert rejoin_a.status_code == 200
    assert rejoin_a.json()["my_role"] == "MEMBER"
    assert rejoin_a.json()["owner_user_id"] == user_b["id"]

    # Alice and Charlie leave, leaving Bob as last member; Bob leaves -> auto-closes room.
    assert client.post(f"/api/rooms/{room_id}/leave", headers=headers_a).status_code == 200
    assert client.post(f"/api/rooms/{room_id}/leave", headers=headers_c).status_code == 200
    leave_b = client.post(f"/api/rooms/{room_id}/leave", headers=headers_b)
    assert leave_b.status_code == 200
    assert leave_b.json()["room_closed"] is True

    # Now that the room is CLOSED, former members CAN see it as closed/read-only (no invite code).
    closed_list_a = client.get("/api/rooms", headers=headers_a).json()
    assert len(closed_list_a) == 1
    assert closed_list_a[0]["id"] == room_id
    assert closed_list_a[0]["status"] == "CLOSED"
    assert closed_list_a[0]["has_left"] is True
    assert closed_list_a[0]["is_read_only"] is True
    assert closed_list_a[0]["invite_code"] is None

    closed_detail_c = client.get(f"/api/rooms/{room_id}", headers=headers_c)
    assert closed_detail_c.status_code == 200
    assert closed_detail_c.json()["is_read_only"] is True
    assert closed_detail_c.json()["invite_code"] is None

    # Closed room rejects joins (410) and mutations (409).
    assert (
        client.post("/api/rooms/join", headers=headers_a, json={"invite_code": invite_code})
        .status_code
        == 410
    )
    assert (
        client.post(f"/api/rooms/{room_id}/goals", headers=headers_b, json={"title": "Nope"})
        .status_code
        == 409
    )


def test_owner_close_freezes_running_timer_and_blocks_non_owner(rooms_client):
    client, _ = rooms_client
    _, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    _, headers_b = _register_and_header(client, "Bob", "b@college.edu")

    room = _create_room(client, headers_a)
    room_id = room["id"]
    invite_code = room["invite_code"]
    assert (
        client.post("/api/rooms/join", headers=headers_b, json={"invite_code": invite_code})
        .status_code
        == 200
    )

    assert client.post(f"/api/rooms/{room_id}/close", headers=headers_b).status_code == 403

    assert (
        client.post(f"/api/rooms/{room_id}/timer", headers=headers_a, json={"action": "start"})
        .status_code
        == 200
    )
    closed = client.post(f"/api/rooms/{room_id}/close", headers=headers_a)
    assert closed.status_code == 200
    body = closed.json()
    assert body["status"] == "CLOSED"
    assert body["invite_code"] is None
    assert body["timer"]["status"] == "PAUSED"
    assert body["timer"]["started_at"] is None


def test_member_study_statuses_and_validation(rooms_client):
    client, _ = rooms_client
    _, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    user_b, headers_b = _register_and_header(client, "Bob", "b@college.edu")

    room = _create_room(client, headers_a)
    room_id = room["id"]
    client.post("/api/rooms/join", headers=headers_b, json={"invite_code": room["invite_code"]})

    for next_status in ("BREAK", "AWAY", "STUDYING"):
        resp = client.patch(
            f"/api/rooms/{room_id}/status",
            headers=headers_b,
            json={"study_status": next_status},
        )
        assert resp.status_code == 200
        members_by_id = {m["user_id"]: m for m in resp.json()["members"]}
        assert members_by_id[user_b["id"]]["study_status"] == next_status

    invalid = client.patch(
        f"/api/rooms/{room_id}/status",
        headers=headers_b,
        json={"study_status": "SLEEPING"},
    )
    assert invalid.status_code == 422


def test_shared_timer_permissions_actual_elapsed_and_reset_never_creates_round(
    rooms_client, monkeypatch
):
    client, SessionLocal = rooms_client
    _, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    _, headers_b = _register_and_header(client, "Bob", "b@college.edu")

    fake_now = {"value": datetime(2026, 12, 16, 15, 0, 0, tzinfo=timezone.utc)}

    class FakeDatetime:
        @classmethod
        def now(cls, tz=None):
            return fake_now["value"]

    monkeypatch.setattr("app.routers.rooms.datetime", FakeDatetime)

    room = _create_room(client, headers_a)
    room_id = room["id"]
    client.post("/api/rooms/join", headers=headers_b, json={"invite_code": room["invite_code"]})

    # Any active member (Bob) can configure and start the shared timer.
    cfg = client.post(
        f"/api/rooms/{room_id}/timer",
        headers=headers_b,
        json={"action": "configure", "duration_minutes": 30},
    )
    assert cfg.status_code == 200
    assert cfg.json()["timer"]["duration_seconds"] == 1800

    started = client.post(
        f"/api/rooms/{room_id}/timer",
        headers=headers_b,
        json={"action": "start"},
    )
    assert started.status_code == 200
    assert started.json()["timer"]["status"] == "RUNNING"

    # Cannot reconfigure while running.
    assert (
        client.post(
            f"/api/rooms/{room_id}/timer",
            headers=headers_a,
            json={"action": "configure", "duration_minutes": 45},
        ).status_code
        == 409
    )

    # Advance 100s: Alice (different member) reads accurate server-computed progress.
    fake_now["value"] += timedelta(seconds=100)
    mid_state = client.get(f"/api/rooms/{room_id}", headers=headers_a).json()
    assert mid_state["timer"]["elapsed_seconds"] == 100
    assert mid_state["timer"]["remaining_seconds"] == 1700

    # Alice pauses at +100s; accumulated_seconds stays 100 even after 150s break.
    paused = client.post(
        f"/api/rooms/{room_id}/timer", headers=headers_a, json={"action": "pause"}
    )
    assert paused.status_code == 200
    assert paused.json()["timer"]["status"] == "PAUSED"
    assert paused.json()["timer"]["accumulated_seconds"] == 100

    fake_now["value"] += timedelta(seconds=150)
    resumed = client.post(
        f"/api/rooms/{room_id}/timer", headers=headers_b, json={"action": "resume"}
    )
    assert resumed.status_code == 200
    assert resumed.json()["timer"]["status"] == "RUNNING"

    # Advance another 45s and manually complete early (145s actual elapsed < 1800s target).
    fake_now["value"] += timedelta(seconds=45)
    completed = client.post(
        f"/api/rooms/{room_id}/timer", headers=headers_a, json={"action": "complete"}
    )
    assert completed.status_code == 200
    comp_body = completed.json()
    assert comp_body["timer"]["status"] == "COMPLETED"
    assert comp_body["timer"]["elapsed_seconds"] == 145
    assert comp_body["progress"]["completed_rounds"] == 1
    assert comp_body["progress"]["total_focused_seconds"] == 145

    # Duplicate complete rejected.
    assert (
        client.post(
            f"/api/rooms/{room_id}/timer", headers=headers_b, json={"action": "complete"}
        ).status_code
        == 409
    )

    # Start another round, run 60s, and reset -> must NEVER create a StudyRoomRound.
    fake_now["value"] += timedelta(seconds=10)
    assert (
        client.post(
            f"/api/rooms/{room_id}/timer", headers=headers_a, json={"action": "start"}
        ).status_code
        == 200
    )
    fake_now["value"] += timedelta(seconds=60)
    reset_resp = client.post(
        f"/api/rooms/{room_id}/timer", headers=headers_b, json={"action": "reset"}
    )
    assert reset_resp.status_code == 200
    assert reset_resp.json()["timer"]["status"] == "IDLE"
    assert reset_resp.json()["timer"]["elapsed_seconds"] == 0
    assert reset_resp.json()["progress"]["completed_rounds"] == 1

    with SessionLocal() as db:
        rounds = db.query(StudyRoomRound).filter(StudyRoomRound.room_id == room_id).all()
        assert len(rounds) == 1
        assert rounds[0].elapsed_seconds == 145
        assert rounds[0].planned_duration_minutes == 30


def test_concurrent_timer_complete_with_separate_sessions_records_one_round(rooms_client):
    client, SessionLocal = rooms_client
    user_a, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    user_b, headers_b = _register_and_header(client, "Bob", "b@college.edu")

    room = _create_room(client, headers_a)
    room_id = room["id"]
    client.post("/api/rooms/join", headers=headers_b, json={"invite_code": room["invite_code"]})
    client.post(f"/api/rooms/{room_id}/timer", headers=headers_a, json={"action": "start"})

    now_utc = datetime.now(timezone.utc) + timedelta(seconds=30)

    def _complete_in_separate_session(uid: int) -> str:
        with SessionLocal() as db:
            try:
                control_room_timer(
                    db,
                    uid,
                    room_id,
                    RoomTimerControlRequest(action="complete"),
                    now_utc,
                )
                return "ok"
            except RoomStateConflictError:
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(_complete_in_separate_session, user_a["id"]),
            pool.submit(_complete_in_separate_session, user_b["id"]),
        ]
        results = sorted(f.result() for f in futures)

    assert results == ["conflict", "ok"]

    with SessionLocal() as db:
        round_count = (
            db.query(StudyRoomRound).filter(StudyRoomRound.room_id == room_id).count()
        )
        assert round_count == 1


def test_group_goals_permissions_and_progress(rooms_client):
    client, _ = rooms_client
    _, headers_a = _register_and_header(client, "Alice", "a@college.edu")
    _, headers_b = _register_and_header(client, "Bob", "b@college.edu")

    room = _create_room(client, headers_a)
    room_id = room["id"]
    client.post("/api/rooms/join", headers=headers_b, json={"invite_code": room["invite_code"]})

    g1_resp = client.post(
        f"/api/rooms/{room_id}/goals",
        headers=headers_a,
        json={"title": "Review Graph Traversal"},
    )
    assert g1_resp.status_code == 201
    goal_1_id = g1_resp.json()["goals"][0]["id"]

    g2_resp = client.post(
        f"/api/rooms/{room_id}/goals",
        headers=headers_b,
        json={"title": "Solve 5 DP problems"},
    )
    assert g2_resp.status_code == 201
    goal_2_id = g2_resp.json()["goals"][1]["id"]

    # Any active member (Bob) can toggle Alice's goal complete.
    toggle = client.patch(
        f"/api/rooms/{room_id}/goals/{goal_1_id}",
        headers=headers_b,
        json={"is_completed": True},
    )
    assert toggle.status_code == 200
    assert toggle.json()["progress"]["total_goals"] == 2
    assert toggle.json()["progress"]["completed_goals"] == 1
    assert toggle.json()["progress"]["remaining_goals"] == 1
    assert toggle.json()["progress"]["goal_completion_pct"] == 50

    # Bob cannot delete or rename Alice's goal.
    assert (
        client.delete(f"/api/rooms/{room_id}/goals/{goal_1_id}", headers=headers_b).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/rooms/{room_id}/goals/{goal_1_id}",
            headers=headers_b,
            json={"title": "Hijacked"},
        ).status_code
        == 403
    )

    # Bob can delete his own goal; Owner Alice can delete any goal (create another by Bob first).
    g3_resp = client.post(
        f"/api/rooms/{room_id}/goals",
        headers=headers_b,
        json={"title": "Write flashcards"},
    )
    goal_3_id = g3_resp.json()["goals"][-1]["id"]

    del_own = client.delete(f"/api/rooms/{room_id}/goals/{goal_2_id}", headers=headers_b)
    assert del_own.status_code == 200
    assert del_own.json()["progress"]["total_goals"] == 2

    del_owner = client.delete(f"/api/rooms/{room_id}/goals/{goal_3_id}", headers=headers_a)
    assert del_owner.status_code == 200
    assert del_owner.json()["progress"]["total_goals"] == 1
    assert del_owner.json()["progress"]["goal_completion_pct"] == 100


def test_study_rooms_never_contaminate_personal_sessions_or_analytics(rooms_client):
    client, _ = rooms_client
    _, headers_a = _register_and_header(client, "Alice", "a@college.edu")

    room = _create_room(client, headers_a)
    room_id = room["id"]
    client.post(f"/api/rooms/{room_id}/goals", headers=headers_a, json={"title": "Ch 4"})
    client.post(f"/api/rooms/{room_id}/timer", headers=headers_a, json={"action": "start"})
    client.post(f"/api/rooms/{room_id}/timer", headers=headers_a, json={"action": "complete"})

    today = client.get("/api/schedule/today", headers=headers_a)
    assert today.status_code == 200
    assert today.json()["sessions"] == []

    analytics = client.get("/api/analytics/summary", headers=headers_a)
    assert analytics.status_code == 200
    summary = analytics.json()
    assert summary["completed_minutes"] == 0
    assert summary["planned_minutes"] == 0
    assert summary["streak"]["current_streak_days"] == 0
    assert summary["task_summary"]["total_tasks"] == 0
