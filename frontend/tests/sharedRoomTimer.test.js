import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_ROOM_TIMER_MINUTES,
  computeSharedTimerSnapshot,
  createTimerAnchor,
  formatRoomTimerSeconds,
  validateRoomTimerMinutes,
} from "../src/utils/sharedRoomTimer.js";

test("sharedRoomTimer computes countdown using monotonic performance.now deltas and re-anchors on newer snapshots", () => {
  let nowMs = 10_000;
  const getNowMs = () => nowMs;

  const initialRoom = {
    id: 1,
    state_version: 2,
    is_read_only: false,
    timer: {
      status: "RUNNING",
      duration_seconds: 1500,
      elapsed_seconds: 120,
      remaining_seconds: 1380,
    },
  };

  const anchor1 = createTimerAnchor(initialRoom, getNowMs);
  nowMs += 45_500; // 45.5s elapsed monotonically -> floors to 45s
  const snap1 = computeSharedTimerSnapshot(anchor1, getNowMs);
  assert.equal(snap1.elapsedSeconds, 165);
  assert.equal(snap1.remainingSeconds, 1335);
  assert.equal(formatRoomTimerSeconds(snap1.remainingSeconds), "22:15");
  assert.equal(snap1.hasReachedZero, false);

  // Newer server snapshot re-anchors elapsed time cleanly (e.g. after tab visibility resync).
  const resyncedRoom = {
    ...initialRoom,
    state_version: 3,
    timer: {
      status: "RUNNING",
      duration_seconds: 1500,
      elapsed_seconds: 200,
      remaining_seconds: 1300,
    },
  };
  const anchor2 = createTimerAnchor(resyncedRoom, getNowMs);
  nowMs += 10_000;
  const snap2 = computeSharedTimerSnapshot(anchor2, getNowMs);
  assert.equal(snap2.elapsedSeconds, 210);
  assert.equal(snap2.remainingSeconds, 1290);
});

test("sharedRoomTimer clamps at 00:00 without mutating status and freezes when paused or read-only", () => {
  let nowMs = 5_000;
  const getNowMs = () => nowMs;

  const runningRoom = {
    id: 2,
    state_version: 4,
    is_read_only: false,
    timer: {
      status: "RUNNING",
      duration_seconds: 60,
      elapsed_seconds: 50,
    },
  };
  const anchor = createTimerAnchor(runningRoom, getNowMs);
  nowMs += 120_000; // Well past target duration
  const zeroSnap = computeSharedTimerSnapshot(anchor, getNowMs);
  assert.equal(zeroSnap.elapsedSeconds, 60);
  assert.equal(zeroSnap.remainingSeconds, 0);
  assert.equal(zeroSnap.hasReachedZero, true);
  assert.equal(zeroSnap.status, "RUNNING"); // Never auto-completed

  // Read-only expired/closed room must never tick further locally.
  const closedAnchor = createTimerAnchor(
    {
      id: 2,
      state_version: 5,
      is_read_only: true,
      timer: { status: "RUNNING", duration_seconds: 60, elapsed_seconds: 35 },
    },
    getNowMs
  );
  nowMs += 20_000;
  const closedSnap = computeSharedTimerSnapshot(closedAnchor, getNowMs);
  assert.equal(closedSnap.elapsedSeconds, 35);
  assert.equal(closedSnap.remainingSeconds, 25);
  assert.equal(closedSnap.isReadOnly, true);
});

test("validateRoomTimerMinutes and formatRoomTimerSeconds handle edge bounds cleanly", () => {
  assert.equal(validateRoomTimerMinutes("25").valid, true);
  assert.equal(validateRoomTimerMinutes("240").minutes, 240);
  assert.equal(validateRoomTimerMinutes(0).valid, false);
  assert.equal(validateRoomTimerMinutes(241).valid, false);
  assert.equal(validateRoomTimerMinutes("12.5").valid, false);
  assert.equal(validateRoomTimerMinutes("").minutes, DEFAULT_ROOM_TIMER_MINUTES);

  assert.equal(formatRoomTimerSeconds(3661), "01:01:01");
  assert.equal(formatRoomTimerSeconds(0), "00:00");
});
