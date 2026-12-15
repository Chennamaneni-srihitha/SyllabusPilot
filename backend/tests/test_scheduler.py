from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.database import _build_engine, get_db, init_db
from app.main import app
from app.models.study_session import StudySession
from app.services.scheduler import (
    NoValidUtcCandidateError,
    PreservedSessionInput,
    SchedulerTaskInput,
    compute_day_segments,
    generate_schedule,
    local_to_utc_safe,
    resolve_local_time,
)


@pytest.fixture()
def schedule_client(tmp_path):
    """Provide a TestClient and SessionLocal backed by a file-based WAL SQLite DB."""
    db_file = tmp_path / "test_schedule.db"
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


def _make_task(
    task_id: int,
    *,
    course_id: int = 1,
    course_code: str = "CS 201",
    course_difficulty: int = 3,
    title: str = "Homework",
    task_type: str = "ASSIGNMENT",
    due_date: datetime,
    estimated_minutes: int = 100,
    weight_percent: float = 10.0,
    difficulty_override: int | None = None,
    status: str = "TODO",
) -> SchedulerTaskInput:
    return SchedulerTaskInput(
        task_id=task_id,
        course_id=course_id,
        course_code=course_code,
        course_title=f"Course {course_code}",
        course_color_hex="#2563eb",
        course_difficulty=course_difficulty,
        title=title,
        task_type=task_type,
        due_date=due_date,
        estimated_minutes=estimated_minutes,
        weight_percent=weight_percent,
        difficulty_override=difficulty_override,
        status=status,
    )


# ---------------------------------------------------------------------------
# 1. Pure DST & Timezone Unit Tests
# ---------------------------------------------------------------------------


def test_dst_spring_forward_nonexistent_time_resolves_to_exact_post_gap_instant():
    ny_tz = ZoneInfo("America/New_York")
    res = resolve_local_time(date(2026, 3, 8), time(2, 30), ny_tz)

    assert res.status == "nonexistent"
    assert len(res.candidates_utc) == 1
    # Must advance to 03:00 EDT (07:00Z), NOT 03:30 EDT (07:30Z).
    assert res.candidates_utc[0] == datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc)
    assert res.candidates_utc[0].astimezone(ny_tz).strftime("%H:%M") == "03:00"

    assert local_to_utc_safe(date(2026, 3, 8), time(2, 30), ny_tz) == datetime(
        2026, 3, 8, 7, 0, tzinfo=timezone.utc
    )


def test_dst_fall_back_ambiguous_time_and_min_utc_handling():
    ny_tz = ZoneInfo("America/New_York")
    res = resolve_local_time(date(2026, 11, 1), time(1, 30), ny_tz)

    assert res.status == "ambiguous"
    assert res.candidates_utc == (
        datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc),  # fold=0 (EDT)
        datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc),  # fold=1 (EST)
    )

    assert local_to_utc_safe(date(2026, 11, 1), time(1, 30), ny_tz) == datetime(
        2026, 11, 1, 5, 30, tzinfo=timezone.utc
    )

    # min_utc between fold=0 and fold=1 selects fold=1
    assert local_to_utc_safe(
        date(2026, 11, 1),
        time(1, 30),
        ny_tz,
        min_utc=datetime(2026, 11, 1, 5, 45, tzinfo=timezone.utc),
    ) == datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc)

    # min_utc past both candidates raises instead of mutating local time
    with pytest.raises(NoValidUtcCandidateError):
        local_to_utc_safe(
            date(2026, 11, 1),
            time(1, 30),
            ny_tz,
            min_utc=datetime(2026, 11, 1, 7, 15, tzinfo=timezone.utc),
        )


