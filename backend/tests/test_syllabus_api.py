from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import io

from fastapi.testclient import TestClient
from pydantic import ValidationError
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
import pytest
from sqlalchemy.orm import sessionmaker

from app.config import Settings, settings
from app.database import _build_engine, get_db, init_db
from app.main import app
from app.models.academic_task import AcademicTask
from app.models.study_session import StudySession
from app.models.syllabus_import import SyllabusImport
from app.models.syllabus_parse_draft import SyllabusParseDraft
from app.models.syllabus_topic import SyllabusTopic
from app.routers.syllabus import get_gemini_client
from app.schemas.syllabus import ExtractedTopicSchema, GeminiSyllabusPayload
from app.services.syllabus_errors import SyllabusError
from app.services.syllabus_import_service import (
    compute_import_fingerprint,
    import_approved_syllabus,
)
from app.schemas.syllabus import SyllabusImportRequest


def _escape_pdf_literal(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _make_text_pdf(text_lines: list[str]) -> bytes:
    writer = PdfWriter()
    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font_dict)
    page = writer.add_blank_page(width=612, height=792)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
    )
    commands = ["BT", "/F1 11 Tf", "72 740 Td", "14 TL"]
    for line in text_lines:
        commands.append(f"({_escape_pdf_literal(line)}) Tj T*")
    commands.append("ET")
    stream = DecodedStreamObject()
    stream.set_data("\n".join(commands).encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_blank_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class FakeGeminiSyllabusClient:
    def __init__(self, payload: GeminiSyllabusPayload | None = None):
        self.payload = payload or GeminiSyllabusPayload(
            detected_course_name="Algorithms & Data Structures",
            topics=[
                ExtractedTopicSchema(
                    unit_name="Unit 1",
                    chapter_name="Chapter 1",
                    title="Asymptotic Complexity",
                    subtopics=["Big-O", "Theta Notation"],
                    week_number=1,
                    page_reference="pp. 1-10",
                    order_index=0,
                    confidence="HIGH",
                ),
                ExtractedTopicSchema(
                    unit_name="Unit 2",
                    chapter_name="Chapter 2",
                    title="Binary Search Trees",
                    subtopics=["Insertion", "Traversal"],
                    week_number=2,
                    page_reference="pp. 11-22",
                    order_index=1,
                    confidence="MEDIUM",
                    uncertainty_note="Chapter number inferred from outline numbering.",
                ),
            ],
            extraction_warnings=[],
        )

    def extract_structure(self, **_kwargs) -> GeminiSyllabusPayload:
        return self.payload


@pytest.fixture()
def syllabus_client(tmp_path, monkeypatch):
    """TestClient + SessionLocal running local syllabus parsing by default without Gemini credentials."""
    db_file = tmp_path / "test_syllabus_api.db"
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

    monkeypatch.setattr(settings, "syllabus_parser_mode", "local")
    monkeypatch.setattr(settings, "gemini_api_key", "")

    fake_gemini = FakeGeminiSyllabusClient()
    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            yield client, TestingSessionLocal, fake_gemini
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()


def _register_and_setup_course(
    client: TestClient, name: str, email: str, code: str = "CS301"
) -> tuple[dict, int]:
    reg = client.post(
        "/api/auth/register",
        json={"name": name, "email": email, "password": "Password123!"},
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    sem = client.post(
        "/api/semesters",
        headers=headers,
        json={
            "name": "Fall 2026",
            "start_date": "2026-08-24",
            "end_date": "2026-12-18",
            "is_active": True,
        },
    )
    assert sem.status_code == 201
    course = client.post(
        "/api/courses",
        headers=headers,
        json={
            "semester_id": sem.json()["id"],
            "code": code,
            "title": "Algorithms",
            "credits": 4,
            "difficulty_level": 4,
        },
    )
    assert course.status_code == 201
    return headers, course.json()["id"]


def test_parse_does_not_save_topics_and_enforces_ownership_and_pdf_errors(
    syllabus_client,
):
    client, SessionLocal, _ = syllabus_client
    headers_a, course_a = _register_and_setup_course(client, "Alice", "alice@example.com")
    headers_b, course_b = _register_and_setup_course(client, "Bob", "bob@example.com", "MATH101")

    pdf_bytes = _make_text_pdf(
        [
            "CS301 Algorithms Syllabus",
            "Unit 1 Chapter 1 Asymptotic Complexity Week 1",
            "Unit 2 Chapter 2 Binary Search Trees Week 2",
        ]
    )

    # Unauthenticated request rejected.
    unauth = client.post(
        f"/api/courses/{course_a}/syllabus/parse",
        files={"file": ("syllabus.pdf", pdf_bytes, "application/pdf")},
    )
    assert unauth.status_code == 401

    # Cross-user parse attempt returns 404.
    cross = client.post(
        f"/api/courses/{course_a}/syllabus/parse",
        headers=headers_b,
        files={"file": ("syllabus.pdf", pdf_bytes, "application/pdf")},
    )
    assert cross.status_code == 404

    # Scanned PDF returns structured 422 OCR_REQUIRED.
    scanned = client.post(
        f"/api/courses/{course_a}/syllabus/parse",
        headers=headers_a,
        files={"file": ("scan.pdf", _make_blank_pdf(), "application/pdf")},
    )
    assert scanned.status_code == 422
    assert scanned.json()["detail"]["code"] == "OCR_REQUIRED"

    # Valid parse succeeds, creates a PENDING draft with server SHA-256, and inserts 0 topics.
    parsed = client.post(
        f"/api/courses/{course_a}/syllabus/parse",
        headers=headers_a,
        files={"file": ("cs301_syllabus.pdf", pdf_bytes, "application/pdf")},
    )
    assert parsed.status_code == 200
    body = parsed.json()
    assert body["course_id"] == course_a
    assert body["filename"] == "cs301_syllabus.pdf"
    assert body["extraction_method"] == "pypdf+local"
    assert len(body["file_hash_sha256"]) == 64
    assert len(body["topics"]) == 2

    topics_res = client.get(f"/api/courses/{course_a}/topics", headers=headers_a)
    assert topics_res.status_code == 200
    assert topics_res.json() == []

    # Cross-user import attempt using Alice's parse_id is blocked.
    cross_imp_a_course = client.post(
        f"/api/courses/{course_a}/syllabus/import",
        headers=headers_b,
        json={
            "parse_id": body["parse_id"],
            "client_request_id": "bob-req-1234",
            "import_mode": "append",
            "topics": [{"title": "Trees", "order_index": 0}],
        },
    )
    assert cross_imp_a_course.status_code == 404

    cross_imp_b_course = client.post(
        f"/api/courses/{course_b}/syllabus/import",
        headers=headers_b,
        json={
            "parse_id": body["parse_id"],
            "client_request_id": "bob-req-5678",
            "import_mode": "append",
            "topics": [{"title": "Trees", "order_index": 0}],
        },
    )
    assert cross_imp_b_course.status_code == 404

    # Same user cannot reuse a parse_id for a different owned course.
    sem_a = client.get("/api/semesters", headers=headers_a).json()[0]["id"]
    other_course_a = client.post(
        "/api/courses",
        headers=headers_a,
        json={"semester_id": sem_a, "code": "CS302", "title": "Systems"},
    ).json()["id"]
    wrong_course_imp = client.post(
        f"/api/courses/{other_course_a}/syllabus/import",
        headers=headers_a,
        json={
            "parse_id": body["parse_id"],
            "client_request_id": "alice-wrong-course-1",
            "import_mode": "append",
            "topics": [{"title": "Trees", "order_index": 0}],
        },
    )
    assert wrong_course_imp.status_code == 404

    with SessionLocal() as db:
        draft = db.get(SyllabusParseDraft, body["parse_id"])
        assert draft is not None and draft.status == "PENDING"


def test_append_mode_reordering_dedup_idempotency_and_history(syllabus_client):
    client, SessionLocal, _ = syllabus_client
    headers, course_id = _register_and_setup_course(client, "Alex", "alex@example.com")

    # Add an existing manual topic at order_index 4.
    manual = client.post(
        f"/api/courses/{course_id}/topics",
        headers=headers,
        json={
            "unit_name": "Unit 1",
            "chapter_name": "Chapter 1",
            "title": "Asymptotic Complexity",
            "week_number": 1,
            "order_index": 4,
        },
    )
    assert manual.status_code == 201

    pdf_bytes = _make_text_pdf(
        [
            "Algorithms syllabus topics for Fall 2026 Semester.",
            "Unit 1 Chapter 1 Asymptotic Complexity Big-O Notation Theta Omega.",
            "Unit 2 Chapter 2 Binary Search Trees Balanced Trees Heaps Graphs.",
        ]
    )
    parse_res = client.post(
        f"/api/courses/{course_id}/syllabus/parse",
        headers=headers,
        files={"file": ("algo.pdf", pdf_bytes, "application/pdf")},
    )
    assert parse_res.status_code == 200
    parse_id = parse_res.json()["parse_id"]

    # Student reorders & adds a topic; first item duplicates existing manual topic.
    import_payload = {
        "parse_id": parse_id,
        "client_request_id": "client-append-0001",
        "import_mode": "append",
        "confirm_replace": False,
        "topics": [
            {
                "unit_name": "Unit 3",
                "chapter_name": "Chapter 5",
                "title": "Dynamic Programming",
                "subtopics": ["Memoization"],
                "week_number": 5,
                "page_reference": "pp. 40-55",
                "order_index": 10,
            },
            {
                "unit_name": "unit 1",
                "chapter_name": "chapter 1",
                "title": "asymptotic  complexity",
                "order_index": 2,
            },
            {
                "unit_name": "Unit 2",
                "chapter_name": "Chapter 2",
                "title": "Binary Search Trees",
                "week_number": 2,
                "order_index": 6,
            },
        ],
    }

    first_res = client.post(
        f"/api/courses/{course_id}/syllabus/import",
        headers=headers,
        json=import_payload,
    )
    assert first_res.status_code == 200
    first_data = first_res.json()
    assert first_data["imported_topic_count"] == 2
    assert first_data["skipped_topic_count"] == 1
    assert [(t["title"], t["order_index"]) for t in first_data["topics"]] == [
        ("Binary Search Trees", 5),
        ("Dynamic Programming", 6),
    ]

    # Retry with SAME client_request_id & SAME payload replays exact committed snapshot,
    # even though draft is now CONSUMED and even if draft subsequently expires!
    with SessionLocal() as db:
        draft = db.get(SyllabusParseDraft, parse_id)
        draft.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()

    replay_res = client.post(
        f"/api/courses/{course_id}/syllabus/import",
        headers=headers,
        json=import_payload,
    )
    assert replay_res.status_code == 200
    assert replay_res.json() == first_data

    # Retry with SAME client_request_id & DIFFERENT payload returns 409 IDEMPOTENCY_CONFLICT.
    conflict_payload = {
        **import_payload,
        "topics": [
            {
                "unit_name": "Unit 3",
                "chapter_name": "Chapter 5",
                "title": "Dynamic Programming Revised",
                "order_index": 0,
            }
        ],
    }
    conflict_res = client.post(
        f"/api/courses/{course_id}/syllabus/import",
        headers=headers,
        json=conflict_payload,
    )
    assert conflict_res.status_code == 409
    assert conflict_res.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"

    # Different client_request_id cannot consume the same parse_id a second time.
    second_req_res = client.post(
        f"/api/courses/{course_id}/syllabus/import",
        headers=headers,
        json={**import_payload, "client_request_id": "client-append-0002"},
    )
    assert second_req_res.status_code == 409
    assert second_req_res.json()["detail"]["code"] == "PARSE_DRAFT_ALREADY_CONSUMED"

    # Audit history endpoint reflects exact counts.
    history_res = client.get(
        f"/api/courses/{course_id}/syllabus/imports", headers=headers
    )
    assert history_res.status_code == 200
    history = history_res.json()
    assert len(history) == 1
    assert history[0]["imported_topic_count"] == 2
    assert history[0]["skipped_topic_count"] == 1


def test_replace_mode_requires_confirmation_and_preserves_tasks_and_sessions(
    syllabus_client,
):
    client, SessionLocal, _ = syllabus_client
    headers, course_id = _register_and_setup_course(client, "Priya", "priya@example.com")

    old_topic = client.post(
        f"/api/courses/{course_id}/topics",
        headers=headers,
        json={"title": "Legacy Topic", "order_index": 0},
    ).json()
    task_res = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course_id,
            "topic_id": old_topic["id"],
            "title": "Midterm Exam",
            "task_type": "EXAM",
            "due_date": "2026-10-15T14:00:00Z",
            "estimated_minutes": 180,
            "weight_percent": 30.0,
        },
    )
    assert task_res.status_code == 201
    task_id = task_res.json()["id"]

    # Insert historical COMPLETED StudySession linked to that task/course.
    with SessionLocal() as db:
        session_row = StudySession(
            user_id=1,
            course_id=course_id,
            task_id=task_id,
            scheduled_date=datetime(2026, 10, 1, tzinfo=timezone.utc).date(),
            scheduled_timezone="UTC",
            scheduled_start=datetime(2026, 10, 1, 10, 0, tzinfo=timezone.utc),
            scheduled_end=datetime(2026, 10, 1, 11, 0, tzinfo=timezone.utc),
            duration_minutes=60,
            title="Midterm Review",
            status="COMPLETED",
        )
        db.add(session_row)
        db.commit()
        session_id = session_row.id

    pdf_bytes = _make_text_pdf(
        [
            "Updated CS301 Syllabus with clean units and weeks.",
            "Unit 1 Foundations of Algorithms Complexity Proofs Recurrence Relations.",
            "Unit 2 Graph Algorithms Dynamic Programming Greedy Techniques.",
        ]
    )
    parse_id = client.post(
        f"/api/courses/{course_id}/syllabus/parse",
        headers=headers,
        files={"file": ("updated.pdf", pdf_bytes, "application/pdf")},
    ).json()["parse_id"]

    # confirm_replace=False rejected.
    unconfirmed = client.post(
        f"/api/courses/{course_id}/syllabus/import",
        headers=headers,
        json={
            "parse_id": parse_id,
            "client_request_id": "replace-req-0001",
            "import_mode": "replace",
            "confirm_replace": False,
            "topics": [{"title": "New Topic 1", "order_index": 0}],
        },
    )
    assert unconfirmed.status_code == 422

    # Confirmed replace succeeds atomically.
    confirmed = client.post(
        f"/api/courses/{course_id}/syllabus/import",
        headers=headers,
        json={
            "parse_id": parse_id,
            "client_request_id": "replace-req-0002",
            "import_mode": "replace",
            "confirm_replace": True,
            "topics": [
                {"title": "New Topic 1", "order_index": 0},
                {"title": "New Topic 2", "order_index": 1},
            ],
        },
    )
    assert confirmed.status_code == 200
    assert [t["title"] for t in confirmed.json()["topics"]] == [
        "New Topic 1",
        "New Topic 2",
    ]

    with SessionLocal() as db:
        assert (
            db.query(SyllabusTopic)
            .filter(
                SyllabusTopic.course_id == course_id,
                SyllabusTopic.title == "Legacy Topic",
            )
            .first()
            is None
        )
        all_course_topics = (
            db.query(SyllabusTopic)
            .filter(SyllabusTopic.course_id == course_id)
            .order_by(SyllabusTopic.order_index.asc())
            .all()
        )
        assert [t.title for t in all_course_topics] == ["New Topic 1", "New Topic 2"]
        preserved_task = db.get(AcademicTask, task_id)
        assert preserved_task is not None
        assert preserved_task.topic_id is None
        preserved_session = db.get(StudySession, session_id)
        assert preserved_session is not None and preserved_session.status == "COMPLETED"


