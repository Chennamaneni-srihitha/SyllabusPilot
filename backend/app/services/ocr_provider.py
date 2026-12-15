from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.services.syllabus_errors import SyllabusError


@dataclass(frozen=True)
class OCRExtractionResult:
    """Output returned by an OCR provider implementation."""

    extracted_text: str
    page_count: int
    provider_name: str
    warnings: list[str] = field(default_factory=list)


class OCRProvider(ABC):
    """Abstraction for extracting text from scanned/image-only syllabus PDFs."""

    provider_name: str = "base"

    @abstractmethod
    def is_available(self) -> bool:
        """Return True when this OCR provider can run in the current environment."""

    @abstractmethod
    def extract_text(self, pdf_bytes: bytes) -> OCRExtractionResult:
        """Extract text from a scanned PDF or raise SyllabusError if unavailable."""


class NoOpOCRProvider(OCRProvider):
    """Phase 4 default OCR provider that reports scanned PDFs cleanly without OCR."""

    provider_name = "noop"

    def is_available(self) -> bool:
        return False

    def extract_text(self, pdf_bytes: bytes) -> OCRExtractionResult:
        raise SyllabusError(
            status_code=422,
            code="OCR_REQUIRED",
            message=(
                "This PDF appears to be scanned or contains too little selectable text. "
                "OCR is not enabled yet; please upload a text-based syllabus PDF or add topics manually."
            ),
        )


def get_default_ocr_provider() -> OCRProvider:
    """Return the active OCR provider (NoOpOCRProvider in Phase 4)."""
    return NoOpOCRProvider()
