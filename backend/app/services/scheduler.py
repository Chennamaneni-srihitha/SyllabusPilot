from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
import math
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MIN_BLOCK_MINUTES = 15
INTERLEAVE_SCORE_TOLERANCE = 15.0

TYPE_WEIGHT: dict[str, float] = {
    "EXAM": 25.0,
    "PROJECT": 18.0,
    "ASSIGNMENT": 12.0,
    "QUIZ": 8.0,
    "READING": 4.0,
}

TIMEZONE_ALIASES: dict[str, str] = {
    "Asia/Calcutta": "Asia/Kolkata",
}


class NoValidUtcCandidateError(ValueError):
    """Raised when no valid UTC instant for a local time satisfies min_utc."""


@dataclass(frozen=True)
class LocalTimeResolution:
    status: Literal["normal", "ambiguous", "nonexistent"]
    candidates_utc: tuple[datetime, ...]


@dataclass(frozen=True)
class DaySegment:
    local_date: date
    segment_start_utc: datetime
    segment_end_utc: datetime
    start_local_iso: str
    end_local_iso: str
    start_fold: int
    end_fold: int
    start_label: str
    end_label: str
    duration_minutes: int
    is_continuation: bool
    continues_next_day: bool


@dataclass(frozen=True)
class SchedulerTaskInput:
    task_id: int
    course_id: int
    course_code: str
    course_title: str
    course_color_hex: str
    course_difficulty: int
    title: str
    task_type: str
    due_date: datetime
    estimated_minutes: int
    weight_percent: float
    difficulty_override: int | None
    status: str

    @property
    def effective_difficulty(self) -> int:
        return (
            self.difficulty_override
            if self.difficulty_override is not None
            else self.course_difficulty
        )


@dataclass(frozen=True)
class PreservedSessionInput:
    session_id: int
    course_id: int
    task_id: int | None
    scheduled_start: datetime
    scheduled_end: datetime
    duration_minutes: int
    status: str


@dataclass(frozen=True)
class PlannedBlock:
    course_id: int
    course_code: str
    course_title: str
    course_color_hex: str
    task_id: int
    title: str
    scheduled_date: date
    scheduled_timezone: str
    scheduled_start: datetime
    scheduled_end: datetime
    duration_minutes: int
    status: str = "PLANNED"


@dataclass(frozen=True)
class ScheduleWarning:
    warning_type: Literal["OVERLOAD", "OVERDUE", "BUFFER_RELAXED"]
    task_id: int
    task_title: str
    course_code: str
    due_date: datetime
    shortfall_minutes: int
    message: str


@dataclass(frozen=True)
class UnscheduledTaskSummary:
    task_id: int
    task_title: str
    course_code: str
    due_date: datetime
    unscheduled_minutes: int
    is_overdue: bool


@dataclass(frozen=True)
class ScheduleResult:
    planned_blocks: list[PlannedBlock]
    warnings: list[ScheduleWarning]
    unscheduled_tasks: list[UnscheduledTaskSummary]
    total_planned_minutes: int
    total_sessions_created: int
    horizon_start_date: date
    horizon_end_date: date
    timezone_name: str


@dataclass
class _TaskWorkState:
    task: SchedulerTaskInput
    remaining_minutes: int
    actual_deadline_utc: datetime
    local_deadline_date: date
    preferred_target_utc: datetime
    is_overdue: bool
    had_buffer_relaxed: bool = False


@dataclass
class _DayBudgetState:
    local_date: date
    midnight_start_utc: datetime
    midnight_end_utc: datetime
    daily_limit: int
    remaining_budget: int
    cursor_utc: datetime
    occupied_intervals: list[tuple[datetime, datetime]] = field(default_factory=list)
    last_course_id: int | None = None


def resolve_user_timezone(timezone_name: str) -> tuple[str, ZoneInfo]:
    """Normalize aliases and return a validated (canonical_name, ZoneInfo)."""
    cleaned = (timezone_name or "").strip() or "UTC"
    canonical = TIMEZONE_ALIASES.get(cleaned, cleaned)
    try:
        return canonical, ZoneInfo(canonical)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return "UTC", ZoneInfo("UTC")


