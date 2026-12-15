"""Representative scheduler benchmark (6 courses, 30 tasks, 21-day horizon).

Run manually from backend/:
    .\\venv\\Scripts\\python.exe -m tests.benchmark_scheduler
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import time

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.database import _build_engine, get_db, init_db
from app.main import app
from app.services.scheduler import (
    PreservedSessionInput,
    SchedulerTaskInput,
    generate_schedule,
)


def run_benchmark() -> None:
    now_utc = datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc)
    task_types = ["ASSIGNMENT", "EXAM", "QUIZ", "PROJECT", "READING"]

    pure_tasks = [
        SchedulerTaskInput(
            task_id=i + 1,
            course_id=(i % 6) + 1,
            course_code=f"COURSE {(i % 6) + 1}",
            course_title=f"Subject {(i % 6) + 1}",
            course_color_hex="#2563eb",
            course_difficulty=(i % 5) + 1,
            title=f"Deliverable {i + 1}",
            task_type=task_types[i % len(task_types)],
            due_date=now_utc + timedelta(days=(i % 20) + 1, hours=10),
            estimated_minutes=60 + ((i % 4) * 30),
            weight_percent=float((i % 5) * 5 + 5),
            difficulty_override=None,
            status="TODO",
        )
        for i in range(30)
    ]
    preserved = [
        PreservedSessionInput(
            session_id=1,
            course_id=1,
            task_id=1,
            scheduled_start=now_utc + timedelta(hours=6),
            scheduled_end=now_utc + timedelta(hours=6, minutes=50),
            duration_minutes=50,
            status="COMPLETED",
        ),
        PreservedSessionInput(
            session_id=2,
            course_id=2,
            task_id=2,
            scheduled_start=now_utc + timedelta(days=1, hours=6),
            scheduled_end=now_utc + timedelta(days=1, hours=6, minutes=50),
            duration_minutes=50,
            status="COMPLETED",
        ),
    ]

    pure_timings_ms = []
    last_result = None
    for _ in range(10):
        t0 = time.perf_counter()
        last_result = generate_schedule(
            reference_now_utc=now_utc,
            timezone_name="America/New_York",
            weekday_max_minutes=180,
            weekend_max_minutes=240,
            default_session_minutes=50,
            tasks=pure_tasks,
            preserved_sessions=preserved,
            horizon_days=21,
        )
        pure_timings_ms.append((time.perf_counter() - t0) * 1000.0)

    print(
        f"Pure generate_schedule (6 courses, 30 tasks, 21 days): "
        f"min={min(pure_timings_ms):.2f} ms, "
        f"median={sorted(pure_timings_ms)[len(pure_timings_ms) // 2]:.2f} ms, "
        f"sessions={last_result.total_sessions_created}"
    )

    with tempfile.TemporaryDirectory() as tmp_dir:
        db_path = Path(tmp_dir) / "bench.db"
        bench_engine = _build_engine(f"sqlite:///{db_path}")
        init_db(bench_engine)
        BenchSession = sessionmaker(autocommit=False, autoflush=False, bind=bench_engine)

        def override_get_db():
            db = BenchSession()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        with TestClient(app) as client:
            reg = client.post(
                "/api/auth/register",
                json={
                    "name": "Bench Student",
                    "email": "bench@college.edu",
                    "password": "Password123!",
                },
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
            course_ids = [
                client.post(
                    "/api/courses",
                    headers=headers,
                    json={
                        "semester_id": sem["id"],
                        "code": f"C{idx + 1}01",
                        "title": f"Course {idx + 1}",
                        "difficulty_level": (idx % 5) + 1,
                    },
                ).json()["id"]
                for idx in range(6)
            ]
            api_now = datetime.now(timezone.utc)
            for i in range(30):
                client.post(
                    "/api/tasks",
                    headers=headers,
                    json={
                        "course_id": course_ids[i % 6],
                        "title": f"Task {i + 1}",
                        "task_type": task_types[i % len(task_types)],
                        "due_date": (api_now + timedelta(days=(i % 20) + 1, hours=10)).isoformat(),
                        "estimated_minutes": 60 + ((i % 4) * 30),
                        "weight_percent": float((i % 5) * 5 + 5),
                    },
                )

            t0 = time.perf_counter()
            gen_resp = client.post(
                "/api/schedule/generate",
                headers=headers,
                json={"horizon_days": 21},
            )
            api_ms = (time.perf_counter() - t0) * 1000.0
            assert gen_resp.status_code == 200
            print(
                f"End-to-end POST /api/schedule/generate (WAL SQLite): "
                f"{api_ms:.2f} ms, sessions={gen_resp.json()['summary']['total_sessions_created']}"
            )

        app.dependency_overrides.clear()
        bench_engine.dispose()


if __name__ == "__main__":
    run_benchmark()
