from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.database import _build_engine, get_db, init_db
from app.main import app
from app.models.academic_task import AcademicTask
from app.models.course import Course
from app.models.semester import Semester
from app.models.syllabus_topic import SyllabusTopic


@pytest.fixture()
def academic_client(tmp_path):
    """Provide a TestClient and SessionLocal backed by a file-based WAL SQLite DB."""
    db_file = tmp_path / "test_academics.db"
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


def _create_semester(client: TestClient, headers: dict, **overrides) -> dict:
    payload = {
        "name": "Fall 2026",
        "start_date": "2026-08-24",
        "end_date": "2026-12-18",
        "is_active": True,
        **overrides,
    }
    resp = client.post("/api/semesters", headers=headers, json=payload)
    assert resp.status_code == 201
    return resp.json()


def _create_course(client: TestClient, headers: dict, semester_id: int, **overrides) -> dict:
    payload = {
        "semester_id": semester_id,
        "code": "CS 201",
        "title": "Data Structures",
        "color_hex": "#2563eb",
        "credits": 4,
        "difficulty_level": 4,
        **overrides,
    }
    resp = client.post("/api/courses", headers=headers, json=payload)
    assert resp.status_code == 201
    return resp.json()


def test_cross_user_access_attempts_return_404_and_preserve_data(academic_client):
    client, _ = academic_client
    _, headers_a = _register_and_header(client, "Student A", "a@college.edu")
    _, headers_b = _register_and_header(client, "Student B", "b@college.edu")

    sem_a = _create_semester(client, headers_a)
    course_a = _create_course(client, headers_a, sem_a["id"])
    topic_a = client.post(
        f"/api/courses/{course_a['id']}/topics",
        headers=headers_a,
        json={"chapter_name": "Ch 1", "title": "Arrays & Big-O", "week_number": 1},
    ).json()
    task_a = client.post(
        "/api/tasks",
        headers=headers_a,
        json={
            "course_id": course_a["id"],
            "topic_id": topic_a["id"],
            "title": "Homework 1",
            "task_type": "ASSIGNMENT",
            "due_date": "2026-09-10T23:59:00Z",
        },
    ).json()

    # Student B sees empty lists
    assert client.get("/api/semesters", headers=headers_b).json() == []
    assert client.get("/api/courses", headers=headers_b).json() == []
    assert client.get("/api/tasks", headers=headers_b).json() == []

    # Student B cannot read, modify, or delete Student A's records
    assert client.patch(f"/api/semesters/{sem_a['id']}", headers=headers_b, json={"name": "Hack"}).status_code == 404
    assert client.delete(f"/api/semesters/{sem_a['id']}", headers=headers_b).status_code == 404

    assert client.post(
        "/api/courses",
        headers=headers_b,
        json={"semester_id": sem_a["id"], "code": "HACK", "title": "Hack"},
    ).status_code == 404
    assert client.get(f"/api/courses/{course_a['id']}", headers=headers_b).status_code == 404
    assert client.patch(f"/api/courses/{course_a['id']}", headers=headers_b, json={"title": "Hack"}).status_code == 404
    assert client.delete(f"/api/courses/{course_a['id']}", headers=headers_b).status_code == 404

    assert client.get(f"/api/courses/{course_a['id']}/topics", headers=headers_b).status_code == 404
    assert client.post(
        f"/api/courses/{course_a['id']}/topics",
        headers=headers_b,
        json={"title": "Injected Topic"},
    ).status_code == 404
    assert client.patch(f"/api/topics/{topic_a['id']}", headers=headers_b, json={"is_completed": True}).status_code == 404
    assert client.delete(f"/api/topics/{topic_a['id']}", headers=headers_b).status_code == 404

    assert client.post(
        "/api/tasks",
        headers=headers_b,
        json={
            "course_id": course_a["id"],
            "title": "Injected Task",
            "due_date": "2026-09-12T12:00:00Z",
        },
    ).status_code == 404
    assert client.patch(f"/api/tasks/{task_a['id']}", headers=headers_b, json={"status": "COMPLETED"}).status_code == 404
    assert client.delete(f"/api/tasks/{task_a['id']}", headers=headers_b).status_code == 404

    # Student A's task remains untouched
    tasks_a = client.get("/api/tasks", headers=headers_a).json()
    assert len(tasks_a) == 1
    assert tasks_a[0]["status"] == "TODO"