def test_draft_expiration_boundary_and_cleanup_preserving_audit_records(syllabus_client):
    client, SessionLocal, _ = syllabus_client
    headers, course_id = _register_and_setup_course(client, "Sam", "sam@example.com")

    pdf_bytes = _make_text_pdf(
        [
            "CS301 Algorithms Syllabus Topics and Outline.",
            "Week 1: Asymptotic Analysis and Recurrence Relations for Divide Conquer.",
            "Week 2: Balanced Search Trees, Heaps, Priority Queues, Hashing.",
        ]
    )

    # Parse 1 -> Import successfully so audit record exists.
    p1 = client.post(
        f"/api/courses/{course_id}/syllabus/parse",
        headers=headers,
        files={"file": ("v1.pdf", pdf_bytes, "application/pdf")},
    ).json()["parse_id"]
    imp1 = client.post(
        f"/api/courses/{course_id}/syllabus/import",
        headers=headers,
        json={
            "parse_id": p1,
            "client_request_id": "sam-import-0001",
            "import_mode": "append",
            "topics": [{"title": "Intro", "order_index": 0}],
        },
    )
    assert imp1.status_code == 200

    # Parse 2 -> Force expiration boundary (expires_at <= now_utc).
    p2 = client.post(
        f"/api/courses/{course_id}/syllabus/parse",
        headers=headers,
        files={"file": ("v2.pdf", pdf_bytes, "application/pdf")},
    ).json()["parse_id"]
    with SessionLocal() as db:
        draft2 = db.get(SyllabusParseDraft, p2)
        exact_expiry = draft2.expires_at
        with pytest.raises(SyllabusError) as boundary_exc:
            import_approved_syllabus(
                db,
                user_id=1,
                course_id=course_id,
                payload=SyllabusImportRequest(
                    parse_id=p2,
                    client_request_id="sam-exact-expiry-1",
                    import_mode="append",
                    topics=[{"title": "Greedy", "order_index": 0}],
                ),
                now=exact_expiry,
            )
        assert boundary_exc.value.status_code == 410
        assert boundary_exc.value.code == "PARSE_DRAFT_EXPIRED"

        draft2.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()

    expired_res = client.post(
        f"/api/courses/{course_id}/syllabus/import",
        headers=headers,
        json={
            "parse_id": p2,
            "client_request_id": "sam-import-0002",
            "import_mode": "append",
            "topics": [{"title": "Greedy", "order_index": 0}],
        },
    )
    assert expired_res.status_code == 410
    assert expired_res.json()["detail"]["code"] == "PARSE_DRAFT_EXPIRED"

    # Parse 3 -> cleans up expired unconsumed draft p2 while keeping import audit records.
    p3_res = client.post(
        f"/api/courses/{course_id}/syllabus/parse",
        headers=headers,
        files={"file": ("v3.pdf", pdf_bytes, "application/pdf")},
    )
    assert p3_res.status_code == 200
    with SessionLocal() as db:
        assert db.get(SyllabusParseDraft, p2) is None
        assert db.query(SyllabusImport).filter(SyllabusImport.course_id == course_id).count() == 1


