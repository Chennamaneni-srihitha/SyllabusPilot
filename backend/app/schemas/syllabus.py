from datetime import datetime
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.academic import TopicOut

ConfidenceLevel = Literal["HIGH", "MEDIUM", "LOW"]
ImportMode = Literal["append", "replace"]

MAX_IMPORT_TOPICS = 150
MAX_SUBTOPICS_PER_TOPIC = 15
MAX_SUBTOPIC_LENGTH = 120


def _collapse_spaces(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = _collapse_spaces(value)
    return cleaned or None


def _clean_required_text(value: str, field_name: str) -> str:
    cleaned = _collapse_spaces(value)
    if not cleaned:
        raise ValueError(f"{field_name} cannot be blank.")
    return cleaned


def _clean_subtopics(value: list[str] | None) -> list[str]:
    if not value:
        return []
    if len(value) > MAX_SUBTOPICS_PER_TOPIC:
        raise ValueError(
            f"A topic can have at most {MAX_SUBTOPICS_PER_TOPIC} subtopics."
        )
    cleaned_items: list[str] = []
    for item in value:
        cleaned = _collapse_spaces(item)
        if not cleaned:
            continue
        if len(cleaned) > MAX_SUBTOPIC_LENGTH:
            raise ValueError(
                f"Each subtopic must be at most {MAX_SUBTOPIC_LENGTH} characters."
            )
        cleaned_items.append(cleaned)
    return cleaned_items


# --- Gemini Structured Output Schemas (internal parser -> validator) ---


class ExtractedTopicSchema(BaseModel):
    """Schema passed to Gemini for structured JSON topic extraction."""

    unit_name: str | None = None
    chapter_name: str | None = None
    title: str
    subtopics: list[str] = Field(default_factory=list)
    week_number: int | None = None
    page_reference: str | None = None
    order_index: int = 0
    confidence: ConfidenceLevel = "MEDIUM"
    uncertainty_note: str | None = None


class GeminiSyllabusPayload(BaseModel):
    """Top-level structured JSON response expected from syllabus parsers."""

    detected_course_name: str | None = None
    topics: list[ExtractedTopicSchema] = Field(default_factory=list)
    extraction_warnings: list[str] = Field(default_factory=list)


ExtractedSyllabusPayload = GeminiSyllabusPayload


# --- API Review & Import Schemas ---


class ParsePreviewTopic(BaseModel):
    """Validated extracted topic shown in the frontend review editor."""

    unit_name: str | None = None
    chapter_name: str | None = None
    title: str
    subtopics: list[str] = Field(default_factory=list)
    week_number: int | None = Field(default=None, ge=1, le=52)
    page_reference: str | None = None
    order_index: int = Field(ge=0)
    confidence: ConfidenceLevel = "MEDIUM"
    uncertainty_note: str | None = None


class SyllabusParseResponse(BaseModel):
    """Response returned by POST /api/courses/{course_id}/syllabus/parse."""

    parse_id: str
    course_id: int
    filename: str
    file_hash_sha256: str
    page_count: int
    extraction_method: str
    detected_course_name: str | None = None
    topics: list[ParsePreviewTopic]
    extraction_warnings: list[str] = Field(default_factory=list)
    duplicate_warning: str | None = None
    expires_at: datetime


class ApprovedTopicItem(BaseModel):
    """Student-approved syllabus topic sent during explicit import confirmation."""

    model_config = ConfigDict(extra="forbid")

    unit_name: str | None = Field(default=None, max_length=160)
    chapter_name: str | None = Field(default=None, max_length=160)
    title: str = Field(min_length=1, max_length=200)
    subtopics: list[str] = Field(default_factory=list)
    week_number: int | None = Field(default=None, ge=1, le=52)
    page_reference: str | None = Field(default=None, max_length=40)
    order_index: int = Field(ge=0, le=500)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        cleaned = _clean_required_text(value, "Topic title")
        if len(cleaned) > 200:
            raise ValueError("Topic title must be at most 200 characters.")
        return cleaned

    @field_validator("unit_name", "chapter_name", "page_reference")
    @classmethod
    def normalize_optional(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @field_validator("subtopics")
    @classmethod
    def validate_subtopics(cls, value: list[str]) -> list[str]:
        return _clean_subtopics(value)


class SyllabusImportRequest(BaseModel):
    """Explicit student approval payload to save reviewed syllabus topics."""

    model_config = ConfigDict(extra="forbid")

    parse_id: str = Field(min_length=1, max_length=36)
    client_request_id: str = Field(min_length=8, max_length=64)
    import_mode: ImportMode
    confirm_replace: bool = False
    topics: list[ApprovedTopicItem] = Field(min_length=1, max_length=MAX_IMPORT_TOPICS)

    @field_validator("parse_id", "client_request_id")
    @classmethod
    def clean_identifiers(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Identifier cannot be blank.")
        return cleaned

    @model_validator(mode="after")
    def validate_and_normalize_topics(self):
        if self.import_mode == "replace" and not self.confirm_replace:
            raise ValueError(
                "confirm_replace must be true before replacing existing syllabus topics."
            )

        seen_orders: set[int] = set()
        for item in self.topics:
            if item.order_index in seen_orders:
                raise ValueError(
                    f"Duplicate order_index {item.order_index} is not allowed."
                )
            seen_orders.add(item.order_index)

        sorted_topics = sorted(self.topics, key=lambda item: item.order_index)
        normalized_topics: list[ApprovedTopicItem] = []
        seen_keys: set[tuple[str, str, str]] = set()

        for dense_index, item in enumerate(sorted_topics):
            dedup_key = (
                (item.unit_name or "").casefold(),
                (item.chapter_name or "").casefold(),
                item.title.casefold(),
            )
            if dedup_key in seen_keys:
                raise ValueError(
                    f"Duplicate topic '{item.title}' is not allowed in the same import."
                )
            seen_keys.add(dedup_key)
            normalized_topics.append(
                item.model_copy(update={"order_index": dense_index})
            )

        self.topics = normalized_topics
        return self


class SyllabusImportResponse(BaseModel):
    """Result returned upon committing (or replaying) an approved syllabus import."""

    import_id: int
    parse_id: str | None
    course_id: int
    client_request_id: str
    filename: str
    file_hash_sha256: str
    import_mode: ImportMode
    imported_topic_count: int
    skipped_topic_count: int
    topics: list[TopicOut]
    created_at: datetime


class SyllabusImportAuditOut(BaseModel):
    """Summary entry for GET /api/courses/{course_id}/syllabus/imports."""

    id: int
    course_id: int
    parse_id: str | None
    client_request_id: str
    filename: str
    file_hash_sha256: str
    import_mode: ImportMode
    imported_topic_count: int
    skipped_topic_count: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
