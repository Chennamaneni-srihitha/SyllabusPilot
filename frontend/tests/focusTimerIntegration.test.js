import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.resolve(__dirname, "..", "src");

test("FocusTimerCard uses ConfirmModal, PLANNED filtering, visibility sync, double-submit guard, and 404 recovery", () => {
  const timerCardSource = fs.readFileSync(
    path.join(srcDir, "components", "FocusTimerCard.jsx"),
    "utf8"
  );

  assert.match(timerCardSource, /canCompleteSessionWithTimer/);
  assert.match(timerCardSource, /reconcileTimerWithSessions/);
  assert.match(timerCardSource, /detachDeletedSessionFromTimer/);
  assert.match(timerCardSource, /buildTimerCompletionPayload/);
  assert.match(timerCardSource, /computeTimerSnapshot/);
  assert.match(timerCardSource, /ConfirmModal/);
  assert.match(timerCardSource, /visibilitychange/);
  assert.match(timerCardSource, /completeInFlightRef/);
  assert.match(timerCardSource, /err\?\.status === 404/);
  assert.match(timerCardSource, /onRefreshSchedule/);
  assert.match(timerCardSource, /duration_minutes/);
  assert.match(timerCardSource, /timerState\.notesDraft\.length > MAX_SESSION_NOTES_LENGTH/);
  // Tick interval effect must never auto-complete sessions
  const intervalEffectMatch = timerCardSource.match(
    /useEffect\(\(\) => \{[\s\S]*?window\.setInterval[\s\S]*?\}, \[timerState\.status, snapshot\.hasReachedZero\]\);/
  );
  assert.ok(intervalEffectMatch, "Expected tick interval useEffect block");
  assert.equal(/onCompleteSession/.test(intervalEffectMatch[0]), false);
  assert.equal(/handleConfirmComplete/.test(intervalEffectMatch[0]), false);
});

test("SessionNotesEditor enforces 2000-char limit, live counter, explicit clear, and error preservation", () => {
  const editorSource = fs.readFileSync(
    path.join(srcDir, "components", "SessionNotesEditor.jsx"),
    "utf8"
  );

  assert.match(editorSource, /SESSION_NOTES_MAX_LENGTH/);
  assert.match(editorSource, /\{draft\.length\} \/ \{SESSION_NOTES_MAX_LENGTH\}/);
  assert.match(editorSource, /Clear Note/);
  assert.match(editorSource, /Save Note/);
  assert.match(editorSource, /Cancel/);
  assert.match(editorSource, /role="alert"/);
});

test("SchedulePage integrates FocusTimerCard, SessionNotesEditor, and updateStudySession with live schedule/health refresh", () => {
  const schedulePageSource = fs.readFileSync(
    path.join(srcDir, "pages", "SchedulePage.jsx"),
    "utf8"
  );

  assert.match(schedulePageSource, /import FocusTimerCard from "\.\.\/components\/FocusTimerCard\.jsx"/);
  assert.match(schedulePageSource, /import SessionNotesEditor from "\.\.\/components\/SessionNotesEditor\.jsx"/);
  assert.match(schedulePageSource, /updateStudySession/);
  assert.match(schedulePageSource, /handleCompleteFromTimer/);
  assert.match(schedulePageSource, /handleSaveSessionNotes/);
  assert.match(schedulePageSource, /<FocusTimerCard/);
  assert.match(schedulePageSource, /<SessionNotesEditor/);
  assert.match(schedulePageSource, /session\.status === "PLANNED"/);
  assert.match(schedulePageSource, /getWorkloadHealth/);
});
