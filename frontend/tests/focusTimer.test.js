import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_CUSTOM_MINUTES,
  MAX_SESSION_NOTES_LENGTH,
  buildTimerCompletionPayload,
  canCompleteSessionWithTimer,
  computeTimerSnapshot,
  createInitialTimerState,
  detachDeletedSessionFromTimer,
  pauseTimer,
  reconcileTimerWithSessions,
  resetTimer,
  resumeTimer,
  selectTimerSession,
  setStandaloneDuration,
  startTimer,
  updateTimerNotesDraft,
} from "../src/utils/focusTimer.js";

function createFakeClocks(initialMonotonicMs = 1000, initialWallMs = 1_700_000_000_000) {
  let monotonic = initialMonotonicMs;
  let wall = initialWallMs;
  return {
    clocks: {
      getMonotonicMs: () => monotonic,
      getWallMs: () => wall,
    },
    advance(ms) {
      monotonic += ms;
      wall += ms;
    },
    jumpWallOnly(deltaMs) {
      wall += deltaMs;
    },
    advanceSleepMismatch({ monotonicDeltaMs, wallDeltaMs }) {
      monotonic += monotonicDeltaMs;
      wall += wallDeltaMs;
    },
  };
}

test("standalone countdown validates custom durations and formats Start/Pause/Resume/Reset accurately", () => {
  const clockSim = createFakeClocks(10_000, 1_700_000_000_000);
  let state = createInitialTimerState();
  assert.equal(state.targetMinutes, DEFAULT_CUSTOM_MINUTES);
  assert.equal(state.selectedSessionId, null);

  // Reject invalid standalone durations
  const invalidZero = setStandaloneDuration(state, 0);
  assert.ok(invalidZero.error);
  assert.equal(invalidZero.state.targetMinutes, DEFAULT_CUSTOM_MINUTES);

  const invalidTooLarge = setStandaloneDuration(state, 481);
  assert.ok(invalidTooLarge.error);

  const invalidFloat = setStandaloneDuration(state, 12.5);
  assert.ok(invalidFloat.error);

  // Valid standalone duration (10 minutes)
  const customSet = setStandaloneDuration(state, 10);
  assert.equal(customSet.error, null);
  state = customSet.state;
  assert.equal(state.targetMinutes, 10);

  state = startTimer(state, clockSim.clocks);
  // Simulate throttled background tab: 4 minutes pass without intermediate ticks
  clockSim.advance(4 * 60 * 1000);
  let snap = computeTimerSnapshot(state, clockSim.clocks);
  assert.equal(snap.isStandalone, true);
  assert.equal(snap.elapsedMs, 4 * 60 * 1000);
  assert.equal(snap.remainingMs, 6 * 60 * 1000);
  assert.equal(snap.formattedRemaining, "06:00");
  assert.equal(snap.formattedElapsed, "04:00");
  assert.equal(snap.hasClockAnomaly, false);
  assert.equal(snap.autoCompleted, false);

  // Pause for 5 minutes (elapsed must not grow while paused)
  state = pauseTimer(state, clockSim.clocks);
  clockSim.advance(5 * 60 * 1000);
  snap = computeTimerSnapshot(state, clockSim.clocks);
  assert.equal(snap.status, "paused");
  assert.equal(snap.elapsedMs, 4 * 60 * 1000);
  assert.equal(snap.formattedRemaining, "06:00");

  // Resume for 6 more minutes -> reaches 00:00 without auto-completing anything
  state = resumeTimer(state, clockSim.clocks);
  clockSim.advance(6 * 60 * 1000);
  snap = computeTimerSnapshot(state, clockSim.clocks);
  assert.equal(snap.remainingMs, 0);
  assert.equal(snap.formattedRemaining, "00:00");
  assert.equal(snap.hasReachedZero, true);
  assert.equal(snap.progressPercent, 100);
  assert.equal(snap.autoCompleted, false);

  // Reset restores 10:00 and idle status
  state = resetTimer(state);
  snap = computeTimerSnapshot(state, clockSim.clocks);
  assert.equal(snap.status, "idle");
  assert.equal(snap.elapsedMs, 0);
  assert.equal(snap.formattedRemaining, "10:00");
  assert.equal(snap.hasReachedZero, false);
});

