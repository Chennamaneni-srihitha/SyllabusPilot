from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import event
from sqlalchemy.orm import sessionmaker

from app.database import _build_engine, init_db
from app.models.academic_task import AcademicTask
from app.models.course import Course
from app.models.semester import Semester
from app.models.study_session import StudySession
from app.models.syllabus_topic import SyllabusTopic
from app.models.user import User
from app.services.analytics import (
    SemesterNotFoundError,
    compute_study_analytics,
    compute_workload_health,
    evaluate_workload_dry_run,
)


@pytest.fixture()
def analytics_db(tmp_path):
    """Provide an isolated SQLite SessionLocal and engine for service-level tests."""
    db_file = tmp_path / "test_analytics_service.db"
    test_engine = _build_engine(f"sqlite:///{db_file}")
    init_db(test_engine)
    TestingSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=test_engine
    )
    try:
        yield TestingSessionLocal, test_engine
    finally:
        test_engine.dispose()


def _make_user(
    db,
    *,
    email: str = "student@example.com",
    tz: str = "UTC",
    weekday_max: int = 180,
    weekend_max: int = 240,
    session_min: int = 50,
    weekday_start: int = 18,
    weekend_start: int = 10,
    break_min: int = 10,
    horizon_days: int = 14,
) -> User:
    user = User(
        email=email,
        name="Test Student",
        hashed_password="hashed-password",
        auth_provider="local",
        timezone=tz,
        weekday_max_minutes=weekday_max,
        weekend_max_minutes=weekend_max,
        default_session_minutes=session_min,
        weekday_start_hour=weekday_start,
        weekend_start_hour=weekend_start,
        default_break_minutes=break_min,
        default_horizon_days=horizon_days,
    )
    db.add(user)
    db.flush()
    return user


def _make_semester(
    db,
    user: User,
    *,
    name: str = "Fall 2026",
    is_active: bool = True,
    start_date: date = date(2026, 8, 24),
    end_date: date = date(2026, 12, 20),
) -> Semester:
    sem = Semester(
        user_id=user.id,
        name=name,
        start_date=start_date,
        end_date=end_date,
        is_active=is_active,
    )
    db.add(sem)
    db.flush()
    return sem


def _make_course(
    db,
    user: User,
    semester: Semester,
    *,
    code: str = "CS301",
    title: str = "Algorithms",
    color_hex: str = "#2563eb",
    difficulty: int = 3,
) -> Course:
    course = Course(
        user_id=user.id,
        semester_id=semester.id,
        code=code,
        title=title,
        color_hex=color_hex,
        credits=3,
        difficulty_level=difficulty,
    )
    db.add(course)
    db.flush()
    return course


def _make_task(
    db,
    user: User,
    course: Course,
    *,
    title: str = "Problem Set 1",
    task_type: str = "ASSIGNMENT",
    due_date: datetime,
    estimated_minutes: int = 120,
    weight_percent: float = 15.0,
    status: str = "TODO",
) -> AcademicTask:
    task = AcademicTask(
        user_id=user.id,
        course_id=course.id,
        title=title,
        task_type=task_type,
        due_date=due_date,
        estimated_minutes=estimated_minutes,
        weight_percent=weight_percent,
        status=status,
    )
    db.add(task)
    db.flush()
    return task


def _make_session(
    db,
    user: User,
    course: Course,
    *,
    task: AcademicTask | None = None,
    start_utc: datetime,
    duration_minutes: int,
    status: str = "PLANNED",
    scheduled_timezone: str = "UTC",
    title: str = "Study Block",
) -> StudySession:
    session = StudySession(
        user_id=user.id,
        course_id=course.id,
        task_id=task.id if task else None,
        scheduled_date=start_utc.date(),
        scheduled_timezone=scheduled_timezone,
        scheduled_start=start_utc,
        scheduled_end=start_utc + timedelta(minutes=duration_minutes),
        duration_minutes=duration_minutes,
        title=title,
        status=status,
    )
    db.add(session)
    db.flush()
    return session


