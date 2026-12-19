from __future__ import annotations

from dataclasses import dataclass, field
import re

from app.schemas.syllabus import (
    ConfidenceLevel,
    ExtractedSyllabusPayload,
    ExtractedTopicSchema,
)

PAGE_MARKER_RE = re.compile(r"^---\s*Page\s+(\d+)\s*---$", re.IGNORECASE)

UNIT_HEADER_RE = re.compile(
    r"^(?:UNIT|MODULE|PART)\s+([IVXLC]+|\d+|[A-Z])\b(?:(?:\s*[:\-\u2013|]\s*|\.\s+|\s+)(.+))?$",
    re.IGNORECASE,
)
CHAPTER_HEADER_RE = re.compile(
    r"^(?:CHAPTER|CH\.?|SECTION)\s+(\d+(?:\.\d+)?|[IVXLC]+)\b(?:(?:\s*[:\-\u2013|]\s*|\.\s+|\s+)(.+))?$",
    re.IGNORECASE,
)
WEEK_HEADER_RE = re.compile(
    r"^(?:WEEKS?|WKS?|LECTURES?|SESSIONS?)\s+(\d{1,2})(?:\s*[-\u2013]\s*(\d{1,2}))?\b(?:(?:\s*[:\-\u2013|]\s*|\.\s+|\s+)(.+))?$",
    re.IGNORECASE,
)
DECIMAL_TOPIC_RE = re.compile(
    r"^(\d{1,2})\.(\d{1,2})(?:\.(\d{1,2}))?\.?\s+(.+)$"
)
NUMBERED_TOPIC_RE = re.compile(
    r"^(?:(?i:Topic)\s+(\d{1,2})\s*[:.\-\u2013]\s*|(\d{1,2})(?:[.)]\s+|\.(?=[A-Z][a-zA-Z-]{2,})))(.+)$"
)
ROMAN_PREFIX_RE = re.compile(r"^([IVX]{1,4})\s*\.\s*([A-Z][A-Za-z0-9\s,&()-]+)$")
BULLET_RE = re.compile(
    r"^(?:[-*•▪◦‣]+|o(?=\s+[A-Za-z0-9])|\([a-zA-Z0-9]{1,4}\)|[a-zA-Z]\))\s+(.+)$"
)
COURSE_HEADER_RE = re.compile(
    r"^(?:Course\s+(?:Title|Name)|Subject(?:\s+Name)?)\s*[:\-]\s*(.+)$",
    re.IGNORECASE,
)

TRAILING_WEEK_RE = re.compile(
    r"\s*(?:\(|\[)?\bWeek\s+(\d{1,2})\b(?:\)|\])?\.?$",
    re.IGNORECASE,
)

RESUME_SECTION_RE = re.compile(
    r"^(?:"
    r"course\s+(?:outline|content|topics|syllabus|schedule)|"
    r"syllabus(?:\s+(?:content|topics|outline))?|"
    r"(?:weekly|lecture|topic)\s+(?:outline|schedule|plan|breakdown)|"
    r"topics\s+covered|"
    r"modules?\s+and\s+topics"
    r")\b",
    re.IGNORECASE,
)

IGNORE_SECTION_RE = re.compile(
    r"^(?:"
    r"grading(?:\s+(?:policy|scale|breakdown|criteria))?|"
    r"evaluation(?:\s+(?:policy|criteria|scheme|breakdown))?|"
    r"assessment(?:\s+(?:breakdown|policy|weights))?|"
    r"marking\s+scheme|"
    r"attendance(?:\s+policy)?|"
    r"late(?:\s+work|\s+submission)?\s+policy|"
    r"(?:course|class|classroom)\s+polic(?:y|ies)|"
    r"academic\s+(?:integrity|honesty)|"
    r"plagiarism(?:\s+policy)?|"
    r"honor\s+code|"
    r"(?:disability|accommodations?|accessibility)(?:\s+(?:services|policy|statement))?|"
    r"prerequisites?|"
    r"co-?requisites?|"
    r"instructor(?:\s+(?:information|details|contact))?|"
    r"teaching\s+assistants?(?:\s+information)?|"
    r"office\s+hours|"
    r"contact\s+information|"
    r"(?:required|recommended)\s+(?:textbooks?|readings?|materials?)|"
    r"textbooks?(?:\s+and\s+references)?|"
    r"reference\s+books?|"
    r"important\s+dates|"
    r"(?:exam|examination|test)\s+schedule|"
    r"schedule\s+of\s+(?:exams|examinations|assessments)|"
    r"learning\s+outcomes?|"
    r"course\s+(?:objectives?|goals?|description)"
    r")\b",
    re.IGNORECASE,
)

