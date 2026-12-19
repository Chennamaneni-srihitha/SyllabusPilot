from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.user import User
from app.schemas.syllabus import (
    SyllabusImportAuditOut,
    SyllabusImportRequest,
    SyllabusImportResponse,
    SyllabusParseResponse,
)
from app.services.gemini_client import GeminiSyllabusClient
from app.services.local_syllabus_parser import LocalSyllabusParser
from app.services.ocr_provider import OCRProvider, get_default_ocr_provider
from app.services.syllabus_errors import SyllabusError
from app.services.syllabus_import_service import (
    SyllabusParser,
    import_approved_syllabus,
    list_syllabus_imports,
    parse_syllabus_pdf_to_draft,
)
from app.utils.security import get_current_user

router = APIRouter(tags=["Syllabus Parser"])


def get_gemini_client() -> GeminiSyllabusClient:
    """Dependency provider for the optional Gemini syllabus client."""
    return GeminiSyllabusClient()


def get_syllabus_parser(
    gemini_client: GeminiSyllabusClient = Depends(get_gemini_client),
) -> SyllabusParser:
    """Select the configured syllabus structure parser (defaults to local mode)."""
    if settings.syllabus_parser_mode == "gemini":
        return gemini_client
    return LocalSyllabusParser()


def get_ocr_provider() -> OCRProvider:
    """Dependency provider for the configured OCR abstraction."""
    return get_default_ocr_provider()


async def _read_upload_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    """Read an uploaded file in chunks while guarding against oversized payloads."""
    chunks: list[bytes] = []
    total = 0
    chunk_size = 64 * 1024

    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
        if total > max_bytes:
            raise SyllabusError(
                status_code=413,
                code="PDF_TOO_LARGE",
                message=(
                    f"PDF file exceeds the maximum allowed size of "
                    f"{settings.max_syllabus_pdf_mb} MB."
                ),
            )
    return b"".join(chunks)


def _raise_http_from_syllabus_error(exc: SyllabusError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message},
    ) from exc


@router.post(
    "/api/courses/{course_id}/syllabus/parse",
    response_model=SyllabusParseResponse,
)
async def parse_course_syllabus(
    course_id: int,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    syllabus_parser: SyllabusParser = Depends(get_syllabus_parser),
    ocr_provider: OCRProvider = Depends(get_ocr_provider),
):
    """Upload a syllabus PDF, extract structured topics with the active parser, and return a draft."""
    max_bytes = settings.max_syllabus_pdf_mb * 1024 * 1024
    try:
        content = await _read_upload_bounded(file, max_bytes=max_bytes)
        return parse_syllabus_pdf_to_draft(
            db,
            user_id=current_user.id,
            course_id=course_id,
            filename=file.filename,
            content=content,
            content_type=file.content_type,
            syllabus_parser=syllabus_parser,
            ocr_provider=ocr_provider,
        )
    except SyllabusError as exc:
        _raise_http_from_syllabus_error(exc)


@router.post(
    "/api/courses/{course_id}/syllabus/import",
    response_model=SyllabusImportResponse,
)
def import_course_syllabus(
    course_id: int,
    payload: SyllabusImportRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Persist student-reviewed syllabus topics atomically with server-side draft & idempotency checks."""
    try:
        return import_approved_syllabus(
            db,
            user_id=current_user.id,
            course_id=course_id,
            payload=payload,
        )
    except SyllabusError as exc:
        _raise_http_from_syllabus_error(exc)


@router.get(
    "/api/courses/{course_id}/syllabus/imports",
    response_model=list[SyllabusImportAuditOut],
)
def get_course_syllabus_imports(
    course_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return syllabus import audit records for an owned course."""
    try:
        return list_syllabus_imports(
            db,
            user_id=current_user.id,
            course_id=course_id,
        )
    except SyllabusError as exc:
        _raise_http_from_syllabus_error(exc)
