from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import _build_engine, get_db, init_db
from app.main import app
from app.models.study_session import StudySession
from app.services.ics_exporter import (
    IcsSessionInput,
    IcsTaskInput,
    build_calendar_ics,
    escape_ics_text,
    fold_ics_line,
    format_ics_utc,
    generate_event_uid,
)


def _unfold_ics_lines(ics_text: str) -> list[str]:
    assert ics_text.endswith("\r\n")
    raw_lines = ics_text.split("\r\n")[:-1]
    unfolded: list[str] = []
    for line in raw_lines:
        assert "\n" not in line and "\r" not in line
        assert len(line.encode("utf-8")) <= 75
        if line.startswith(" "):
            unfolded[-1] += line[1:]
        else:
            unfolded.append(line)
    return unfolded


def _split_vevents(unfolded_lines: list[str]) -> list[dict[str, str]]:
    events: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for line in unfolded_lines:
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT":
            assert current is not None
            events.append(current)
            current = None
        elif current is not None and ":" in line:
            key, val = line.split(":", 1)
            current[key] = val
    return events


# ---------------------------------------------------------------------------
# 1. Pure RFC 5545 Serializer Unit Tests
# ---------------------------------------------------------------------------


def test_escape_ics_text_escapes_delimiters_controls_and_blocks_property_injection():
    raw = "Unit 1\\2, Notes; Review\r\nATTENDEE:mailto:evil@example.com\rNEXT\x00\x07\tEnd"
    escaped = escape_ics_text(raw)
    assert escaped == (
        "Unit 1\\\\2\\, Notes\\; Review\\nATTENDEE:mailto:evil@example.com\\nNEXT End"
    )
    assert "\r" not in escaped
    assert "\n" not in escaped
    assert "\x00" not in escaped
    assert "\x07" not in escaped


def test_fold_ics_line_respects_75_octet_limit_with_multibyte_utf8_and_emojis():
    text = "DESCRIPTION:" + ("Algorithms — 📚🎯 review notes, café naïve; " * 8)
    folded = fold_ics_line(text)
    physical_lines = folded.split("\r\n")
    assert len(physical_lines) > 1

    for idx, line in enumerate(physical_lines):
        octet_len = len(line.encode("utf-8"))
        assert octet_len <= 75, f"Line {idx} exceeded 75 octets: {octet_len}"
        if idx > 0:
            assert line.startswith(" ")

    # Unfolding reconstructs valid UTF-8 matching the original string byte-for-byte.
    rebuilt = physical_lines[0] + "".join(line[1:] for line in physical_lines[1:])
    assert rebuilt == text


def test_format_ics_utc_and_rejects_naive_datetime():
    ist_like = timezone(timedelta(hours=5, minutes=30))
    aware_dt = datetime(2026, 12, 15, 23, 45, tzinfo=ist_like)
    assert format_ics_utc(aware_dt) == "20261215T181500Z"

    with pytest.raises(ValueError, match="timezone-aware"):
        format_ics_utc(datetime(2026, 12, 15, 23, 45))


def test_generate_event_uid_is_deterministic_and_collision_free(monkeypatch):
    uid1 = generate_event_uid(
        user_id=7, event_type="session", record_id=42, app_instance_id="prod-east-1"
    )
    uid1_repeat = generate_event_uid(
        user_id=7, event_type="session", record_id=42, app_instance_id="prod-east-1"
    )
    assert uid1 == uid1_repeat
    assert uid1.startswith("sp-u7-session-42-")
    assert "@" not in uid1

    # Changing FRONTEND_URL does NOT change UIDs (depends only on APP_INSTANCE_ID).
    monkeypatch.setattr(settings, "frontend_url", "https://custom-domain.example.com")
    assert (
        generate_event_uid(
            user_id=7, event_type="session", record_id=42, app_instance_id="prod-east-1"
        )
        == uid1
    )

    # Different user, event type, record id, or deployment instance all produce distinct UIDs.
    uid_diff_user = generate_event_uid(
        user_id=8, event_type="session", record_id=42, app_instance_id="prod-east-1"
    )
    uid_diff_type = generate_event_uid(
        user_id=7, event_type="task", record_id=42, app_instance_id="prod-east-1"
    )
    uid_diff_record = generate_event_uid(
        user_id=7, event_type="session", record_id=43, app_instance_id="prod-east-1"
    )
    uid_diff_instance = generate_event_uid(
        user_id=7, event_type="session", record_id=42, app_instance_id="prod-west-2"
    )
    assert len({uid1, uid_diff_user, uid_diff_type, uid_diff_record, uid_diff_instance}) == 5


