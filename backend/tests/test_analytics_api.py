from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.database import _build_engine, get_db, init_db
from app.main import app
from app.models.study_session import StudySession
from app.schemas.analytics import StudyAnalyticsResponse, WorkloadHealthResponse


@pytest.fixture()
def api_client(tmp_path):
    """Provide FastAPI TestClient and SessionLocal backed by an isolated SQLite DB."""
    db_file = tmp_path / "test_analytics_api.db"
    test_engine = _build_engine(f"sqlite:///{db_file}")
    init_db(test_engine)

    TestingSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=test_engine
    )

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


def _create_semester(
    client: TestClient,
    headers: dict,
    *,
    name: str = "Fall 2026",
    is_active: bool = True,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    today = datetime.now(timezone.utc).date()
    resp = client.post(
        "/api/semesters",
        headers=headers,
        json={
            "name": name,
            "start_date": start_date or (today - timedelta(days=30)).isoformat(),
            "end_date": end_date or (today + timedelta(days=90)).isoformat(),
            "is_active": is_active,
        },
    )
    assert resp.status_code == 201
    return resp.json()


def _create_course(
    client: TestClient,
    headers: dict,
    semester_id: int,
    *,
    code: str = "CS301",
    title: str = "Algorithms",
) -> dict:
    resp = client.post(
        "/api/courses",
        headers=headers,
        json={
            "semester_id": semester_id,
            "code": code,
            "title": title,
            "color_hex": "#2563eb",
            "credits": 3,
            "difficulty_level": 3,
        },
    )
    assert resp.status_code == 201
    return resp.json()


def test_analytics_endpoints_require_auth_and_validate_query_params(api_client):
    client, _ = api_client

    # Unauthenticated requests must fail with 401
    assert client.get("/api/analytics/workload-health").status_code == 401
    assert client.get("/api/analytics/summary").status_code == 401

    bad_headers = {"Authorization": "Bearer not-a-valid-jwt"}
    assert client.get("/api/analytics/workload-health", headers=bad_headers).status_code == 401
    assert client.get("/api/analytics/summary", headers=bad_headers).status_code == 401

    _, headers = _register_and_header(client, "Validator", "validator@example.com")

    # Query param bounds (weeks: 1..26, semester_id: >0)
    assert client.get("/api/analytics/summary?weeks=0", headers=headers).status_code == 422
    assert client.get("/api/analytics/summary?weeks=27", headers=headers).status_code == 422
    assert client.get("/api/analytics/summary?semester_id=0", headers=headers).status_code == 422
    assert client.get("/api/analytics/workload-health?semester_id=-1", headers=headers).status_code == 422

    # Non-existent semester_id returns 404
    assert client.get("/api/analytics/workload-health?semester_id=9999", headers=headers).status_code == 404
    assert client.get("/api/analytics/summary?semester_id=9999", headers=headers).status_code == 404


def test_analytics_empty_account_and_schema_compliance(api_client):
    client, _ = api_client
    _, headers = _register_and_header(client, "Fresh Student", "fresh@example.com")

    health_resp = client.get("/api/analytics/workload-health", headers=headers)
    assert health_resp.status_code == 200
    health = WorkloadHealthResponse.model_validate(health_resp.json())
    assert health.has_academic_work is False
    assert health.status == "healthy"
    assert health.health_score == 100
    assert health.alerts == []

    summary_resp = client.get("/api/analytics/summary", headers=headers)
    assert summary_resp.status_code == 200
    summary = StudyAnalyticsResponse.model_validate(summary_resp.json())
    assert summary.has_academic_work is False
    assert summary.weeks == 6
    assert len(summary.weekly_activity) == 6
    assert all(b.week_start.weekday() == 0 for b in summary.weekly_activity)
    assert summary.completed_minutes == 0
    assert summary.adherence_percent == 0.0
    assert summary.streak.current_streak_days == 0


def test_analytics_end_to_end_readonly_health_rebalance_and_summary(api_client):
    client, SessionLocal = api_client
    user, headers = _register_and_header(client, "Maya", "maya@example.com")

    # Configure comfortable study limits so rebalancing can resolve gaps cleanly.
    pref_resp = client.patch(
        "/api/users/me/preferences",
        headers=headers,
        json={
            "timezone": "UTC",
            "weekday_max_minutes": 180,
            "weekend_max_minutes": 240,
            "default_session_minutes": 50,
            "weekday_start_hour": 0,
            "weekend_start_hour": 0,
            "default_break_minutes": 10,
            "default_horizon_days": 14,
        },
    )
    assert pref_resp.status_code == 200

    sem = _create_semester(client, headers, name="Active Term", is_active=True)
    course = _create_course(client, headers, sem["id"], code="CS401", title="Systems")

    topic_resp = client.post(
        f"/api/courses/{course['id']}/topics",
        headers=headers,
        json={"title": "Processes & Threads", "is_completed": True, "order_index": 0},
    )
    assert topic_resp.status_code == 201

    now = datetime.now(timezone.utc)
    # Create an assignment due in 4 days -> generate schedule blocks for it.
    t1_resp = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course["id"],
            "title": "Lab 1",
            "task_type": "ASSIGNMENT",
            "due_date": (now + timedelta(days=4)).isoformat(),
            "estimated_minutes": 100,
            "weight_percent": 20.0,
        },
    )
    assert t1_resp.status_code == 201

    gen_resp = client.post("/api/schedule/generate", headers=headers, json={})
    assert gen_resp.status_code == 200
    sessions = gen_resp.json()["sessions"]
    assert len(sessions) >= 2

    # Mark first block COMPLETED and second block MISSED.
    assert client.patch(
        f"/api/sessions/{sessions[0]['id']}",
        headers=headers,
        json={"status": "COMPLETED"},
    ).status_code == 200
    assert client.patch(
        f"/api/sessions/{sessions[1]['id']}",
        headers=headers,
        json={"status": "MISSED"},
    ).status_code == 200

    # Add a brand-new urgent unscheduled quiz due in 48 hours.
    t2_resp = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course["id"],
            "title": "Quiz 1",
            "task_type": "QUIZ",
            "due_date": (now + timedelta(hours=48)).isoformat(),
            "estimated_minutes": 45,
            "weight_percent": 10.0,
        },
    )
    assert t2_resp.status_code == 201
    t2_id = t2_resp.json()["id"]

    # Snapshot every StudySession row before calling workload-health to prove read-only behavior.
    def _snapshot_sessions():
        with SessionLocal() as db:
            rows = (
                db.query(StudySession)
                .filter(StudySession.user_id == user["id"])
                .order_by(StudySession.id.asc())
                .all()
            )
            return [
                (r.id, r.status, r.scheduled_start, r.scheduled_end, r.task_id)
                for r in rows
            ]

    before_snapshot = _snapshot_sessions()

    health_before = client.get("/api/analytics/workload-health", headers=headers)
    assert health_before.status_code == 200
    parsed_before = WorkloadHealthResponse.model_validate(health_before.json())

    assert _snapshot_sessions() == before_snapshot  # Strictly read-only: zero DB mutations!

    assert parsed_before.has_academic_work is True
    assert parsed_before.needs_rebalance is True
    assert parsed_before.status == "overloaded"
    cats_before = {a.category for a in parsed_before.alerts}
    assert "UNSCHEDULED_TASK" in cats_before
    assert "UNREBALANCED_SESSIONS" in cats_before
    quiz_alert = next(a for a in parsed_before.alerts if a.task_id == t2_id)
    assert quiz_alert.severity == "critical"

    # Rebalance now -> unscheduled urgent gap & missed rebalance warning should clear!
    assert client.post("/api/schedule/generate", headers=headers, json={}).status_code == 200

    health_after = client.get("/api/analytics/workload-health", headers=headers)
    assert health_after.status_code == 200
    parsed_after = WorkloadHealthResponse.model_validate(health_after.json())
    assert parsed_after.status == "healthy"
    assert parsed_after.health_score == 100
    assert parsed_after.needs_rebalance is False
    assert parsed_after.alerts == []

    # Verify /api/analytics/summary reflects completed/planned/missed minutes, course, and types
    summary_resp = client.get("/api/analytics/summary?weeks=4", headers=headers)
    assert summary_resp.status_code == 200
    summary = StudyAnalyticsResponse.model_validate(summary_resp.json())

    assert summary.weeks == 4
    assert summary.scope_semester_id == sem["id"]
    assert summary.completed_minutes == 50
    assert summary.missed_minutes == 50
    assert summary.planned_minutes > 0
    assert summary.adherence_percent == 50.0  # 50 completed / (50 completed + 50 missed)
    assert summary.streak.current_streak_days >= 1
    assert summary.task_summary.total_tasks == 2
    assert summary.course_distribution[0].code == "CS401"
    assert summary.course_distribution[0].topic_count == 1
    assert summary.course_distribution[0].completed_topic_count == 1
    assert {tb.task_type for tb in summary.task_type_breakdown} == {"ASSIGNMENT", "QUIZ"}


