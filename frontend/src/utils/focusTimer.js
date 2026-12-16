/**
 * Pure countdown focus timer state machine and clock-safety helpers.
 *
 * Clock behavior documented by design:
 * 1. Background-tab throttling: Browsers throttle `setInterval` timers when a tab
 *    is inactive. Because elapsed time is always computed from start-segment anchor
 *    timestamps (`accumulated + (now - startedAt)`), never by counting interval ticks,
 *    resuming tab visibility (`visibilitychange`) or receiving delayed ticks immediately
 *    catches up accurately.
 * 2. System clock adjustments (NTP / manual clock changes): `Date.now()` returns wall
 *    clock time and can jump forward or backward. `performance.now()` provides a
 *    monotonic high-resolution clock relative to the page origin, so active countdown
 *    elapsed time ignores NTP/manual wall jumps.
 * 3. Laptop sleep / hibernation vs. wall-clock jumps: Depending on OS and browser,
 *    `performance.now()` may pause or lag while a device sleeps whereas `Date.now()`
 *    advances. Whenever wall-clock delta diverges from monotonic delta beyond
 *    `CLOCK_DRIFT_TOLERANCE_MS`, `computeTimerSnapshot()` preserves deterministic
 *    monotonic elapsed time AND surfaces `clockAnomaly` so the UI never silently
 *    reports uncertain elapsed time without warning the user.
 * 4. Explicit completion invariant: Reaching `00:00` never automatically calls the API
 *    or marks a `StudySession` as `COMPLETED`. Completion always requires explicit user
 *    action on a currently valid `PLANNED` session.
 */

export const DEFAULT_CUSTOM_MINUTES = 25;
export const MIN_CUSTOM_MINUTES = 1;
export const MAX_CUSTOM_MINUTES = 480;
export const CLOCK_DRIFT_TOLERANCE_MS = 5000;
export const MAX_SESSION_NOTES_LENGTH = 2000;

function defaultGetMonotonicMs() {
  if (
    typeof globalThis.performance !== "undefined" &&
    typeof globalThis.performance.now === "function"
  ) {
    return globalThis.performance.now();
  }
  return null;
}

function defaultGetWallMs() {
  return Date.now();
}

export function readClocks(clocks = {}) {
  const getWallMs =
    typeof clocks.getWallMs === "function" ? clocks.getWallMs : defaultGetWallMs;
  const wallMs = Number(getWallMs());

  const getMonotonicMs =
    typeof clocks.getMonotonicMs === "function"
      ? clocks.getMonotonicMs
      : defaultGetMonotonicMs;
  const rawMonotonic = getMonotonicMs();

  if (typeof rawMonotonic === "number" && Number.isFinite(rawMonotonic)) {
    return {
      monotonicMs: rawMonotonic,
      wallMs,
      clockSource: "monotonic",
    };
  }

  return {
    monotonicMs: wallMs,
    wallMs,
    clockSource: "wall-fallback",
  };
}

export function normalizeCustomMinutes(value) {
  const parsed = Number(value);
  if (!Number.isInteger(parsed)) {
    return {
      valid: false,
      minutes: DEFAULT_CUSTOM_MINUTES,
      error: `Duration must be a whole number between ${MIN_CUSTOM_MINUTES} and ${MAX_CUSTOM_MINUTES} minutes.`,
    };
  }
  if (parsed < MIN_CUSTOM_MINUTES || parsed > MAX_CUSTOM_MINUTES) {
    return {
      valid: false,
      minutes: DEFAULT_CUSTOM_MINUTES,
      error: `Duration must be between ${MIN_CUSTOM_MINUTES} and ${MAX_CUSTOM_MINUTES} minutes.`,
    };
  }
  return {
    valid: true,
    minutes: parsed,
    error: null,
  };
}

function getSessionDurationMinutes(session) {
  if (!session || typeof session !== "object") {
    return undefined;
  }
  return session.duration_minutes ?? session.planned_minutes;
}

function normalizeSessionTargetMinutes(plannedMinutes) {
  const parsed = Number(plannedMinutes);
  if (Number.isFinite(parsed) && parsed >= MIN_CUSTOM_MINUTES) {
    return Math.min(MAX_CUSTOM_MINUTES, Math.round(parsed));
  }
  return DEFAULT_CUSTOM_MINUTES;
}