def test_day_segments_distinguish_repeated_dst_fold_and_treat_2400_as_label_only():
    ny_tz = ZoneInfo("America/New_York")
    # 50-minute session starting at 01:30 EDT (05:30Z) and another at 01:30 EST (06:30Z)
    seg_edt = compute_day_segments(
        datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc),
        datetime(2026, 11, 1, 6, 20, tzinfo=timezone.utc),
        ny_tz,
    )
    seg_est = compute_day_segments(
        datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc),
        datetime(2026, 11, 1, 7, 20, tzinfo=timezone.utc),
        ny_tz,
    )

    assert seg_edt[0].start_fold == 0
    assert seg_est[0].start_fold == 1
    assert seg_edt[0].start_local_iso != seg_est[0].start_local_iso
    assert seg_edt[0].duration_minutes == 50
    assert seg_est[0].duration_minutes == 50

    # Cross-midnight session in IST uses 24:00 as display label only, valid ISO in timestamps
    ist_tz = ZoneInfo("Asia/Kolkata")
    ist_segs = compute_day_segments(
        datetime(2026, 7, 15, 18, 0, tzinfo=timezone.utc),
        datetime(2026, 7, 15, 19, 0, tzinfo=timezone.utc),
        ist_tz,
    )
    assert len(ist_segs) == 2
    assert ist_segs[0].local_date == date(2026, 7, 15)
    assert ist_segs[0].start_label == "23:30"
    assert ist_segs[0].end_label == "24:00"
    assert "24:00" not in ist_segs[0].end_local_iso
    assert ist_segs[0].end_local_iso == "2026-07-16T00:00:00+05:30"
    assert ist_segs[0].duration_minutes == 30
    assert ist_segs[1].local_date == date(2026, 7, 16)
    assert ist_segs[1].start_label == "00:00"
    assert ist_segs[1].end_label == "00:30"
    assert ist_segs[1].duration_minutes == 30


# ---------------------------------------------------------------------------
# 2. Pure Scheduler Algorithm Tests
# ---------------------------------------------------------------------------


def test_determinism_daily_limits_breaks_and_no_overlaps():
    now_utc = datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc)  # Monday
    tasks = [
        _make_task(
            1,
            course_id=10,
            course_code="CS 201",
            title="Trees Lab",
            due_date=datetime(2026, 10, 16, 23, 59, tzinfo=timezone.utc),
            estimated_minutes=140,
        ),
        _make_task(
            2,
            course_id=20,
            course_code="MATH 220",
            title="Eigenvalue Quiz",
            task_type="QUIZ",
            due_date=datetime(2026, 10, 16, 23, 59, tzinfo=timezone.utc),
            estimated_minutes=100,
        ),
    ]

    kwargs = dict(
        reference_now_utc=now_utc,
        timezone_name="UTC",
        weekday_max_minutes=120,
        weekend_max_minutes=180,
        default_session_minutes=50,
        tasks=tasks,
        preserved_sessions=[],
        horizon_days=7,
        break_minutes=10,
        weekday_start_hour=18,
    )
    res_a = generate_schedule(**kwargs)
    res_b = generate_schedule(**kwargs)

    assert res_a.planned_blocks == res_b.planned_blocks
    assert res_a.total_planned_minutes == 240
    assert res_a.unscheduled_tasks == []

    # Verify daily limits, breaks, and zero overlap
    by_day: dict[date, list] = {}
    for idx, block in enumerate(res_a.planned_blocks):
        by_day.setdefault(block.scheduled_date, []).append(block)
        if idx > 0:
            prev = res_a.planned_blocks[idx - 1]
            assert prev.scheduled_end <= block.scheduled_start
            if prev.scheduled_date == block.scheduled_date:
                assert (block.scheduled_start - prev.scheduled_end) >= timedelta(minutes=10)

    for d, day_blocks in by_day.items():
        cap = 180 if d.weekday() >= 5 else 120
        assert sum(b.duration_minutes for b in day_blocks) <= cap


def test_exam_buffer_and_two_pass_priority_do_not_displace_urgent_tasks():
    # Today is Mon Oct 12 09:00 UTC. Daily cap = 100 min.
    now_utc = datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)

    # Assignment A is due TODAY at 22:00 UTC (needs 100 min).
    urgent_assignment = _make_task(
        1,
        course_id=1,
        course_code="ENG 101",
        title="Essay Due Tonight",
        task_type="ASSIGNMENT",
        due_date=datetime(2026, 10, 12, 22, 0, tzinfo=timezone.utc),
        estimated_minutes=100,
        weight_percent=10.0,
    )
    # Exam B is tomorrow Tue Oct 13 at 22:00 UTC (needs 100 min).
    # Pass 1 buffer for Exam B is Mon Oct 12; Pass 2 relaxes into Tue Oct 13 18:00-20:00.
    tomorrow_exam = _make_task(
        2,
        course_id=2,
        course_code="PHYS 101",
        title="Midterm Exam",
        task_type="EXAM",
        due_date=datetime(2026, 10, 13, 22, 0, tzinfo=timezone.utc),
        estimated_minutes=100,
        weight_percent=30.0,
        course_difficulty=5,
    )

    res = generate_schedule(
        reference_now_utc=now_utc,
        timezone_name="UTC",
        weekday_max_minutes=100,
        weekend_max_minutes=100,
        default_session_minutes=50,
        tasks=[tomorrow_exam, urgent_assignment],
        preserved_sessions=[],
        horizon_days=5,
        break_minutes=10,
        weekday_start_hour=18,
    )

    # Urgent Assignment A gets Monday's 100 min in Pass 1 (not displaced by Exam B).
    # Exam B relaxes buffer into Tuesday 18:00-19:50 BEFORE 22:00 deadline in Pass 2.
    assert res.unscheduled_tasks == []
    assert any(w.warning_type == "BUFFER_RELAXED" and w.task_id == 2 for w in res.warnings)

    day1_blocks = [b for b in res.planned_blocks if b.scheduled_date == date(2026, 10, 12)]
    day2_blocks = [b for b in res.planned_blocks if b.scheduled_date == date(2026, 10, 13)]
    assert all(b.task_id == 1 for b in day1_blocks)
    assert all(b.task_id == 2 for b in day2_blocks)
    assert all(b.scheduled_end <= tomorrow_exam.due_date for b in day2_blocks)


