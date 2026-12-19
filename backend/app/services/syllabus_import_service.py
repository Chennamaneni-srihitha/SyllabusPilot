from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
from typing import Protocol

from sqlalchemy.orm import Session

from app.config import settings
from app.database import immediate_transaction
from app.models.course import Course
from app.models.syllabus_import import SyllabusImport
from app.models.syllabus_parse_draft import SyllabusParseDraft
from app.models.syllabus_topic import SyllabusTopic
from app.schemas.academic import TopicOut
from app.schemas.syllabus import (
    ExtractedSyllabusPayload,
    SyllabusImportAuditOut,
    SyllabusImportRequest,
    SyllabusImportResponse,
    SyllabusParseResponse,
)
from app.services.extraction_validator import validate_and_normalize_extraction
from app.services.local_syllabus_parser import LocalSyllabusParser
from app.services.ocr_provider import OCRProvider
from app.services.pdf_extractor import extract_pdf_text
from app.services.pdf_validator import validate_pdf_upload
from app.services.syllabus_errors import SyllabusError


class SyllabusParser(Protocol):
    """Protocol implemented by syllabus structure parsers (local or Gemini)."""

    def extract_structure(
        self,
        *,
        course_code: str,
        course_title: str,
        page_count: int,
        extracted_text: str,
    ) -> ExtractedSyllabusPayload:
        """Extract course structure from normalized PDF text."""


def _resolve_parser_label(parser: SyllabusParser) -> str:
    if isinstance(parser, LocalSyllabusParser):
        return "local"
    explicit = getattr(parser, "parser_name", None)
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    return "gemini"


def _combine_extraction_method(base_method: str, parser_label: str) -> str:
    combined = f"{base_method}+{parser_label}"
    if len(combined) <= 32:
        return combined
    return base_method


def _normalize_topic_key(
    unit_name: str | None,
    chapter_name: str | None,
    title: str,
) -> tuple[str, str, str]:
    def norm(value: str | None) -> str:
        return re.sub(r"\s+", " ", value or "").strip().casefold()

    return (norm(unit_name), norm(chapter_name), norm(title))


def _get_owned_course_or_404(db: Session, user_id: int, course_id: int) -> Course:
    course = (
        db.query(Course)
        .filter(Course.id == course_id, Course.user_id == user_id)
        .first()
    )
    if course is None:
        raise SyllabusError(
            status_code=404,
            code="COURSE_NOT_FOUND",
            message="Course not found.",
        )
    return course


def cleanup_expired_parse_drafts(
    db: Session,
    *,
    user_id: int,
    now_utc: datetime | None = None,
) -> int:
    """Remove unconsumed parse drafts whose expiration time has passed."""
    effective_now = now_utc or datetime.now(timezone.utc)
    deleted = (
        db.query(SyllabusParseDraft)
        .filter(
            SyllabusParseDraft.user_id == user_id,
            SyllabusParseDraft.status != "CONSUMED",
            SyllabusParseDraft.expires_at <= effective_now,
        )
        .delete(synchronize_session=False)
    )
    return int(deleted or 0)