def resolve_local_time(
    local_date: date,
    local_time: time,
    user_tz: ZoneInfo,
) -> LocalTimeResolution:
    """Resolve a local wall-clock date/time into exact valid UTC candidates.

    Distinguishes normal, ambiguous (fall-back fold=0/1), and nonexistent
    (spring-forward gap) local times. For nonexistent times, finds the exact
    first valid post-gap UTC instant via binary search in integer seconds.
    """
    naive = datetime.combine(local_date, local_time)
    dt0 = naive.replace(tzinfo=user_tz, fold=0)
    utc0 = dt0.astimezone(timezone.utc)
    rt0 = utc0.astimezone(user_tz)

    dt1 = naive.replace(tzinfo=user_tz, fold=1)
    utc1 = dt1.astimezone(timezone.utc)
    rt1 = utc1.astimezone(user_tz)

    if rt0.replace(tzinfo=None) != naive:
        lo_ts = int(min(utc0, utc1).timestamp())
        hi_ts = int(max(utc0, utc1).timestamp())
        post_offset = utc0.astimezone(user_tz).utcoffset()

        while lo_ts < hi_ts:
            mid = (lo_ts + hi_ts) // 2
            mid_offset = (
                datetime.fromtimestamp(mid, tz=timezone.utc)
                .astimezone(user_tz)
                .utcoffset()
            )
            if mid_offset == post_offset:
                hi_ts = mid
            else:
                lo_ts = mid + 1

        gap_end_utc = datetime.fromtimestamp(hi_ts, tz=timezone.utc)
        return LocalTimeResolution(
            status="nonexistent",
            candidates_utc=(gap_end_utc,),
        )

    if rt1.replace(tzinfo=None) == naive and utc0 != utc1:
        ordered = tuple(sorted((utc0, utc1)))
        return LocalTimeResolution(status="ambiguous", candidates_utc=ordered)

    return LocalTimeResolution(status="normal", candidates_utc=(utc0,))


def local_to_utc_safe(
    local_date: date,
    local_time: time,
    user_tz: ZoneInfo,
    min_utc: datetime | None = None,
) -> datetime:
    """Convert a local wall-clock time to UTC without mutating the requested local time.

    When `min_utc` is provided, selects the earliest valid candidate >= `min_utc`.
    Raises `NoValidUtcCandidateError` if no candidate satisfies `min_utc`.
    """
    resolution = resolve_local_time(local_date, local_time, user_tz)
    if min_utc is None:
        return resolution.candidates_utc[0]

    min_utc_norm = min_utc.astimezone(timezone.utc)
    for candidate in resolution.candidates_utc:
        if candidate >= min_utc_norm:
            return candidate

    raise NoValidUtcCandidateError(
        f"No valid UTC instant for {local_date} {local_time} at or after {min_utc_norm.isoformat()}."
    )