def test_concurrent_imports_protect_one_time_draft_and_idempotency(syllabus_client):
    client, SessionLocal, _ = syllabus_client
    headers, course_id = _register_and_setup_course(client, "Maya", "maya@example.com")
    pdf_bytes = _make_text_pdf(
        [
            "CS301 Algorithms Syllabus Concurrency Test.",
            "Week 1: Dynamic Arrays, Amortized Analysis, Stacks and Queues.",
            "Week 2: Hash Tables, Collision Resolution, Open Addressing, Chaining.",
        ]
    )

    # Case A: Two different client_request_ids racing for the same parse_id.
    parse_a = client.post(
        f"/api/courses/{course_id}/syllabus/parse",
        headers=headers,
        files={"file": ("race_a.pdf", pdf_bytes, "application/pdf")},
    ).json()["parse_id"]

    def _run_distinct_import(req_id: str) -> tuple[int, str | None]:
        with TestClient(app) as local_client:
            res = local_client.post(
                f"/api/courses/{course_id}/syllabus/import",
                headers=headers,
                json={
                    "parse_id": parse_a,
                    "client_request_id": req_id,
                    "import_mode": "append",
                    "topics": [{"title": "Dynamic Arrays", "order_index": 0}],
                },
            )
            code = res.json().get("detail", {}).get("code") if res.status_code != 200 else None
            return res.status_code, code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results_a = list(pool.map(_run_distinct_import, ["race-req-1111", "race-req-2222"]))

    statuses_a = sorted(status_code for status_code, _ in results_a)
    assert statuses_a == [200, 409]
    conflict_codes = [code for status_code, code in results_a if status_code == 409]
    assert conflict_codes == ["PARSE_DRAFT_ALREADY_CONSUMED"]

    # Case B: Two concurrent identical requests sharing the SAME client_request_id.
    parse_b = client.post(
        f"/api/courses/{course_id}/syllabus/parse",
        headers=headers,
        files={"file": ("race_b.pdf", pdf_bytes, "application/pdf")},
    ).json()["parse_id"]

    def _run_same_import(_idx: int):
        with TestClient(app) as local_client:
            return local_client.post(
                f"/api/courses/{course_id}/syllabus/import",
                headers=headers,
                json={
                    "parse_id": parse_b,
                    "client_request_id": "same-race-req-9999",
                    "import_mode": "append",
                    "topics": [{"title": "Hash Tables", "order_index": 0}],
                },
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses_b = list(pool.map(_run_same_import, [0, 1]))

    assert [r.status_code for r in responses_b] == [200, 200]
    assert responses_b[0].json() == responses_b[1].json()

    with SessionLocal() as db:
        titles = [
            t.title
            for t in db.query(SyllabusTopic)
            .filter(SyllabusTopic.course_id == course_id)
            .order_by(SyllabusTopic.order_index.asc())
            .all()
        ]
        assert titles == ["Dynamic Arrays", "Hash Tables"]


def test_import_transaction_rolls_back_replace_on_failure(syllabus_client, monkeypatch):
    client, SessionLocal, _ = syllabus_client
    headers, course_id = _register_and_setup_course(client, "Nina", "nina@example.com")

    existing = client.post(
        f"/api/courses/{course_id}/topics",
        headers=headers,
        json={"title": "Original Topic", "order_index": 0},
    ).json()
    task_resp = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "course_id": course_id,
            "topic_id": existing["id"],
            "title": "Keep Task Link",
            "task_type": "ASSIGNMENT",
            "due_date": "2026-10-20T18:00:00Z",
            "estimated_minutes": 60,
        },
    )
    assert task_resp.status_code == 201
    task = task_resp.json()

    pdf_bytes = _make_text_pdf(
        [
            "CS301 Algorithms Syllabus Rollback Verification.",
            "Unit 1: Asymptotic Complexity, Induction Proofs, Divide and Conquer.",
            "Unit 2: Greedy Algorithms, Graph Traversal, Shortest Path Algorithms.",
        ]
    )
    parse_id = client.post(
        f"/api/courses/{course_id}/syllabus/parse",
        headers=headers,
        files={"file": ("rollback.pdf", pdf_bytes, "application/pdf")},
    ).json()["parse_id"]

    # Force a failure inside immediate_transaction right when serializing TopicOut response.
    import app.services.syllabus_import_service as svc

    def _boom(_obj):
        raise RuntimeError("Simulated mid-transaction failure after replace")

    monkeypatch.setattr(svc.TopicOut, "model_validate", staticmethod(_boom))

    req = SyllabusImportRequest(
        parse_id=parse_id,
        client_request_id="rollback-req-0001",
        import_mode="replace",
        confirm_replace=True,
        topics=[{"title": "Replacement Topic", "order_index": 0}],
    )
    with SessionLocal() as db:
        with pytest.raises(RuntimeError, match="Simulated mid-transaction failure"):
            import_approved_syllabus(
                db, user_id=1, course_id=course_id, payload=req
            )

    # Confirm original topic, task.topic_id link, zero imports, and PENDING draft remain intact.
    with SessionLocal() as db:
        kept_topic = db.get(SyllabusTopic, existing["id"])
        assert kept_topic is not None and kept_topic.title == "Original Topic"
        kept_task = db.get(AcademicTask, task["id"])
        assert kept_task is not None and kept_task.topic_id == existing["id"]
        assert db.query(SyllabusImport).filter(SyllabusImport.course_id == course_id).count() == 0
        draft = db.get(SyllabusParseDraft, parse_id)
        assert draft is not None and draft.status == "PENDING"


