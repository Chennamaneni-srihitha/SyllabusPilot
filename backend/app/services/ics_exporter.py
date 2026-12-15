from dataclasses import dataclass
from datetime import datetime, timezone
import re
from typing import Literal
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Fixed root namespace UUID for SyllabusPilot RFC 4122 v5 event UID derivation.
SYLLABUSPILOT_ROOT_NAMESPACE_UUID = uuid.UUID("8f2a9c4e-6b1d-4e3a-9c7b-2f5a1d8e4b6c")

# Strip ASCII C0/DEL control bytes other than newline (\n), which is escaped to \\n.
_UNSAFE_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


@dataclass(frozen=True)
class IcsSessionInput:
    """Serialized study session data needed to render an RFC 5545 VEVENT."""

    session_id: int
    user_id: int
    course_code: str
    course_title: str
    title: str
    status: str
    scheduled_start: datetime
    scheduled_end: datetime
    duration_minutes: int
    task_title: str | None = None
    notes: str | None = None
    created_at: datetime | None = None


@dataclass(frozen=True)
class IcsTaskInput:
    """Serialized academic deadline data needed to render an RFC 5545 VEVENT."""

    task_id: int
    user_id: int
    course_code: str
    course_title: str
    title: str
    task_type: str
    status: str
    due_date: datetime
    estimated_minutes: int
    weight_percent: float
    created_at: datetime | None = None


def _resolve_tz(timezone_name: str | None) -> tuple[str, ZoneInfo]:
    candidate = (timezone_name or "UTC").strip() or "UTC"
    try:
        return candidate, ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return "UTC", ZoneInfo("UTC")


def generate_event_uid(
    *,
    user_id: int,
    event_type: Literal["session", "task"],
    record_id: int,
    app_instance_id: str,
) -> str:
    """Generate a stable, globally unique UID scoped to deployment, user, type, and ID."""
    cleaned_instance = (app_instance_id or "").strip() or "syllabuspilot-local-default"
    instance_namespace = uuid.uuid5(
        SYLLABUSPILOT_ROOT_NAMESPACE_UUID, cleaned_instance
    )
    event_uuid = uuid.uuid5(
        instance_namespace, f"u{user_id}:{event_type}:{record_id}"
    )
    return f"sp-u{user_id}-{event_type}-{record_id}-{event_uuid.hex}"