test("detects backward wall-clock jumps and sleep/forward jumps without silently corrupting monotonic elapsed time", () => {
  const clockSim = createFakeClocks(5_000, 1_700_000_000_000);
  const plannedSession = { id: 14, status: "PLANNED", planned_minutes: 50 };
  let state = createInitialTimerState({ selectedSession: plannedSession });

  state = startTimer(state, clockSim.clocks);
  clockSim.advance(60 * 1000);
  // Wall clock jumps backward by 10 minutes (NTP/manual OS adjustment)
  clockSim.jumpWallOnly(-10 * 60 * 1000);

  let snap = computeTimerSnapshot(state, clockSim.clocks);
  assert.equal(snap.elapsedMs, 60 * 1000);
  assert.equal(snap.formattedElapsed, "01:00");
  assert.equal(snap.hasClockAnomaly, true);
  assert.equal(snap.clockAnomaly.kind, "BACKWARD_WALL_CLOCK_JUMP");

  // Pause & resume should preserve notice of earlier clock anomaly
  state = pauseTimer(state, clockSim.clocks);
  snap = computeTimerSnapshot(state, clockSim.clocks);
  assert.equal(snap.hasClockAnomaly, true);

  // Fresh segment experiencing laptop sleep mismatch (monotonic +5s, wall +30m)
  state = resetTimer(state);
  state = startTimer(state, clockSim.clocks);
  clockSim.advanceSleepMismatch({
    monotonicDeltaMs: 5_000,
    wallDeltaMs: 30 * 60 * 1000,
  });

  snap = computeTimerSnapshot(state, clockSim.clocks);
  assert.equal(snap.elapsedMs, 5_000);
  assert.equal(snap.hasClockAnomaly, true);
  assert.equal(snap.clockAnomaly.kind, "SLEEP_OR_FORWARD_CLOCK_JUMP");
});

test("only PLANNED sessions can be selected and completed via timer, and completion preserves existing notes unless edited non-empty", () => {
  const completedSession = { id: 7, status: "COMPLETED", planned_minutes: 30, notes: "Keep me" };
  const missedSession = { id: 8, status: "MISSED", planned_minutes: 30 };
  const skippedSession = { id: 9, status: "SKIPPED", planned_minutes: 30 };
  const plannedSession = {
    id: 10,
    status: "PLANNED",
    planned_minutes: 45,
    notes: "Existing chapter 3 notes",
  };

  assert.equal(canCompleteSessionWithTimer(completedSession), false);
  assert.equal(canCompleteSessionWithTimer(missedSession), false);
  assert.equal(canCompleteSessionWithTimer(skippedSession), false);
  assert.equal(canCompleteSessionWithTimer(plannedSession), true);

  let state = createInitialTimerState();
  state = selectTimerSession(state, completedSession);
  assert.equal(state.selectedSessionId, null);
  assert.ok(state.reconcileNotice);

  state = selectTimerSession(state, plannedSession);
  assert.equal(state.selectedSessionId, 10);
  assert.equal(state.targetMinutes, 45);
  assert.equal(state.reconcileNotice, null);

  // Completing without editing notes omits `notes` so backend keeps existing notes
  assert.deepEqual(
    buildTimerCompletionPayload({
      session: plannedSession,
      notesDraft: state.notesDraft,
      notesDirty: state.notesDirty,
    }),
    { status: "COMPLETED" }
  );

  // Editing timer notes to whitespace also omits `notes` (no accidental empty overwrite)
  state = updateTimerNotesDraft(state, "   ");
  assert.deepEqual(
    buildTimerCompletionPayload({
      session: plannedSession,
      notesDraft: state.notesDraft,
      notesDirty: state.notesDirty,
    }),
    { status: "COMPLETED" }
  );

  // Intentionally typing new notes includes trimmed notes in completion payload
  state = updateTimerNotesDraft(state, "  Finished graph traversal exercises  ");
  assert.deepEqual(
    buildTimerCompletionPayload({
      session: plannedSession,
      notesDraft: state.notesDraft,
      notesDirty: state.notesDirty,
    }),
    { status: "COMPLETED", notes: "Finished graph traversal exercises" }
  );

  // Attempting completion on non-PLANNED session throws
  assert.throws(
    () =>
      buildTimerCompletionPayload({
        session: completedSession,
        notesDraft: "Attempted",
        notesDirty: true,
      }),
    /PLANNED/
  );
});