NON_TOPICAL_EVENT_RE = re.compile(
    r"^(?:"
    r"(?:midterm|final)\s+(?:exam|examination|test)(?:\s+\d+)?|"
    r"(?:spring|fall|winter|midterm|thanksgiving)\s+break|"
    r"holiday|no\s+class(?:es)?|drop\s+deadline|course\s+wrap-?up|"
    r"exam\s+(?:week|review\s+only)"
    r")\.?$",
    re.IGNORECASE,
)

URL_OR_EMAIL_RE = re.compile(r"(?:https?://|www\.|\S+@\S+\.\S+)", re.IGNORECASE)
PHONE_RE = re.compile(r"\b(?:\+?\d[\d\s\-()]{7,}\d)\b")
PERCENT_WEIGHT_RE = re.compile(r"\b\d{1,3}(?:\.\d+)?\s*%")
TIME_RANGE_RE = re.compile(
    r"\b\d{1,2}:\d{2}\s*(?:am|pm)?\s*[-\u2013]\s*\d{1,2}:\d{2}\s*(?:am|pm)?\b",
    re.IGNORECASE,
)
PAGE_FOOTER_RE = re.compile(r"^Page\s+\d+(?:\s+of\s+\d+)?$", re.IGNORECASE)
SEPARATOR_RE = re.compile(r"^[-=_*~.]{3,}$")
PROMPT_INJECTION_RE = re.compile(
    r"\b(?:ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions|"
    r"system\s+prompt|you\s+must\s+(?:output|respond|return)|"
    r"act\s+as\s+(?:a|an)\s+|jailbreak)\b",
    re.IGNORECASE,
)
METADATA_PREFIX_RE = re.compile(
    r"^(?:Instructor|Professor|Lecturer|TA|Email|Phone|Office|Office Hours|"
    r"Location|Room|Time|Schedule|Credits|Credit Hours|Semester|Term|"
    r"Prerequisites?|Department|ISBN|Edition)\s*:",
    re.IGNORECASE,
)
SUBTOPICS_PREFIX_RE = re.compile(
    r"^(?:Subtopics?|Topics?|Contents?|Includes?|Covering)\s*:\s*(.+)$",
    re.IGNORECASE,
)

# Prose lead-ins, figure/example sentences, and diagram fragments that are never headings.
NON_HEADING_LEAD_RE = re.compile(
    r"^(?:"
    r"(?:Suppose|Let's|For\s+example|Consider|Note\s+that|In\s+the\s+above|"
    r"Here,|Therefore,|Rule\s+\d+|Step\s+\d+|Figure\s+\d|Fig\.?\s*\d|Table\s+\d|"
    r"From\s+\w+(?:\s+\w+)*\s+Layer|To\s+\w+(?:\s+\w+)*\s+Layer|"
    r"Sender|Receiver|Source|Destination|Divisor|Remainder|Data|Time|"
    r"Initial|Request|Arrival|Lost|Star\s+timer|Stop\s+timer|Modem|Netwok)\b"
    r"|.*?\b(?:are|is|be)\s+as\s+follows\s*:?$"
    r"|.*?\bthe\s+following\b.*:$"
    r")",
    re.IGNORECASE,
)

PROSE_SENTENCE_START_RE = re.compile(
    r"^(?:This|These|That|Those|It|They|We|You|Here|There|When|Where|While|"
    r"If|Unless|Before|After|Because|Since|However|Therefore|Thus|Hence|Also|"
    r"Each|Every|All|Some|Many|Most|Once|First(?:ly)?|Second(?:ly)?|Third(?:ly)?)\s+",
    re.IGNORECASE,
)

SUPPORTING_SUBFACET_RE = re.compile(
    r"^(?:"
    r"(?:Advantages|Disadvantages|Drawbacks|Limitations|Benefits|Properties|"
    r"Characteristics|Applications|Primitives)\s+of\b|"
    r"(?:Sender|Receiver)\s+side\b|"
    r"(?:What|Why|How|Which)\s+(?:is|are)\s+.+\?$|"
    r"Difference\s+between\b.*\?$"
    r")",
    re.IGNORECASE,
)

DIAGRAM_LABEL_RE = re.compile(
    r"^(?:[01\s]{4,}|(?:Frame|ACK|NAK|Slot|Station)\s*\d+(?:\.\d+)?(?:\s+\d+)?)$",
    re.IGNORECASE,
)

# Incomplete prose lead-in phrases ending in linking verbs/list words (never topic titles).
DANGLING_LEAD_RE = re.compile(
    r"(?:\b(?:are|is|was|were|be|include|includes|including|categories)\s*:?$|"
    r"\b(?:can\s+be|will\s+be|is\s+used|are\s+used|must\s+be|should\s+be|"
    r"is\s+known\s+as|refers\s+to|consists\s+of|depends\s+on|divided\s+into)\b)",
    re.IGNORECASE,
)