def test_course_interleaving_vs_urgent_dominance():
    now_utc = datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)

    # Case A: Two tasks from different courses due same week (within 15-pt tolerance) -> interleave!
    cs_task = _make_task(
        1,
        course_id=10,
        course_code="CS 201",
        due_date=datetime(2026, 10, 18, 23, 59, tzinfo=timezone.utc),
        estimated_minutes=100,
        weight_percent=10.0,
    )
    math_task = _make_task(
        2,
        course_id=20,
        course_code="MATH 201",
        due_date=datetime(2026, 10, 18, 23, 59, tzinfo=timezone.utc),
        estimated_minutes=100,
        weight_percent=10.0,
    )
    res_interleave = generate_schedule(
        reference_now_utc=now_utc,
        timezone_name="UTC",
        weekday_max_minutes=150,
        weekend_max_minutes=150,
        default_session_minutes=50,
        tasks=[cs_task, math_task],
        preserved_sessions=[],
        horizon_days=5,
        weekday_start_hour=18,
    )
    day1 = [b for b in res_interleave.planned_blocks if b.scheduled_date == date(2026, 10, 12)]
    assert [b.course_id for b in day1] == [10, 20, 10]

    # Case B: Urgent task due tomorrow (score diff > 15) vs far reading -> NO interleaving delay!
    urgent_cs = _make_task(
        3,
        course_id=10,
        course_code="CS 201",
        due_date=datetime(2026, 10, 13, 23, 0, tzinfo=timezone.utc),
        estimated_minutes=100,
        weight_percent=20.0,
    )
    far_hist = _make_task(
        4,
        course_id=30,
        course_code="HIST 101",
        task_type="READING",
        due_date=datetime(2026, 10, 22, 23, 0, tzinfo=timezone.utc),
        estimated_minutes=100,
        weight_percent=0.0,
    )
    res_urgent = generate_schedule(
        reference_now_utc=now_utc,
        timezone_name="UTC",
        weekday_max_minutes=150,
        weekend_max_minutes=150,
        default_session_minutes=50,
        tasks=[urgent_cs, far_hist],
        preserved_sessions=[],
        horizon_days=5,
        weekday_start_hour=18,
    )
    day1_urgent = [b for b in res_urgent.planned_blocks if b.scheduled_date == date(2026, 10, 12)]
    assert [b.course_id for b in day1_urgent] == [10, 10, 30]