def test_empty_account_and_completed_only_account_states(analytics_db):
    SessionLocal, _ = analytics_db
    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)

    with SessionLocal() as db:
        empty_user = _make_user(db, email="empty@example.com")
        db.commit()

        health_empty = compute_workload_health(db, empty_user, now_utc=now)
        summary_empty = compute_study_analytics(db, empty_user, weeks=6, now_utc=now)

        assert health_empty.has_academic_work is False
        assert health_empty.status == "healthy"
        assert health_empty.health_score == 100
        assert health_empty.alerts == []

        assert summary_empty.has_academic_work is False
        assert summary_empty.completed_minutes == 0
        assert summary_empty.adherence_percent == 0.0
        assert summary_empty.streak.current_streak_days == 0
        assert len(summary_empty.weekly_activity) == 6

        # Completed past-due tasks must NEVER trigger overdue alerts and keep has_academic_work=True
        sem = _make_semester(db, empty_user)
        course = _make_course(db, empty_user, sem)
        _make_task(
            db,
            empty_user,
            course,
            title="Finished Old HW",
            due_date=now - timedelta(days=3),
            estimated_minutes=60,
            status="COMPLETED",
        )
        db.commit()

        health_done = compute_workload_health(db, empty_user, now_utc=now)
        summary_done = compute_study_analytics(db, empty_user, weeks=4, now_utc=now)

        assert health_done.has_academic_work is True
        assert health_done.status == "healthy"
        assert health_done.health_score == 100
        assert health_done.overdue_tasks_count == 0
        assert health_done.alerts == []

        assert summary_done.has_academic_work is True
        assert summary_done.task_summary.completed_tasks == 1
        assert summary_done.task_summary.overdue_tasks == 0


def test_dry_run_feasible_schedule_uses_remaining_80_minutes_without_double_counting_or_writes(
    analytics_db,
):
    SessionLocal, _ = analytics_db
    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)  # Monday 10:00 UTC

    with SessionLocal() as db:
        user = _make_user(
            db,
            tz="UTC",
            weekday_max=180,
            weekend_max=240,
            session_min=50,
            weekday_start=18,
            weekend_start=10,
            break_min=10,
            horizon_days=7,
        )
        sem = _make_semester(db, user)
        course = _make_course(db, user, sem)
        task = _make_task(
            db,
            user,
            course,
            title="HW 2",
            task_type="ASSIGNMENT",
            due_date=datetime(2026, 10, 15, 23, 59, tzinfo=timezone.utc),
            estimated_minutes=120,
            status="IN_PROGRESS",
        )
        # 40m completed yesterday, 30m planned tonight -> 80m remaining, 50m unplanned gap
        _make_session(
            db,
            user,
            course,
            task=task,
            start_utc=datetime(2026, 10, 11, 18, 0, tzinfo=timezone.utc),
            duration_minutes=40,
            status="COMPLETED",
        )
        _make_session(
            db,
            user,
            course,
            task=task,
            start_utc=datetime(2026, 10, 12, 18, 0, tzinfo=timezone.utc),
            duration_minutes=30,
            status="PLANNED",
        )
        db.commit()

        all_sessions = (
            db.query(StudySession).filter(StudySession.user_id == user.id).all()
        )
        dry_run = evaluate_workload_dry_run(
            user=user,
            open_tasks=[task],
            user_sessions=all_sessions,
            now_utc=now,
            canonical_tz="UTC",
        )
        # Dry-run schedules exact remaining 80m (120 - 40), not 120m or 40m.
        assert dry_run.total_planned_minutes == 80
        assert sum(b.duration_minutes for b in dry_run.planned_blocks if b.task_id == task.id) == 80
        assert dry_run.warnings == []

        health = compute_workload_health(db, user, now_utc=now)
        assert health.status == "caution"
        assert health.needs_rebalance is True
        assert health.total_shortfall_minutes == 0
        assert len(health.alerts) == 1
        assert health.alerts[0].category == "APPROACHING_DEADLINE_GAP"
        assert health.alerts[0].shortfall_minutes == 50  # 80 remaining - 30 planned
        assert health.health_score == 94  # 100 - 6

        # DB must remain untouched (read-only guarantee)
        assert db.query(StudySession).filter(StudySession.user_id == user.id).count() == 2