def test_build_calendar_ics_structure_crlf_dtstamp_and_task_deadline_without_dtend():
    generated_at = datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc)
    session_in = IcsSessionInput(
        session_id=10,
        user_id=3,
        course_code="CS301",
        course_title="Algorithms, Graphs & Trees",
        title="Study Graphs — 📚",
        status="PLANNED",
        scheduled_start=datetime(2026, 10, 12, 13, 0, tzinfo=timezone.utc),
        scheduled_end=datetime(2026, 10, 12, 13, 50, tzinfo=timezone.utc),
        duration_minutes=50,
        task_title="Problem Set 2",
        notes="Line 1\r\nFAKEPROP:Injected\nReview Bellman-Ford; Dijkstra",
    )
    task_in = IcsTaskInput(
        task_id=20,
        user_id=3,
        course_code="CS301",
        course_title="Algorithms, Graphs & Trees",
        title="Midterm Exam",
        task_type="EXAM",
        status="TODO",
        due_date=datetime(2026, 10, 15, 18, 29, tzinfo=timezone.utc),
        estimated_minutes=180,
        weight_percent=30.0,
    )

    ics = build_calendar_ics(
        sessions=[session_in],
        tasks=[task_in],
        timezone_name="Asia/Kolkata",
        app_instance_id="test-instance",
        generated_at_utc=generated_at,
    )

    assert "X-WR-TIMEZONE" not in ics
    unfolded = _unfold_ics_lines(ics)
    assert unfolded[0] == "BEGIN:VCALENDAR"
    assert unfolded[-1] == "END:VCALENDAR"

    # Injected FAKEPROP must never appear as a top-level iCalendar property.
    assert not any(line.startswith("FAKEPROP:") for line in unfolded)

    events = _split_vevents(unfolded)
    assert len(events) == 2

    session_ev, task_ev = events
    assert session_ev["DTSTAMP"] == "20261012T120000Z"
    assert session_ev["DTSTART"] == "20261012T130000Z"
    assert session_ev["DTEND"] == "20261012T135000Z"
    assert "FAKEPROP:Injected" in session_ev["DESCRIPTION"]
    assert "\\nFAKEPROP:Injected" in session_ev["DESCRIPTION"]

    assert task_ev["DTSTAMP"] == "20261012T120000Z"
    assert task_ev["DTSTART"] == "20261015T182900Z"
    assert "DTEND" not in task_ev
    assert "DURATION" not in task_ev


def test_categories_escape_commas_semicolons_and_prevent_property_injection():
    generated_at = datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc)
    malicious_course_code = "CS,301;HONORS\r\nFAKECAT:Injected"

    session_in = IcsSessionInput(
        session_id=15,
        user_id=2,
        course_code=malicious_course_code,
        course_title="Algorithms",
        title="Review Sorting",
        status="PLANNED",
        scheduled_start=datetime(2026, 10, 12, 14, 0, tzinfo=timezone.utc),
        scheduled_end=datetime(2026, 10, 12, 14, 50, tzinfo=timezone.utc),
        duration_minutes=50,
    )
    task_in = IcsTaskInput(
        task_id=25,
        user_id=2,
        course_code=malicious_course_code,
        course_title="Algorithms",
        title="Homework 1",
        task_type="ASSIGNMENT",
        status="TODO",
        due_date=datetime(2026, 10, 14, 18, 0, tzinfo=timezone.utc),
        estimated_minutes=60,
        weight_percent=10.0,
    )

    ics = build_calendar_ics(
        sessions=[session_in],
        tasks=[task_in],
        timezone_name="UTC",
        app_instance_id="cat-test",
        generated_at_utc=generated_at,
    )
    unfolded = _unfold_ics_lines(ics)

    # Embedded CRLF must not produce a new top-level property line.
    assert not any(line.startswith("FAKECAT:") for line in unfolded)

    events = _split_vevents(unfolded)
    assert len(events) == 2

    # Unescaped commas separate the 3 structural category items, while internal
    # commas/semicolons/newlines remain backslash-escaped.
    assert (
        events[0]["CATEGORIES"]
        == "CS\\,301\\;HONORS\\nFAKECAT:Injected,PLANNED,STUDY_SESSION"
    )
    assert (
        events[1]["CATEGORIES"]
        == "CS\\,301\\;HONORS\\nFAKECAT:Injected,ASSIGNMENT,DEADLINE"
    )