def test_duplicate_pdf_detection_warns_only_for_same_user_and_course_and_allows_reimport(
    syllabus_client,
):
    client, _, _ = syllabus_client
    headers_a, course_a1 = _register_and_setup_course(client, "Liam", "liam@example.com")
    sem_a = client.get("/api/semesters", headers=headers_a).json()[0]["id"]
    course_a2 = client.post(
        "/api/courses",
        headers=headers_a,
        json={"semester_id": sem_a, "code": "CS302", "title": "Compilers"},
    ).json()["id"]
    headers_b, course_b = _register_and_setup_course(client, "Zoe", "zoe@example.com")

    pdf_bytes = _make_text_pdf(
        [
            "CS301 Algorithms Syllabus Duplicate Detection Test.",
            "Unit 1: Asymptotic Complexity and Recurrence Equations.",
            "Unit 2: Graph Traversal, Minimum Spanning Trees, Shortest Paths.",
        ]
    )

    first_parse = client.post(
        f"/api/courses/{course_a1}/syllabus/parse",
        headers=headers_a,
        files={"file": ("syllabus_v1.pdf", pdf_bytes, "application/pdf")},
    )
    assert first_parse.status_code == 200
    assert first_parse.json()["duplicate_warning"] is None

    first_import = client.post(
        f"/api/courses/{course_a1}/syllabus/import",
        headers=headers_a,
        json={
            "parse_id": first_parse.json()["parse_id"],
            "client_request_id": "dup-check-req-0001",
            "import_mode": "append",
            "topics": [{"title": "Asymptotic Complexity", "order_index": 0}],
        },
    )
    assert first_import.status_code == 200

    # Same user & same course re-parsing identical PDF receives duplicate_warning.
    reparse_same = client.post(
        f"/api/courses/{course_a1}/syllabus/parse",
        headers=headers_a,
        files={"file": ("syllabus_reupload.pdf", pdf_bytes, "application/pdf")},
    )
    assert reparse_same.status_code == 200
    reparse_body = reparse_same.json()
    assert reparse_body["file_hash_sha256"] == first_parse.json()["file_hash_sha256"]
    assert reparse_body["duplicate_warning"] is not None
    assert "syllabus_v1.pdf" in reparse_body["duplicate_warning"]

    # Student can still review and intentionally re-import (e.g., replace mode).
    intentional_reimport = client.post(
        f"/api/courses/{course_a1}/syllabus/import",
        headers=headers_a,
        json={
            "parse_id": reparse_body["parse_id"],
            "client_request_id": "dup-check-req-0002",
            "import_mode": "replace",
            "confirm_replace": True,
            "topics": [{"title": "Updated Complexity Topic", "order_index": 0}],
        },
    )
    assert intentional_reimport.status_code == 200
    assert intentional_reimport.json()["imported_topic_count"] == 1

    # Different course (same user) and different user do NOT trigger duplicate_warning.
    other_course_parse = client.post(
        f"/api/courses/{course_a2}/syllabus/parse",
        headers=headers_a,
        files={"file": ("syllabus.pdf", pdf_bytes, "application/pdf")},
    )
    assert other_course_parse.status_code == 200
    assert other_course_parse.json()["duplicate_warning"] is None

    other_user_parse = client.post(
        f"/api/courses/{course_b}/syllabus/parse",
        headers=headers_b,
        files={"file": ("syllabus.pdf", pdf_bytes, "application/pdf")},
    )
    assert other_user_parse.status_code == 200
    assert other_user_parse.json()["duplicate_warning"] is None