def test_overloaded_day_excludes_historical_days_and_slices_cross_midnight_boundaries(
    analytics_db,
):
    SessionLocal, _ = analytics_db
    # 2026-10-12 10:00 UTC
    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)

    with SessionLocal() as db:
        user = _make_user(
            db,
            tz="UTC",
            weekday_max=180,
            weekend_max=240,
            horizon_days=7,
        )
        sem = _make_semester(db, user)
        course = _make_course(db, user, sem)
        task = _make_task(
            db,
            user,
            course,
            due_date=datetime(2026, 10, 18, 23, 59, tzinfo=timezone.utc),
            estimated_minutes=60,
            status="IN_PROGRESS",
        )
        # Huge historical cram day yesterday (300m > 240m) must NOT overload today!
        _make_session(
            db,
            user,
            course,
            task=None,
            start_utc=datetime(2026, 10, 11, 10, 0, tzinfo=timezone.utc),
            duration_minutes=300,
            status="COMPLETED",
        )
        # Cross-midnight completed session: 30m yesterday + 30m today (12th).
        _make_session(
            db,
            user,
            course,
            task=task,
            start_utc=datetime(2026, 10, 11, 23, 30, tzinfo=timezone.utc),
            duration_minutes=60,
            status="COMPLETED",
        )
        # Full coverage for task so only day load is tested.
        _make_session(
            db,
            user,
            course,
            task=task,
            start_utc=datetime(2026, 10, 12, 18, 0, tzinfo=timezone.utc),
            duration_minutes=120,
            status="PLANNED",
        )
        db.commit()

        # 30m (cross-midnight today portion) + 120m = 150m <= 180m -> zero overloaded days!
        health_ok = compute_workload_health(db, user, now_utc=now)
        assert health_ok.overloaded_days_count == 0
        assert all(a.category != "OVERLOADED_DAY" for a in health_ok.alerts)

        # Lower weekday_max to 130m -> today has 150m (+20m over) while yesterday remains ignored.
        user.weekday_max_minutes = 130
        db.commit()
        health_over = compute_workload_health(db, user, now_utc=now)
        assert health_over.overloaded_days_count == 1
        assert health_over.overloaded_days[0].local_date == date(2026, 10, 12)
        assert health_over.overloaded_days[0].total_minutes == 150
        assert health_over.overloaded_days[0].over_by_minutes == 20