def test_cross_course_topic_linking_rejected_on_post_and_patch(academic_client):
    client, _ = academic_client
    _, headers = _register_and_header(client, "Ada", "ada@college.edu")
    sem = _create_semester(client, headers)
    course_cs = _create_course(client, headers, sem["id"], code="CS 201", title="Algorithms")
    course_math = _create_course(client, headers, sem["id"], code="MATH 220", title="Linear Algebra")

    topic_cs = client.post(
        f"/api/courses/{course_cs['id']}/topics",
        headers=headers,
        json={"title": "Dynamic Programming"},
    ).json()
    topic_math = client.post(
        f"/api/courses/{course_math['id']}/topics",
        headers=headers,
        json={"title": "Eigenvalues"},
    ).json()

    # POST: linking a Math task to a CS topic fails
    bad_post = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course_math["id"],
            "topic_id": topic_cs["id"],
            "title": "Matrix Proof",
            "due_date": "2026-10-01T18:00:00Z",
        },
    )
    assert bad_post.status_code == 400

    # Valid POST in CS course linked to CS topic
    task = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course_cs["id"],
            "topic_id": topic_cs["id"],
            "title": "DP Lab",
            "due_date": "2026-10-05T18:00:00Z",
        },
    ).json()

    # PATCH: trying to link CS task to Math topic fails
    bad_topic_patch = client.patch(
        f"/api/tasks/{task['id']}",
        headers=headers,
        json={"topic_id": topic_math["id"]},
    )
    assert bad_topic_patch.status_code == 400

    # PATCH: moving task to Math course without updating/clearing topic_id fails
    bad_move_patch = client.patch(
        f"/api/tasks/{task['id']}",
        headers=headers,
        json={"course_id": course_math["id"]},
    )
    assert bad_move_patch.status_code == 400

    # PATCH: moving task to Math course while explicitly clearing topic_id succeeds
    good_move_patch = client.patch(
        f"/api/tasks/{task['id']}",
        headers=headers,
        json={"course_id": course_math["id"], "topic_id": None},
    )
    assert good_move_patch.status_code == 200
    assert good_move_patch.json()["course_id"] == course_math["id"]
    assert good_move_patch.json()["topic_id"] is None


def test_invalid_semester_date_ranges_rejected_on_post_and_partial_patch(academic_client):
    client, _ = academic_client
    _, headers = _register_and_header(client, "Grace", "grace@college.edu")

    bad_equal = client.post(
        "/api/semesters",
        headers=headers,
        json={"name": "Bad", "start_date": "2026-09-01", "end_date": "2026-09-01"},
    )
    assert bad_equal.status_code == 422

    bad_reversed = client.post(
        "/api/semesters",
        headers=headers,
        json={"name": "Bad", "start_date": "2026-12-01", "end_date": "2026-09-01"},
    )
    assert bad_reversed.status_code == 422

    sem = _create_semester(client, headers, start_date="2026-08-24", end_date="2026-12-18")

    # Partial PATCH moving end_date before existing start_date fails
    bad_patch_end = client.patch(
        f"/api/semesters/{sem['id']}",
        headers=headers,
        json={"end_date": "2026-08-01"},
    )
    assert bad_patch_end.status_code == 422

    # Partial PATCH moving start_date past existing end_date fails
    bad_patch_start = client.patch(
        f"/api/semesters/{sem['id']}",
        headers=headers,
        json={"start_date": "2027-01-10"},
    )
    assert bad_patch_start.status_code == 422


