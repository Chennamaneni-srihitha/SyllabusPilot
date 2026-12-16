import { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  DEFAULT_CUSTOM_MINUTES,
  MAX_CUSTOM_MINUTES,
  MAX_SESSION_NOTES_LENGTH,
  MIN_CUSTOM_MINUTES,
  buildTimerCompletionPayload,
  canCompleteSessionWithTimer,
  computeTimerSnapshot,
  createInitialTimerState,
  detachDeletedSessionFromTimer,
  formatElapsedMs,
  pauseTimer,
  reconcileTimerWithSessions,
  resetTimer,
  resumeTimer,
  selectTimerSession,
  setStandaloneDuration,
  startTimer,
  updateTimerNotesDraft,
} from "../utils/focusTimer.js";
import ConfirmModal from "./ConfirmModal.jsx";

const CUSTOM_PRESETS = [15, 25, 45, 60];

export default function FocusTimerCard({
  sessions = [],
  focusRequest = null,
  onSelectedSessionChange = null,
  onCompleteSession,
  onRefreshSchedule = null,
}) {
  const selectId = useId();
  const customMinutesId = useId();
  const notesInputId = useId();

  const [timerState, setTimerState] = useState(() => createInitialTimerState());
  const [customMinutesInput, setCustomMinutesInput] = useState(
    String(DEFAULT_CUSTOM_MINUTES)
  );
  const [customDurationError, setCustomDurationError] = useState("");
  const [, setTickEpoch] = useState(0);

  const [confirmOpen, setConfirmOpen] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [timerSuccessNotice, setTimerSuccessNotice] = useState("");

  const cardRef = useRef(null);
  const completeTriggerRef = useRef(null);
  const completeInFlightRef = useRef(false);
  const lastHandledFocusNonceRef = useRef(null);

  const plannedSessions = useMemo(
    () => (Array.isArray(sessions) ? sessions.filter(canCompleteSessionWithTimer) : []),
    [sessions]
  );

  const selectedSession = useMemo(
    () =>
      timerState.selectedSessionId !== null
        ? plannedSessions.find(
            (item) => Number(item.id) === Number(timerState.selectedSessionId)
          ) || null
        : null,
    [plannedSessions, timerState.selectedSessionId]
  );

  // Reconcile selected session whenever live schedule data changes.
  useEffect(() => {
    setTimerState((prev) => reconcileTimerWithSessions(prev, sessions));
  }, [sessions]);

  // If the selected session disappears or loses PLANNED status while modal is open, close modal safely.
  useEffect(() => {
    if (confirmOpen && !canCompleteSessionWithTimer(selectedSession)) {
      setConfirmOpen(false);
      setSubmitError("");
    }
  }, [confirmOpen, selectedSession]);

  // Keep parent page informed about active timer session selection.
  useEffect(() => {
    onSelectedSessionChange?.(timerState.selectedSessionId);
  }, [onSelectedSessionChange, timerState.selectedSessionId]);

  // Handle "Focus in Timer" click from Today's Study Plan rows once per request nonce.
  useEffect(() => {
    if (
      !focusRequest ||
      !focusRequest.sessionId ||
      focusRequest.nonce === lastHandledFocusNonceRef.current
    ) {
      return;
    }
    const target = plannedSessions.find(
      (item) => Number(item.id) === Number(focusRequest.sessionId)
    );
    if (!target) {
      return;
    }
    lastHandledFocusNonceRef.current = focusRequest.nonce;
    setSubmitError("");
    setCustomDurationError("");
    setTimerSuccessNotice("");
    setTimerState((prev) => selectTimerSession(prev, target));
    cardRef.current?.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
  }, [focusRequest, plannedSessions]);

  const snapshot = computeTimerSnapshot(timerState);

  // Tick every 250ms while running (until countdown reaches zero) and resync on tab visibility/focus.
  useEffect(() => {
    if (timerState.status !== "running" || snapshot.hasReachedZero) {
      return undefined;
    }

    const triggerTick = () => {
      setTickEpoch((n) => (n + 1) % 1_000_000);
    };

    const intervalId = window.setInterval(triggerTick, 250);
    const handleVisibility = () => {
      if (document.visibilityState === "visible") {
        triggerTick();
      }
    };

    document.addEventListener("visibilitychange", handleVisibility);
    window.addEventListener("focus", triggerTick);

    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", handleVisibility);
      window.removeEventListener("focus", triggerTick);
    };
  }, [timerState.status, snapshot.hasReachedZero]);

  function handleSelectTarget(event) {
    const val = event.target.value;
    setSubmitError("");
    setCustomDurationError("");
    setTimerSuccessNotice("");

    if (!val) {
      setTimerState((prev) => selectTimerSession(prev, null));
      return;
    }
    const target = plannedSessions.find((s) => String(s.id) === val);
    if (target) {
      setTimerState((prev) => selectTimerSession(prev, target));
    }
  }

  function applyCustomDuration(minutesValue) {
    setCustomDurationError("");
    setTimerSuccessNotice("");
    setCustomMinutesInput(String(minutesValue));
    const result = setStandaloneDuration(timerState, minutesValue);
    if (result.error) {
      setCustomDurationError(result.error);
      return;
    }
    setTimerState(result.state);
  }

  function handleApplyCustomSubmit(event) {
    event.preventDefault();
    applyCustomDuration(customMinutesInput);
  }

  function handleOpenCompleteConfirm() {
    setSubmitError("");
    setTimerSuccessNotice("");
    if (!canCompleteSessionWithTimer(selectedSession)) {
      return;
    }
    if (timerState.notesDraft.length > MAX_SESSION_NOTES_LENGTH) {
      setSubmitError(
        `Session notes must be ${MAX_SESSION_NOTES_LENGTH} characters or fewer.`
      );
      return;
    }
    setConfirmOpen(true);
  }

  async function handleConfirmComplete() {
    if (completeInFlightRef.current || isSubmitting) {
      return;
    }

    const liveSession = plannedSessions.find(
      (s) => Number(s.id) === Number(timerState.selectedSessionId)
    );
    if (!canCompleteSessionWithTimer(liveSession)) {
      setConfirmOpen(false);
      setTimerState((prev) => reconcileTimerWithSessions(prev, sessions));
      return;
    }

    let payload;
    try {
      payload = buildTimerCompletionPayload({
        session: liveSession,
        notesDraft: timerState.notesDraft,
        notesDirty: timerState.notesDirty,
      });
    } catch (err) {
      setSubmitError(err.message || "Could not prepare session completion.");
      return;
    }

    completeInFlightRef.current = true;
    setIsSubmitting(true);
    setSubmitError("");

    try {
      await onCompleteSession(liveSession.id, payload);
      setConfirmOpen(false);
      setTimerSuccessNotice(
        `Marked "${liveSession.title}" as COMPLETED${
          payload.notes ? " with your session note." : "."
        }`
      );
      setTimerState(createInitialTimerState({ customMinutes: timerState.customMinutes }));
    } catch (err) {
      if (err?.status === 404) {
        setConfirmOpen(false);
        setTimerState((prev) => detachDeletedSessionFromTimer(prev));
        setSubmitError(
          "This study session was deleted or replaced and could not be completed. Your typed notes were preserved."
        );
        await onRefreshSchedule?.();
      } else {
        setSubmitError(
          err?.message || "Could not complete study session. Your notes are preserved."
        );
      }
    } finally {
      completeInFlightRef.current = false;
      setIsSubmitting(false);
    }
  }

  const trimmedNotesLen = timerState.notesDraft.trim().length;
  const notesTooLong = timerState.notesDraft.length > MAX_SESSION_NOTES_LENGTH;
  const canCompleteNow =
    canCompleteSessionWithTimer(selectedSession) && !notesTooLong && !isSubmitting;

  const willSendNewNotes =
    timerState.notesDirty && trimmedNotesLen > 0;

  return (
    <section
      ref={cardRef}
      tabIndex={-1}
      className="card section-spacer focus-timer-card"
    >
      <div className="focus-timer-header">
        <div>
          <h2 className="card-heading">Focus Countdown Timer</h2>
          <p className="muted-meta">
            Run a countdown for any PLANNED session today or use a standalone custom timer.
          </p>
        </div>
        <span
          className={`timer-state-pill timer-state-${timerState.status}`}
          aria-live="polite"
        >
          {snapshot.hasReachedZero
            ? "Time Reached"
            : timerState.status === "running"
            ? "Running"
            : timerState.status === "paused"
            ? "Paused"
            : "Ready"}
        </span>
      </div>

      {timerSuccessNotice && (
        <div className="status-banner success section-spacer-sm" role="status">
          {timerSuccessNotice}
        </div>
      )}

      {timerState.reconcileNotice && (
        <div className="status-banner warning section-spacer-sm" role="status">
          {timerState.reconcileNotice}
        </div>
      )}

      {snapshot.hasClockAnomaly && (
        <div className="status-banner warning section-spacer-sm" role="alert">
          <div>{snapshot.clockAnomaly.message}</div>
          <div className="muted-meta">
            Monotonic elapsed: {snapshot.formattedElapsed} • Wall-clock delta:{" "}
            {formatElapsedMs(Math.max(0, snapshot.wallElapsedMs))}
          </div>
        </div>
      )}

      {submitError && !confirmOpen && (
        <div className="status-banner error section-spacer-sm" role="alert">
          {submitError}
        </div>
      )}

      <div className="focus-timer-grid">
        <div className="focus-timer-clock-panel">
          <div className="focus-timer-target-label">
            {selectedSession ? (
              <>
                <span
                  className="course-code-badge"
                  style={{
                    backgroundColor: selectedSession.course_color_hex || "#2563eb",
                  }}
                >
                  {selectedSession.course_code || "COURSE"}
                </span>
                <span>{selectedSession.title}</span>
              </>
            ) : (
              <span>Standalone Focus Block ({timerState.targetMinutes} min)</span>
            )}
          </div>

          <div
            className={
              snapshot.hasReachedZero
                ? "focus-timer-readout timer-reached-zero"
                : "focus-timer-readout"
            }
            aria-label={`Remaining countdown ${snapshot.formattedRemaining}`}
          >
            {snapshot.formattedRemaining}
          </div>

          <div className="focus-timer-submeta">
            <span>Elapsed: {snapshot.formattedElapsed}</span>
            <span>Target: {timerState.targetMinutes} min</span>
            <span>{snapshot.progressPercent}%</span>
          </div>

          <div
            className="progress-track"
            role="progressbar"
            aria-valuenow={snapshot.progressPercent}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label="Focus countdown progress"
          >
            <div
              className="progress-fill"
              style={{
                width: `${snapshot.progressPercent}%`,
                backgroundColor: snapshot.hasReachedZero ? "#059669" : "#2563eb",
              }}
            />
          </div>

          {snapshot.hasReachedZero && (
            <p className="muted-note" role="status">
              Countdown reached 00:00. Sessions are never marked completed automatically
              {selectedSession
                ? " — click Complete Session below when you are ready."
                : "."}
            </p>
          )}

          <div className="focus-timer-controls">
            {timerState.status === "idle" && (
              <button
                type="button"
                className="primary-button"
                disabled={snapshot.hasReachedZero}
                onClick={() => {
                  setTimerSuccessNotice("");
                  setTimerState((prev) => startTimer(prev));
                }}
              >
                Start
              </button>
            )}

            {timerState.status === "running" && !snapshot.hasReachedZero && (
              <button
                type="button"
                className="secondary-button"
                onClick={() => setTimerState((prev) => pauseTimer(prev))}
              >
                Pause
              </button>
            )}

            {timerState.status === "paused" && (
              <button
                type="button"
                className="primary-button"
                disabled={snapshot.hasReachedZero}
                onClick={() => setTimerState((prev) => resumeTimer(prev))}
              >
                Resume
              </button>
            )}

            <button
              type="button"
              className="secondary-button"
              disabled={timerState.status === "idle" && snapshot.elapsedMs === 0}
              onClick={() => setTimerState((prev) => resetTimer(prev))}
            >
              Reset
            </button>

            {selectedSession && (
              <button
                ref={completeTriggerRef}
                type="button"
                className="primary-button"
                disabled={!canCompleteNow}
                onClick={handleOpenCompleteConfirm}
              >
                Complete Session
              </button>
            )}
          </div>
        </div>

        <div className="focus-timer-config-panel">
          <div className="form-field">
            <label htmlFor={selectId}>Study Session Target</label>
            <select
              id={selectId}
              value={
                timerState.selectedSessionId !== null
                  ? String(timerState.selectedSessionId)
                  : ""
              }
              onChange={handleSelectTarget}
              disabled={isSubmitting}
            >
              <option value="">Standalone Custom Timer</option>
              {plannedSessions.map((session) => (
                <option key={session.id} value={String(session.id)}>
                  {session.course_code ? `${session.course_code}: ` : ""}
                  {session.title} ({session.duration_minutes}m)
                </option>
              ))}
            </select>
            {plannedSessions.length === 0 && (
              <span className="field-hint">
                No PLANNED sessions are scheduled for today. Use a standalone countdown or
                generate your study plan below.
              </span>
            )}
          </div>

          {!selectedSession ? (
            <form className="standalone-duration-form" onSubmit={handleApplyCustomSubmit}>
              <div className="form-field">
                <label htmlFor={customMinutesId}>
                  Custom Duration ({MIN_CUSTOM_MINUTES}–{MAX_CUSTOM_MINUTES} min)
                </label>
                <div className="custom-duration-row">
                  <input
                    id={customMinutesId}
                    type="number"
                    min={MIN_CUSTOM_MINUTES}
                    max={MAX_CUSTOM_MINUTES}
                    value={customMinutesInput}
                    onChange={(e) => setCustomMinutesInput(e.target.value)}
                  />
                  <button type="submit" className="secondary-button">
                    Set
                  </button>
                </div>
              </div>

              <div className="preset-chips-row" role="group" aria-label="Duration presets">
                {CUSTOM_PRESETS.map((mins) => (
                  <button
                    key={mins}
                    type="button"
                    className={
                      timerState.customMinutes === mins
                        ? "secondary-button small-btn preset-active"
                        : "secondary-button small-btn"
                    }
                    onClick={() => applyCustomDuration(mins)}
                  >
                    {mins}m
                  </button>
                ))}
              </div>

              {customDurationError && (
                <div className="status-banner error modal-error" role="alert">
                  {customDurationError}
                </div>
              )}
            </form>
          ) : (
            <div className="form-field">
              <div className="notes-label-row">
                <label htmlFor={notesInputId}>Completion Note (optional)</label>
                <span
                  className={
                    notesTooLong ? "char-counter char-counter-error" : "char-counter"
                  }
                >
                  {timerState.notesDraft.length} / {MAX_SESSION_NOTES_LENGTH}
                </span>
              </div>

              {selectedSession.notes && !willSendNewNotes && (
                <div className="existing-note-hint">
                  Existing note preserved unless you enter new text:{" "}
                  <span>&ldquo;{selectedSession.notes}&rdquo;</span>
                </div>
              )}

              <textarea
                id={notesInputId}
                rows={3}
                className="session-notes-textarea"
                placeholder="Optional note to save when you mark this session complete..."
                value={timerState.notesDraft}
                onChange={(e) =>
                  setTimerState((prev) => updateTimerNotesDraft(prev, e.target.value))
                }
                disabled={isSubmitting}
              />

              {notesTooLong && (
                <span className="field-error-text" role="alert">
                  Notes exceed the {MAX_SESSION_NOTES_LENGTH}-character limit.
                </span>
              )}
            </div>
          )}
        </div>
      </div>

      <ConfirmModal
        isOpen={confirmOpen}
        title="Complete Study Session"
        description={
          selectedSession ? (
            <>
              Mark <strong>{selectedSession.title}</strong> as{" "}
              <strong>COMPLETED</strong>? Elapsed timer time:{" "}
              <strong>{snapshot.formattedElapsed}</strong> (planned{" "}
              {selectedSession.duration_minutes} min).
            </>
          ) : null
        }
        confirmLabel="Yes, Mark Completed"
        confirmingLabel="Completing..."
        cancelLabel="Keep Studying"
        confirmVariant="primary"
        isConfirming={isSubmitting}
        errorMessage={submitError}
        fallbackFocusRef={cardRef}
        onCancel={() => {
          if (!isSubmitting) {
            setConfirmOpen(false);
            setSubmitError("");
          }
        }}
        onConfirm={handleConfirmComplete}
      >
        {selectedSession && (
          <div className="status-banner info">
            {willSendNewNotes ? (
              <span>
                Your typed note will be saved with this session.
              </span>
            ) : selectedSession.notes ? (
              <span>
                Existing session notes will be preserved unchanged.
              </span>
            ) : (
              <span>No note will be added.</span>
            )}
          </div>
        )}
      </ConfirmModal>
    </section>
  );
}