def test_worked_health_score_scenarios_caps_and_deduplication(analytics_db):
    SessionLocal, _ = analytics_db
    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)

    # Scenario A: 1 overdue task producing BOTH OVERDUE and OVERLOAD in scheduler -> deduplicated to OVERDUE_TASK -> 82
    with SessionLocal() as db:
        u_a = _make_user(db, email="a@example.com", weekday_max=60, horizon_days=3)
        sem_a = _make_semester(db, u_a)
        c_a = _make_course(db, u_a, sem_a, code="CS1")
        t_a = _make_task(
            db,
            u_a,
            c_a,
            due_date=now - timedelta(days=1),
            estimated_minutes=300,  # exceeds 3*60=180 -> scheduler emits OVERDUE + OVERLOAD
        )
        db.commit()
        dry_a = evaluate_workload_dry_run(
            user=u_a,
            open_tasks=[t_a],
            user_sessions=[],
            now_utc=now,
            canonical_tz="UTC",
        )
        assert {w.warning_type for w in dry_a.warnings} == {"OVERDUE", "OVERLOAD"}

        h_a = compute_workload_health(db, u_a, now_utc=now)
        assert h_a.status == "overloaded"
        assert h_a.health_score == 82
        assert [a.category for a in h_a.alerts] == ["OVERDUE_TASK"]
        assert h_a.alerts[0].shortfall_minutes > 0

    # Scenario B: 1 non-overdue feasibility overload (shortfall=120m) -> 100 - (10 + 8) = 82
    with SessionLocal() as db:
        u_b = _make_user(
            db,
            email="b@example.com",
            weekday_max=60,
            weekday_start=18,
            session_min=60,
            break_min=0,
            horizon_days=7,
        )
        sem_b = _make_semester(db, u_b)
        c_b = _make_course(db, u_b, sem_b, code="CS2")
        # Due tomorrow evening -> only today (60m) + tomorrow (60m) = 120m capacity vs 240m est -> 120m shortfall
        _make_task(
            db,
            u_b,
            c_b,
            due_date=datetime(2026, 10, 13, 23, 59, tzinfo=timezone.utc),
            estimated_minutes=240,
        )
        db.commit()
        h_b = compute_workload_health(db, u_b, now_utc=now)
        assert h_b.status == "overloaded"
        assert h_b.total_shortfall_minutes == 120
        assert h_b.health_score == 82
        assert [a.category for a in h_b.alerts] == ["FEASIBILITY_OVERLOAD"]

    # Scenario C: 3 overloaded days (+20m -> 8, +65m -> 10, +90m -> 11) -> capped at 24 -> 100 - 24 = 76
    with SessionLocal() as db:
        u_c = _make_user(db, email="c@example.com", weekday_max=100, horizon_days=7)
        sem_c = _make_semester(db, u_c)
        c_c = _make_course(db, u_c, sem_c, code="CS3")
        _make_session(
            db,
            u_c,
            c_c,
            start_utc=datetime(2026, 10, 12, 18, 0, tzinfo=timezone.utc),
            duration_minutes=120,  # +20m
            status="PLANNED",
        )
        _make_session(
            db,
            u_c,
            c_c,
            start_utc=datetime(2026, 10, 13, 18, 0, tzinfo=timezone.utc),
            duration_minutes=165,  # +65m
            status="PLANNED",
        )
        _make_session(
            db,
            u_c,
            c_c,
            start_utc=datetime(2026, 10, 14, 18, 0, tzinfo=timezone.utc),
            duration_minutes=190,  # +90m
            status="PLANNED",
        )
        db.commit()
        h_c = compute_workload_health(db, u_c, now_utc=now)
        assert h_c.overloaded_days_count == 3
        assert h_c.status == "overloaded"
        assert h_c.health_score == 76

    # Scenario D: Overdue task taking Day 0 + non-overdue BUFFER_RELAXED exam on Day 1 -> 100 - 18 - 5 = 77
    with SessionLocal() as db:
        u_d = _make_user(
            db,
            email="d@example.com",
            weekday_max=60,
            weekday_start=18,
            session_min=60,
            break_min=0,
            horizon_days=5,
        )
        sem_d = _make_semester(db, u_d)
        c_d = _make_course(db, u_d, sem_d, code="CS4")
        # Overdue task takes today's 60m in dry-run and completes, leaving tomorrow for exam Pass 2
        _make_task(
            db,
            u_d,
            c_d,
            title="Old Lab",
            due_date=now - timedelta(hours=2),
            estimated_minutes=60,
        )
        # Exam due tomorrow at 23:00 -> today's capacity used by Old Lab, so dry-run uses tomorrow's 60m (BUFFER_RELAXED)
        exam_d = _make_task(
            db,
            u_d,
            c_d,
            title="Midterm",
            task_type="EXAM",
            due_date=datetime(2026, 10, 13, 23, 0, tzinfo=timezone.utc),
            estimated_minutes=60,
        )
        # Give exam 60m planned tomorrow so UNSCHEDULED/APPROACHING_GAP don't also fire
        _make_session(
            db,
            u_d,
            c_d,
            task=exam_d,
            start_utc=datetime(2026, 10, 13, 18, 0, tzinfo=timezone.utc),
            duration_minutes=60,
            status="PLANNED",
        )
        db.commit()
        h_d = compute_workload_health(db, u_d, now_utc=now)
        assert h_d.status == "overloaded"
        cats_d = {a.category for a in h_d.alerts}
        assert cats_d == {"OVERDUE_TASK", "EXAM_BUFFER_AT_RISK"}
        assert h_d.health_score == 77

    # Scenario E: Info-only UNMARKED_PAST_SESSIONS -> score=100, status="healthy"
    with SessionLocal() as db:
        u_e = _make_user(db, email="e@example.com")
        sem_e = _make_semester(db, u_e)
        c_e = _make_course(db, u_e, sem_e, code="CS5")
        _make_session(
            db,
            u_e,
            c_e,
            start_utc=now - timedelta(hours=4),
            duration_minutes=50,
            status="PLANNED",
        )
        db.commit()
        h_e = compute_workload_health(db, u_e, now_utc=now)
        assert h_e.status == "healthy"
        assert h_e.health_score == 100
        assert h_e.unmarked_past_sessions_count == 1
        assert [a.severity for a in h_e.alerts] == ["info"]


