from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import sessionmaker

from app.database import _build_engine, get_db, init_db
from app.main import app
from app.models.study_session import StudySession


@pytest.fixture()
def coverage_client(tmp_path):
    """Provide TestClient, SessionLocal, and SQLAlchemy engine for rollup tests."""
    db_file = tmp_path / "test_task_coverage.db"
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
        yield client, TestingSessionLocal, test_engine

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


def _seed_semester_and_course(
    client: TestClient, headers: dict, *, code: str = "CS301"
) -> tuple[int, int]:
    sem_resp = client.post(
        "/api/semesters",
        headers=headers,
        json={
            "name": "Fall 2026",
            "start_date": "2026-08-01",
            "end_date": "2026-12-20",
            "is_active": True,
        },
    )
    assert sem_resp.status_code == 201
    sem_id = sem_resp.json()["id"]

    course_resp = client.post(
        "/api/courses",
        headers=headers,
        json={
            "semester_id": sem_id,
            "code": code,
            "title": f"{code} Course",
            "color_hex": "#2563eb",
            "credits": 3,
            "difficulty_level": 3,
        },
    )
    assert course_resp.status_code == 201
    return sem_id, course_resp.json()["id"]


def _create_task(
    client: TestClient,
    headers: dict,
    course_id: int,
    *,
    title: str = "Problem Set",
    estimated_minutes: int = 120,
    status: str = "TODO",
) -> dict:
    due_dt = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    resp = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course_id,
            "title": title,
            "task_type": "ASSIGNMENT",
            "due_date": due_dt,
            "estimated_minutes": estimated_minutes,
            "weight_percent": 15.0,
            "status": status,
        },
    )
    assert resp.status_code == 201
    return resp.json()


def _add_session(
    db,
    *,
    user_id: int,
    course_id: int,
    task_id: int | None,
    start_utc: datetime,
    duration_minutes: int,
    status: str,
    title: str = "Study Block",
) -> None:
    db.add(
        StudySession(
            user_id=user_id,
            course_id=course_id,
            task_id=task_id,
            scheduled_date=start_utc.date(),
            scheduled_timezone="UTC",
            scheduled_start=start_utc,
            scheduled_end=start_utc + timedelta(minutes=duration_minutes),
            duration_minutes=duration_minutes,
            title=title,
            status=status,
        )
    )


def test_task_coverage_distinguishes_completed_remaining_and_upcoming_planned(
    coverage_client,
):
    client, SessionLocal, _ = coverage_client
    user, headers = _register_and_header(client, "Alice", "alice@example.com")
    _, course_id = _seed_semester_and_course(client, headers)

    task = _create_task(
        client,
        headers,
        course_id,
        title="Midterm Prep",
        estimated_minutes=120,
        status="IN_PROGRESS",
    )
    # POST /api/tasks starts with zero session rollups.
    assert task["completed_minutes"] == 0
    assert task["planned_minutes"] == 0
    assert task["remaining_minutes"] == 120
    assert task["coverage_percent"] == 0.0

    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        # Completed effort (40m) reduces remaining_minutes.
        _add_session(
            db,
            user_id=user["id"],
            course_id=course_id,
            task_id=task["id"],
            start_utc=now - timedelta(days=1),
            duration_minutes=40,
            status="COMPLETED",
        )
        # Future planned block (35m) counts toward planned_minutes, NOT completed/remaining.
        _add_session(
            db,
            user_id=user["id"],
            course_id=course_id,
            task_id=task["id"],
            start_utc=now + timedelta(hours=4),
            duration_minutes=35,
            status="PLANNED",
        )
        # In-progress planned block (15m: started 5m ago, ends 10m from now) counts as planned coverage.
        _add_session(
            db,
            user_id=user["id"],
            course_id=course_id,
            task_id=task["id"],
            start_utc=now - timedelta(minutes=5),
            duration_minutes=15,
            status="PLANNED",
        )
        # Past-end unmarked PLANNED block (30m) must NOT count as upcoming planned coverage.
        _add_session(
            db,
            user_id=user["id"],
            course_id=course_id,
            task_id=task["id"],
            start_utc=now - timedelta(hours=3),
            duration_minutes=30,
            status="PLANNED",
        )
        # MISSED and SKIPPED sessions must NOT count.
        _add_session(
            db,
            user_id=user["id"],
            course_id=course_id,
            task_id=task["id"],
            start_utc=now - timedelta(hours=5),
            duration_minutes=30,
            status="MISSED",
        )
        _add_session(
            db,
            user_id=user["id"],
            course_id=course_id,
            task_id=task["id"],
            start_utc=now - timedelta(hours=7),
            duration_minutes=20,
            status="SKIPPED",
        )
        # Unlinked course session (task_id=None) must NOT affect task rollups.
        _add_session(
            db,
            user_id=user["id"],
            course_id=course_id,
            task_id=None,
            start_utc=now + timedelta(hours=8),
            duration_minutes=50,
            status="PLANNED",
        )
        db.commit()

    tasks_resp = client.get("/api/tasks", headers=headers)
    assert tasks_resp.status_code == 200
    tasks_list = tasks_resp.json()
    assert len(tasks_list) == 1
    item = tasks_list[0]

    assert item["completed_minutes"] == 40
    assert item["planned_minutes"] == 50  # 35m future + 15m in-progress
    # Planned minutes never reduce remaining work: 120 - 40 = 80
    assert item["remaining_minutes"] == 80
    assert item["coverage_percent"] == 75.0  # (40 + 50) / 120 * 100

    # Course detail endpoint must match identically.
    course_resp = client.get(f"/api/courses/{course_id}", headers=headers)
    assert course_resp.status_code == 200
    detail_tasks = course_resp.json()["tasks"]
    assert len(detail_tasks) == 1
    assert detail_tasks[0]["completed_minutes"] == 40
    assert detail_tasks[0]["planned_minutes"] == 50
    assert detail_tasks[0]["remaining_minutes"] == 80
    assert detail_tasks[0]["coverage_percent"] == 75.0


