from dataclasses import dataclass, field
import re

from app.schemas.syllabus import (
    ConfidenceLevel,
    GeminiSyllabusPayload,
    MAX_IMPORT_TOPICS,
    MAX_SUBTOPICS_PER_TOPIC,
    MAX_SUBTOPIC_LENGTH,
    ParsePreviewTopic,
)
from app.services.syllabus_errors import SyllabusError

MAX_UNIT_CHAPTER_LENGTH = 160
MAX_TITLE_LENGTH = 200
MAX_PAGE_REF_LENGTH = 40
MAX_COURSE_NAME_LENGTH = 200
MAX_UNCERTAINTY_LENGTH = 300


@dataclass(frozen=True)
class ValidatedSyllabusExtraction:
    """Normalized, bounded syllabus extraction ready for draft persistence & review."""

    detected_course_name: str | None
    topics: list[ParsePreviewTopic]
    extraction_warnings: list[str] = field(default_factory=list)


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = re.sub(r"\s+", " ", value).strip()
    return cleaned or None


def _truncate(value: str | None, max_len: int) -> str | None:
    if value is None:
        return None
    if len(value) <= max_len:
        return value
    return value[:max_len].rstrip()


def _dedupe_warnings(warnings: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for warning in warnings:
        cleaned = _clean_text(warning)
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key not in seen:
            seen.add(key)
            result.append(_truncate(cleaned, 300) or cleaned)
    return result


def validate_and_normalize_extraction(
    payload: GeminiSyllabusPayload,
    *,
    pdf_warnings: list[str] | None = None,
) -> ValidatedSyllabusExtraction:
    """Validate, sanitize, deduplicate, and bound Gemini syllabus output."""
    warnings: list[str] = list(pdf_warnings or [])
    warnings.extend(payload.extraction_warnings or [])

    detected_course_name = _truncate(_clean_text(payload.detected_course_name), MAX_COURSE_NAME_LENGTH)

    sorted_raw = [
        item
        for _, item in sorted(
            enumerate(payload.topics),
            key=lambda pair: (pair[1].order_index, pair[0]),
        )
    ]

    normalized_topics: list[ParsePreviewTopic] = []
    seen_topic_keys: set[tuple[str, str, str]] = set()
    dropped_blank = 0
    dropped_duplicates = 0

    for raw_topic in sorted_raw:
        clean_title = _truncate(_clean_text(raw_topic.title), MAX_TITLE_LENGTH)
        if not clean_title:
            dropped_blank += 1
            continue

        unit_name = _truncate(_clean_text(raw_topic.unit_name), MAX_UNIT_CHAPTER_LENGTH)
        chapter_name = _truncate(_clean_text(raw_topic.chapter_name), MAX_UNIT_CHAPTER_LENGTH)
        page_reference = _truncate(_clean_text(raw_topic.page_reference), MAX_PAGE_REF_LENGTH)
        uncertainty_note = _truncate(
            _clean_text(raw_topic.uncertainty_note),
            MAX_UNCERTAINTY_LENGTH,
        )

        dedup_key = (
            (unit_name or "").casefold(),
            (chapter_name or "").casefold(),
            clean_title.casefold(),
        )
        if dedup_key in seen_topic_keys:
            dropped_duplicates += 1
            continue
        seen_topic_keys.add(dedup_key)

        week_number = raw_topic.week_number
        if week_number is not None and not (1 <= week_number <= 52):
            week_number = None
            extra_note = "Excluded out-of-range week number from extracted syllabus."
            uncertainty_note = (
                f"{uncertainty_note} {extra_note}".strip()
                if uncertainty_note
                else extra_note
            )
            uncertainty_note = _truncate(uncertainty_note, MAX_UNCERTAINTY_LENGTH)

        cleaned_subtopics: list[str] = []
        seen_subtopics: set[str] = set()
        for sub in raw_topic.subtopics:
            sub_clean = _truncate(_clean_text(sub), MAX_SUBTOPIC_LENGTH)
            if not sub_clean:
                continue
            sub_key = sub_clean.casefold()
            if sub_key in seen_subtopics:
                continue
            if len(cleaned_subtopics) >= MAX_SUBTOPICS_PER_TOPIC:
                warnings.append(
                    f"Subtopics for '{clean_title}' were capped at {MAX_SUBTOPICS_PER_TOPIC}."
                )
                break
            seen_subtopics.add(sub_key)
            cleaned_subtopics.append(sub_clean)

        confidence: ConfidenceLevel = (
            raw_topic.confidence
            if raw_topic.confidence in ("HIGH", "MEDIUM", "LOW")
            else "LOW"
        )

        normalized_topics.append(
            ParsePreviewTopic(
                unit_name=unit_name,
                chapter_name=chapter_name,
                title=clean_title,
                subtopics=cleaned_subtopics,
                week_number=week_number,
                page_reference=page_reference,
                order_index=len(normalized_topics),
                confidence=confidence,
                uncertainty_note=uncertainty_note,
            )
        )

        if len(normalized_topics) >= MAX_IMPORT_TOPICS:
            if len(sorted_raw) > len(normalized_topics) + dropped_blank + dropped_duplicates:
                warnings.append(
                    f"Extracted topics were capped at {MAX_IMPORT_TOPICS} items."
                )
            break

    if dropped_blank:
        warnings.append(f"Ignored {dropped_blank} blank topic entry(ies) in AI output.")
    if dropped_duplicates:
        warnings.append(
            f"Removed {dropped_duplicates} duplicate topic(s) detected in AI output."
        )

    if not normalized_topics:
        raise SyllabusError(
            status_code=422,
            code="NO_TOPICS_EXTRACTED",
            message="No structured syllabus topics could be extracted from this PDF.",
        )

    return ValidatedSyllabusExtraction(
        detected_course_name=detected_course_name,
        topics=normalized_topics,
        extraction_warnings=_dedupe_warnings(warnings),
    )