def test_late_night_same_day_deadline_overdue_and_overload_handling():
    # Late night at 23:50 UTC -> less than 15 min before 00:00, so today gets 0 blocks.
    late_now = datetime(2026, 10, 12, 23, 50, tzinfo=timezone.utc)

    # Non-overdue task due tomorrow at 18:30 UTC (only 30 min available after 18:00 start), needs 90 min -> 60 min shortfall.
    tight_task = _make_task(
        1,
        course_id=1,
        course_code="BIO 101",
        title="Lab Report",
        due_date=datetime(2026, 10, 13, 18, 30, tzinfo=timezone.utc),
        estimated_minutes=90,
    )
    # Overdue task past due yesterday -> schedules catch-up with OVERDUE warning.
    overdue_task = _make_task(
        2,
        course_id=2,
        course_code="CHEM 101",
        title="Overdue Worksheet",
        due_date=datetime(2026, 10, 11, 20, 0, tzinfo=timezone.utc),
        estimated_minutes=50,
    )

    res = generate_schedule(
        reference_now_utc=late_now,
        timezone_name="UTC",
        weekday_max_minutes=180,
        weekend_max_minutes=180,
        default_session_minutes=50,
        tasks=[tight_task, overdue_task],
        preserved_sessions=[],
        horizon_days=5,
        weekday_start_hour=18,
    )

    # Nothing scheduled in the past or tonight at 23:50
    assert all(b.scheduled_start >= late_now for b in res.planned_blocks)
    assert all(b.scheduled_date >= date(2026, 10, 13) for b in res.planned_blocks)

    # Tight non-overdue task never scheduled past 18:30 UTC deadline
    bio_blocks = [b for b in res.planned_blocks if b.task_id == 1]
    assert all(b.scheduled_end <= tight_task.due_date for b in bio_blocks)

    assert any(w.warning_type == "OVERLOAD" and w.task_id == 1 and w.shortfall_minutes == 60 for w in res.warnings)
    assert any(w.warning_type == "OVERDUE" and w.task_id == 2 for w in res.warnings)


def test_timezone_change_cross_midnight_capacity_split():
    # Single 60-min COMPLETED session:
    # NY EDT: 14:00-15:00 | UTC: 18:00-19:00 | Asia/Kolkata IST: 23:30-00:30 (Jul 15 -> Jul 16)
    completed = PreservedSessionInput(
        session_id=101,
        course_id=1,
        task_id=None,
        scheduled_start=datetime(2026, 7, 15, 18, 0, tzinfo=timezone.utc),
        scheduled_end=datetime(2026, 7, 15, 19, 0, tzinfo=timezone.utc),
        duration_minutes=60,
        status="COMPLETED",
    )

    # Now in Asia/Kolkata on Jul 15 17:00 IST (11:30 UTC). Daily limit = 60 min/day.
    # Day 1 (Jul 15 IST) loses 30 min (remaining = 30 min).
    # Day 2 (Jul 16 IST) loses 30 min (remaining = 30 min).
    now_utc = datetime(2026, 7, 15, 11, 30, tzinfo=timezone.utc)
    task = _make_task(
        1,
        course_id=1,
        course_code="CS 301",
        due_date=datetime(2026, 7, 17, 18, 0, tzinfo=timezone.utc),
        estimated_minutes=60,
    )

    res = generate_schedule(
        reference_now_utc=now_utc,
        timezone_name="Asia/Kolkata",
        weekday_max_minutes=60,
        weekend_max_minutes=60,
        default_session_minutes=50,
        tasks=[task],
        preserved_sessions=[completed],
        horizon_days=2,
        weekday_start_hour=18,
    )

    day1_blocks = [b for b in res.planned_blocks if b.scheduled_date == date(2026, 7, 15)]
    day2_blocks = [b for b in res.planned_blocks if b.scheduled_date == date(2026, 7, 16)]

    assert sum(b.duration_minutes for b in day1_blocks) == 30
    assert sum(b.duration_minutes for b in day2_blocks) == 30
    assert res.total_planned_minutes == 60