export function canCompleteSessionWithTimer(session) {
  if (!session || typeof session !== "object") {
    return false;
  }
  const id = Number(session.id);
  return Number.isInteger(id) && id > 0 && session.status === "PLANNED";
}

function detectSegmentClockAnomaly(monotonicDeltaMs, wallDeltaMs) {
  const skewMs = wallDeltaMs - monotonicDeltaMs;
  if (Math.abs(skewMs) <= CLOCK_DRIFT_TOLERANCE_MS) {
    return null;
  }

  if (skewMs < -CLOCK_DRIFT_TOLERANCE_MS) {
    return {
      kind: "BACKWARD_WALL_CLOCK_JUMP",
      skewMs,
      monotonicDeltaMs,
      wallDeltaMs,
      message:
        "System wall clock jumped backward while the timer was active. Countdown used monotonic time; verify your session time before completing.",
    };
  }

  return {
    kind: "SLEEP_OR_FORWARD_CLOCK_JUMP",
    skewMs,
    monotonicDeltaMs,
    wallDeltaMs,
    message:
      "Device sleep or a forward system clock jump was detected. Monotonic timer elapsed time may differ from wall-clock time; verify before completing.",
  };
}

function computeActiveSegmentDeltas(state, clocks) {
  if (state.status !== "running" || state.startedAtMonotonicMs === null) {
    return {
      monotonicDeltaMs: 0,
      wallDeltaMs: 0,
      clockSource: state.clockSource || "monotonic",
      anomaly: null,
    };
  }

  const now = readClocks(clocks);
  const monotonicDeltaMs = Math.max(0, now.monotonicMs - state.startedAtMonotonicMs);
  const wallDeltaMs =
    state.startedAtWallMs !== null ? now.wallMs - state.startedAtWallMs : monotonicDeltaMs;
  const anomaly =
    now.clockSource === "monotonic" && state.clockSource === "monotonic"
      ? detectSegmentClockAnomaly(monotonicDeltaMs, wallDeltaMs)
      : null;

  return {
    monotonicDeltaMs,
    wallDeltaMs,
    clockSource: now.clockSource,
    anomaly,
  };
}

export function createInitialTimerState({
  customMinutes = DEFAULT_CUSTOM_MINUTES,
  selectedSession = null,
} = {}) {
  const normalizedCustom = normalizeCustomMinutes(customMinutes);
  const safeCustom = normalizedCustom.valid
    ? normalizedCustom.minutes
    : DEFAULT_CUSTOM_MINUTES;

  const hasValidSession = canCompleteSessionWithTimer(selectedSession);

  return {
    status: "idle",
    selectedSessionId: hasValidSession ? Number(selectedSession.id) : null,
    targetMinutes: hasValidSession
      ? normalizeSessionTargetMinutes(getSessionDurationMinutes(selectedSession))
      : safeCustom,
    customMinutes: safeCustom,
    accumulatedElapsedMs: 0,
    accumulatedWallElapsedMs: 0,
    startedAtMonotonicMs: null,
    startedAtWallMs: null,
    clockSource: "monotonic",
    persistedClockAnomaly: null,
    notesDraft: "",
    notesDirty: false,
    reconcileNotice: null,
  };
}

export function startTimer(state, clocks = {}) {
  if (state.status === "running") {
    return state;
  }
  const now = readClocks(clocks);
  return {
    ...state,
    status: "running",
    startedAtMonotonicMs: now.monotonicMs,
    startedAtWallMs: now.wallMs,
    clockSource: now.clockSource,
    reconcileNotice: null,
  };
}

export function resumeTimer(state, clocks = {}) {
  if (state.status !== "paused") {
    return state;
  }
  return startTimer(state, clocks);
}

