import { useEffect, useId, useMemo, useState } from "react";
import {
  MAX_ROOM_TIMER_MINUTES,
  MIN_ROOM_TIMER_MINUTES,
  computeSharedTimerSnapshot,
  createTimerAnchor,
  formatRoomTimerSeconds,
  validateRoomTimerMinutes,
} from "../utils/sharedRoomTimer.js";
import { canMutateRoom } from "../utils/studyRoomState.js";

const DURATION_PRESETS = [15, 25, 45, 60];

function getStatusBadgeInfo(status, isReadOnly) {
  if (isReadOnly) {
    return { label: "Frozen (Read-Only)", className: "status-pill status-missed" };
  }
  if (status === "RUNNING") {
    return { label: "Running", className: "status-pill status-planned" };
  }
  if (status === "PAUSED") {
    return { label: "Paused", className: "status-pill status-warning" };
  }
  if (status === "COMPLETED") {
    return { label: "Round Complete", className: "status-pill status-completed" };
  }
  return { label: "Idle", className: "status-pill status-neutral" };
}

export default function RoomTimerCard({
  room,
  onTimerAction,
  busyAction = "",
  timerError = "",
}) {
  const customMinutesId = useId();
  const headingId = useId();

  const anchor = useMemo(() => createTimerAnchor(room), [room]);
  const [, setTickEpoch] = useState(0);

  const configuredMinutes = Math.max(
    MIN_ROOM_TIMER_MINUTES,
    Math.round(anchor.durationSeconds / 60)
  );
  const [customMinutesInput, setCustomMinutesInput] = useState(
    String(configuredMinutes)
  );
  const [durationValidationError, setDurationValidationError] = useState("");

  useEffect(() => {
    setCustomMinutesInput(String(configuredMinutes));
  }, [configuredMinutes]);

  // Local monotonic ticks keep the display smooth while RUNNING without modifying room state.
  useEffect(() => {
    if (anchor.status !== "RUNNING" || anchor.isReadOnly) {
      return undefined;
    }

    const triggerTick = () => {
      setTickEpoch((prev) => (prev + 1) % 1_000_000);
    };
    const intervalId = setInterval(triggerTick, 250);
    const handleVisibility = () => {
      if (document.visibilityState === "visible") {
        triggerTick();
      }
    };

    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      clearInterval(intervalId);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [anchor]);

  const snapshot = computeSharedTimerSnapshot(anchor);
  const editableRoom = canMutateRoom(room);
  const canConfigureDuration =
    editableRoom && (snapshot.status === "IDLE" || snapshot.status === "COMPLETED");
  const isBusy = Boolean(busyAction);
  const badge = getStatusBadgeInfo(snapshot.status, snapshot.isReadOnly);

  function handlePresetClick(minutes) {
    setDurationValidationError("");
    setCustomMinutesInput(String(minutes));
    onTimerAction({ action: "configure", durationMinutes: minutes });
  }

  function handleCustomDurationSubmit(event) {
    event.preventDefault();
    const result = validateRoomTimerMinutes(customMinutesInput);
    if (!result.valid) {
      setDurationValidationError(result.error);
      return;
    }
    setDurationValidationError("");
    onTimerAction({ action: "configure", durationMinutes: result.minutes });
  }

  const displayError = durationValidationError || timerError;

  return (
    <section className="card room-timer-card" aria-labelledby={headingId}>
      <div className="section-title-row">
        <div>
          <h2 id={headingId}>Shared Focus Timer</h2>
          <p className="muted-text room-card-subtitle">
            Synchronized across everyone in this room using server UTC state.
          </p>
        </div>
        <span className={badge.className}>{badge.label}</span>
      </div>

      <div
        className={`focus-timer-readout room-timer-readout ${
          snapshot.hasReachedZero ? "timer-reached-zero" : ""
        }`}
        aria-label={`Shared timer remaining ${formatRoomTimerSeconds(snapshot.remainingSeconds)}`}
      >
        {formatRoomTimerSeconds(snapshot.remainingSeconds)}
      </div>

      <div className="coverage-progress-track room-timer-track" aria-hidden="true">
        <div
          className="coverage-progress-fill"
          style={{ width: `${snapshot.progressPercent}%` }}
        />
      </div>

      <div className="focus-timer-submeta">
        <span>Elapsed: {formatRoomTimerSeconds(snapshot.elapsedSeconds)}</span>
        <span>Target: {formatRoomTimerSeconds(snapshot.durationSeconds)}</span>
        {room?.timer?.updated_by_name && (
          <span>Updated by {room.timer.updated_by_name}</span>
        )}
      </div>

      {snapshot.hasReachedZero && !snapshot.isReadOnly && (
        <div className="info-banner" role="status" aria-live="polite">
          Target reached. Click <strong>Complete Round</strong> to log this shared
          focus round, or <strong>Reset</strong> to start fresh.
        </div>
      )}

      {displayError && (
        <div className="error-banner" role="alert">
          {displayError}
        </div>
      )}

      <div className="focus-timer-controls">
        {(snapshot.status === "IDLE" || snapshot.status === "COMPLETED") && (
          <button
            type="button"
            className="primary-button"
            disabled={!editableRoom || isBusy}
            onClick={() => onTimerAction({ action: "start" })}
          >
            {busyAction === "start" ? "Starting..." : "Start Timer"}
          </button>
        )}

        {snapshot.status === "RUNNING" && (
          <button
            type="button"
            className="secondary-button"
            disabled={!editableRoom || isBusy}
            onClick={() => onTimerAction({ action: "pause" })}
          >
            {busyAction === "pause" ? "Pausing..." : "Pause"}
          </button>
        )}

        {snapshot.status === "PAUSED" && (
          <button
            type="button"
            className="primary-button"
            disabled={!editableRoom || isBusy}
            onClick={() => onTimerAction({ action: "resume" })}
          >
            {busyAction === "resume" ? "Resuming..." : "Resume"}
          </button>
        )}

        {(snapshot.status === "RUNNING" || snapshot.status === "PAUSED") && (
          <button
            type="button"
            className="primary-button"
            disabled={!editableRoom || isBusy}
            onClick={() => onTimerAction({ action: "complete" })}
          >
            {busyAction === "complete" ? "Completing..." : "Complete Round"}
          </button>
        )}

        <button
          type="button"
          className="secondary-button"
          disabled={!editableRoom || isBusy || snapshot.status === "IDLE"}
          onClick={() => onTimerAction({ action: "reset" })}
        >
          {busyAction === "reset" ? "Resetting..." : "Reset"}
        </button>
      </div>

      <div className="room-timer-duration-box">
        <div className="room-duration-header">
          <span className="muted-text">Round Duration</span>
          {!canConfigureDuration && editableRoom && (
            <span className="muted-text">Reset timer to change duration</span>
          )}
        </div>

        <div className="preset-chips-row">
          {DURATION_PRESETS.map((minutes) => (
            <button
              key={minutes}
              type="button"
              className={`secondary-button small-btn ${
                configuredMinutes === minutes ? "preset-active" : ""
              }`}
              disabled={!canConfigureDuration || isBusy}
              onClick={() => handlePresetClick(minutes)}
            >
              {minutes}m
            </button>
          ))}
        </div>

        <form className="custom-duration-row" onSubmit={handleCustomDurationSubmit}>
          <label htmlFor={customMinutesId} className="sr-only">
            Custom duration in minutes
          </label>
          <input
            id={customMinutesId}
            type="number"
            min={MIN_ROOM_TIMER_MINUTES}
            max={MAX_ROOM_TIMER_MINUTES}
            step={1}
            value={customMinutesInput}
            onChange={(e) => {
              setCustomMinutesInput(e.target.value);
              setDurationValidationError("");
            }}
            disabled={!canConfigureDuration || isBusy}
            aria-label="Custom timer duration in minutes"
          />
          <button
            type="submit"
            className="secondary-button small-btn"
            disabled={!canConfigureDuration || isBusy}
          >
            {busyAction === "configure" ? "Saving..." : "Set Minutes"}
          </button>
        </form>
      </div>
    </section>
  );
}