def test_canonical_timezone_comparison_and_unscheduled_72h_threshold(analytics_db):
    SessionLocal, _ = analytics_db
    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)

    with SessionLocal() as db:
        user = _make_user(db, email="tz@example.com", tz="Asia/Kolkata", horizon_days=10)
        sem = _make_semester(db, user)
        course = _make_course(db, user, sem, code="IST101")

        # Legacy alias Asia/Calcutta == Asia/Kolkata -> must NOT trigger TIMEZONE_MISMATCH
        t_ok = _make_task(
            db,
            user,
            course,
            title="Covered Task",
            due_date=now + timedelta(days=5),
            estimated_minutes=50,
        )
        _make_session(
            db,
            user,
            course,
            task=t_ok,
            start_utc=now + timedelta(hours=5),
            duration_minutes=50,
            status="PLANNED",
            scheduled_timezone="Asia/Calcutta",
        )
        db.commit()

        h1 = compute_workload_health(db, user, now_utc=now)
        assert h1.has_timezone_mismatch is False

        # Add truly mismatched America/New_York future session + urgent 48h unscheduled task
        _make_session(
            db,
            user,
            course,
            task=t_ok,
            start_utc=now + timedelta(days=1),
            duration_minutes=30,
            status="PLANNED",
            scheduled_timezone="America/New_York",
        )
        t_urgent = _make_task(
            db,
            user,
            course,
            title="Urgent Quiz",
            task_type="QUIZ",
            due_date=now + timedelta(hours=48),
            estimated_minutes=45,
        )
        t_later = _make_task(
            db,
            user,
            course,
            title="Distant Essay",
            due_date=now + timedelta(days=6),
            estimated_minutes=60,
        )
        db.commit()

        h2 = compute_workload_health(db, user, now_utc=now)
        assert h2.has_timezone_mismatch is True
        by_task = {a.task_id: a for a in h2.alerts if a.task_id is not None}
        assert by_task[t_urgent.id].category == "UNSCHEDULED_TASK"
        assert by_task[t_urgent.id].severity == "critical"
        assert by_task[t_later.id].category == "UNSCHEDULED_TASK"
        assert by_task[t_later.id].severity == "warning"