def ceil_to_15_min_utc(dt_utc: datetime) -> datetime:
    """Round a UTC datetime up to the next 15-minute boundary (or keep if exact)."""
    dt_norm = dt_utc.astimezone(timezone.utc)
    epoch_seconds = int(math.ceil(dt_norm.timestamp()))
    step = 15 * 60
    rounded_seconds = ((epoch_seconds + step - 1) // step) * step
    return datetime.fromtimestamp(rounded_seconds, tz=timezone.utc)


def compute_day_segments(
    start_utc: datetime,
    end_utc: datetime,
    user_tz: ZoneInfo,
) -> list[DaySegment]:
    """Split a UTC session interval into per-local-day segments with exact UTC bounds."""
    s_utc = start_utc.astimezone(timezone.utc)
    e_utc = end_utc.astimezone(timezone.utc)
    if e_utc <= s_utc:
        return []

    segments: list[DaySegment] = []
    cur_date = s_utc.astimezone(user_tz).date()

    while True:
        day_start_utc = local_to_utc_safe(cur_date, time(0, 0), user_tz)
        day_end_utc = local_to_utc_safe(cur_date + timedelta(days=1), time(0, 0), user_tz)

        seg_start = max(s_utc, day_start_utc)
        seg_end = min(e_utc, day_end_utc)

        if seg_end > seg_start:
            seg_start_local = seg_start.astimezone(user_tz)
            seg_end_local = seg_end.astimezone(user_tz)
            seg_minutes = int(round((seg_end - seg_start).total_seconds() / 60))
            end_label = "24:00" if seg_end == day_end_utc else seg_end_local.strftime("%H:%M")

            segments.append(
                DaySegment(
                    local_date=cur_date,
                    segment_start_utc=seg_start,
                    segment_end_utc=seg_end,
                    start_local_iso=seg_start_local.isoformat(),
                    end_local_iso=seg_end_local.isoformat(),
                    start_fold=seg_start_local.fold,
                    end_fold=seg_end_local.fold,
                    start_label=seg_start_local.strftime("%H:%M"),
                    end_label=end_label,
                    duration_minutes=seg_minutes,
                    is_continuation=seg_start > s_utc,
                    continues_next_day=seg_end < e_utc,
                )
            )

        if e_utc <= day_end_utc:
            break
        cur_date = cur_date + timedelta(days=1)

    return segments


def _compute_priority_score(
    state: _TaskWorkState,
    current_day: date,
) -> float:
    """Compute deterministic priority score anchored to actual_deadline_utc."""
    if state.is_overdue:
        urgency = 120.0
    else:
        days_left = max(0, (state.local_deadline_date - current_day).days)
        urgency = 150.0 if days_left == 0 else 100.0 / (days_left + 1.0)

    type_bonus = TYPE_WEIGHT.get(state.task.task_type, 10.0)
    importance_bonus = state.task.weight_percent * 0.6
    difficulty_bonus = state.task.effective_difficulty * 4.0
    return urgency + type_bonus + importance_bonus + difficulty_bonus


def _find_available_slot(
    start_cursor_utc: datetime,
    hard_cap_utc: datetime,
    occupied_intervals: list[tuple[datetime, datetime]],
    break_minutes: int,
    min_needed_minutes: int,
) -> tuple[datetime, int] | None:
    """Find the earliest conflict-free UTC start and contiguous available minutes."""
    candidate = start_cursor_utc
    sorted_occupied = sorted(occupied_intervals, key=lambda pair: (pair[0], pair[1]))
    break_delta = timedelta(minutes=break_minutes)

    while candidate < hard_cap_utc:
        jumped = False
        next_wall = hard_cap_utc

        for occ_start, occ_end in sorted_occupied:
            occ_clear = occ_end + break_delta
            if occ_start <= candidate < occ_clear:
                candidate = occ_clear
                jumped = True
                break
            if occ_start > candidate:
                next_wall = min(next_wall, occ_start)
                break

        if jumped:
            continue

        gap_minutes = int((next_wall - candidate).total_seconds() // 60)
        if gap_minutes >= min_needed_minutes:
            return candidate, gap_minutes

        if next_wall < hard_cap_utc:
            # Jump past the blocking occupied interval and keep scanning.
            for occ_start, occ_end in sorted_occupied:
                if occ_start == next_wall:
                    candidate = max(candidate, occ_end + break_delta)
                    jumped = True
                    break
            if jumped:
                continue

        return None

    return None


def _select_task_with_interleaving(
    ranked_candidates: list[tuple[float, _TaskWorkState, datetime, int]],
    last_course_id: int | None,
    day_midnight_end_utc: datetime,
) -> tuple[float, _TaskWorkState, datetime, int]:
    """Select highest-priority task while honoring bounded course interleaving."""
    top_entry = ranked_candidates[0]
    top_score, top_state, _, _ = top_entry

    if last_course_id is None or top_state.task.course_id != last_course_id:
        return top_entry

    if top_state.is_overdue:
        return top_entry

    top_within_24h = (
        top_state.actual_deadline_utc - day_midnight_end_utc <= timedelta(hours=24)
    )

    for entry in ranked_candidates[1:]:
        alt_score, alt_state, _, _ = entry
        if alt_state.task.course_id == last_course_id:
            continue

        alt_within_24h = (
            alt_state.actual_deadline_utc - day_midnight_end_utc <= timedelta(hours=24)
        )
        if top_within_24h and not alt_within_24h:
            continue

        if top_score - alt_score <= INTERLEAVE_SCORE_TOLERANCE:
            return entry

    return top_entry


def _choose_block_minutes(
    remaining_task_minutes: int,
    default_session_minutes: int,
    remaining_daily_budget: int,
    available_gap_minutes: int,
) -> int:
    block = min(
        default_session_minutes,
        remaining_task_minutes,
        remaining_daily_budget,
        available_gap_minutes,
    )
    leftover = remaining_task_minutes - block
    if (
        1 <= leftover < MIN_BLOCK_MINUTES
        and remaining_daily_budget >= remaining_task_minutes
        and available_gap_minutes >= remaining_task_minutes
        and remaining_task_minutes <= default_session_minutes + (MIN_BLOCK_MINUTES - 1)
    ):
        block = remaining_task_minutes
    return block


def generate_schedule(
    *,
    reference_now_utc: datetime,
    timezone_name: str,
    weekday_max_minutes: int,
    weekend_max_minutes: int,
    default_session_minutes: int,
    tasks: list[SchedulerTaskInput],
    preserved_sessions: list[PreservedSessionInput],
    horizon_days: int = 21,
    break_minutes: int = 10,
    weekday_start_hour: int = 18,
    weekend_start_hour: int = 10,
) -> ScheduleResult:
    """Deterministically build study blocks across `horizon_days` without DB access."""
    canonical_tz, user_tz = resolve_user_timezone(timezone_name)
    now_utc = reference_now_utc.astimezone(timezone.utc)
    now_local = now_utc.astimezone(user_tz)
    today_local = now_local.date()
    end_date = today_local + timedelta(days=horizon_days - 1)

    completed_by_task: dict[int, int] = {}
    completed_sessions: list[PreservedSessionInput] = []
    in_progress_planned_sessions: list[PreservedSessionInput] = []
    for session in preserved_sessions:
        if session.status == "COMPLETED":
            completed_sessions.append(session)
            if session.task_id is not None:
                completed_by_task[session.task_id] = (
                    completed_by_task.get(session.task_id, 0) + session.duration_minutes
                )
        elif session.status == "PLANNED":
            s_start = session.scheduled_start.astimezone(timezone.utc)
            s_end = session.scheduled_end.astimezone(timezone.utc)
            if s_start < now_utc < s_end:
                in_progress_planned_sessions.append(session)
        # Finished past PLANNED, MISSED, and SKIPPED sessions neither consume daily
        # limits nor reserve future clock intervals.

    day_states: list[_DayBudgetState] = []
    for offset in range(horizon_days):
        d = today_local + timedelta(days=offset)
        midnight_start = local_to_utc_safe(d, time(0, 0), user_tz)
        midnight_end = local_to_utc_safe(d + timedelta(days=1), time(0, 0), user_tz)
        daily_limit = weekend_max_minutes if d.weekday() >= 5 else weekday_max_minutes

        deducted_minutes = 0
        occupied: list[tuple[datetime, datetime]] = []
        latest_completed_end: datetime | None = None
        latest_completed_course: int | None = None

        for comp in completed_sessions:
            c_start = comp.scheduled_start.astimezone(timezone.utc)
            c_end = comp.scheduled_end.astimezone(timezone.utc)
            overlap_start = max(c_start, midnight_start)
            overlap_end = min(c_end, midnight_end)
            if overlap_end > overlap_start:
                overlap_mins = int(
                    round((overlap_end - overlap_start).total_seconds() / 60)
                )
                deducted_minutes += overlap_mins
                occupied.append((overlap_start, overlap_end))
                if latest_completed_end is None or overlap_end > latest_completed_end:
                    latest_completed_end = overlap_end
                    latest_completed_course = comp.course_id

        for running in in_progress_planned_sessions:
            r_start = running.scheduled_start.astimezone(timezone.utc)
            r_end = running.scheduled_end.astimezone(timezone.utc)
            overlap_start = max(r_start, midnight_start)
            overlap_end = min(r_end, midnight_end)
            if overlap_end > overlap_start:
                occupied.append((overlap_start, overlap_end))

        pref_hour = weekend_start_hour if d.weekday() >= 5 else weekday_start_hour
        pref_start_utc = local_to_utc_safe(d, time(pref_hour, 0), user_tz)
        cursor_utc = (
            max(pref_start_utc, ceil_to_15_min_utc(now_utc))
            if d == today_local
            else pref_start_utc
        )

        day_states.append(
            _DayBudgetState(
                local_date=d,
                midnight_start_utc=midnight_start,
                midnight_end_utc=midnight_end,
                daily_limit=daily_limit,
                remaining_budget=max(0, daily_limit - deducted_minutes),
                cursor_utc=cursor_utc,
                occupied_intervals=occupied,
                last_course_id=latest_completed_course,
            )
        )

    work_states: list[_TaskWorkState] = []
    for task in tasks:
        if task.status == "COMPLETED":
            continue
        already_done = completed_by_task.get(task.task_id, 0)
        remaining = max(0, task.estimated_minutes - already_done)
        if remaining == 0:
            continue

        actual_deadline = task.due_date.astimezone(timezone.utc)
        local_deadline_date = actual_deadline.astimezone(user_tz).date()
        is_overdue = actual_deadline <= now_utc

        if task.task_type == "EXAM" and not is_overdue:
            # Soft 1-day exam prep buffer: end of the calendar day prior to the exam.
            buffer_midnight_utc = local_to_utc_safe(
                local_deadline_date, time(0, 0), user_tz
            )
            if buffer_midnight_utc > now_utc:
                preferred_target = min(actual_deadline, buffer_midnight_utc)
            else:
                preferred_target = actual_deadline
        else:
            preferred_target = actual_deadline

        work_states.append(
            _TaskWorkState(
                task=task,
                remaining_minutes=remaining,
                actual_deadline_utc=actual_deadline,
                local_deadline_date=local_deadline_date,
                preferred_target_utc=preferred_target,
                is_overdue=is_overdue,
            )
        )

    planned_blocks: list[PlannedBlock] = []

    def _allocate_pass(pass_number: int) -> None:
        for day_state in day_states:
            while day_state.remaining_budget >= 1:
                candidates: list[tuple[float, _TaskWorkState, datetime, int]] = []

                for state in work_states:
                    if state.remaining_minutes <= 0:
                        continue

                    if pass_number == 1:
                        cutoff_utc = (
                            day_state.midnight_end_utc
                            if state.is_overdue
                            else min(day_state.midnight_end_utc, state.preferred_target_utc)
                        )
                    else:
                        if state.task.task_type != "EXAM" or state.is_overdue:
                            continue
                        if state.preferred_target_utc >= state.actual_deadline_utc:
                            continue
                        cutoff_utc = min(
                            day_state.midnight_end_utc, state.actual_deadline_utc
                        )

                    min_needed = min(MIN_BLOCK_MINUTES, state.remaining_minutes)
                    if day_state.remaining_budget < min_needed:
                        continue

                    slot = _find_available_slot(
                        start_cursor_utc=day_state.cursor_utc,
                        hard_cap_utc=cutoff_utc,
                        occupied_intervals=day_state.occupied_intervals,
                        break_minutes=break_minutes,
                        min_needed_minutes=min_needed,
                    )
                    if slot is None:
                        continue

                    slot_start, gap_minutes = slot
                    score = _compute_priority_score(state, day_state.local_date)
                    candidates.append((score, state, slot_start, gap_minutes))

                if not candidates:
                    break

                if pass_number == 1:
                    candidates.sort(
                        key=lambda item: (
                            -item[0],
                            item[1].actual_deadline_utc,
                            item[1].task.task_id,
                        )
                    )
                else:
                    candidates.sort(
                        key=lambda item: (
                            item[1].actual_deadline_utc,
                            -item[0],
                            item[1].task.task_id,
                        )
                    )

                _, chosen_state, slot_start, gap_minutes = _select_task_with_interleaving(
                    candidates,
                    day_state.last_course_id,
                    day_state.midnight_end_utc,
                )

                block_minutes = _choose_block_minutes(
                    remaining_task_minutes=chosen_state.remaining_minutes,
                    default_session_minutes=default_session_minutes,
                    remaining_daily_budget=day_state.remaining_budget,
                    available_gap_minutes=gap_minutes,
                )
                if block_minutes <= 0:
                    break

                slot_end = slot_start + timedelta(minutes=block_minutes)
                if pass_number == 2:
                    chosen_state.had_buffer_relaxed = True

                planned_blocks.append(
                    PlannedBlock(
                        course_id=chosen_state.task.course_id,
                        course_code=chosen_state.task.course_code,
                        course_title=chosen_state.task.course_title,
                        course_color_hex=chosen_state.task.course_color_hex,
                        task_id=chosen_state.task.task_id,
                        title=f"{chosen_state.task.course_code}: {chosen_state.task.title}",
                        scheduled_date=slot_start.astimezone(user_tz).date(),
                        scheduled_timezone=canonical_tz,
                        scheduled_start=slot_start,
                        scheduled_end=slot_end,
                        duration_minutes=block_minutes,
                        status="PLANNED",
                    )
                )

                chosen_state.remaining_minutes -= block_minutes
                day_state.remaining_budget -= block_minutes
                day_state.occupied_intervals.append((slot_start, slot_end))
                day_state.last_course_id = chosen_state.task.course_id
                day_state.cursor_utc = max(
                    day_state.cursor_utc,
                    slot_end + timedelta(minutes=break_minutes),
                )

    # Pass 1: Buffer-preferred priority allocation.
    _allocate_pass(1)
    # Pass 2: Relax soft 1-day exam buffer into leftover pre-deadline capacity only.
    _allocate_pass(2)

    planned_blocks.sort(key=lambda block: (block.scheduled_start, block.task_id))

    warnings: list[ScheduleWarning] = []
    unscheduled_tasks: list[UnscheduledTaskSummary] = []

    for state in sorted(
        work_states, key=lambda s: (s.actual_deadline_utc, s.task.task_id)
    ):
        if state.had_buffer_relaxed:
            warnings.append(
                ScheduleWarning(
                    warning_type="BUFFER_RELAXED",
                    task_id=state.task.task_id,
                    task_title=state.task.title,
                    course_code=state.task.course_code,
                    due_date=state.actual_deadline_utc,
                    shortfall_minutes=0,
                    message=(
                        f"Exam prep buffer relaxed for {state.task.course_code}: "
                        f"{state.task.title}; some study time was placed on exam day "
                        f"before the deadline."
                    ),
                )
            )

        if state.is_overdue:
            warnings.append(
                ScheduleWarning(
                    warning_type="OVERDUE",
                    task_id=state.task.task_id,
                    task_title=state.task.title,
                    course_code=state.task.course_code,
                    due_date=state.actual_deadline_utc,
                    shortfall_minutes=state.remaining_minutes,
                    message=(
                        f"{state.task.course_code}: {state.task.title} is past due "
                        f"and scheduled for immediate catch-up."
                    ),
                )
            )

        if state.remaining_minutes > 0:
            unscheduled_tasks.append(
                UnscheduledTaskSummary(
                    task_id=state.task.task_id,
                    task_title=state.task.title,
                    course_code=state.task.course_code,
                    due_date=state.actual_deadline_utc,
                    unscheduled_minutes=state.remaining_minutes,
                    is_overdue=state.is_overdue,
                )
            )
            warnings.append(
                ScheduleWarning(
                    warning_type="OVERLOAD",
                    task_id=state.task.task_id,
                    task_title=state.task.title,
                    course_code=state.task.course_code,
                    due_date=state.actual_deadline_utc,
                    shortfall_minutes=state.remaining_minutes,
                    message=(
                        f"Insufficient available time before deadline for "
                        f"{state.task.course_code}: {state.task.title} "
                        f"({state.remaining_minutes} min unscheduled). Consider "
                        f"increasing your daily study limit or adjusting estimates."
                    ),
                )
            )

    total_planned = sum(block.duration_minutes for block in planned_blocks)
    return ScheduleResult(
        planned_blocks=planned_blocks,
        warnings=warnings,
        unscheduled_tasks=unscheduled_tasks,
        total_planned_minutes=total_planned,
        total_sessions_created=len(planned_blocks),
        horizon_start_date=today_local,
        horizon_end_date=end_date,
        timezone_name=canonical_tz,
    )
