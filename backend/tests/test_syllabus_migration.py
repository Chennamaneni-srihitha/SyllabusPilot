from datetime import date, datetime, timezone

import pytest
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import Session

import app.database as db_module
from app.database import _ensure_sqlite_columns, init_db
from app.models import (
    AcademicTask,
    Course,
    Semester,
    StudySession,
    SyllabusImport,
    SyllabusParseDraft,
    SyllabusTopic,
    User,
)


def _create_phase3_sqlite_file(db_path) -> str:
    """Create a realistic Phase 3 SQLite database before Phase 4 schema additions."""
    db_url = f"sqlite:///{db_path}"
    raw_engine = create_engine(db_url, connect_args={"check_same_thread": False})

    @event.listens_for(raw_engine, "connect")
    def _fk_on(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys = ON;")
        cur.close()

    with raw_engine.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                email VARCHAR(255) NOT NULL UNIQUE,
                name VARCHAR(120) NOT NULL,
                hashed_password VARCHAR(255),
                google_sub VARCHAR(255) UNIQUE,
                auth_provider VARCHAR(20) NOT NULL DEFAULT 'local',
                timezone VARCHAR(64) NOT NULL DEFAULT 'UTC',
                weekday_max_minutes INTEGER NOT NULL DEFAULT 180,
                weekend_max_minutes INTEGER NOT NULL DEFAULT 240,
                default_session_minutes INTEGER NOT NULL DEFAULT 50,
                created_at DATETIME NOT NULL
            );
            """
        )
        conn.exec_driver_sql(
            """
            CREATE TABLE semesters (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                name VARCHAR(120) NOT NULL,
                start_date DATE NOT NULL,
                end_date DATE NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT 0,
                created_at DATETIME NOT NULL,
                UNIQUE (id, user_id)
            );
            """
        )
        conn.exec_driver_sql(
            """
            CREATE TABLE courses (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                semester_id INTEGER NOT NULL,
                code VARCHAR(32) NOT NULL,
                title VARCHAR(160) NOT NULL,
                color_hex VARCHAR(7) NOT NULL DEFAULT '#2563eb',
                credits INTEGER NOT NULL DEFAULT 3,
                difficulty_level INTEGER NOT NULL DEFAULT 3,
                created_at DATETIME NOT NULL,
                UNIQUE (id, user_id),
                FOREIGN KEY (semester_id, user_id)
                    REFERENCES semesters(id, user_id) ON DELETE CASCADE
            );
            """
        )
        conn.exec_driver_sql(
            """
            CREATE TABLE syllabus_topics (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                course_id INTEGER NOT NULL,
                chapter_name VARCHAR(160),
                title VARCHAR(200) NOT NULL,
                week_number INTEGER,
                order_index INTEGER NOT NULL DEFAULT 0,
                is_completed BOOLEAN NOT NULL DEFAULT 0,
                FOREIGN KEY (course_id, user_id)
                    REFERENCES courses(id, user_id) ON DELETE CASCADE
            );
            """
        )
        conn.exec_driver_sql(
            """
            CREATE TABLE academic_tasks (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                course_id INTEGER NOT NULL,
                topic_id INTEGER REFERENCES syllabus_topics(id) ON DELETE SET NULL,
                title VARCHAR(200) NOT NULL,
                task_type VARCHAR(20) NOT NULL DEFAULT 'ASSIGNMENT',
                due_date DATETIME NOT NULL,
                estimated_minutes INTEGER NOT NULL DEFAULT 60,
                weight_percent FLOAT NOT NULL DEFAULT 0.0,
                difficulty_override INTEGER,
                status VARCHAR(20) NOT NULL DEFAULT 'TODO',
                created_at DATETIME NOT NULL,
                FOREIGN KEY (course_id, user_id)
                    REFERENCES courses(id, user_id) ON DELETE CASCADE
            );
            """
        )
        conn.exec_driver_sql(
            """
            CREATE TABLE study_sessions (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                course_id INTEGER NOT NULL,
                task_id INTEGER REFERENCES academic_tasks(id) ON DELETE SET NULL,
                scheduled_date DATE NOT NULL,
                scheduled_timezone VARCHAR(64) NOT NULL,
                scheduled_start DATETIME NOT NULL,
                scheduled_end DATETIME NOT NULL,
                duration_minutes INTEGER NOT NULL,
                title VARCHAR(240) NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'PLANNED',
                notes TEXT,
                created_at DATETIME NOT NULL,
                FOREIGN KEY (course_id, user_id)
                    REFERENCES courses(id, user_id) ON DELETE CASCADE
            );
            """
        )

        now_iso = "2026-09-01 10:00:00"
        conn.execute(
            text(
                """
                INSERT INTO users (id, email, name, timezone, created_at)
                VALUES (1, 'student@example.edu', 'Alex Student', 'Asia/Kolkata', :created_at)
                """
            ),
            {"created_at": now_iso},
        )
        conn.execute(
            text(
                """
                INSERT INTO semesters (id, user_id, name, start_date, end_date, is_active, created_at)
                VALUES (10, 1, 'Fall 2026', '2026-08-24', '2026-12-15', 1, :created_at)
                """
            ),
            {"created_at": now_iso},
        )
        conn.execute(
            text(
                """
                INSERT INTO courses (id, user_id, semester_id, code, title, credits, difficulty_level, created_at)
                VALUES (100, 1, 10, 'CS301', 'Algorithms', 4, 4, :created_at)
                """
            ),
            {"created_at": now_iso},
        )
        conn.execute(
            text(
                """
                INSERT INTO syllabus_topics (id, user_id, course_id, chapter_name, title, week_number, order_index, is_completed)
                VALUES (1000, 1, 100, 'Chapter 1', 'Asymptotic Analysis', 1, 0, 1)
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO academic_tasks (id, user_id, course_id, topic_id, title, task_type, due_date, estimated_minutes, created_at)
                VALUES (2000, 1, 100, 1000, 'Problem Set 1', 'ASSIGNMENT', '2026-09-10 18:29:00', 180, :created_at)
                """
            ),
            {"created_at": now_iso},
        )
        conn.execute(
            text(
                """
                INSERT INTO study_sessions (id, user_id, course_id, task_id, scheduled_date, scheduled_timezone, scheduled_start, scheduled_end, duration_minutes, title, status, created_at)
                VALUES (3000, 1, 100, 2000, '2026-09-02', 'Asia/Kolkata', '2026-09-02 12:00:00', '2026-09-02 13:00:00', 60, 'Algorithms — Problem Set 1', 'COMPLETED', :created_at)
                """
            ),
            {"created_at": now_iso},
        )

    raw_engine.dispose()
    return db_url


def test_phase4_migration_preserves_phase3_data_and_is_idempotent(tmp_path):
    db_path = tmp_path / "legacy_phase3.db"
    db_url = _create_phase3_sqlite_file(db_path)

    migrated_engine = db_module._build_engine(db_url)
    try:
        init_db(migrated_engine)
        # Running init_db a second time must be a safe no-op.
        init_db(migrated_engine)

        inspector = inspect(migrated_engine)
        table_names = set(inspector.get_table_names())
        assert "syllabus_parse_drafts" in table_names
        assert "syllabus_imports" in table_names

        topic_columns = {col["name"] for col in inspector.get_columns("syllabus_topics")}
        assert {"unit_name", "subtopics", "page_reference", "import_id"}.issubset(
            topic_columns
        )
        user_columns = {col["name"] for col in inspector.get_columns("users")}
        assert {
            "weekday_start_hour",
            "weekend_start_hour",
            "default_break_minutes",
            "default_horizon_days",
        }.issubset(user_columns)

        with Session(migrated_engine) as session:
            journal_mode = session.execute(text("PRAGMA journal_mode;")).scalar_one()
            assert str(journal_mode).lower() == "wal"

            user = session.get(User, 1)
            semester = session.get(Semester, 10)
            course = session.get(Course, 100)
            topic = session.get(SyllabusTopic, 1000)
            task = session.get(AcademicTask, 2000)
            study_session = session.get(StudySession, 3000)

            assert user is not None and user.email == "student@example.edu"
            assert user.weekday_start_hour == 18
            assert user.weekend_start_hour == 10
            assert user.default_break_minutes == 10
            assert user.default_horizon_days == 21
            assert semester is not None and semester.name == "Fall 2026"
            assert course is not None and course.code == "CS301"
            assert topic is not None
            assert topic.title == "Asymptotic Analysis"
            assert topic.unit_name is None
            assert topic.subtopics is None
            assert topic.page_reference is None
            assert topic.import_id is None
            assert task is not None and task.topic_id == 1000
            assert study_session is not None and study_session.status == "COMPLETED"

            # Verify new Phase 4 models and ON DELETE SET NULL on import_id work cleanly.
            draft = SyllabusParseDraft(
                user_id=user.id,
                course_id=course.id,
                filename="cs301_syllabus.pdf",
                file_hash_sha256="a" * 64,
                page_count=4,
                extraction_method="pypdf",
                detected_course_name="Algorithms",
                extracted_payload_json={"topics": []},
                status="PENDING",
                expires_at=datetime(2026, 9, 2, 12, 0, tzinfo=timezone.utc),
            )
            session.add(draft)
            session.flush()

            imp = SyllabusImport(
                user_id=user.id,
                course_id=course.id,
                parse_id=draft.id,
                client_request_id="req-123",
                request_fingerprint_sha256="b" * 64,
                response_snapshot_json={"imported_topic_count": 1},
                filename="cs301_syllabus.pdf",
                file_hash_sha256="a" * 64,
                import_mode="append",
                imported_topic_count=1,
                skipped_topic_count=0,
            )
            session.add(imp)
            session.flush()

            new_topic = SyllabusTopic(
                user_id=user.id,
                course_id=course.id,
                unit_name="Unit 2",
                chapter_name="Chapter 4",
                title="Divide and Conquer",
                subtopics=["Master Theorem", "Strassen Matrix Multiply"],
                week_number=3,
                page_reference="pp. 65-80",
                order_index=1,
                import_id=imp.id,
            )
            session.add(new_topic)
            session.commit()

            session.delete(imp)
            session.commit()
            session.refresh(new_topic)
            assert new_topic.import_id is None
            assert new_topic.subtopics == ["Master Theorem", "Strassen Matrix Multiply"]
    finally:
        migrated_engine.dispose()


def test_phase4_migration_rolls_back_tables_and_columns_on_ddl_failure(
    tmp_path, monkeypatch
):
    db_path = tmp_path / "rollback_phase3.db"
    db_url = _create_phase3_sqlite_file(db_path)

    failing_engine = db_module._build_engine(db_url)
    try:
        def _partially_failing_ensure(conn):
            conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN weekday_start_hour INTEGER NOT NULL DEFAULT 18;"
            )
            conn.exec_driver_sql(
                "ALTER TABLE syllabus_topics ADD COLUMN unit_name VARCHAR(160);"
            )
            raise RuntimeError("Simulated mid-migration DDL failure")

        monkeypatch.setattr(
            db_module, "_ensure_sqlite_columns", _partially_failing_ensure
        )

        with pytest.raises(RuntimeError, match="Simulated mid-migration DDL failure"):
            init_db(failing_engine)

        # Both create_all() tables and the partial ALTER TABLE column must be rolled back.
        inspector = inspect(failing_engine)
        table_names = set(inspector.get_table_names())
        assert "syllabus_parse_drafts" not in table_names
        assert "syllabus_imports" not in table_names

        topic_columns = {col["name"] for col in inspector.get_columns("syllabus_topics")}
        assert "unit_name" not in topic_columns
        assert "subtopics" not in topic_columns
        user_columns = {col["name"] for col in inspector.get_columns("users")}
        assert "weekday_start_hour" not in user_columns
        assert "default_horizon_days" not in user_columns

        # Existing rows must still be untouched.
        with Session(failing_engine) as session:
            row = session.execute(
                text("SELECT id, title FROM syllabus_topics WHERE id = 1000")
            ).one()
            assert row == (1000, "Asymptotic Analysis")
            start_date_value = session.execute(
                text("SELECT start_date FROM semesters WHERE id = 10")
            ).scalar_one()
            assert str(start_date_value) == "2026-08-24"

        # Restoring real _ensure_sqlite_columns should now complete the migration cleanly.
        monkeypatch.setattr(db_module, "_ensure_sqlite_columns", _ensure_sqlite_columns)
        init_db(failing_engine)

        inspector = inspect(failing_engine)
        assert "syllabus_parse_drafts" in set(inspector.get_table_names())
        assert "unit_name" in {
            col["name"] for col in inspector.get_columns("syllabus_topics")
        }
    finally:
        failing_engine.dispose()