def test_analytics_semester_scoping_fallback_and_cross_user_isolation(api_client):
    client, SessionLocal = api_client
    user_a, headers_a = _register_and_header(client, "User A", "ua@example.com")
    user_b, headers_b = _register_and_header(client, "User B", "ub@example.com")

    # User A creates an INACTIVE semester only -> omission falls back to all owned academic data
    sem_a_inactive = _create_semester(
        client, headers_a, name="Winter Term", is_active=False
    )
    course_a = _create_course(client, headers_a, sem_a_inactive["id"], code="HIST101")
    due_dt = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    task_a_resp = client.post(
        "/api/tasks",
        headers=headers_a,
        json={
            "course_id": course_a["id"],
            "title": "Essay",
            "task_type": "ASSIGNMENT",
            "due_date": due_dt,
            "estimated_minutes": 60,
        },
    )
    assert task_a_resp.status_code == 201

    # Add historical completed session in inactive semester for User A
    with SessionLocal() as db:
        now = datetime.now(timezone.utc)
        db.add(
            StudySession(
                user_id=user_a["id"],
                course_id=course_a["id"],
                task_id=task_a_resp.json()["id"],
                scheduled_date=now.date(),
                scheduled_timezone="UTC",
                scheduled_start=now - timedelta(hours=3),
                scheduled_end=now - timedelta(hours=2),
                duration_minutes=60,
                title="Done Block",
                status="COMPLETED",
            )
        )
        db.commit()

    # User B sets up an active semester with private data
    sem_b = _create_semester(client, headers_b, name="User B Term", is_active=True)
    course_b = _create_course(client, headers_b, sem_b["id"], code="BIO202")
    assert (
        client.post(
            "/api/tasks",
            headers=headers_b,
            json={
                "course_id": course_b["id"],
                "title": "Lab Report",
                "task_type": "PROJECT",
                "due_date": due_dt,
                "estimated_minutes": 90,
            },
        ).status_code
        == 201
    )

    # User A (no active semester) falls back cleanly to their inactive semester's course
    sum_a = client.get("/api/analytics/summary", headers=headers_a).json()
    assert sum_a["scope_semester_id"] is None
    assert sum_a["has_academic_work"] is True
    assert sum_a["completed_minutes"] == 60
    assert [c["code"] for c in sum_a["course_distribution"]] == ["HIST101"]

    # Explicit semester_id for User A works
    sum_a_explicit = client.get(
        f"/api/analytics/summary?semester_id={sem_a_inactive['id']}",
        headers=headers_a,
    ).json()
    assert sum_a_explicit["scope_semester_id"] == sem_a_inactive["id"]
    assert sum_a_explicit["scope_semester_name"] == "Winter Term"

    # Cross-user semester_id access returns 404
    assert (
        client.get(
            f"/api/analytics/workload-health?semester_id={sem_b['id']}",
            headers=headers_a,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/analytics/summary?semester_id={sem_b['id']}",
            headers=headers_a,
        ).status_code
        == 404
    )

    # User B sees only BIO202 and zero leaked minutes from User A
    sum_b = client.get("/api/analytics/summary", headers=headers_b).json()
    assert sum_b["completed_minutes"] == 0
    assert [c["code"] for c in sum_b["course_distribution"]] == ["BIO202"]
