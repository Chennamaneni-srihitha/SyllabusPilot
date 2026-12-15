from dataclasses import dataclass, field
import io
import re

from pypdf import PdfReader
from pypdf.errors import (
    EmptyFileError,
    FileNotDecryptedError,
    ParseError,
    PdfReadError,
    PdfStreamError,
    PyPdfError,
    WrongPasswordError,
)

from app.services.ocr_provider import OCRProvider, get_default_ocr_provider
from app.services.syllabus_errors import SyllabusError

MAX_SYLLABUS_PAGES = 60
MIN_TOTAL_NON_WS_CHARS = 80
MIN_AVG_NON_WS_CHARS_PER_PAGE = 30
MAX_EXTRACTED_CHARS = 120_000


@dataclass(frozen=True)
class PdfExtractionResult:
    """Extracted text and metadata from a syllabus PDF."""

    page_count: int
    extracted_text: str
    non_whitespace_chars: int
    extraction_method: str
    warnings: list[str] = field(default_factory=list)


def _normalize_page_text(raw_text: str) -> str:
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    normalized = "\n".join(lines)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized).strip()
    return normalized


def _count_non_whitespace(text: str) -> int:
    return len(re.sub(r"\s+", "", text))


def extract_pdf_text(
    pdf_bytes: bytes,
    ocr_provider: OCRProvider | None = None,
) -> PdfExtractionResult:
    """Extract readable text from a PDF, detecting encryption, corruption, or scanned pages."""
    if not pdf_bytes:
        raise SyllabusError(
            status_code=400,
            code="PDF_EMPTY",
            message="Uploaded PDF file is empty.",
        )

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes), strict=False)
    except (FileNotDecryptedError, WrongPasswordError) as exc:
        raise SyllabusError(
            status_code=422,
            code="PDF_ENCRYPTED",
            message="Encrypted or password-protected PDFs cannot be parsed. Upload an unlocked PDF.",
        ) from exc
    except (
        EmptyFileError,
        PdfReadError,
        PdfStreamError,
        ParseError,
        PyPdfError,
        EOFError,
        ValueError,
    ) as exc:
        raise SyllabusError(
            status_code=422,
            code="PDF_CORRUPTED",
            message="Could not read this PDF file. It may be corrupted or malformed.",
        ) from exc

    if reader.is_encrypted:
        try:
            decrypt_result = reader.decrypt("")
        except Exception as exc:
            raise SyllabusError(
                status_code=422,
                code="PDF_ENCRYPTED",
                message="Encrypted or password-protected PDFs cannot be parsed. Upload an unlocked PDF.",
            ) from exc
        if decrypt_result == 0:
            raise SyllabusError(
                status_code=422,
                code="PDF_ENCRYPTED",
                message="Encrypted or password-protected PDFs cannot be parsed. Upload an unlocked PDF.",
            )

    try:
        page_count = len(reader.pages)
    except (FileNotDecryptedError, WrongPasswordError) as exc:
        raise SyllabusError(
            status_code=422,
            code="PDF_ENCRYPTED",
            message="Encrypted or password-protected PDFs cannot be parsed. Upload an unlocked PDF.",
        ) from exc
    except (PyPdfError, KeyError, ValueError, EOFError) as exc:
        raise SyllabusError(
            status_code=422,
            code="PDF_CORRUPTED",
            message="Could not inspect pages in this PDF. The file appears corrupted.",
        ) from exc

    if page_count == 0:
        raise SyllabusError(
            status_code=422,
            code="PDF_CORRUPTED",
            message="This PDF contains zero pages.",
        )

    if page_count > MAX_SYLLABUS_PAGES:
        raise SyllabusError(
            status_code=422,
            code="PDF_TOO_MANY_PAGES",
            message=f"PDF has {page_count} pages, exceeding the {MAX_SYLLABUS_PAGES}-page limit.",
        )

    page_blocks: list[str] = []
    total_non_ws = 0
    for page_num, page in enumerate(reader.pages, start=1):
        try:
            raw_page_text = page.extract_text() or ""
        except (FileNotDecryptedError, WrongPasswordError) as exc:
            raise SyllabusError(
                status_code=422,
                code="PDF_ENCRYPTED",
                message="Encrypted or password-protected PDFs cannot be parsed. Upload an unlocked PDF.",
            ) from exc
        except (PyPdfError, KeyError, ValueError, EOFError) as exc:
            raise SyllabusError(
                status_code=422,
                code="PDF_CORRUPTED",
                message=f"Failed while reading page {page_num}; the PDF may be corrupted.",
            ) from exc

        cleaned = _normalize_page_text(raw_page_text)
        total_non_ws += _count_non_whitespace(cleaned)
        if cleaned:
            page_blocks.append(f"--- Page {page_num} ---\n{cleaned}")

    avg_chars_per_page = total_non_ws / page_count
    if total_non_ws < MIN_TOTAL_NON_WS_CHARS or avg_chars_per_page < MIN_AVG_NON_WS_CHARS_PER_PAGE:
        provider = ocr_provider or get_default_ocr_provider()
        ocr_result = provider.extract_text(pdf_bytes)
        ocr_text = _normalize_page_text(ocr_result.extracted_text)
        return PdfExtractionResult(
            page_count=ocr_result.page_count or page_count,
            extracted_text=ocr_text,
            non_whitespace_chars=_count_non_whitespace(ocr_text),
            extraction_method=f"ocr:{ocr_result.provider_name}",
            warnings=list(ocr_result.warnings),
        )

    warnings: list[str] = []
    combined_parts: list[str] = []
    current_len = 0
    truncated = False

    for block in page_blocks:
        addition = len(block) + (2 if combined_parts else 0)
        if current_len + addition > MAX_EXTRACTED_CHARS:
            truncated = True
            break
        combined_parts.append(block)
        current_len += addition

    if truncated:
        if not combined_parts:
            combined_parts.append(page_blocks[0][:MAX_EXTRACTED_CHARS])
        warnings.append(
            "Syllabus text exceeded 120,000 characters and later pages were truncated before AI parsing."
        )

    return PdfExtractionResult(
        page_count=page_count,
        extracted_text="\n\n".join(combined_parts),
        non_whitespace_chars=total_non_ws,
        extraction_method="pypdf",
        warnings=warnings,
    )