def test_status_overlap_and_capacity_rules_for_completed_missed_skipped():
    now_utc = datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc)
    preserved = [
        # COMPLETED 18:00-18:50: blocks slot & deducts 50 min from daily cap (100 -> 50 left)
        PreservedSessionInput(
            session_id=1,
            course_id=1,
            task_id=1,
            scheduled_start=datetime(2026, 10, 12, 18, 0, tzinfo=timezone.utc),
            scheduled_end=datetime(2026, 10, 12, 18, 50, tzinfo=timezone.utc),
            duration_minutes=50,
            status="COMPLETED",
        ),
        # MISSED 19:00-19:50: freed! Neither blocks 19:00 nor deducts from daily cap
        PreservedSessionInput(
            session_id=2,
            course_id=1,
            task_id=1,
            scheduled_start=datetime(2026, 10, 12, 19, 0, tzinfo=timezone.utc),
            scheduled_end=datetime(2026, 10, 12, 19, 50, tzinfo=timezone.utc),
            duration_minutes=50,
            status="MISSED",
        ),
        # SKIPPED 20:00-20:50: freed!
        PreservedSessionInput(
            session_id=3,
            course_id=1,
            task_id=1,
            scheduled_start=datetime(2026, 10, 12, 20, 0, tzinfo=timezone.utc),
            scheduled_end=datetime(2026, 10, 12, 20, 50, tzinfo=timezone.utc),
            duration_minutes=50,
            status="SKIPPED",
        ),
    ]

    task = _make_task(
        1,
        course_id=1,
        due_date=datetime(2026, 10, 15, 23, 59, tzinfo=timezone.utc),
        estimated_minutes=100,  # 50 completed -> 50 remaining
    )

    res = generate_schedule(
        reference_now_utc=now_utc,
        timezone_name="UTC",
        weekday_max_minutes=100,
        weekend_max_minutes=100,
        default_session_minutes=50,
        tasks=[task],
        preserved_sessions=preserved,
        horizon_days=3,
        break_minutes=10,
        weekday_start_hour=18,
    )

    assert len(res.planned_blocks) == 1
    block = res.planned_blocks[0]
    # Uses 19:00-19:50 (right after 18:50 COMPLETED + 10 min break) even though MISSED was there!
    assert block.scheduled_start == datetime(2026, 10, 12, 19, 0, tzinfo=timezone.utc)
    assert block.scheduled_end == datetime(2026, 10, 12, 19, 50, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# 3. API + SQLite Integration Tests
# ---------------------------------------------------------------------------


def _setup_student_with_task(client: TestClient, email: str):
    reg = client.post(
        "/api/auth/register",
        json={"name": "Student", "email": email, "password": "Password123!"},
    ).json()
    headers = {"Authorization": f"Bearer {reg['access_token']}"}
    sem = client.post(
        "/api/semesters",
        headers=headers,
        json={
            "name": "Fall 2026",
            "start_date": "2026-01-01",
            "end_date": "2027-12-31",
            "is_active": True,
        },
    ).json()
    course = client.post(
        "/api/courses",
        headers=headers,
        json={
            "semester_id": sem["id"],
            "code": "CS 201",
            "title": "Algorithms",
            "difficulty_level": 4,
        },
    ).json()
    due_dt = (datetime.now(timezone.utc) + timedelta(days=5)).replace(
        hour=23, minute=0, second=0, microsecond=0
    )
    task = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course["id"],
            "title": "Problem Set 1",
            "task_type": "ASSIGNMENT",
            "due_date": due_dt.isoformat(),
            "estimated_minutes": 150,
            "weight_percent": 15.0,
        },
    ).json()
    return reg["user"], headers, course, task


def test_api_generate_rebalance_preserves_history_and_isolates_users(schedule_client):
    client, SessionLocal = schedule_client
    user_a, headers_a, _, task_a = _setup_student_with_task(client, "sched_a@college.edu")
    _, headers_b, _, _ = _setup_student_with_task(client, "sched_b@college.edu")

    gen1 = client.post("/api/schedule/generate", headers=headers_a, json={"horizon_days": 7})
    assert gen1.status_code == 200
    sessions_a = gen1.json()["sessions"]
    assert len(sessions_a) == 3  # 150 min / 50 min blocks
    assert gen1.json()["summary"]["total_planned_minutes"] == 150

    # Mark first session COMPLETED and second session MISSED
    s1_id = sessions_a[0]["id"]
    s2_id = sessions_a[1]["id"]
    assert client.patch(
        f"/api/sessions/{s1_id}",
        headers=headers_a,
        json={"status": "COMPLETED", "notes": "Finished section 1"},
    ).status_code == 200
    assert client.patch(
        f"/api/sessions/{s2_id}",
        headers=headers_a,
        json={"status": "MISSED"},
    ).status_code == 200

    # User B cannot view, patch, or delete User A's sessions
    assert client.patch(f"/api/sessions/{s1_id}", headers=headers_b, json={"status": "SKIPPED"}).status_code == 404
    assert client.delete(f"/api/sessions/{s1_id}", headers=headers_b).status_code == 404
    assert client.get("/api/schedule", headers=headers_b).json() == []

    # Rebalance: COMPLETED (50m) and MISSED remain untouched; remaining 100m (2x50m) regenerated
    gen2 = client.post("/api/schedule/generate", headers=headers_a, json={"horizon_days": 7})
    assert gen2.status_code == 200
    assert gen2.json()["summary"]["total_planned_minutes"] == 100
    assert len(gen2.json()["sessions"]) == 2

    with SessionLocal() as db:
        all_a = (
            db.query(StudySession)
            .filter(StudySession.user_id == user_a["id"])
            .order_by(StudySession.id.asc())
            .all()
        )
        statuses = [s.status for s in all_a]
        assert statuses.count("COMPLETED") == 1
        assert statuses.count("MISSED") == 1
        assert statuses.count("PLANNED") == 2

    # Deleting the task preserves COMPLETED/MISSED historical sessions via ON DELETE SET NULL
    assert client.delete(f"/api/tasks/{task_a['id']}", headers=headers_a).status_code == 204
    with SessionLocal() as db:
        comp_row = db.query(StudySession).filter(StudySession.id == s1_id).first()
        assert comp_row is not None
        assert comp_row.task_id is None
        assert comp_row.status == "COMPLETED"