# ---------------------------------------------------------------------------
# 2. API Endpoint Integration, Filtering, Security & DST Tests
# ---------------------------------------------------------------------------


@pytest.fixture()
def ics_client(tmp_path):
    db_file = tmp_path / "test_ics_export.db"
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


def _create_user_course_and_items(client: TestClient, SessionLocal, email: str, tz: str = "UTC"):
    reg = client.post(
        "/api/auth/register",
        json={"name": "Student", "email": email, "password": "Password123!"},
    ).json()
    headers = {"Authorization": f"Bearer {reg['access_token']}"}
    user_id = reg["user"]["id"]

    assert (
        client.patch(
            "/api/users/me/preferences",
            headers=headers,
            json={"timezone": tz},
        ).status_code
        == 200
    )

    sem = client.post(
        "/api/semesters",
        headers=headers,
        json={
            "name": "Fall 2026",
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "is_active": True,
        },
    ).json()

    c1 = client.post(
        "/api/courses",
        headers=headers,
        json={"semester_id": sem["id"], "code": "CS301", "title": "Algorithms"},
    ).json()
    c2 = client.post(
        "/api/courses",
        headers=headers,
        json={"semester_id": sem["id"], "code": "MATH201", "title": "Linear Algebra"},
    ).json()

    # Open assignment & completed task
    t_open = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": c1["id"],
            "title": "Graph Homework",
            "task_type": "ASSIGNMENT",
            "due_date": "2026-10-16T22:00:00Z",
            "estimated_minutes": 120,
            "weight_percent": 15.0,
            "status": "TODO",
        },
    ).json()
    t_done = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": c1["id"],
            "title": "Done Quiz",
            "task_type": "QUIZ",
            "due_date": "2026-10-14T15:00:00Z",
            "estimated_minutes": 45,
            "status": "COMPLETED",
        },
    ).json()

    return user_id, headers, c1, c2, t_open, t_done