def test_task_coverage_edge_cases_completed_task_cap_and_patch_recalculation(
    coverage_client,
):
    client, SessionLocal, _ = coverage_client
    user, headers = _register_and_header(client, "Bob", "bob@example.com")
    _, course_id = _seed_semester_and_course(client, headers)

    task_over = _create_task(
        client,
        headers,
        course_id,
        title="Reading Heavy",
        estimated_minutes=60,
        status="TODO",
    )
    task_done = _create_task(
        client,
        headers,
        course_id,
        title="Submitted Lab",
        estimated_minutes=120,
        status="COMPLETED",
    )
    task_empty = _create_task(
        client,
        headers,
        course_id,
        title="Brand New Essay",
        estimated_minutes=90,
        status="TODO",
    )
    assert task_done["remaining_minutes"] == 0
    assert task_done["coverage_percent"] == 100.0

    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        _add_session(
            db,
            user_id=user["id"],
            course_id=course_id,
            task_id=task_over["id"],
            start_utc=now - timedelta(days=1),
            duration_minutes=90,
            status="COMPLETED",
        )
        _add_session(
            db,
            user_id=user["id"],
            course_id=course_id,
            task_id=task_done["id"],
            start_utc=now - timedelta(days=2),
            duration_minutes=45,
            status="COMPLETED",
        )
        _add_session(
            db,
            user_id=user["id"],
            course_id=course_id,
            task_id=task_done["id"],
            start_utc=now + timedelta(hours=3),
            duration_minutes=30,
            status="PLANNED",
        )
        db.commit()

    by_id = {t["id"]: t for t in client.get("/api/tasks", headers=headers).json()}

    assert by_id[task_over["id"]]["completed_minutes"] == 90
    assert by_id[task_over["id"]]["remaining_minutes"] == 0
    assert by_id[task_over["id"]]["coverage_percent"] == 100.0

    # Completed task preserves actual session minutes while remaining=0 and coverage=100.0
    assert by_id[task_done["id"]]["completed_minutes"] == 45
    assert by_id[task_done["id"]]["planned_minutes"] == 30
    assert by_id[task_done["id"]]["remaining_minutes"] == 0
    assert by_id[task_done["id"]]["coverage_percent"] == 100.0

    assert by_id[task_empty["id"]]["completed_minutes"] == 0
    assert by_id[task_empty["id"]]["planned_minutes"] == 0
    assert by_id[task_empty["id"]]["remaining_minutes"] == 90
    assert by_id[task_empty["id"]]["coverage_percent"] == 0.0

    # PATCH estimated_minutes upward and mark COMPLETED back to IN_PROGRESS
    patched = client.patch(
        f"/api/tasks/{task_done['id']}",
        headers=headers,
        json={"status": "IN_PROGRESS", "estimated_minutes": 150},
    )
    assert patched.status_code == 200
    patched_data = patched.json()
    assert patched_data["completed_minutes"] == 45
    assert patched_data["planned_minutes"] == 30
    assert patched_data["remaining_minutes"] == 105  # 150 - 45
    assert patched_data["coverage_percent"] == 50.0  # (45 + 30) / 150 * 100