def test_api_concurrent_schedule_generation_creates_no_duplicates(schedule_client):
    client, SessionLocal = schedule_client
    user, headers, _, _ = _setup_student_with_task(client, "conc_sched@college.edu")

    def run_generate(_):
        resp = client.post("/api/schedule/generate", headers=headers, json={"horizon_days": 7})
        return resp.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(pool.map(run_generate, range(4)))

    assert all(c == 200 for c in codes)

    with SessionLocal() as db:
        planned = (
            db.query(StudySession)
            .filter(StudySession.user_id == user["id"], StudySession.status == "PLANNED")
            .all()
        )
        assert sum(s.duration_minutes for s in planned) == 150
        assert len(planned) == 3


def test_api_cross_midnight_session_retrieved_in_both_daily_schedule_queries(schedule_client):
    client, SessionLocal = schedule_client
    user, headers, course, task = _setup_student_with_task(client, "midnight@college.edu")

    # Switch user timezone to Asia/Kolkata
    assert client.patch(
        "/api/users/me/preferences",
        headers=headers,
        json={"timezone": "Asia/Kolkata"},
    ).status_code == 200

    with SessionLocal() as db:
        # 18:00-19:00 UTC = 23:30-00:30 IST (Jul 15 -> Jul 16)
        cross_session = StudySession(
            user_id=user["id"],
            course_id=course["id"],
            task_id=task["id"],
            scheduled_date=date(2026, 7, 15),
            scheduled_timezone="America/New_York",
            scheduled_start=datetime(2026, 7, 15, 18, 0, tzinfo=timezone.utc),
            scheduled_end=datetime(2026, 7, 15, 19, 0, tzinfo=timezone.utc),
            duration_minutes=60,
            title="CS 201: Late Review",
            status="COMPLETED",
        )
        # 17:30-18:30 UTC = 23:00-00:00 IST (ends right at midnight -> Jul 15 ONLY)
        exact_midnight_end = StudySession(
            user_id=user["id"],
            course_id=course["id"],
            task_id=task["id"],
            scheduled_date=date(2026, 7, 15),
            scheduled_timezone="Asia/Kolkata",
            scheduled_start=datetime(2026, 7, 15, 17, 30, tzinfo=timezone.utc),
            scheduled_end=datetime(2026, 7, 15, 18, 30, tzinfo=timezone.utc),
            duration_minutes=60,
            title="CS 201: Ends At Midnight",
            status="PLANNED",
        )
        db.add_all([cross_session, exact_midnight_end])
        db.commit()
        db.refresh(cross_session)
        cross_id = cross_session.id
        exact_id = exact_midnight_end.id

    # Daily query for Jul 15 returns BOTH sessions
    day1_resp = client.get(
        "/api/schedule?start_date=2026-07-15&end_date=2026-07-15",
        headers=headers,
    )
    assert day1_resp.status_code == 200
    day1_ids = [s["id"] for s in day1_resp.json()]
    assert cross_id in day1_ids
    assert exact_id in day1_ids

    # Daily query for Jul 16 returns ONLY cross_id (not exact_id ending at 00:00)
    day2_resp = client.get(
        "/api/schedule?start_date=2026-07-16&end_date=2026-07-16",
        headers=headers,
    )
    assert day2_resp.status_code == 200
    day2_data = day2_resp.json()
    assert [s["id"] for s in day2_data] == [cross_id]
    assert day2_data[0]["crosses_midnight"] is True
    assert day2_data[0]["scheduled_timezone"] == "America/New_York"
    assert [seg["duration_minutes"] for seg in day2_data[0]["day_segments"]] == [30, 30]

    # /today with target_date checks exact per-day split in Asia/Kolkata
    today1 = client.get("/api/schedule/today?target_date=2026-07-15", headers=headers).json()
    today2 = client.get("/api/schedule/today?target_date=2026-07-16", headers=headers).json()
    assert today1["completed_minutes"] == 30
    assert today1["planned_minutes"] == 60
    assert today2["completed_minutes"] == 30
    assert today2["planned_minutes"] == 0