def test_export_ics_filtering_statuses_tasks_course_validation_and_isolation(
    ics_client, monkeypatch
):
    import app.routers.schedule as schedule_router_module

    client, SessionLocal = ics_client
    user_a, headers_a, c1_a, c2_a, t_open_a, _ = _create_user_course_and_items(
        client, SessionLocal, "ics_a@college.edu", tz="Asia/Kolkata"
    )
    user_b, headers_b, c1_b, _, _, _ = _create_user_course_and_items(
        client, SessionLocal, "ics_b@college.edu", tz="UTC"
    )

    # Freeze "now" at 2026-10-12 12:30Z
    fixed_now = datetime(2026, 10, 12, 12, 30, tzinfo=timezone.utc)

    class _FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return fixed_now.replace(tzinfo=None)
            return fixed_now.astimezone(tz)

    monkeypatch.setattr(schedule_router_module, "datetime", _FixedDateTime)

    with SessionLocal() as db:
        db.add_all(
            [
                # Past PLANNED session (ended 11:50Z <= 12:30Z) -> excluded by default
                StudySession(
                    user_id=user_a,
                    course_id=c1_a["id"],
                    task_id=t_open_a["id"],
                    scheduled_date=date(2026, 10, 12),
                    scheduled_timezone="Asia/Kolkata",
                    scheduled_start=datetime(2026, 10, 12, 11, 0, tzinfo=timezone.utc),
                    scheduled_end=datetime(2026, 10, 12, 11, 50, tzinfo=timezone.utc),
                    duration_minutes=50,
                    title="Past Planned",
                    status="PLANNED",
                ),
                # In-progress PLANNED session (12:00Z..12:50Z overlaps 12:30Z) -> included by default
                StudySession(
                    user_id=user_a,
                    course_id=c1_a["id"],
                    task_id=t_open_a["id"],
                    scheduled_date=date(2026, 10, 12),
                    scheduled_timezone="Asia/Kolkata",
                    scheduled_start=datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc),
                    scheduled_end=datetime(2026, 10, 12, 12, 50, tzinfo=timezone.utc),
                    duration_minutes=50,
                    title="In Progress Planned",
                    status="PLANNED",
                    notes="Focus on Dijkstra.",
                ),
                # Future PLANNED session in course 2
                StudySession(
                    user_id=user_a,
                    course_id=c2_a["id"],
                    scheduled_date=date(2026, 10, 13),
                    scheduled_timezone="Asia/Kolkata",
                    scheduled_start=datetime(2026, 10, 13, 14, 0, tzinfo=timezone.utc),
                    scheduled_end=datetime(2026, 10, 13, 14, 50, tzinfo=timezone.utc),
                    duration_minutes=50,
                    title="Future C2 Planned",
                    status="PLANNED",
                ),
                # Historical COMPLETED session -> excluded by default, included with include_completed=true
                StudySession(
                    user_id=user_a,
                    course_id=c1_a["id"],
                    scheduled_date=date(2026, 10, 10),
                    scheduled_timezone="Asia/Kolkata",
                    scheduled_start=datetime(2026, 10, 10, 10, 0, tzinfo=timezone.utc),
                    scheduled_end=datetime(2026, 10, 10, 10, 50, tzinfo=timezone.utc),
                    duration_minutes=50,
                    title="Completed Session",
                    status="COMPLETED",
                ),
                # MISSED and SKIPPED -> NEVER exported
                StudySession(
                    user_id=user_a,
                    course_id=c1_a["id"],
                    scheduled_date=date(2026, 10, 11),
                    scheduled_timezone="Asia/Kolkata",
                    scheduled_start=datetime(2026, 10, 11, 10, 0, tzinfo=timezone.utc),
                    scheduled_end=datetime(2026, 10, 11, 10, 50, tzinfo=timezone.utc),
                    duration_minutes=50,
                    title="Missed Session",
                    status="MISSED",
                ),
                StudySession(
                    user_id=user_a,
                    course_id=c1_a["id"],
                    scheduled_date=date(2026, 10, 11),
                    scheduled_timezone="Asia/Kolkata",
                    scheduled_start=datetime(2026, 10, 11, 11, 0, tzinfo=timezone.utc),
                    scheduled_end=datetime(2026, 10, 11, 11, 50, tzinfo=timezone.utc),
                    duration_minutes=50,
                    title="Skipped Session",
                    status="SKIPPED",
                ),
                # User B's session -> must NEVER appear in User A's export
                StudySession(
                    user_id=user_b,
                    course_id=c1_b["id"],
                    scheduled_date=date(2026, 10, 13),
                    scheduled_timezone="UTC",
                    scheduled_start=datetime(2026, 10, 13, 15, 0, tzinfo=timezone.utc),
                    scheduled_end=datetime(2026, 10, 13, 15, 50, tzinfo=timezone.utc),
                    duration_minutes=50,
                    title="User B Secret Session",
                    status="PLANNED",
                ),
            ]
        )
        db.commit()

    # Auth required (no token query parameter support)
    assert client.get("/api/schedule/export.ics").status_code == 401
    assert (
        client.get(
            f"/api/schedule/export.ics?token={headers_a['Authorization'].split()[1]}"
        ).status_code
        == 401
    )

    # Validation: empty selection and invalid date range -> 422
    assert (
        client.get(
            "/api/schedule/export.ics?include_planned=false&include_completed=false&include_tasks=false",
            headers=headers_a,
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/schedule/export.ics?start_date=2026-10-15&end_date=2026-10-10",
            headers=headers_a,
        ).status_code
        == 422
    )

    # Foreign course_id returns 404
    assert (
        client.get(
            f"/api/schedule/export.ics?course_id={c1_b['id']}",
            headers=headers_a,
        ).status_code
        == 404
    )

    # 1. Default export: In-progress + Future PLANNED only
    default_resp = client.get("/api/schedule/export.ics", headers=headers_a)
    assert default_resp.status_code == 200
    assert default_resp.headers["content-type"].startswith("text/calendar")
    assert 'filename="syllabuspilot-schedule.ics"' in default_resp.headers["content-disposition"]
    assert default_resp.headers["cache-control"] == "no-store"

    default_events = _split_vevents(_unfold_ics_lines(default_resp.text))
    default_summaries = [e["SUMMARY"] for e in default_events]
    assert default_summaries == [
        "[CS301] In Progress Planned",
        "[MATH201] Future C2 Planned",
    ]
    assert "User B Secret Session" not in default_resp.text
    assert "Past Planned" not in default_resp.text
    assert "Completed Session" not in default_resp.text
    assert "Missed Session" not in default_resp.text
    assert "Skipped Session" not in default_resp.text
    assert "Graph Homework" not in default_resp.text

    # 2. Combined export: planned + completed + tasks
    combined_resp = client.get(
        "/api/schedule/export.ics?include_planned=true&include_completed=true&include_tasks=true",
        headers=headers_a,
    )
    assert combined_resp.status_code == 200
    combined_events = _split_vevents(_unfold_ics_lines(combined_resp.text))
    combined_summaries = [e["SUMMARY"] for e in combined_events]
    assert "[Completed] [CS301] Completed Session" in combined_summaries
    assert "[CS301] In Progress Planned" in combined_summaries
    assert "[MATH201] Future C2 Planned" in combined_summaries
    assert "[DUE - CS301] Graph Homework (ASSIGNMENT)" in combined_summaries
    assert "Done Quiz" not in combined_resp.text
    assert "Missed Session" not in combined_resp.text
    assert "Skipped Session" not in combined_resp.text

    # 3. Course filter
    c1_resp = client.get(
        f"/api/schedule/export.ics?course_id={c1_a['id']}&include_tasks=true",
        headers=headers_a,
    )
    c1_summaries = [e["SUMMARY"] for e in _split_vevents(_unfold_ics_lines(c1_resp.text))]
    assert c1_summaries == [
        "[CS301] In Progress Planned",
        "[DUE - CS301] Graph Homework (ASSIGNMENT)",
    ]

    # 4. Explicit historical date range includes Past Planned session on 2026-10-12 (IST)
    hist_resp = client.get(
        "/api/schedule/export.ics?start_date=2026-10-12&end_date=2026-10-12",
        headers=headers_a,
    )
    hist_summaries = [e["SUMMARY"] for e in _split_vevents(_unfold_ics_lines(hist_resp.text))]
    assert hist_summaries == [
        "[CS301] Past Planned",
        "[CS301] In Progress Planned",
    ]