def format_ics_utc(dt: datetime) -> str:
    """Format a timezone-aware datetime as an RFC 5545 UTC timestamp."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("format_ics_utc requires a timezone-aware datetime.")
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def escape_ics_text(value: str | None) -> str:
    """Escape RFC 5545 TEXT values and prevent embedded CRLF property injection."""
    if value is None:
        return ""
    text = value.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    text = _UNSAFE_CONTROL_RE.sub("", text)
    # Escape backslashes first, then delimiters and line breaks.
    text = text.replace("\\", "\\\\")
    text = text.replace(";", "\\;")
    text = text.replace(",", "\\,")
    text = text.replace("\n", "\\n")
    return text


def fold_ics_line(line: str, max_octets: int = 75) -> str:
    """Fold an iCalendar line at <= 75 UTF-8 octets without splitting characters."""
    if max_octets < 2:
        raise ValueError("max_octets must be at least 2.")

    sanitized = line.replace("\r", "").replace("\n", "")
    if len(sanitized.encode("utf-8")) <= max_octets:
        return sanitized

    segments: list[str] = []
    current_chars: list[str] = []
    current_bytes = 0
    limit = max_octets

    for ch in sanitized:
        ch_bytes = len(ch.encode("utf-8"))
        if ch_bytes > limit:
            raise ValueError("Single character exceeds maximum line octet budget.")
        if current_bytes + ch_bytes > limit:
            prefix = " " if segments else ""
            segments.append(prefix + "".join(current_chars))
            current_chars = [ch]
            current_bytes = ch_bytes
            # Continuation lines include 1 leading space byte.
            limit = max_octets - 1
        else:
            current_chars.append(ch)
            current_bytes += ch_bytes

    if current_chars:
        prefix = " " if segments else ""
        segments.append(prefix + "".join(current_chars))

    return "\r\n".join(segments)


def _format_local_window(
    start_dt: datetime, end_dt: datetime | None, tz: ZoneInfo, tz_label: str
) -> str:
    local_start = start_dt.astimezone(tz)
    if end_dt is None:
        return f"{local_start.strftime('%Y-%m-%d %H:%M')} ({tz_label})"
    local_end = end_dt.astimezone(tz)
    if local_start.date() == local_end.date():
        return (
            f"{local_start.strftime('%Y-%m-%d %H:%M')} - "
            f"{local_end.strftime('%H:%M')} ({tz_label})"
        )
    return (
        f"{local_start.strftime('%Y-%m-%d %H:%M')} - "
        f"{local_end.strftime('%Y-%m-%d %H:%M')} ({tz_label})"
    )


def _build_session_vevent(
    session: IcsSessionInput,
    *,
    dtstamp_utc: str,
    user_tz: ZoneInfo,
    tz_label: str,
    app_instance_id: str,
) -> list[str]:
    uid = generate_event_uid(
        user_id=session.user_id,
        event_type="session",
        record_id=session.session_id,
        app_instance_id=app_instance_id,
    )
    course_prefix = f"[{session.course_code}] " if session.course_code else ""
    status_prefix = "[Completed] " if session.status == "COMPLETED" else ""
    summary = f"{status_prefix}{course_prefix}{session.title}"

    desc_lines = [
        f"Course: {session.course_code} - {session.course_title}"
        if session.course_code or session.course_title
        else None,
        f"Status: {session.status}",
        f"Duration: {session.duration_minutes} minutes",
        f"Local Time: {_format_local_window(session.scheduled_start, session.scheduled_end, user_tz, tz_label)}",
        f"Task: {session.task_title}" if session.task_title else None,
        f"Notes: {session.notes}" if session.notes else None,
    ]
    description = "\n".join(line for line in desc_lines if line)
    categories = ",".join(
        escape_ics_text(part)
        for part in (session.course_code, session.status, "STUDY_SESSION")
        if part
    )

    return [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{dtstamp_utc}",
        f"DTSTART:{format_ics_utc(session.scheduled_start)}",
        f"DTEND:{format_ics_utc(session.scheduled_end)}",
        f"SUMMARY:{escape_ics_text(summary)}",
        f"DESCRIPTION:{escape_ics_text(description)}",
        f"CATEGORIES:{categories}",
        "STATUS:CONFIRMED",
        "END:VEVENT",
    ]


def _build_task_vevent(
    task: IcsTaskInput,
    *,
    dtstamp_utc: str,
    user_tz: ZoneInfo,
    tz_label: str,
    app_instance_id: str,
) -> list[str]:
    uid = generate_event_uid(
        user_id=task.user_id,
        event_type="task",
        record_id=task.task_id,
        app_instance_id=app_instance_id,
    )
    course_prefix = f" - {task.course_code}" if task.course_code else ""
    summary = f"[DUE{course_prefix}] {task.title} ({task.task_type})"

    desc_lines = [
        f"Course: {task.course_code} - {task.course_title}"
        if task.course_code or task.course_title
        else None,
        f"Type: {task.task_type}",
        f"Status: {task.status}",
        f"Due (Local): {_format_local_window(task.due_date, None, user_tz, tz_label)}",
        f"Estimated Study: {task.estimated_minutes} minutes",
        f"Grade Weight: {task.weight_percent:g}%",
    ]
    description = "\n".join(line for line in desc_lines if line)
    categories = ",".join(
        escape_ics_text(part)
        for part in (task.course_code, task.task_type, "DEADLINE")
        if part
    )

    # RFC 5545 Section 3.6.1: DATE-TIME VEVENT with DTSTART and no DTEND/DURATION
    # represents a zero-duration point-in-time deadline moment cleanly.
    return [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{dtstamp_utc}",
        f"DTSTART:{format_ics_utc(task.due_date)}",
        f"SUMMARY:{escape_ics_text(summary)}",
        f"DESCRIPTION:{escape_ics_text(description)}",
        f"CATEGORIES:{categories}",
        "STATUS:CONFIRMED",
        "END:VEVENT",
    ]


def build_calendar_ics(
    *,
    sessions: list[IcsSessionInput] | None = None,
    tasks: list[IcsTaskInput] | None = None,
    timezone_name: str = "UTC",
    app_instance_id: str = "syllabuspilot-local-default",
    generated_at_utc: datetime | None = None,
) -> str:
    """Serialize study sessions and task deadlines into an RFC 5545 VCALENDAR string."""
    tz_label, user_tz = _resolve_tz(timezone_name)
    stamp = format_ics_utc(generated_at_utc or datetime.now(timezone.utc))

    sortable_items: list[tuple[datetime, int, int, Literal["session", "task"], object]] = []
    for s in sessions or ():
        sortable_items.append(
            (
                s.scheduled_start.astimezone(timezone.utc),
                0,
                s.session_id,
                "session",
                s,
            )
        )
    for t in tasks or ():
        sortable_items.append(
            (
                t.due_date.astimezone(timezone.utc),
                1,
                t.task_id,
                "task",
                t,
            )
        )

    sortable_items.sort(key=lambda item: (item[0], item[1], item[2]))

    raw_lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//SyllabusPilot//Study Planner//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:SyllabusPilot Schedule",
    ]

    for _, _, _, kind, obj in sortable_items:
        if kind == "session":
            raw_lines.extend(
                _build_session_vevent(
                    obj,
                    dtstamp_utc=stamp,
                    user_tz=user_tz,
                    tz_label=tz_label,
                    app_instance_id=app_instance_id,
                )
            )
        else:
            raw_lines.extend(
                _build_task_vevent(
                    obj,
                    dtstamp_utc=stamp,
                    user_tz=user_tz,
                    tz_label=tz_label,
                    app_instance_id=app_instance_id,
                )
            )

    raw_lines.append("END:VCALENDAR")
    folded_lines = [fold_ics_line(line) for line in raw_lines]
    return "\r\n".join(folded_lines) + "\r\n"