def test_analytics_splits_planned_sessions_crossing_now_and_cross_midnight_weeks(
    analytics_db,
):
    SessionLocal, _ = analytics_db
    # Monday 2026-10-12 09:30 UTC
    now = datetime(2026, 10, 12, 9, 30, tzinfo=timezone.utc)

    with SessionLocal() as db:
        user = _make_user(db, email="split@example.com", tz="UTC")
        sem = _make_semester(db, user)
        course = _make_course(db, user, sem, code="STAT201", color_hex="#10b981")
        _make_task(
            db,
            user,
            course,
            title="Week Cohort Done",
            due_date=datetime(2026, 10, 13, 12, 0, tzinfo=timezone.utc),
            estimated_minutes=60,
            status="COMPLETED",
        )
        _make_task(
            db,
            user,
            course,
            title="Week Cohort Pending",
            due_date=datetime(2026, 10, 14, 12, 0, tzinfo=timezone.utc),
            estimated_minutes=60,
            status="TODO",
        )

        # In-progress PLANNED session 09:00-10:00 at 09:30 -> 30m stale + 30m upcoming planned (no double-count)
        _make_session(
            db,
            user,
            course,
            start_utc=datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc),
            duration_minutes=60,
            status="PLANNED",
        )
        # Cross-midnight Sunday 2026-10-11 23:30 -> Monday 2026-10-12 00:30 COMPLETED (30m Week N-1 + 30m Week N)
        _make_session(
            db,
            user,
            course,
            start_utc=datetime(2026, 10, 11, 23, 30, tzinfo=timezone.utc),
            duration_minutes=60,
            status="COMPLETED",
        )
        # Orphaned MISSED session (task_id=None) -> still included in course/weekly analytics
        _make_session(
            db,
            user,
            course,
            task=None,
            start_utc=datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc),
            duration_minutes=30,
            status="MISSED",
        )
        db.commit()

        summary = compute_study_analytics(db, user, weeks=2, now_utc=now)
        assert len(summary.weekly_activity) == 2
        prev_week, curr_week = summary.weekly_activity

        # Week -1 (Oct 5..11) gets 30m from Sunday evening before midnight
        assert prev_week.week_start == date(2026, 10, 5)
        assert prev_week.completed_minutes == 30
        assert prev_week.planned_minutes == 0

        # Current week (Oct 12..18) gets 30m completed, 30m planned, 30m stale planned, 30m missed
        assert curr_week.week_start == date(2026, 10, 12)
        assert curr_week.completed_minutes == 30
        assert curr_week.planned_minutes == 30
        assert curr_week.stale_planned_minutes == 30
        assert curr_week.missed_minutes == 30
        # Adherence = 30 / (30 completed + 30 missed + 30 stale_planned) = 33.3%
        assert curr_week.adherence_percent == 33.3

        assert curr_week.tasks_due_total == 2
        assert curr_week.tasks_due_completed == 1
        assert curr_week.tasks_due_pending == 1

        # Total minutes across window preserve 60m split without double counting
        assert summary.completed_minutes == 60
        assert summary.planned_minutes == 30
        assert summary.stale_planned_minutes == 30
        assert summary.missed_minutes == 30
        assert summary.course_distribution[0].total_active_minutes == 90
        assert summary.course_distribution[0].missed_minutes == 30