@dataclass
class _WorkingTopic:
    unit_name: str | None
    chapter_name: str | None
    title: str
    subtopics: list[str] = field(default_factory=list)
    week_number: int | None = None
    start_page: int | None = None
    end_page: int | None = None
    confidence: ConfidenceLevel = "MEDIUM"
    uncertainty_note: str | None = None

    def touch_page(self, page: int | None) -> None:
        if page is None:
            return
        if self.start_page is None:
            self.start_page = page
            self.end_page = page
        else:
            self.end_page = max(self.end_page or page, page)

    def format_page_reference(self) -> str | None:
        if self.start_page is None:
            return None
        if self.end_page is not None and self.end_page > self.start_page:
            return f"pp. {self.start_page}-{self.end_page}"
        return f"p. {self.start_page}"

    def add_subtopics(self, items: list[str], page: int | None) -> None:
        existing = {sub.casefold() for sub in self.subtopics}
        added_any = False
        for item in items:
            cleaned = _extract_subtopic_label(item)
            if not cleaned or _is_noise_line(cleaned):
                continue
            key = cleaned.casefold()
            if key in existing:
                continue
            existing.add(key)
            self.subtopics.append(cleaned)
            added_any = True
        if added_any:
            self.touch_page(page)


def _clean_space(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _extract_subtopic_label(raw_item: str) -> str | None:
    """Keep concise subtopic labels; extract Term from 'Term: long sentence' bullets."""
    cleaned = _clean_space(raw_item).strip(" .;,-")
    if not cleaned:
        return None

    # Handle bullets like "Framing: The data link layer translates raw bits into frames."
    if ":" in cleaned:
        head, tail = cleaned.split(":", 1)
        head_clean = _clean_space(head).strip(" .;,-")
        tail_clean = _clean_space(tail)
        if (
            head_clean
            and 2 <= len(head_clean) <= 55
            and len(head_clean.split()) <= 6
            and (len(tail_clean) >= 35 or tail_clean.endswith(".") or len(tail_clean.split()) >= 6)
        ):
            return head_clean

    # Reject full explanatory prose bullets or lead-in stubs ending in ':' without details.
    if raw_item.strip().endswith(":"):
        return None
    words = cleaned.split()
    if len(words) >= 8 and (cleaned.endswith(".") or raw_item.strip().endswith(".")):
        return None
    if len(words) >= 5 and PROSE_SENTENCE_START_RE.match(cleaned):
        return None
    return cleaned


def _is_prose_sentence(line: str) -> bool:
    cleaned = _clean_space(line)
    if not cleaned:
        return False
    words = cleaned.split()
    if len(cleaned) > 100 and ":" not in cleaned:
        return True
    if cleaned.endswith(".") and len(words) >= 7:
        return True
    if len(words) >= 9 and PROSE_SENTENCE_START_RE.match(cleaned):
        return True
    return False


def _looks_like_unnumbered_heading(line: str) -> bool:
    cleaned = _clean_space(line)
    if not cleaned:
        return False
    candidate = cleaned.strip(" :-")
    if not (3 <= len(candidate) <= 85):
        return False
    words = candidate.split()
    if len(words) > 9:
        return False
    if candidate.endswith((".", ",", ";", "!")):
        return False
    if BULLET_RE.match(cleaned) or PAGE_MARKER_RE.match(cleaned):
        return False
    if _is_noise_line(cleaned) or _is_non_topical_event(candidate):
        return False
    if NON_HEADING_LEAD_RE.match(candidate) or DIAGRAM_LABEL_RE.match(candidate):
        return False
    if PROSE_SENTENCE_START_RE.match(candidate) or DANGLING_LEAD_RE.search(cleaned):
        return False
    first_alpha = next((ch for ch in candidate if ch.isalpha()), None)
    if first_alpha is None or not first_alpha.isupper():
        return False
    # Reject isolated single short words like "Data", "Time", "Bits", unless uppercase acronyms or >= 6 chars.
    if len(words) == 1 and not (len(candidate) >= 6 or (candidate.isupper() and len(candidate) >= 3)):
        return False
    return True


def _is_decimal_prose_measurement(raw_title: str) -> bool:
    """Reject decimal measurement prose like '3.14 seconds timeout occurred.'."""
    cleaned = _clean_space(raw_title)
    if not cleaned:
        return True
    first_alpha = next((ch for ch in cleaned if ch.isalpha()), None)
    if first_alpha is None or first_alpha.islower():
        return True
    if _is_prose_sentence(cleaned):
        return True
    return False


def _shares_subject_keywords(candidate: str, recent_topics: list[_WorkingTopic]) -> bool:
    """Return True if candidate's keywords overlap a recently opened topic (supporting sub-facet)."""
    stop = {
        "advantages", "disadvantages", "drawbacks", "limitations", "benefits",
        "properties", "characteristics", "applications", "primitives", "difference",
        "between", "what", "why", "how", "which", "side", "the", "and", "for", "with",
    }
    cand_tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]+", candidate.casefold())
        if len(tok) >= 3 and tok not in stop
    }
    if not cand_tokens:
        return True
    for topic in recent_topics:
        topic_tokens = {
            tok
            for tok in re.findall(r"[a-z0-9]+", topic.title.casefold())
            if len(tok) >= 3 and tok not in stop
        }
        if cand_tokens & topic_tokens:
            return True
    return False