def test_export_ics_date_range_respects_timezone_dst_and_end_date_inclusive(ics_client):
    client, SessionLocal = ics_client
    user_id, headers, c1, _, _, _ = _create_user_course_and_items(
        client, SessionLocal, "dst_ics@college.edu", tz="America/New_York"
    )

    # 2026-03-08 is Spring Forward in America/New_York:
    # Local 2026-03-08 00:00 EST = 05:00Z; local 2026-03-09 00:00 EDT = 04:00Z.
    # Add a task due at local 2026-03-08 23:59 EDT (= 2026-03-09 03:59Z) -> inside end_date=2026-03-08!
    # Add a task due at local 2026-03-09 00:00 EDT (= 2026-03-09 04:00Z) -> outside end_date=2026-03-08!
    assert (
        client.post(
            "/api/tasks",
            headers=headers,
            json={
                "course_id": c1["id"],
                "title": "Inside End Date DST",
                "task_type": "ASSIGNMENT",
                "due_date": "2026-03-09T03:59:00Z",
                "estimated_minutes": 60,
            },
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/tasks",
            headers=headers,
            json={
                "course_id": c1["id"],
                "title": "Outside Next Day DST",
                "task_type": "ASSIGNMENT",
                "due_date": "2026-03-09T04:00:00Z",
                "estimated_minutes": 60,
            },
        ).status_code
        == 201
    )

    # Also add a cross-midnight session starting 2026-03-07 23:30 EST (04:30Z) and ending 2026-03-08 00:30 EST (05:30Z)
    with SessionLocal() as db:
        db.add(
            StudySession(
                user_id=user_id,
                course_id=c1["id"],
                scheduled_date=date(2026, 3, 7),
                scheduled_timezone="America/New_York",
                scheduled_start=datetime(2026, 3, 8, 4, 30, tzinfo=timezone.utc),
                scheduled_end=datetime(2026, 3, 8, 5, 30, tzinfo=timezone.utc),
                duration_minutes=60,
                title="Overlapping DST Night Session",
                status="PLANNED",
            )
        )
        db.commit()

    resp = client.get(
        "/api/schedule/export.ics?include_planned=true&include_tasks=true&start_date=2026-03-08&end_date=2026-03-08",
        headers=headers,
    )
    assert resp.status_code == 200
    events = _split_vevents(_unfold_ics_lines(resp.text))
    summaries = [e["SUMMARY"] for e in events]
    assert "[CS301] Overlapping DST Night Session" in summaries
    assert "[DUE - CS301] Inside End Date DST (ASSIGNMENT)" in summaries
    assert "Outside Next Day DST" not in resp.text