def test_fingerprint_preserves_order_covers_all_persisted_fields_and_excludes_confidence(
    syllabus_client,
):
    client, _, _ = syllabus_client
    headers, course_id = _register_and_setup_course(client, "Owen", "owen@example.com")
    pdf_bytes = _make_text_pdf(
        [
            "CS301 Algorithms Syllabus Fingerprint Verification.",
            "Unit 1: Sorting, Lower Bounds, Radix Sort, Counting Sort.",
            "Unit 2: Shortest Paths, Bellman-Ford, Dijkstra, Floyd-Warshall.",
        ]
    )
    parse_id = client.post(
        f"/api/courses/{course_id}/syllabus/parse",
        headers=headers,
        files={"file": ("fp.pdf", pdf_bytes, "application/pdf")},
    ).json()["parse_id"]

    base_topics = [
        {
            "unit_name": "Unit 1",
            "chapter_name": "Ch 1",
            "title": "Sorting",
            "subtopics": ["Merge Sort"],
            "week_number": 1,
            "page_reference": "pp. 1-5",
            "order_index": 2,
        },
        {
            "unit_name": "Unit 2",
            "chapter_name": "Ch 2",
            "title": "Graphs",
            "subtopics": ["BFS"],
            "week_number": 2,
            "page_reference": "pp. 6-10",
            "order_index": 10,
        },
    ]
    req_base = SyllabusImportRequest(
        parse_id=parse_id,
        client_request_id="fp-req-0001",
        import_mode="append",
        topics=base_topics,
    )
    req_dense_equivalent = SyllabusImportRequest(
        parse_id=parse_id,
        client_request_id="fp-req-0001",
        import_mode="append",
        topics=[
            {**base_topics[0], "order_index": 0},
            {**base_topics[1], "order_index": 1},
        ],
    )
    assert compute_import_fingerprint(req_base) == compute_import_fingerprint(
        req_dense_equivalent
    )

    # Swapping order produces a distinct fingerprint.
    req_reordered = SyllabusImportRequest(
        parse_id=parse_id,
        client_request_id="fp-req-0001",
        import_mode="append",
        topics=[
            {**base_topics[0], "order_index": 10},
            {**base_topics[1], "order_index": 2},
        ],
    )
    assert compute_import_fingerprint(req_reordered) != compute_import_fingerprint(req_base)

    # Mutating any persisted topic attribute produces a distinct fingerprint.
    for field_name, new_value in [
        ("unit_name", "Unit 9"),
        ("chapter_name", "Ch 9"),
        ("title", "Sorting Updated"),
        ("subtopics", ["Quick Sort"]),
        ("week_number", 4),
        ("page_reference", "p. 99"),
    ]:
        mutated = [{**base_topics[0], field_name: new_value}, base_topics[1]]
        req_mutated = SyllabusImportRequest(
            parse_id=parse_id,
            client_request_id="fp-req-0001",
            import_mode="append",
            topics=mutated,
        )
        assert compute_import_fingerprint(req_mutated) != compute_import_fingerprint(
            req_base
        )

    # Live HTTP import + reordered replay with same client_request_id returns 409.
    first = client.post(
        f"/api/courses/{course_id}/syllabus/import",
        headers=headers,
        json=req_base.model_dump(),
    )
    assert first.status_code == 200
    reordered_replay = client.post(
        f"/api/courses/{course_id}/syllabus/import",
        headers=headers,
        json={
            "parse_id": parse_id,
            "client_request_id": "fp-req-0001",
            "import_mode": "append",
            "topics": [
                {**base_topics[1], "order_index": 0},
                {**base_topics[0], "order_index": 1},
            ],
        },
    )
    assert reordered_replay.status_code == 409
    assert reordered_replay.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"


