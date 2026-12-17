/**
 * Pure server-anchored shared study room timer utilities.
 *
 * Uses `performance.now()` monotonic elapsed deltas from the most recently
 * accepted server snapshot (`elapsed_seconds` at `server_now_utc`) so countdowns
 * stay synchronized across participants regardless of browser wall-clock skew.
 *
 * Reaching 00:00 never automatically calls `/timer` to complete a round.
 */

export const DEFAULT_ROOM_TIMER_MINUTES = 25;
export const MIN_ROOM_TIMER_MINUTES = 1;
export const MAX_ROOM_TIMER_MINUTES = 240;

export function readMonotonicMs(getNowMs = null) {
  if (typeof getNowMs === "function") {
    return Number(getNowMs());
  }
  if (
    typeof globalThis.performance !== "undefined" &&
    typeof globalThis.performance.now === "function"
  ) {
    return globalThis.performance.now();
  }
  return Date.now();
}

export function validateRoomTimerMinutes(rawValue) {
  const parsed = Number(rawValue);
  if (
    !Number.isInteger(parsed) ||
    parsed < MIN_ROOM_TIMER_MINUTES ||
    parsed > MAX_ROOM_TIMER_MINUTES
  ) {
    return {
      valid: false,
      minutes: DEFAULT_ROOM_TIMER_MINUTES,
      error: `Timer duration must be a whole number between ${MIN_ROOM_TIMER_MINUTES} and ${MAX_ROOM_TIMER_MINUTES} minutes.`,
    };
  }
  return {
    valid: true,
    minutes: parsed,
    error: null,
  };
}

export function createTimerAnchor(room, getNowMs = null) {
  const timer = room?.timer || {};
  const rawDuration = Number(timer.duration_seconds);
  const durationSeconds =
    Number.isFinite(rawDuration) && rawDuration >= 60
      ? Math.round(rawDuration)
      : DEFAULT_ROOM_TIMER_MINUTES * 60;

  const rawElapsed = Number(timer.elapsed_seconds);
  const baseElapsedSeconds = Number.isFinite(rawElapsed)
    ? Math.min(durationSeconds, Math.max(0, Math.floor(rawElapsed)))
    : 0;

  return {
    status: timer.status || "IDLE",
    isReadOnly: Boolean(room?.is_read_only),
    durationSeconds,
    baseElapsedSeconds,
    syncedAtMs: readMonotonicMs(getNowMs),
    stateVersion: Number(room?.state_version) || 0,
  };
}

export function computeSharedTimerSnapshot(anchor, getNowMs = null) {
  if (!anchor) {
    const defaultSeconds = DEFAULT_ROOM_TIMER_MINUTES * 60;
    return {
      status: "IDLE",
      isReadOnly: false,
      durationSeconds: defaultSeconds,
      elapsedSeconds: 0,
      remainingSeconds: defaultSeconds,
      progressPercent: 0,
      hasReachedZero: false,
    };
  }

  let extraSeconds = 0;
  if (anchor.status === "RUNNING" && !anchor.isReadOnly) {
    const nowMs = readMonotonicMs(getNowMs);
    extraSeconds = Math.max(0, Math.floor((nowMs - anchor.syncedAtMs) / 1000));
  }

  const elapsedSeconds = Math.min(
    anchor.durationSeconds,
    anchor.baseElapsedSeconds + extraSeconds
  );
  const remainingSeconds = Math.max(0, anchor.durationSeconds - elapsedSeconds);
  const progressPercent =
    anchor.durationSeconds > 0
      ? Math.min(100, Math.round((elapsedSeconds / anchor.durationSeconds) * 100))
      : 0;

  return {
    status: anchor.status,
    isReadOnly: anchor.isReadOnly,
    durationSeconds: anchor.durationSeconds,
    elapsedSeconds,
    remainingSeconds,
    progressPercent,
    hasReachedZero: remainingSeconds === 0 && anchor.status === "RUNNING",
  };
}

export function formatRoomTimerSeconds(totalSeconds) {
  const safe = Math.max(0, Math.floor(Number(totalSeconds) || 0));
  const hours = Math.floor(safe / 3600);
  const minutes = Math.floor((safe % 3600) / 60);
  const seconds = safe % 60;

  const mm = String(minutes).padStart(2, "0");
  const ss = String(seconds).padStart(2, "0");
  if (hours > 0) {
    return `${String(hours).padStart(2, "0")}:${mm}:${ss}`;
  }
  return `${mm}:${ss}`;
}
