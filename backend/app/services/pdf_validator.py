from dataclasses import dataclass
import hashlib
from pathlib import PurePath
import re

from app.config import settings
from app.services.syllabus_errors import SyllabusError

ALLOWED_PDF_CONTENT_TYPES = frozenset(
    {
        "",
        "application/pdf",
        "application/x-pdf",
        "application/octet-stream",
    }
)
PDF_MAGIC_PREFIX = b"%PDF-"


@dataclass(frozen=True)
class ValidatedPdf:
    """Validated in-memory syllabus PDF upload metadata and raw bytes."""

    safe_filename: str
    size_bytes: int
    file_hash_sha256: str
    content: bytes


def sanitize_pdf_filename(filename: str | None) -> str:
    """Strip path segments and unsafe characters while keeping a .pdf suffix."""
    raw_name = (filename or "").replace("\\", "/").strip()
    base_name = PurePath(raw_name).name if raw_name else "syllabus.pdf"
    if not base_name:
        base_name = "syllabus.pdf"

    if not base_name.lower().endswith(".pdf"):
        raise SyllabusError(
            status_code=400,
            code="PDF_INVALID_EXTENSION",
            message="Only .pdf syllabus files are supported.",
        )

    stem = base_name[:-4]
    cleaned_stem = re.sub(r"[^A-Za-z0-9._ -]+", "_", stem).strip(" ._")
    if not cleaned_stem:
        cleaned_stem = "syllabus"
    cleaned_stem = cleaned_stem[:120]
    return f"{cleaned_stem}.pdf"


def validate_pdf_upload(
    filename: str | None,
    content: bytes,
    content_type: str | None = None,
    max_pdf_mb: int | None = None,
) -> ValidatedPdf:
    """Validate uploaded PDF extension, MIME type, size, emptiness, and signature."""
    safe_filename = sanitize_pdf_filename(filename)

    normalized_mime = (content_type or "").split(";", 1)[0].strip().lower()
    if normalized_mime not in ALLOWED_PDF_CONTENT_TYPES:
        raise SyllabusError(
            status_code=400,
            code="PDF_INVALID_MIME_TYPE",
            message="Uploaded file does not have a valid PDF content type.",
        )

    size_bytes = len(content)
    if size_bytes == 0:
        raise SyllabusError(
            status_code=400,
            code="PDF_EMPTY",
            message="Uploaded PDF file is empty.",
        )

    limit_mb = settings.max_syllabus_pdf_mb if max_pdf_mb is None else max_pdf_mb
    max_bytes = limit_mb * 1024 * 1024
    if size_bytes > max_bytes:
        raise SyllabusError(
            status_code=413,
            code="PDF_TOO_LARGE",
            message=f"PDF file exceeds the maximum allowed size of {limit_mb} MB.",
        )

    if PDF_MAGIC_PREFIX not in content[:1024]:
        raise SyllabusError(
            status_code=400,
            code="PDF_INVALID_MAGIC",
            message="File content does not match a valid PDF header.",
        )

    file_hash_sha256 = hashlib.sha256(content).hexdigest()
    return ValidatedPdf(
        safe_filename=safe_filename,
        size_bytes=size_bytes,
        file_hash_sha256=file_hash_sha256,
        content=content,
    )