def test_deleting_draft_preserves_import_audit_history_and_replay(syllabus_client):
    client, SessionLocal, _ = syllabus_client
    headers, course_id = _register_and_setup_course(client, "Ella", "ella@example.com")
    pdf_bytes = _make_text_pdf(
        [
            "CS301 Algorithms Syllabus Audit Retention Test.",
            "Unit 1: Divide and Conquer, Master Theorem, Recurrences.",
            "Unit 2: Greedy Choice, Huffman Coding, Activity Selection.",
        ]
    )
    parse_id = client.post(
        f"/api/courses/{course_id}/syllabus/parse",
        headers=headers,
        files={"file": ("audit.pdf", pdf_bytes, "application/pdf")},
    ).json()["parse_id"]

    payload = {
        "parse_id": parse_id,
        "client_request_id": "audit-retain-0001",
        "import_mode": "append",
        "topics": [{"title": "Master Theorem", "order_index": 0}],
    }
    res = client.post(
        f"/api/courses/{course_id}/syllabus/import", headers=headers, json=payload
    )
    assert res.status_code == 200
    import_id = res.json()["import_id"]

    # Deleting the draft sets SyllabusImport.parse_id to NULL rather than deleting the audit row.
    with SessionLocal() as db:
        draft = db.get(SyllabusParseDraft, parse_id)
        assert draft is not None and draft.status == "CONSUMED"
        db.delete(draft)
        db.commit()

        imp_row = db.get(SyllabusImport, import_id)
        assert imp_row is not None
        assert imp_row.parse_id is None

    history = client.get(f"/api/courses/{course_id}/syllabus/imports", headers=headers)
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["parse_id"] is None

    replay = client.post(
        f"/api/courses/{course_id}/syllabus/import", headers=headers, json=payload
    )
    assert replay.status_code == 200
    assert replay.json() == res.json()