def test_api_regeneration_preserves_past_today_planned_and_replaces_only_future_planned(
    schedule_client, monkeypatch
):
    import app.routers.schedule as schedule_router_module

    client, SessionLocal = schedule_client
    user, headers, course, task = _setup_student_with_task(client, "past_today@college.edu")

    # Ensure task due date is cleanly in the future relative to fixed_now
    fixed_now = datetime(2026, 10, 12, 19, 30, tzinfo=timezone.utc)
    client.patch(
        f"/api/tasks/{task['id']}",
        headers=headers,
        json={
            "due_date": "2026-10-16T23:59:00Z",
            "estimated_minutes": 150,
        },
    )

    class _FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return fixed_now.replace(tzinfo=None)
            return fixed_now.astimezone(tz)

    monkeypatch.setattr(schedule_router_module, "datetime", _FixedDateTime)

    with SessionLocal() as db:
        completed_today = StudySession(
            user_id=user["id"],
            course_id=course["id"],
            task_id=task["id"],
            scheduled_date=date(2026, 10, 12),
            scheduled_timezone="UTC",
            scheduled_start=datetime(2026, 10, 12, 16, 0, tzinfo=timezone.utc),
            scheduled_end=datetime(2026, 10, 12, 16, 50, tzinfo=timezone.utc),
            duration_minutes=50,
            title="Completed Today",
            status="COMPLETED",
        )
        missed_today = StudySession(
            user_id=user["id"],
            course_id=course["id"],
            task_id=task["id"],
            scheduled_date=date(2026, 10, 12),
            scheduled_timezone="UTC",
            scheduled_start=datetime(2026, 10, 12, 17, 0, tzinfo=timezone.utc),
            scheduled_end=datetime(2026, 10, 12, 17, 50, tzinfo=timezone.utc),
            duration_minutes=50,
            title="Missed Today",
            status="MISSED",
        )
        past_today_planned = StudySession(
            user_id=user["id"],
            course_id=course["id"],
            task_id=task["id"],
            scheduled_date=date(2026, 10, 12),
            scheduled_timezone="UTC",
            scheduled_start=datetime(2026, 10, 12, 18, 0, tzinfo=timezone.utc),
            scheduled_end=datetime(2026, 10, 12, 18, 50, tzinfo=timezone.utc),
            duration_minutes=50,
            title="Past Today Planned",
            status="PLANNED",
        )
        future_today_planned = StudySession(
            user_id=user["id"],
            course_id=course["id"],
            task_id=task["id"],
            scheduled_date=date(2026, 10, 12),
            scheduled_timezone="UTC",
            scheduled_start=datetime(2026, 10, 12, 20, 0, tzinfo=timezone.utc),
            scheduled_end=datetime(2026, 10, 12, 20, 50, tzinfo=timezone.utc),
            duration_minutes=50,
            title="Stale Future Today Planned",
            status="PLANNED",
        )
        db.add_all([completed_today, missed_today, past_today_planned, future_today_planned])
        db.commit()
        comp_id = completed_today.id
        missed_id = missed_today.id
        past_planned_id = past_today_planned.id
        future_planned_id = future_today_planned.id

    # First regeneration at 19:30Z
    resp1 = client.post("/api/schedule/generate", headers=headers, json={"horizon_days": 5})
    assert resp1.status_code == 200
    # 150 estimated - 50 completed = 100 remaining -> 2 new 50-min future sessions
    assert resp1.json()["summary"]["total_planned_minutes"] == 100
    assert len(resp1.json()["sessions"]) == 2
    assert all(
        datetime.fromisoformat(s["scheduled_start"].replace("Z", "+00:00")) >= fixed_now
        for s in resp1.json()["sessions"]
    )

    with SessionLocal() as db:
        ids_by_id = {
            s.id: s
            for s in db.query(StudySession).filter(StudySession.user_id == user["id"]).all()
        }
        assert comp_id in ids_by_id and ids_by_id[comp_id].status == "COMPLETED"
        assert missed_id in ids_by_id and ids_by_id[missed_id].status == "MISSED"
        assert past_planned_id in ids_by_id and ids_by_id[past_planned_id].status == "PLANNED"
        assert all(s.title != "Stale Future Today Planned" for s in ids_by_id.values())
        assert len(ids_by_id) == 5  # 3 preserved + 2 newly generated

    # Repeated regeneration with identical inputs produces no duplicates
    resp2 = client.post("/api/schedule/generate", headers=headers, json={"horizon_days": 5})
    assert resp2.status_code == 200
    assert len(resp2.json()["sessions"]) == 2
    assert [
        (s["scheduled_start"], s["scheduled_end"], s["duration_minutes"])
        for s in resp2.json()["sessions"]
    ] == [
        (s["scheduled_start"], s["scheduled_end"], s["duration_minutes"])
        for s in resp1.json()["sessions"]
    ]

    with SessionLocal() as db:
        all_after_second = (
            db.query(StudySession).filter(StudySession.user_id == user["id"]).all()
        )
        assert len(all_after_second) == 5
        assert comp_id in {s.id for s in all_after_second}
        assert missed_id in {s.id for s in all_after_second}
        assert past_planned_id in {s.id for s in all_after_second}