test("reconcileTimerWithSessions stops running timer on deleted or non-PLANNED session while keeping unsaved note draft and leaving standalone timers alone", () => {
  const clockSim = createFakeClocks();
  const s1 = { id: 21, status: "PLANNED", planned_minutes: 30 };
  const s2 = { id: 22, status: "PLANNED", planned_minutes: 40 };

  let state = createInitialTimerState({ selectedSession: s1 });
  state = startTimer(state, clockSim.clocks);
  state = updateTimerNotesDraft(state, "Draft note in progress");
  clockSim.advance(120_000);

  // Schedule regenerated: s1 disappeared, s3 created
  state = reconcileTimerWithSessions(state, [s2, { id: 23, status: "PLANNED", duration_minutes: 30 }]);
  assert.equal(state.selectedSessionId, null);
  assert.equal(state.status, "idle");
  assert.equal(state.accumulatedElapsedMs, 0);
  assert.equal(state.notesDraft, "Draft note in progress");
  assert.equal(state.notesDirty, true);
  assert.match(state.reconcileNotice, /deleted or replaced/i);

  // Uses backend StudySessionOut.duration_minutes when present
  const backendSession = { id: 99, status: "PLANNED", duration_minutes: 75 };
  const fromBackend = selectTimerSession(createInitialTimerState(), backendSession);
  assert.equal(fromBackend.selectedSessionId, 99);
  assert.equal(fromBackend.targetMinutes, 75);

  // Session transitioned to SKIPPED while selected
  let state2 = createInitialTimerState({ selectedSession: s2 });
  state2 = reconcileTimerWithSessions(state2, [{ id: 22, status: "SKIPPED", planned_minutes: 40 }]);
  assert.equal(state2.selectedSessionId, null);
  assert.equal(state2.status, "idle");
  assert.match(state2.reconcileNotice, /SKIPPED/);

  // Standalone custom timer is unaffected when schedule sessions refresh
  let standalone = createInitialTimerState({ customMinutes: 15 });
  standalone = startTimer(standalone, clockSim.clocks);
  const afterRefresh = reconcileTimerWithSessions(standalone, [s2]);
  assert.equal(afterRefresh.status, "running");
  assert.equal(afterRefresh.targetMinutes, 15);
  assert.equal(afterRefresh.selectedSessionId, null);
});

test("waiting past 00:00 freezes elapsed countdown at target and labels overtime separately", () => {
  const clockSim = createFakeClocks();
  let state = createInitialTimerState({ customMinutes: 10 });
  state = startTimer(state, clockSim.clocks);

  // User lets countdown finish and waits 3 extra minutes before confirming
  clockSim.advance(13 * 60 * 1000);
  const snap = computeTimerSnapshot(state, clockSim.clocks);
  assert.equal(snap.elapsedMs, 10 * 60 * 1000);
  assert.equal(snap.formattedElapsed, "10:00");
  assert.equal(snap.overtimeMs, 3 * 60 * 1000);
  assert.equal(snap.formattedOvertime, "03:00");
  assert.equal(snap.remainingMs, 0);
  assert.equal(snap.formattedRemaining, "00:00");
  assert.equal(snap.hasReachedZero, true);
  assert.equal(snap.autoCompleted, false);

  state = pauseTimer(state, clockSim.clocks);
  assert.equal(state.accumulatedElapsedMs, 10 * 60 * 1000);
});

test("detachDeletedSessionFromTimer clears stale ID without setting duplicate reconcileNotice while keeping note draft", () => {
  const clockSim = createFakeClocks();
  let state = createInitialTimerState({
    selectedSession: { id: 55, status: "PLANNED", duration_minutes: 30 },
  });
  state = startTimer(state, clockSim.clocks);
  state = updateTimerNotesDraft(state, "Keep my typed note on 404");

  state = detachDeletedSessionFromTimer(state);
  assert.equal(state.selectedSessionId, null);
  assert.equal(state.status, "idle");
  assert.equal(state.reconcileNotice, null);
  assert.equal(state.notesDraft, "Keep my typed note on 404");
  assert.equal(state.notesDirty, true);

  // Subsequent schedule refresh does not emit a duplicate reconcileNotice
  const afterRefresh = reconcileTimerWithSessions(state, [
    { id: 56, status: "PLANNED", duration_minutes: 30 },
  ]);
  assert.equal(afterRefresh.reconcileNotice, null);
});

test("buildTimerCompletionPayload rejects raw notes exceeding 2000 characters consistently with UI counter", () => {
  const planned = { id: 77, status: "PLANNED", duration_minutes: 25 };
  const overLimitWithTrailingSpaces = "a".repeat(MAX_SESSION_NOTES_LENGTH - 1) + "   ";
  assert.equal(overLimitWithTrailingSpaces.length, MAX_SESSION_NOTES_LENGTH + 2);

  assert.throws(
    () =>
      buildTimerCompletionPayload({
        session: planned,
        notesDraft: overLimitWithTrailingSpaces,
        notesDirty: true,
      }),
    /2000 characters/
  );
});