def test_streaks_span_all_semesters_scope_isolation_and_query_counts(analytics_db):
    SessionLocal, test_engine = analytics_db
    # Wednesday 2026-10-14 08:00 UTC (morning before today's session -> yesterday anchor!)
    now = datetime(2026, 10, 14, 8, 0, tzinfo=timezone.utc)

    with SessionLocal() as db:
        user = _make_user(db, email="streak@example.com", tz="UTC")
        other = _make_user(db, email="other@example.com", tz="UTC")

        past_sem = _make_semester(
            db,
            user,
            name="Spring 2026",
            is_active=False,
            start_date=date(2026, 1, 10),
            end_date=date(2026, 5, 20),
        )
        active_sem = _make_semester(db, user, name="Fall 2026", is_active=True)
        other_sem = _make_semester(db, other, name="Other Fall", is_active=True)

        c_past = _make_course(db, user, past_sem, code="OLD101")
        c_act1 = _make_course(db, user, active_sem, code="CS101")
        c_act2 = _make_course(db, user, active_sem, code="MATH201")
        c_other = _make_course(db, other, other_sem, code="PRIV999")

        db.add(
            SyllabusTopic(
                user_id=user.id,
                course_id=c_act1.id,
                title="Trees",
                order_index=0,
                is_completed=True,
            )
        )

        # Past semester streak of 2 consecutive days (Oct 11, Oct 12) + Active semester Oct 13 -> 3-day active streak!
        _make_session(
            db,
            user,
            c_past,
            start_utc=datetime(2026, 10, 11, 18, 0, tzinfo=timezone.utc),
            duration_minutes=45,
            status="COMPLETED",
        )
        _make_session(
            db,
            user,
            c_past,
            start_utc=datetime(2026, 10, 12, 18, 0, tzinfo=timezone.utc),
            duration_minutes=45,
            status="COMPLETED",
        )
        _make_session(
            db,
            user,
            c_act1,
            start_utc=datetime(2026, 10, 13, 18, 0, tzinfo=timezone.utc),
            duration_minutes=60,
            status="COMPLETED",
        )
        # Earlier longer streak in past semester: Sep 1..4 (4 days)
        for day_num in range(1, 5):
            _make_session(
                db,
                user,
                c_past,
                start_utc=datetime(2026, 9, day_num, 18, 0, tzinfo=timezone.utc),
                duration_minutes=30,
                status="COMPLETED",
            )
        # Future planned in c_act2 (40m) -> total active in Fall 2026 = 60 + 40 = 100
        _make_session(
            db,
            user,
            c_act2,
            start_utc=datetime(2026, 10, 14, 18, 0, tzinfo=timezone.utc),
            duration_minutes=40,
            status="PLANNED",
        )
        # Other user session must never leak
        _make_session(
            db,
            other,
            c_other,
            start_utc=datetime(2026, 10, 14, 10, 0, tzinfo=timezone.utc),
            duration_minutes=120,
            status="COMPLETED",
        )
        db.commit()

        # Default scope -> active_sem (Fall 2026), yet streak counts ALL user completed sessions!
        summary_active = compute_study_analytics(db, user, weeks=4, now_utc=now)
        assert summary_active.scope_semester_id == active_sem.id
        assert summary_active.completed_minutes == 60
        assert summary_active.planned_minutes == 40
        assert summary_active.streak.current_streak_days == 3  # Oct 11, 12, 13
        assert summary_active.streak.longest_streak_days == 4  # Sep 1..4

        by_code = {c.code: c for c in summary_active.course_distribution}
        assert set(by_code.keys()) == {"CS101", "MATH201"}
        assert by_code["CS101"].share_percent == 60.0
        assert by_code["CS101"].topic_count == 1
        assert by_code["CS101"].completed_topic_count == 1
        assert by_code["MATH201"].share_percent == 40.0

        # Explicit past semester still preserves user-wide streak!
        summary_past = compute_study_analytics(
            db, user, weeks=4, semester_id=past_sem.id, now_utc=now
        )
        assert summary_past.scope_semester_id == past_sem.id
        assert summary_past.streak.current_streak_days == 3
        assert summary_past.streak.longest_streak_days == 4

        # Foreign semester_id raises SemesterNotFoundError (mapped to 404 in router)
        with pytest.raises(SemesterNotFoundError):
            compute_workload_health(db, user, semester_id=other_sem.id, now_utc=now)
        with pytest.raises(SemesterNotFoundError):
            compute_study_analytics(db, user, semester_id=other_sem.id, now_utc=now)

        # Constant query count check (no N+1)
        selects: list[str] = []

        def _count_selects(conn, cursor, statement, parameters, context, executemany):
            stmt = statement.strip().upper()
            if stmt.startswith("SELECT"):
                selects.append(stmt)

        event.listen(test_engine, "before_cursor_execute", _count_selects)
        try:
            compute_study_analytics(db, user, weeks=6, now_utc=now)
        finally:
            event.remove(test_engine, "before_cursor_execute", _count_selects)
        assert len(selects) <= 7