def test_api_generate_uses_saved_user_defaults_and_allows_explicit_overrides(
    schedule_client, monkeypatch
):
    import app.routers.schedule as schedule_router_module

    client, _ = schedule_client
    _, headers, _, task = _setup_student_with_task(
        client, "saved_defaults@college.edu"
    )
    due_dt = datetime(2026, 10, 20, 23, 0, tzinfo=timezone.utc)
    assert (
        client.patch(
            f"/api/tasks/{task['id']}",
            headers=headers,
            json={"due_date": due_dt.isoformat()},
        ).status_code
        == 200
    )

    # Save custom scheduling defaults on the student's profile.
    pref_resp = client.patch(
        "/api/users/me/preferences",
        headers=headers,
        json={
            "weekday_start_hour": 9,
            "weekend_start_hour": 11,
            "default_break_minutes": 15,
            "default_horizon_days": 5,
        },
    )
    assert pref_resp.status_code == 200

    # 2026-10-12 is a Monday at 07:00 UTC (before 09:00 saved weekday_start_hour).
    fixed_now = datetime(2026, 10, 12, 7, 0, tzinfo=timezone.utc)

    class _FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return fixed_now.replace(tzinfo=None)
            return fixed_now.astimezone(tz)

    monkeypatch.setattr(schedule_router_module, "datetime", _FixedDateTime)

    # Omitting parameters (empty JSON body) falls back to saved user defaults.
    default_gen = client.post("/api/schedule/generate", headers=headers, json={})
    assert default_gen.status_code == 200
    body = default_gen.json()
    assert body["summary"]["horizon_start_date"] == "2026-10-12"
    assert body["summary"]["horizon_end_date"] == "2026-10-16"  # 5-day horizon
    sessions = body["sessions"]
    assert len(sessions) == 3  # 150m / 50m
    assert sessions[0]["scheduled_start"] == "2026-10-12T09:00:00Z"
    # Second session starts after 50m session + 15m saved default break = 10:05Z.
    assert sessions[1]["scheduled_start"] == "2026-10-12T10:05:00Z"

    # Explicit one-time overrides take precedence without mutating saved user prefs.
    override_gen = client.post(
        "/api/schedule/generate",
        headers=headers,
        json={
            "weekday_start_hour": 14,
            "break_minutes": 5,
            "horizon_days": 10,
        },
    )
    assert override_gen.status_code == 200
    override_body = override_gen.json()
    assert override_body["summary"]["horizon_end_date"] == "2026-10-21"  # 10-day horizon
    assert override_body["sessions"][0]["scheduled_start"] == "2026-10-12T14:00:00Z"
    assert override_body["sessions"][1]["scheduled_start"] == "2026-10-12T14:55:00Z"

    # Saved preferences remain untouched after one-time override.
    me_resp = client.get("/api/auth/me", headers=headers)
    assert me_resp.status_code == 200
    assert me_resp.json()["weekday_start_hour"] == 9
    assert me_resp.json()["default_break_minutes"] == 15
    assert me_resp.json()["default_horizon_days"] == 5

    # Explicit null scheduling parameters are rejected with 422.
    for null_field in (
        "horizon_days",
        "break_minutes",
        "weekday_start_hour",
        "weekend_start_hour",
    ):
        null_resp = client.post(
            "/api/schedule/generate",
            headers=headers,
            json={null_field: None},
        )
        assert null_resp.status_code == 422