export function pauseTimer(state, clocks = {}) {
  if (state.status !== "running") {
    return state;
  }
  const targetMs = state.targetMinutes * 60 * 1000;
  const segment = computeActiveSegmentDeltas(state, clocks);
  const cappedElapsedMs = Math.min(
    targetMs,
    state.accumulatedElapsedMs + segment.monotonicDeltaMs
  );
  return {
    ...state,
    status: "paused",
    accumulatedElapsedMs: cappedElapsedMs,
    accumulatedWallElapsedMs: state.accumulatedWallElapsedMs + segment.wallDeltaMs,
    startedAtMonotonicMs: null,
    startedAtWallMs: null,
    clockSource: segment.clockSource,
    persistedClockAnomaly: segment.anomaly || state.persistedClockAnomaly,
  };
}

export function resetTimer(state) {
  return {
    ...state,
    status: "idle",
    accumulatedElapsedMs: 0,
    accumulatedWallElapsedMs: 0,
    startedAtMonotonicMs: null,
    startedAtWallMs: null,
    persistedClockAnomaly: null,
    reconcileNotice: null,
  };
}

export function selectTimerSession(state, session) {
  if (session === null || session === undefined) {
    return {
      ...state,
      status: "idle",
      selectedSessionId: null,
      targetMinutes: state.customMinutes,
      accumulatedElapsedMs: 0,
      accumulatedWallElapsedMs: 0,
      startedAtMonotonicMs: null,
      startedAtWallMs: null,
      persistedClockAnomaly: null,
      notesDraft: "",
      notesDirty: false,
      reconcileNotice: null,
    };
  }

  if (!canCompleteSessionWithTimer(session)) {
    return {
      ...state,
      reconcileNotice:
        "Only PLANNED study sessions can be focused and completed using the timer.",
    };
  }

  return {
    ...state,
    status: "idle",
    selectedSessionId: Number(session.id),
    targetMinutes: normalizeSessionTargetMinutes(getSessionDurationMinutes(session)),
    accumulatedElapsedMs: 0,
    accumulatedWallElapsedMs: 0,
    startedAtMonotonicMs: null,
    startedAtWallMs: null,
    persistedClockAnomaly: null,
    notesDraft: "",
    notesDirty: false,
    reconcileNotice: null,
  };
}

export function setStandaloneDuration(state, minutesInput) {
  const normalized = normalizeCustomMinutes(minutesInput);
  if (!normalized.valid) {
    return {
      state,
      error: normalized.error,
    };
  }

  return {
    state: {
      ...state,
      status: "idle",
      selectedSessionId: null,
      customMinutes: normalized.minutes,
      targetMinutes: normalized.minutes,
      accumulatedElapsedMs: 0,
      accumulatedWallElapsedMs: 0,
      startedAtMonotonicMs: null,
      startedAtWallMs: null,
      persistedClockAnomaly: null,
      reconcileNotice: null,
    },
    error: null,
  };
}

export function updateTimerNotesDraft(state, notesValue) {
  return {
    ...state,
    notesDraft: typeof notesValue === "string" ? notesValue : "",
    notesDirty: true,
  };
}

export function reconcileTimerWithSessions(state, sessions) {
  if (state.selectedSessionId === null) {
    return state;
  }

  const list = Array.isArray(sessions) ? sessions : [];
  const matched = list.find(
    (item) => Number(item?.id) === Number(state.selectedSessionId)
  );

  if (!matched) {
    return {
      ...state,
      status: "idle",
      selectedSessionId: null,
      targetMinutes: state.customMinutes,
      accumulatedElapsedMs: 0,
      accumulatedWallElapsedMs: 0,
      startedAtMonotonicMs: null,
      startedAtWallMs: null,
      persistedClockAnomaly: null,
      reconcileNotice:
        "The selected study session was deleted or replaced after schedule changes. Timer stopped to prevent stale updates.",
    };
  }

  if (!canCompleteSessionWithTimer(matched)) {
    return {
      ...state,
      status: "idle",
      selectedSessionId: null,
      targetMinutes: state.customMinutes,
      accumulatedElapsedMs: 0,
      accumulatedWallElapsedMs: 0,
      startedAtMonotonicMs: null,
      startedAtWallMs: null,
      persistedClockAnomaly: null,
      reconcileNotice: `The selected session is now ${matched.status} and can no longer be completed through the timer.`,
    };
  }

  const syncedTargetMinutes = normalizeSessionTargetMinutes(
    getSessionDurationMinutes(matched)
  );
  if (state.status === "idle" && syncedTargetMinutes !== state.targetMinutes) {
    return {
      ...state,
      targetMinutes: syncedTargetMinutes,
    };
  }

  return state;
}