def test_multiple_active_semesters_and_db_partial_unique_constraint(academic_client):
    client, SessionLocal = academic_client
    user, headers = _register_and_header(client, "Alan", "alan@college.edu")

    s1 = _create_semester(client, headers, name="Fall 2026", is_active=True)
    s2 = _create_semester(
        client,
        headers,
        name="Spring 2027",
        start_date="2027-01-15",
        end_date="2027-05-15",
        is_active=True,
    )
    # Multiple inactive archived semesters are allowed
    s3 = _create_semester(
        client,
        headers,
        name="Summer 2027",
        start_date="2027-06-01",
        end_date="2027-08-10",
        is_active=False,
    )

    semesters = client.get("/api/semesters", headers=headers).json()
    active_ids = [s["id"] for s in semesters if s["is_active"]]
    assert active_ids == [s2["id"]]
    assert len([s for s in semesters if not s["is_active"]]) == 2

    # Reactivating s1 deactivates s2
    patch_resp = client.patch(
        f"/api/semesters/{s1['id']}",
        headers=headers,
        json={"is_active": True},
    )
    assert patch_resp.status_code == 200
    semesters_after = client.get("/api/semesters", headers=headers).json()
    assert [s["id"] for s in semesters_after if s["is_active"]] == [s1["id"]]

    # Direct DB bypass attempting two active semesters fails via partial unique index
    with SessionLocal() as db:
        db.add(
            Semester(
                user_id=user["id"],
                name="Illegal Second Active",
                start_date=datetime(2028, 1, 1).date(),
                end_date=datetime(2028, 5, 1).date(),
                is_active=True,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    assert s3["is_active"] is False


def test_concurrent_semester_activation_with_file_sqlite(academic_client):
    client, SessionLocal = academic_client
    user, headers = _register_and_header(client, "Concurrent", "conc@college.edu")

    sem_ids = []
    for idx in range(4):
        sem = _create_semester(
            client,
            headers,
            name=f"Term {idx}",
            start_date=f"202{6 + idx}-01-10",
            end_date=f"202{6 + idx}-05-10",
            is_active=(idx == 0),
        )
        sem_ids.append(sem["id"])

    def activate_semester(target_id: int) -> int:
        resp = client.patch(
            f"/api/semesters/{target_id}",
            headers=headers,
            json={"is_active": True},
        )
        return resp.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(activate_semester, sem_ids * 2))

    assert all(code == 200 for code in statuses)

    with SessionLocal() as db:
        active_count = (
            db.query(Semester)
            .filter(Semester.user_id == user["id"], Semester.is_active.is_(True))
            .count()
        )
        assert active_count == 1


def test_cascade_deletion_and_composite_fk_user_consistency(academic_client):
    client, SessionLocal = academic_client
    user_a, headers_a = _register_and_header(client, "User A", "ca@college.edu")
    user_b, _ = _register_and_header(client, "User B", "cb@college.edu")

    sem = _create_semester(client, headers_a)
    course = _create_course(client, headers_a, sem["id"])
    topic = client.post(
        f"/api/courses/{course['id']}/topics",
        headers=headers_a,
        json={"title": "Graph Traversal"},
    ).json()
    task = client.post(
        "/api/tasks",
        headers=headers_a,
        json={
            "course_id": course["id"],
            "topic_id": topic["id"],
            "title": "BFS Assignment",
            "due_date": "2026-10-10T23:59:00Z",
        },
    ).json()

    # Composite FK prevents mismatched (semester_id, user_id) even directly in SQLAlchemy
    with SessionLocal() as db:
        db.add(
            Course(
                user_id=user_b["id"],
                semester_id=sem["id"],
                code="BAD",
                title="Mismatch",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    # Deleting the Semester cascades to Course, SyllabusTopic, and AcademicTask
    del_resp = client.delete(f"/api/semesters/{sem['id']}", headers=headers_a)
    assert del_resp.status_code == 204

    with SessionLocal() as db:
        assert db.query(Semester).filter(Semester.id == sem["id"]).first() is None
        assert db.query(Course).filter(Course.id == course["id"]).first() is None
        assert db.query(SyllabusTopic).filter(SyllabusTopic.id == topic["id"]).first() is None
        assert db.query(AcademicTask).filter(AcademicTask.id == task["id"]).first() is None


def test_topic_delete_sets_task_topic_id_to_null(academic_client):
    client, SessionLocal = academic_client
    _, headers = _register_and_header(client, "Topic Tester", "topic@college.edu")

    sem = _create_semester(client, headers)
    course = _create_course(client, headers, sem["id"])
    topic = client.post(
        f"/api/courses/{course['id']}/topics",
        headers=headers,
        json={"chapter_name": "Ch 4", "title": "Recursion"},
    ).json()
    task = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course["id"],
            "topic_id": topic["id"],
            "title": "Midterm 1",
            "task_type": "EXAM",
            "due_date": "2026-10-18T14:00:00Z",
            "weight_percent": 25.0,
        },
    ).json()

    del_topic = client.delete(f"/api/topics/{topic['id']}", headers=headers)
    assert del_topic.status_code == 204

    with SessionLocal() as db:
        remaining_task = db.query(AcademicTask).filter(AcademicTask.id == task["id"]).first()
        assert remaining_task is not None
        assert remaining_task.topic_id is None
        assert remaining_task.title == "Midterm 1"


def test_invalid_task_updates_rejected(academic_client):
    client, _ = academic_client
    _, headers = _register_and_header(client, "Validator", "val@college.edu")
    sem = _create_semester(client, headers)
    course = _create_course(client, headers, sem["id"])
    task = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course["id"],
            "title": "Lab 1",
            "due_date": "2026-09-20T12:00:00Z",
        },
    ).json()

    assert client.patch(f"/api/tasks/{task['id']}", headers=headers, json={"task_type": "INVALID"}).status_code == 422
    assert client.patch(f"/api/tasks/{task['id']}", headers=headers, json={"status": "DONE"}).status_code == 422
    assert client.patch(f"/api/tasks/{task['id']}", headers=headers, json={"estimated_minutes": 0}).status_code == 422
    assert client.patch(f"/api/tasks/{task['id']}", headers=headers, json={"weight_percent": 150}).status_code == 422
    assert client.patch(f"/api/tasks/{task['id']}", headers=headers, json={"difficulty_override": 6}).status_code == 422
    assert client.patch(f"/api/tasks/{task['id']}", headers=headers, json={"due_date": None}).status_code == 422
    assert client.patch(f"/api/tasks/{task['id']}", headers=headers, json={"course_id": 99999}).status_code == 404