def _has_supporting_body_below(start_idx: int, raw_lines: list[str]) -> bool:
    """Return True if the next lines contain prose, bullets, or numbered children."""
    inspected = 0
    for next_raw in raw_lines[start_idx + 1 :]:
        nxt = _clean_space(next_raw)
        if not nxt or PAGE_MARKER_RE.match(nxt):
            continue
        inspected += 1
        if IGNORE_SECTION_RE.match(nxt.rstrip(":")) or UNIT_HEADER_RE.match(nxt) or CHAPTER_HEADER_RE.match(nxt) or WEEK_HEADER_RE.match(nxt):
            return False
        if BULLET_RE.match(nxt) or NUMBERED_TOPIC_RE.match(nxt) or DECIMAL_TOPIC_RE.match(nxt):
            return True
        if _is_prose_sentence(nxt):
            return True
        if inspected >= 2:
            return False
    return False


def _normalize_label(kind: str, ident: str) -> str:
    kw = kind.capitalize()
    return f"{kw} {ident.upper() if ident.isalpha() and len(ident) <= 5 else ident}"


def _is_noise_line(line: str) -> bool:
    cleaned = _clean_space(line)
    if len(cleaned) < 3:
        return True
    if SEPARATOR_RE.match(cleaned) or PAGE_FOOTER_RE.match(cleaned):
        return True
    if URL_OR_EMAIL_RE.search(cleaned):
        return True
    if PROMPT_INJECTION_RE.search(cleaned):
        return True
    if METADATA_PREFIX_RE.match(cleaned):
        return True
    if TIME_RANGE_RE.search(cleaned):
        return True
    if PERCENT_WEIGHT_RE.search(cleaned) and not UNIT_HEADER_RE.match(cleaned):
        return True
    if PHONE_RE.search(cleaned) and len(re.sub(r"\D", "", cleaned)) >= 9:
        return True
    if re.fullmatch(r"[\d\s.,:/()-]+", cleaned):
        return True
    # Long narrative sentences are likely course policies/prose rather than outline headings.
    if len(cleaned) > 180 and ":" not in cleaned and ";" not in cleaned:
        return True
    word_count = len(cleaned.split())
    if cleaned.endswith(".") and word_count >= 16 and ":" not in cleaned and ";" not in cleaned:
        return True
    return False


def _detect_course_name(
    lines: list[str],
    course_code: str,
    course_title: str,
) -> str | None:
    code_compact = re.sub(r"\s+", "", course_code or "").casefold()
    title_norm = _clean_space(course_title or "").casefold()
    inspected = 0

    for raw in lines:
        line = _clean_space(raw)
        if not line or PAGE_MARKER_RE.match(line):
            continue
        inspected += 1
        if inspected > 20:
            break
        if _is_noise_line(line):
            continue

        header_match = COURSE_HEADER_RE.match(line)
        if header_match:
            candidate = _clean_space(header_match.group(1))
            if candidate and not PROMPT_INJECTION_RE.search(candidate):
                return candidate

        compact_line = re.sub(r"\s+", "", line).casefold()
        if code_compact and code_compact in compact_line and len(line) <= 140:
            if not IGNORE_SECTION_RE.match(line):
                return line
        if title_norm and len(title_norm) >= 4 and title_norm in line.casefold() and len(line) <= 140:
            return line
    return None


def _split_delimited_items(raw_text: str) -> list[str]:
    """Split comma/semicolon-separated items cleanly when text resembles a topic list."""
    cleaned = _clean_space(raw_text)
    if not cleaned:
        return []
    if ";" in cleaned:
        parts = [_clean_space(part) for part in cleaned.split(";")]
    elif "," in cleaned:
        parts = [_clean_space(part) for part in cleaned.split(",")]
    else:
        return []

    filtered = [part.strip(" .-") for part in parts if part.strip(" .-")]
    if len(filtered) < 2:
        return []
    # Preserve natural Oxford-comma phrases like "Variables, Loops, and Functions" as one topic.
    if ";" not in cleaned and any(
        re.match(r"^(?:and|or)\s+", part, re.IGNORECASE) for part in filtered
    ):
        return []
    # Reject prose clauses or over-long chunks split on accidental sentence commas.
    if any(len(part) > 75 or len(part.split()) > 10 for part in filtered):
        return []
    if any(_is_noise_line(part) for part in filtered):
        return []
    return filtered