export function formatCountdownMs(ms) {
  const safeMs = Math.max(0, Number(ms) || 0);
  const totalSeconds = Math.ceil(safeMs / 1000);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;

  const pad = (n) => String(n).padStart(2, "0");
  if (hours > 0) {
    return `${pad(hours)}:${pad(minutes)}:${pad(seconds)}`;
  }
  return `${pad(minutes)}:${pad(seconds)}`;
}

export function formatElapsedMs(ms) {
  const safeMs = Math.max(0, Number(ms) || 0);
  const totalSeconds = Math.floor(safeMs / 1000);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;

  const pad = (n) => String(n).padStart(2, "0");
  if (hours > 0) {
    return `${pad(hours)}:${pad(minutes)}:${pad(seconds)}`;
  }
  return `${pad(minutes)}:${pad(seconds)}`;
}

export function detachDeletedSessionFromTimer(state) {
  return {
    ...state,
    status: "idle",
    selectedSessionId: null,
    targetMinutes: state.customMinutes,
    accumulatedElapsedMs: 0,
    accumulatedWallElapsedMs: 0,
    startedAtMonotonicMs: null,
    startedAtWallMs: null,
    persistedClockAnomaly: null,
    reconcileNotice: null,
  };
}

export function computeTimerSnapshot(state, clocks = {}) {
  const targetMs = state.targetMinutes * 60 * 1000;
  const segment = computeActiveSegmentDeltas(state, clocks);
  const rawElapsedMs = state.accumulatedElapsedMs + segment.monotonicDeltaMs;
  // Freeze reported countdown elapsed time at targetMs once countdown hits 00:00,
  // while tracking overtimeMs separately so delayed confirmation never looks misleading.
  const elapsedMs = targetMs > 0 ? Math.min(rawElapsedMs, targetMs) : 0;
  const overtimeMs = targetMs > 0 ? Math.max(0, rawElapsedMs - targetMs) : 0;
  const wallElapsedMs = state.accumulatedWallElapsedMs + segment.wallDeltaMs;
  const remainingMs = Math.max(0, targetMs - elapsedMs);
  const hasReachedZero = rawElapsedMs >= targetMs;
  const progressPercent =
    targetMs > 0 ? Math.min(100, Math.round((elapsedMs / targetMs) * 100)) : 0;

  const clockAnomaly = segment.anomaly || state.persistedClockAnomaly || null;

  return {
    status: state.status,
    isStandalone: state.selectedSessionId === null,
    selectedSessionId: state.selectedSessionId,
    targetMinutes: state.targetMinutes,
    targetMs,
    rawElapsedMs,
    elapsedMs,
    overtimeMs,
    wallElapsedMs,
    remainingMs,
    hasReachedZero,
    autoCompleted: false,
    progressPercent,
    formattedRemaining: formatCountdownMs(remainingMs),
    formattedElapsed: formatElapsedMs(elapsedMs),
    formattedOvertime: formatElapsedMs(overtimeMs),
    clockSource: segment.clockSource,
    clockAnomaly,
    hasClockAnomaly: clockAnomaly !== null,
  };
}

export function buildTimerCompletionPayload({
  session,
  notesDraft = "",
  notesDirty = false,
  maxNotesLength = MAX_SESSION_NOTES_LENGTH,
} = {}) {
  if (!canCompleteSessionWithTimer(session)) {
    throw new Error(
      "Only a valid PLANNED study session can be completed with the focus timer."
    );
  }

  const rawDraft = typeof notesDraft === "string" ? notesDraft : "";
  if (rawDraft.length > maxNotesLength) {
    throw new Error(
      `Session notes must be ${maxNotesLength} characters or fewer.`
    );
  }

  const trimmed = rawDraft.trim();

  // Never overwrite existing session.notes with an accidental empty value.
  if (!notesDirty || trimmed.length === 0) {
    return { status: "COMPLETED" };
  }

  return {
    status: "COMPLETED",
    notes: trimmed,
  };
}