def test_timezone_aware_due_dates_and_dst_transitions(academic_client):
    client, SessionLocal = academic_client
    _, headers = _register_and_header(client, "Time User", "tz@college.edu")
    sem = _create_semester(client, headers)
    course = _create_course(client, headers, sem["id"])

    # Naive timestamp without timezone offset or Z must be rejected
    naive_resp = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course["id"],
            "title": "Naive Deadline",
            "due_date": "2026-10-15T23:59:00",
        },
    )
    assert naive_resp.status_code == 422

    # Winter EST (-05:00) -> 19:30 UTC
    est_task = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course["id"],
            "title": "Winter EST Task",
            "due_date": "2026-01-15T14:30:00-05:00",
        },
    )
    assert est_task.status_code == 201
    assert est_task.json()["due_date"].startswith("2026-01-15T19:30:00")

    # Summer EDT (-04:00) -> 18:30 UTC
    edt_task = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course["id"],
            "title": "Summer EDT Task",
            "due_date": "2026-07-15T14:30:00-04:00",
        },
    )
    assert edt_task.status_code == 201
    assert edt_task.json()["due_date"].startswith("2026-07-15T18:30:00")

    # DST Spring-Forward (America/New_York 2026-03-08): 03:00 EDT (-04:00) -> 07:00 UTC
    spring_task = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course["id"],
            "title": "Spring DST Task",
            "due_date": "2026-03-08T03:00:00-04:00",
        },
    )
    assert spring_task.status_code == 201
    assert spring_task.json()["due_date"].startswith("2026-03-08T07:00:00")

    # DST Fall-Back (America/New_York 2026-11-01):
    # 01:30 EDT (-04:00) -> 05:30 UTC vs 01:30 EST (-05:00) -> 06:30 UTC
    fall_edt = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course["id"],
            "title": "Fall Back First 01:30",
            "due_date": "2026-11-01T01:30:00-04:00",
        },
    )
    fall_est = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course["id"],
            "title": "Fall Back Second 01:30",
            "due_date": "2026-11-01T01:30:00-05:00",
        },
    )
    assert fall_edt.status_code == 201
    assert fall_est.status_code == 201

    # Verify SQLAlchemy UTCDateTime returns timezone-aware UTC datetimes on read
    with SessionLocal() as db:
        rows = (
            db.query(AcademicTask)
            .filter(AcademicTask.course_id == course["id"])
            .order_by(AcademicTask.due_date.asc())
            .all()
        )
        assert len(rows) == 5
        for row in rows:
            assert row.due_date.tzinfo == timezone.utc
            assert row.created_at.tzinfo == timezone.utc

        due_map = {row.title: row.due_date for row in rows}
        assert due_map["Fall Back Second 01:30"] > due_map["Fall Back First 01:30"]
        assert (due_map["Fall Back Second 01:30"] - due_map["Fall Back First 01:30"]).seconds == 3600