def compute_import_fingerprint(payload: SyllabusImportRequest) -> str:
    """Compute a canonical SHA-256 fingerprint for idempotency conflict detection."""
    canonical = {
        "parse_id": payload.parse_id,
        "import_mode": payload.import_mode,
        "topics": [
            {
                "unit_name": item.unit_name,
                "chapter_name": item.chapter_name,
                "title": item.title,
                "subtopics": list(item.subtopics),
                "week_number": item.week_number,
                "page_reference": item.page_reference,
                "order_index": item.order_index,
            }
            for item in payload.topics
        ],
    }
    serialized = json.dumps(
        canonical,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def parse_syllabus_pdf_to_draft(
    db: Session,
    *,
    user_id: int,
    course_id: int,
    filename: str | None,
    content: bytes,
    content_type: str | None,
    syllabus_parser: SyllabusParser | None = None,
    ocr_provider: OCRProvider | None = None,
    now: datetime | None = None,
) -> SyllabusParseResponse:
    """Validate, extract text, parse structure locally or via Gemini, and persist a temporary draft."""
    course = _get_owned_course_or_404(db, user_id, course_id)
    active_parser = syllabus_parser or LocalSyllabusParser()

    # Run validation, PDF extraction, and parser calls outside database locks.
    validated_pdf = validate_pdf_upload(
        filename=filename,
        content=content,
        content_type=content_type,
    )
    extraction = extract_pdf_text(
        validated_pdf.content,
        ocr_provider=ocr_provider,
    )
    raw_parsed_payload = active_parser.extract_structure(
        course_code=course.code,
        course_title=course.title,
        page_count=extraction.page_count,
        extracted_text=extraction.extracted_text,
    )
    validated = validate_and_normalize_extraction(
        raw_parsed_payload,
        pdf_warnings=extraction.warnings,
    )
    combined_extraction_method = _combine_extraction_method(
        extraction.extraction_method,
        _resolve_parser_label(active_parser),
    )

    now_utc = now or datetime.now(timezone.utc)
    expires_at = now_utc + timedelta(minutes=settings.syllabus_draft_ttl_minutes)

    draft_payload_json = {
        "detected_course_name": validated.detected_course_name,
        "topics": [topic.model_dump(mode="json") for topic in validated.topics],
        "extraction_warnings": list(validated.extraction_warnings),
    }

    with immediate_transaction(db) as tx:
        _get_owned_course_or_404(tx, user_id, course_id)
        cleanup_expired_parse_drafts(tx, user_id=user_id, now_utc=now_utc)

        prior_import = (
            tx.query(SyllabusImport)
            .filter(
                SyllabusImport.user_id == user_id,
                SyllabusImport.course_id == course_id,
                SyllabusImport.file_hash_sha256 == validated_pdf.file_hash_sha256,
            )
            .order_by(SyllabusImport.created_at.desc(), SyllabusImport.id.desc())
            .first()
        )
        duplicate_warning = None
        if prior_import is not None:
            imported_at = prior_import.created_at.astimezone(timezone.utc).strftime(
                "%Y-%m-%d %H:%M UTC"
            )
            duplicate_warning = (
                f"This PDF matches a previously imported syllabus ('{prior_import.filename}', "
                f"imported on {imported_at}). You can still review and import it again intentionally."
            )

        draft = SyllabusParseDraft(
            user_id=user_id,
            course_id=course_id,
            filename=validated_pdf.safe_filename,
            file_hash_sha256=validated_pdf.file_hash_sha256,
            page_count=extraction.page_count,
            extraction_method=combined_extraction_method,
            detected_course_name=validated.detected_course_name,
            extracted_payload_json=draft_payload_json,
            status="PENDING",
            expires_at=expires_at,
            created_at=now_utc,
        )
        tx.add(draft)
        tx.flush()

        return SyllabusParseResponse(
            parse_id=draft.id,
            course_id=course_id,
            filename=draft.filename,
            file_hash_sha256=draft.file_hash_sha256,
            page_count=draft.page_count,
            extraction_method=draft.extraction_method,
            detected_course_name=draft.detected_course_name,
            topics=validated.topics,
            extraction_warnings=validated.extraction_warnings,
            duplicate_warning=duplicate_warning,
            expires_at=draft.expires_at,
        )


def import_approved_syllabus(
    db: Session,
    *,
    user_id: int,
    course_id: int,
    payload: SyllabusImportRequest,
    now: datetime | None = None,
) -> SyllabusImportResponse:
    """Atomically save student-approved syllabus topics with strict idempotency."""
    now_utc = now or datetime.now(timezone.utc)
    fingerprint = compute_import_fingerprint(payload)

    with immediate_transaction(db) as tx:
        _get_owned_course_or_404(tx, user_id, course_id)

        # 1. Perform idempotency lookup BEFORE draft expiration/consumption checks.
        existing_import = (
            tx.query(SyllabusImport)
            .filter(
                SyllabusImport.user_id == user_id,
                SyllabusImport.course_id == course_id,
                SyllabusImport.client_request_id == payload.client_request_id,
            )
            .first()
        )
        if existing_import is not None:
            if existing_import.request_fingerprint_sha256 == fingerprint:
                return SyllabusImportResponse.model_validate(
                    existing_import.response_snapshot_json
                )
            raise SyllabusError(
                status_code=409,
                code="IDEMPOTENCY_CONFLICT",
                message="This client_request_id was already used with a different import payload.",
            )

        # 2. Verify parse draft ownership, course binding, consumption, and expiration.
        draft = (
            tx.query(SyllabusParseDraft)
            .filter(
                SyllabusParseDraft.id == payload.parse_id,
                SyllabusParseDraft.user_id == user_id,
                SyllabusParseDraft.course_id == course_id,
            )
            .first()
        )
        if draft is None:
            raise SyllabusError(
                status_code=404,
                code="PARSE_DRAFT_NOT_FOUND",
                message="Parsed syllabus draft not found for this course.",
            )

        if draft.status == "CONSUMED":
            raise SyllabusError(
                status_code=409,
                code="PARSE_DRAFT_ALREADY_CONSUMED",
                message="This parsed syllabus draft has already been imported. Please parse the PDF again.",
            )

        if draft.status == "EXPIRED" or now_utc >= draft.expires_at:
            raise SyllabusError(
                status_code=410,
                code="PARSE_DRAFT_EXPIRED",
                message="This parsed syllabus draft has expired. Please upload and parse the PDF again.",
            )

        if payload.import_mode == "replace" and not payload.confirm_replace:
            raise SyllabusError(
                status_code=422,
                code="REPLACE_CONFIRMATION_REQUIRED",
                message="confirm_replace must be true to replace existing syllabus topics.",
            )

        # 3. Create audit record first so imported topics reference import_id.
        syllabus_import = SyllabusImport(
            user_id=user_id,
            course_id=course_id,
            parse_id=draft.id,
            client_request_id=payload.client_request_id,
            request_fingerprint_sha256=fingerprint,
            response_snapshot_json={},
            filename=draft.filename,
            file_hash_sha256=draft.file_hash_sha256,
            import_mode=payload.import_mode,
            imported_topic_count=0,
            skipped_topic_count=0,
            created_at=now_utc,
        )
        tx.add(syllabus_import)
        tx.flush()

        # 4. Apply atomic replace or append topic updates.
        created_topics: list[SyllabusTopic] = []
        skipped_count = 0

        if payload.import_mode == "replace":
            # ON DELETE SET NULL on academic_tasks.topic_id keeps tasks & study sessions intact.
            tx.query(SyllabusTopic).filter(
                SyllabusTopic.course_id == course_id,
                SyllabusTopic.user_id == user_id,
            ).delete(synchronize_session=False)
            tx.flush()

            for index, item in enumerate(payload.topics):
                topic = SyllabusTopic(
                    user_id=user_id,
                    course_id=course_id,
                    unit_name=item.unit_name,
                    chapter_name=item.chapter_name,
                    title=item.title,
                    subtopics=list(item.subtopics) if item.subtopics else None,
                    week_number=item.week_number,
                    page_reference=item.page_reference,
                    order_index=index,
                    is_completed=False,
                    import_id=syllabus_import.id,
                )
                tx.add(topic)
                created_topics.append(topic)
        else:
            existing_topics = (
                tx.query(SyllabusTopic)
                .filter(
                    SyllabusTopic.course_id == course_id,
                    SyllabusTopic.user_id == user_id,
                )
                .all()
            )
            existing_keys = {
                _normalize_topic_key(t.unit_name, t.chapter_name, t.title)
                for t in existing_topics
            }
            next_order = max((t.order_index for t in existing_topics), default=-1) + 1

            for item in payload.topics:
                key = _normalize_topic_key(item.unit_name, item.chapter_name, item.title)
                if key in existing_keys:
                    skipped_count += 1
                    continue
                existing_keys.add(key)
                topic = SyllabusTopic(
                    user_id=user_id,
                    course_id=course_id,
                    unit_name=item.unit_name,
                    chapter_name=item.chapter_name,
                    title=item.title,
                    subtopics=list(item.subtopics) if item.subtopics else None,
                    week_number=item.week_number,
                    page_reference=item.page_reference,
                    order_index=next_order,
                    is_completed=False,
                    import_id=syllabus_import.id,
                )
                tx.add(topic)
                created_topics.append(topic)
                next_order += 1

        tx.flush()

        # 5. Consume draft one time only and save immutable response snapshot.
        draft.status = "CONSUMED"
        draft.consumed_at = now_utc

        syllabus_import.imported_topic_count = len(created_topics)
        syllabus_import.skipped_topic_count = skipped_count

        response = SyllabusImportResponse(
            import_id=syllabus_import.id,
            parse_id=draft.id,
            course_id=course_id,
            client_request_id=syllabus_import.client_request_id,
            filename=syllabus_import.filename,
            file_hash_sha256=syllabus_import.file_hash_sha256,
            import_mode=payload.import_mode,
            imported_topic_count=len(created_topics),
            skipped_topic_count=skipped_count,
            topics=[TopicOut.model_validate(topic) for topic in created_topics],
            created_at=syllabus_import.created_at,
        )
        syllabus_import.response_snapshot_json = response.model_dump(mode="json")
        tx.flush()

        return response


def list_syllabus_imports(
    db: Session,
    *,
    user_id: int,
    course_id: int,
) -> list[SyllabusImportAuditOut]:
    """List syllabus import audit records for an owned course."""
    _get_owned_course_or_404(db, user_id, course_id)
    records = (
        db.query(SyllabusImport)
        .filter(
            SyllabusImport.course_id == course_id,
            SyllabusImport.user_id == user_id,
        )
        .order_by(SyllabusImport.created_at.desc(), SyllabusImport.id.desc())
        .all()
    )
    return [SyllabusImportAuditOut.model_validate(record) for record in records]