def _split_title_and_inline_subtopics(text: str) -> tuple[str, list[str]]:
    """Split 'Topic Heading: sub1, sub2, sub3' into a title and subtopics if valid."""
    cleaned = _clean_space(text)
    if ":" not in cleaned:
        return cleaned, []
    head, tail = cleaned.split(":", 1)
    head_clean = _clean_space(head)
    tail_items = _split_delimited_items(tail)
    if head_clean and len(head_clean) <= 100 and tail_items:
        return head_clean, tail_items
    return cleaned, []


def _extract_trailing_week(text: str) -> tuple[str, int | None]:
    match = TRAILING_WEEK_RE.search(text)
    if not match:
        return text, None
    week_num = int(match.group(1))
    if not (1 <= week_num <= 52):
        return text, None
    stripped = _clean_space(text[: match.start()])
    return stripped or text, week_num


def _is_non_topical_event(text: str) -> bool:
    return bool(NON_TOPICAL_EVENT_RE.match(_clean_space(text)))


class LocalSyllabusParser:
    """Deterministic local rule-based parser for text-extracted syllabus PDFs."""

    def extract_structure(
        self,
        *,
        course_code: str,
        course_title: str,
        page_count: int,  # kept for interface parity with GeminiSyllabusClient
        extracted_text: str,
    ) -> ExtractedSyllabusPayload:
        """Detect units, chapters, weeks, topics, and subtopics locally without AI calls."""
        del page_count
        raw_lines = (extracted_text or "").splitlines()
        detected_course_name = _detect_course_name(raw_lines, course_code, course_title)

        topics: list[_WorkingTopic] = []
        warnings: list[str] = []

        current_page: int | None = 1 if raw_lines else None
        current_unit: str | None = None
        current_chapter: str | None = None
        current_week: int | None = None
        current_topic: _WorkingTopic | None = None
        in_ignored_section = False
        in_topical_section = False

        pending_unit_title: str | None = None
        pending_unit_page: int | None = None
        pending_chapter_title: str | None = None
        pending_chapter_page: int | None = None
        saw_child_under_unit = False
        saw_child_under_chapter = False

        def flush_pending_chapter() -> None:
            nonlocal pending_chapter_title, pending_chapter_page, current_topic
            if pending_chapter_title and not saw_child_under_chapter:
                t_clean, inline_subs = _split_title_and_inline_subtopics(pending_chapter_title)
                if not _is_noise_line(t_clean) and not _is_non_topical_event(t_clean):
                    item = _WorkingTopic(
                        unit_name=current_unit,
                        chapter_name=current_chapter,
                        title=t_clean,
                        subtopics=inline_subs,
                        week_number=current_week,
                        confidence="HIGH" if inline_subs else "MEDIUM",
                    )
                    item.touch_page(pending_chapter_page)
                    topics.append(item)
                    current_topic = item
            pending_chapter_title = None
            pending_chapter_page = None

        def flush_pending_unit() -> None:
            nonlocal pending_unit_title, pending_unit_page, current_topic
            if pending_unit_title and not saw_child_under_unit:
                t_clean, inline_subs = _split_title_and_inline_subtopics(pending_unit_title)
                if not _is_noise_line(t_clean) and not _is_non_topical_event(t_clean):
                    item = _WorkingTopic(
                        unit_name=current_unit,
                        chapter_name=None,
                        title=t_clean,
                        subtopics=inline_subs,
                        week_number=current_week,
                        confidence="HIGH" if inline_subs else "MEDIUM",
                    )
                    item.touch_page(pending_unit_page)
                    topics.append(item)
                    current_topic = item
            pending_unit_title = None
            pending_unit_page = None

        def append_topic(
            *,
            title: str,
            subtopics: list[str] | None = None,
            week_number: int | None = None,
            confidence: ConfidenceLevel = "HIGH",
            uncertainty_note: str | None = None,
            page: int | None = None,
        ) -> None:
            nonlocal current_topic, saw_child_under_unit, saw_child_under_chapter
            cleaned_title = _clean_space(title).strip(" :-")
            if not cleaned_title or _is_noise_line(cleaned_title) or _is_non_topical_event(cleaned_title):
                return
            item = _WorkingTopic(
                unit_name=current_unit,
                chapter_name=current_chapter,
                title=cleaned_title,
                week_number=week_number if week_number is not None else current_week,
                confidence=confidence,
                uncertainty_note=uncertainty_note,
            )
            item.touch_page(page)
            if subtopics:
                item.add_subtopics(subtopics, page)
            topics.append(item)
            current_topic = item
            saw_child_under_unit = True
            saw_child_under_chapter = True

        # --- Pass 1: Structured Outline State Machine ---
        for idx, raw_line in enumerate(raw_lines):
            line = _clean_space(raw_line)
            if not line:
                continue

            page_match = PAGE_MARKER_RE.match(line)
            if page_match:
                current_page = int(page_match.group(1))
                continue

            if IGNORE_SECTION_RE.match(line.rstrip(":")):
                flush_pending_chapter()
                flush_pending_unit()
                in_ignored_section = True
                in_topical_section = False
                current_topic = None
                continue

            if RESUME_SECTION_RE.match(line.rstrip(":")):
                in_ignored_section = False
                in_topical_section = True
                continue

            # Explicit Unit / Module headers always resume topical context unless boilerplate.
            unit_match = UNIT_HEADER_RE.match(line)
            if unit_match:
                flush_pending_chapter()
                flush_pending_unit()
                in_ignored_section = False
                current_topic = None
                current_chapter = None
                saw_child_under_unit = False
                saw_child_under_chapter = False

                unit_keyword = line.split()[0]
                unit_ident = unit_match.group(1)
                remainder = _clean_space(unit_match.group(2) or "")
                remainder, inline_week = _extract_trailing_week(remainder)
                if inline_week is not None:
                    current_week = inline_week

                base_label = _normalize_label(unit_keyword, unit_ident)

                # Handle combined single-line "Unit 1 Chapter 1 Topic"
                nested_ch = CHAPTER_HEADER_RE.match(remainder)
                if nested_ch:
                    current_unit = base_label
                    ch_kw = remainder.split()[0]
                    ch_ident = nested_ch.group(1)
                    ch_rest = _clean_space(nested_ch.group(2) or "")
                    current_chapter = _normalize_label(ch_kw, ch_ident)
                    if ch_rest:
                        head, inline_subs = _split_title_and_inline_subtopics(ch_rest)
                        append_topic(
                            title=head,
                            subtopics=inline_subs,
                            week_number=inline_week,
                            confidence="HIGH",
                            page=current_page,
                        )
                    continue

                comma_topics = _split_delimited_items(remainder)
                if comma_topics and ":" not in remainder:
                    current_unit = base_label
                    for topic_title in comma_topics:
                        append_topic(
                            title=topic_title,
                            week_number=inline_week,
                            confidence="MEDIUM",
                            page=current_page,
                        )
                elif remainder and not _is_noise_line(remainder):
                    current_unit = f"{base_label}: {remainder}"
                    pending_unit_title = remainder
                    pending_unit_page = current_page
                else:
                    current_unit = base_label
                continue

            # Explicit Chapter / Section headers
            chapter_match = CHAPTER_HEADER_RE.match(line)
            if chapter_match:
                flush_pending_chapter()
                in_ignored_section = False
                current_topic = None
                saw_child_under_chapter = False
                saw_child_under_unit = True

                ch_kw = line.split()[0]
                ch_ident = chapter_match.group(1)
                remainder = _clean_space(chapter_match.group(2) or "")
                remainder, inline_week = _extract_trailing_week(remainder)
                if inline_week is not None:
                    current_week = inline_week

                base_label = _normalize_label(ch_kw, ch_ident)
                comma_topics = _split_delimited_items(remainder)
                if comma_topics and ":" not in remainder:
                    current_chapter = base_label
                    for topic_title in comma_topics:
                        append_topic(
                            title=topic_title,
                            week_number=inline_week,
                            confidence="MEDIUM",
                            page=current_page,
                        )
                elif remainder and not _is_noise_line(remainder):
                    current_chapter = f"{base_label}: {remainder}"
                    pending_chapter_title = remainder
                    pending_chapter_page = current_page
                else:
                    current_chapter = base_label
                continue

            # Explicit Week / Module schedule headers
            week_match = WEEK_HEADER_RE.match(line)
            if week_match:
                flush_pending_chapter()
                in_ignored_section = False
                week_num = int(week_match.group(1))
                if 1 <= week_num <= 52:
                    current_week = week_num
                remainder = _clean_space(week_match.group(3) or "")
                if not remainder or _is_noise_line(remainder) or _is_non_topical_event(remainder):
                    current_topic = None
                    continue

                comma_topics = _split_delimited_items(remainder)
                if comma_topics and ":" not in remainder:
                    for topic_title in comma_topics:
                        append_topic(
                            title=topic_title,
                            week_number=current_week,
                            confidence="MEDIUM",
                            page=current_page,
                        )
                else:
                    head, inline_subs = _split_title_and_inline_subtopics(remainder)
                    append_topic(
                        title=head,
                        subtopics=inline_subs,
                        week_number=current_week,
                        confidence="HIGH",
                        page=current_page,
                    )
                continue

            if in_ignored_section or _is_noise_line(line):
                continue

            # Subtopics prefix line (e.g. "Subtopics: Big-O, Theta, Omega")
            sub_prefix_match = SUBTOPICS_PREFIX_RE.match(line)
            if sub_prefix_match and current_topic is not None:
                items = _split_delimited_items(sub_prefix_match.group(1)) or [
                    sub_prefix_match.group(1)
                ]
                current_topic.add_subtopics(items, current_page)
                continue

            # Multi-level decimal outlines: 1.1 Topic or 1.1.1 Subtopic
            decimal_match = DECIMAL_TOPIC_RE.match(line)
            if decimal_match:
                sub_level = decimal_match.group(3)
                raw_title = _clean_space(decimal_match.group(4))
                raw_title, inline_week = _extract_trailing_week(raw_title)

                if sub_level is not None:
                    # 1.1.1 -> attach as subtopic to active topic if available
                    if current_topic is not None:
                        current_topic.add_subtopics([raw_title], current_page)
                    elif not _is_decimal_prose_measurement(raw_title):
                        pending_unit_title = None
                        pending_chapter_title = None
                        head, inline_subs = _split_title_and_inline_subtopics(raw_title)
                        append_topic(
                            title=head,
                            subtopics=inline_subs,
                            week_number=inline_week,
                            confidence="MEDIUM",
                            page=current_page,
                        )
                elif not _is_decimal_prose_measurement(raw_title):
                    pending_unit_title = None
                    pending_chapter_title = None
                    current_topic = None
                    head, inline_subs = _split_title_and_inline_subtopics(raw_title)
                    append_topic(
                        title=head,
                        subtopics=inline_subs,
                        week_number=inline_week,
                        confidence="HIGH",
                        page=current_page,
                    )
                continue

            # Single-level numbered topic: "1. Stacks" or "Topic 2: Trees"
            numbered_match = NUMBERED_TOPIC_RE.match(line)
            if numbered_match:
                num_str = numbered_match.group(1) or numbered_match.group(2)
                raw_title = _clean_space(numbered_match.group(3))
                num_val = int(num_str) if num_str else 0
                if 1 <= num_val <= 80 and not _is_noise_line(raw_title) and not _is_non_topical_event(raw_title):
                    pending_unit_title = None
                    pending_chapter_title = None
                    current_topic = None
                    raw_title, inline_week = _extract_trailing_week(raw_title)
                    head, inline_subs = _split_title_and_inline_subtopics(raw_title)
                    append_topic(
                        title=head,
                        subtopics=inline_subs,
                        week_number=inline_week,
                        confidence="HIGH" if (current_unit or current_chapter or current_week) else "MEDIUM",
                        page=current_page,
                    )
                continue

            # Roman-numeral subheadings (e.g. "I .Pure Aloha") when supported by content
            roman_match = ROMAN_PREFIX_RE.match(line)
            if roman_match and _has_supporting_body_below(idx, raw_lines):
                roman_title = _clean_space(roman_match.group(2))
                if _looks_like_unnumbered_heading(roman_title):
                    pending_unit_title = None
                    pending_chapter_title = None
                    current_topic = None
                    head, inline_subs = _split_title_and_inline_subtopics(roman_title)
                    append_topic(
                        title=head,
                        subtopics=inline_subs,
                        confidence="MEDIUM",
                        page=current_page,
                    )
                    continue

            # Bullets & lettered list items
            bullet_match = BULLET_RE.match(line)
            if bullet_match:
                bullet_text = _clean_space(bullet_match.group(1))
                if not bullet_text or _is_noise_line(bullet_text) or _is_non_topical_event(bullet_text):
                    continue
                if current_topic is not None:
                    current_topic.add_subtopics([bullet_text], current_page)
                elif current_unit or current_chapter or current_week is not None or in_topical_section:
                    # Bullets directly under a Unit/Chapter/Week/Outline become topics.
                    pending_unit_title = None
                    pending_chapter_title = None
                    head, inline_subs = _split_title_and_inline_subtopics(bullet_text)
                    append_topic(
                        title=head,
                        subtopics=inline_subs,
                        confidence="MEDIUM",
                        page=current_page,
                    )
                continue

            # Context-aware check for supporting sub-facets (e.g. "Drawbacks Of...",
            # "Advantages of...", "What is ...?") when they elaborate a recent topic.
            if (
                SUPPORTING_SUBFACET_RE.match(line)
                and current_topic is not None
                and _shares_subject_keywords(line, topics[-2:])
            ):
                # Reset current_topic so unrelated drawback/advantage bullets don't bleed across sections.
                current_topic = None
                continue

            # Unnumbered standalone headings supported by following prose/bullets/lists.
            # Evaluated before delimiter splitting so headings ending in ':' are captured cleanly.
            if _looks_like_unnumbered_heading(line) and _has_supporting_body_below(idx, raw_lines):
                pending_unit_title = None
                pending_chapter_title = None
                current_topic = None
                heading_title = line.rstrip(":").strip()
                head, inline_subs = _split_title_and_inline_subtopics(heading_title)
                append_topic(
                    title=head,
                    subtopics=inline_subs,
                    confidence="MEDIUM",
                    page=current_page,
                )
                continue

            # Inside an active Unit/Chapter/Week: detect inline delimited topic lists or Topic: sub1, sub2
            if current_unit or current_chapter or current_week is not None:
                # If a header line like "Sorting: Merge Sort, Quick Sort" appears inside a unit
                if ":" in line:
                    head, inline_subs = _split_title_and_inline_subtopics(line)
                    if inline_subs and not _is_noise_line(head):
                        pending_unit_title = None
                        pending_chapter_title = None
                        append_topic(
                            title=head,
                            subtopics=inline_subs,
                            confidence="MEDIUM",
                            page=current_page,
                        )
                        continue

                comma_items = _split_delimited_items(line)
                if comma_items:
                    pending_unit_title = None
                    pending_chapter_title = None
                    if current_topic is not None and current_topic.unit_name == current_unit and not current_topic.subtopics:
                        current_topic.add_subtopics(comma_items, current_page)
                    else:
                        for item_title in comma_items:
                            append_topic(
                                title=item_title,
                                confidence="MEDIUM",
                                page=current_page,
                            )
                    continue

        flush_pending_chapter()
        flush_pending_unit()

        # --- Pass 2: Conservative Fallback for Plain Unnumbered Topic Headings ---
        if not topics:
            topics, used_fallback = self._fallback_plain_headings(raw_lines, detected_course_name)
            if used_fallback:
                warnings.append(
                    "No explicit Unit, Chapter, Week, or numbered headings were detected; "
                    "candidate topics were extracted heuristically with LOW confidence—please review carefully."
                )

        if any(item.confidence == "LOW" for item in topics):
            warnings.append(
                "Some extracted topics are marked LOW confidence; verify names and grouping before importing."
            )

        schema_topics = [
            ExtractedTopicSchema(
                unit_name=item.unit_name,
                chapter_name=item.chapter_name,
                title=item.title,
                subtopics=item.subtopics,
                week_number=item.week_number,
                page_reference=item.format_page_reference(),
                order_index=index,
                confidence=item.confidence,
                uncertainty_note=item.uncertainty_note,
            )
            for index, item in enumerate(topics)
        ]

        return ExtractedSyllabusPayload(
            detected_course_name=detected_course_name,
            topics=schema_topics,
            extraction_warnings=warnings,
        )

    def _fallback_plain_headings(
        self,
        raw_lines: list[str],
        detected_course_name: str | None,
    ) -> tuple[list[_WorkingTopic], bool]:
        """Extract conservative plain heading lines only when Pass 1 yielded zero topics."""
        candidates: list[_WorkingTopic] = []
        current_page: int | None = 1 if raw_lines else None
        in_ignored_section = False
        course_norm = (detected_course_name or "").casefold()

        for raw_line in raw_lines:
            line = _clean_space(raw_line)
            if not line:
                continue

            page_match = PAGE_MARKER_RE.match(line)
            if page_match:
                current_page = int(page_match.group(1))
                continue

            if IGNORE_SECTION_RE.match(line.rstrip(":")):
                in_ignored_section = True
                continue

            if RESUME_SECTION_RE.match(line.rstrip(":")):
                in_ignored_section = False
                continue

            if in_ignored_section or _is_noise_line(line) or _is_non_topical_event(line):
                continue

            if course_norm and line.casefold() == course_norm:
                continue

            bullet_match = BULLET_RE.match(line)
            if bullet_match:
                line = _clean_space(bullet_match.group(1))

            # Only consider concise non-sentence lines (4..90 chars, max 12 words).
            if not (4 <= len(line) <= 90) or len(line.split()) > 12 or line.endswith("."):
                continue

            line_clean, inline_week = _extract_trailing_week(line)
            comma_items = _split_delimited_items(line_clean)
            if comma_items and ":" not in line_clean:
                for sub_item in comma_items:
                    wt = _WorkingTopic(
                        unit_name=None,
                        chapter_name=None,
                        title=sub_item,
                        week_number=inline_week,
                        confidence="LOW",
                        uncertainty_note="Split from unnumbered plain text list; please verify.",
                    )
                    wt.touch_page(current_page)
                    candidates.append(wt)
            else:
                head, inline_subs = _split_title_and_inline_subtopics(line_clean)
                wt = _WorkingTopic(
                    unit_name=None,
                    chapter_name=None,
                    title=head,
                    subtopics=inline_subs,
                    week_number=inline_week,
                    confidence="LOW",
                    uncertainty_note="Detected without explicit unit/chapter/week headings; please verify.",
                )
                wt.touch_page(current_page)
                candidates.append(wt)

        return candidates, bool(candidates)