def test_task_coverage_avoids_n_plus_one_queries_across_tasks_and_course_detail(
    coverage_client,
):
    client, SessionLocal, test_engine = coverage_client
    user, headers = _register_and_header(client, "QueryCheck", "queries@example.com")
    _, course_id = _seed_semester_and_course(client, headers)

    def _capture_selects(fn):
        selects: list[str] = []

        def _before_cursor_execute(
            conn, cursor, statement, parameters, context, executemany
        ):
            normalized = " ".join(statement.strip().upper().split())
            if normalized.startswith("SELECT"):
                selects.append(normalized)

        event.listen(test_engine, "before_cursor_execute", _before_cursor_execute)
        try:
            fn()
        finally:
            event.remove(test_engine, "before_cursor_execute", _before_cursor_execute)
        return selects

    now = datetime.now(timezone.utc)
    # Baseline with 1 task + 1 session
    t1 = _create_task(client, headers, course_id, title="Task 1")
    with SessionLocal() as db:
        _add_session(
            db,
            user_id=user["id"],
            course_id=course_id,
            task_id=t1["id"],
            start_utc=now + timedelta(hours=2),
            duration_minutes=30,
            status="PLANNED",
        )
        db.commit()

    tasks_selects_1 = _capture_selects(
        lambda: assert_ok(client.get("/api/tasks", headers=headers))
    )
    course_selects_1 = _capture_selects(
        lambda: assert_ok(client.get(f"/api/courses/{course_id}", headers=headers))
    )

    # Add 14 more tasks (total 15) each with 2 sessions
    new_tasks = [
        _create_task(client, headers, course_id, title=f"Task {idx}")
        for idx in range(2, 16)
    ]
    with SessionLocal() as db:
        for idx, t in enumerate(new_tasks):
            _add_session(
                db,
                user_id=user["id"],
                course_id=course_id,
                task_id=t["id"],
                start_utc=now - timedelta(days=1, hours=idx),
                duration_minutes=25,
                status="COMPLETED",
            )
            _add_session(
                db,
                user_id=user["id"],
                course_id=course_id,
                task_id=t["id"],
                start_utc=now + timedelta(hours=3 + idx),
                duration_minutes=30,
                status="PLANNED",
            )
        db.commit()

    tasks_selects_15 = _capture_selects(
        lambda: assert_ok(client.get("/api/tasks", headers=headers))
    )
    course_selects_15 = _capture_selects(
        lambda: assert_ok(client.get(f"/api/courses/{course_id}", headers=headers))
    )

    assert len(tasks_selects_15) == len(tasks_selects_1)
    assert len(course_selects_15) == len(course_selects_1)
    assert sum("FROM STUDY_SESSIONS" in q for q in tasks_selects_15) == 1
    assert sum("FROM STUDY_SESSIONS" in q for q in course_selects_15) == 1


def assert_ok(resp):
    assert resp.status_code == 200
    return resp


def test_task_coverage_enforces_user_isolation(coverage_client):
    client, SessionLocal, _ = coverage_client
    user_a, headers_a = _register_and_header(client, "User A", "usera@example.com")
    user_b, headers_b = _register_and_header(client, "User B", "userb@example.com")

    _, course_a = _seed_semester_and_course(client, headers_a, code="MATH101")
    _, course_b = _seed_semester_and_course(client, headers_b, code="PHYS101")

    task_a = _create_task(client, headers_a, course_a, estimated_minutes=100)
    task_b = _create_task(client, headers_b, course_b, estimated_minutes=100)

    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        _add_session(
            db,
            user_id=user_a["id"],
            course_id=course_a,
            task_id=task_a["id"],
            start_utc=now - timedelta(hours=2),
            duration_minutes=80,
            status="COMPLETED",
        )
        _add_session(
            db,
            user_id=user_b["id"],
            course_id=course_b,
            task_id=task_b["id"],
            start_utc=now + timedelta(hours=2),
            duration_minutes=20,
            status="PLANNED",
        )
        db.commit()

    resp_a = client.get("/api/tasks", headers=headers_a).json()
    resp_b = client.get("/api/tasks", headers=headers_b).json()

    assert len(resp_a) == 1
    assert resp_a[0]["id"] == task_a["id"]
    assert resp_a[0]["completed_minutes"] == 80
    assert resp_a[0]["planned_minutes"] == 0
    assert resp_a[0]["remaining_minutes"] == 20

    assert len(resp_b) == 1
    assert resp_b[0]["id"] == task_b["id"]
    assert resp_b[0]["completed_minutes"] == 0
    assert resp_b[0]["planned_minutes"] == 20
    assert resp_b[0]["remaining_minutes"] == 100

    # Foreign course detail remains 404
    assert client.get(f"/api/courses/{course_a}", headers=headers_b).status_code == 404