def test_syllabus_parser_mode_settings_validation():
    default_cfg = Settings(_env_file=None)
    assert default_cfg.syllabus_parser_mode == "local"
    assert default_cfg.gemini_api_key == ""

    normalized_cfg = Settings(
        _env_file=None,
        syllabus_parser_mode="  GEMINI ",
        gemini_api_key="",
    )
    assert normalized_cfg.syllabus_parser_mode == "gemini"

    with pytest.raises(ValidationError):
        Settings(_env_file=None, syllabus_parser_mode="auto")


def test_explicit_gemini_mode_uses_dependency_override_and_requires_key(
    syllabus_client,
    monkeypatch,
):
    client, _, fake_gemini = syllabus_client
    headers, course_id = _register_and_setup_course(client, "Kai", "kai@example.com")
    pdf_bytes = _make_text_pdf(
        [
            "CS301 Algorithms Syllabus",
            "Unit 1: Asymptotic Complexity, Recurrence Proofs, and Master Theorem.",
            "Unit 2: Binary Search Trees, Balanced Trees, and Graph Traversals.",
        ]
    )

    monkeypatch.setattr(settings, "syllabus_parser_mode", "gemini")
    app.dependency_overrides[get_gemini_client] = lambda: fake_gemini
    try:
        gemini_res = client.post(
            f"/api/courses/{course_id}/syllabus/parse",
            headers=headers,
            files={"file": ("gemini.pdf", pdf_bytes, "application/pdf")},
        )
    finally:
        app.dependency_overrides.pop(get_gemini_client, None)

    assert gemini_res.status_code == 200
    gemini_body = gemini_res.json()
    assert gemini_body["extraction_method"] == "pypdf+gemini"
    assert gemini_body["detected_course_name"] == "Algorithms & Data Structures"
    assert len(gemini_body["topics"]) == 2

    # Without an override or GEMINI_API_KEY in explicit gemini mode, server fails cleanly.
    monkeypatch.setattr(settings, "gemini_api_key", "")
    missing_key_res = client.post(
        f"/api/courses/{course_id}/syllabus/parse",
        headers=headers,
        files={"file": ("gemini.pdf", pdf_bytes, "application/pdf")},
    )
    assert missing_key_res.status_code == 503
    assert missing_key_res.json()["detail"]["code"] == "AI_UNAVAILABLE"
    assert (
        missing_key_res.json()["detail"]["message"]
        == "Gemini syllabus parsing is not configured on this server."
    )


def test_local_mode_policy_only_pdf_returns_no_topics_extracted(syllabus_client):
    client, SessionLocal, _ = syllabus_client
    headers, course_id = _register_and_setup_course(client, "Ria", "ria@example.com")
    policy_pdf = _make_text_pdf(
        [
            "Grading Policy",
            "Midterm Exam: 40%",
            "Final Exam: 60%",
            "Course Policies",
            "Attendance is mandatory and late work receives zero credit.",
        ]
    )

    res = client.post(
        f"/api/courses/{course_id}/syllabus/parse",
        headers=headers,
        files={"file": ("policies.pdf", policy_pdf, "application/pdf")},
    )
    assert res.status_code == 422
    assert res.json()["detail"]["code"] == "NO_TOPICS_EXTRACTED"
    with SessionLocal() as db:
        assert db.query(SyllabusParseDraft).filter(SyllabusParseDraft.course_id == course_id).count() == 0
