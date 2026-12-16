import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { getWorkloadHealth } from "../api/analytics.js";
import { apiRequest } from "../api/client.js";
import {
  downloadScheduleIcs,
  resolveScheduleDefaults,
  triggerBlobDownload,
  updateStudySession,
} from "../api/schedule.js";
import FocusTimerCard from "../components/FocusTimerCard.jsx";
import Navbar from "../components/Navbar.jsx";
import SessionNotesEditor from "../components/SessionNotesEditor.jsx";
import WorkloadHealthCard from "../components/WorkloadHealthCard.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import {
  addDaysToDateKey,
  formatDateKeyHeader,
  getLocalDateKey,
  groupSessionsByDaySegments,
  resolveValidTimeZone,
} from "../utils/datetime.js";

const GENERATOR_VALIDATION_RULES = [
  { key: "horizonDays", label: "Planning Horizon (days)", min: 1, max: 60 },
  { key: "weekdayStartHour", label: "Weekday Start Hour", min: 0, max: 23 },
  { key: "weekendStartHour", label: "Weekend Start Hour", min: 0, max: 23 },
  { key: "breakMinutes", label: "Break Between Blocks (min)", min: 0, max: 30 },
];

export default function SchedulePage() {
  const { user } = useAuth();
  const activeTimeZone = resolveValidTimeZone(user?.timezone);
  const savedDefaults = useMemo(() => resolveScheduleDefaults(user), [user]);

  const todayKey = useMemo(
    () => getLocalDateKey(new Date(), activeTimeZone),
    [activeTimeZone]
  );

  const [weekStartKey, setWeekStartKey] = useState(todayKey);
  const [todaySummary, setTodaySummary] = useState(null);
  const [weekSessions, setWeekSessions] = useState([]);
  const [warnings, setWarnings] = useState([]);
  const [summaryInfo, setSummaryInfo] = useState(null);

  const [horizonDays, setHorizonDays] = useState(savedDefaults.horizonDays);
  const [weekdayStartHour, setWeekdayStartHour] = useState(
    savedDefaults.weekdayStartHour
  );
  const [weekendStartHour, setWeekendStartHour] = useState(
    savedDefaults.weekendStartHour
  );
  const [breakMinutes, setBreakMinutes] = useState(savedDefaults.breakMinutes);
  const [hasGeneratorOverrides, setHasGeneratorOverrides] = useState(false);

  const [includePlanned, setIncludePlanned] = useState(true);
  const [includeCompleted, setIncludeCompleted] = useState(false);
  const [includeTasks, setIncludeTasks] = useState(false);
  const [exportStartDate, setExportStartDate] = useState("");
  const [exportEndDate, setExportEndDate] = useState("");
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState("");
  const [exportSuccess, setExportSuccess] = useState("");
  const exportInFlightRef = useRef(false);

  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [needsRebalanceHint, setNeedsRebalanceHint] = useState(false);
  const [workloadHealth, setWorkloadHealth] = useState(null);
  const [loadingHealth, setLoadingHealth] = useState(true);
  const [healthError, setHealthError] = useState("");

  const [timerFocusRequest, setTimerFocusRequest] = useState(null);
  const [activeTimerSessionId, setActiveTimerSessionId] = useState(null);
  const focusNonceRef = useRef(0);

  useEffect(() => {
    setWeekStartKey(todayKey);
  }, [todayKey]);

  useEffect(() => {
    if (!hasGeneratorOverrides) {
      setHorizonDays(savedDefaults.horizonDays);
      setWeekdayStartHour(savedDefaults.weekdayStartHour);
      setWeekendStartHour(savedDefaults.weekendStartHour);
      setBreakMinutes(savedDefaults.breakMinutes);
    }
  }, [savedDefaults, hasGeneratorOverrides]);

  const weekDateKeys = useMemo(
    () => Array.from({ length: 7 }, (_, idx) => addDaysToDateKey(weekStartKey, idx)),
    [weekStartKey]
  );

  const loadSchedule = useCallback(async () => {
    setLoading(true);
    setLoadingHealth(true);
    setError("");
    setHealthError("");
    const weekEndKey = addDaysToDateKey(weekStartKey, 6);

    const [todayRes, rangeRes, healthRes] = await Promise.allSettled([
      apiRequest("/api/schedule/today"),
      apiRequest(
        `/api/schedule?start_date=${weekStartKey}&end_date=${weekEndKey}`
      ),
      getWorkloadHealth(),
    ]);

    if (todayRes.status === "fulfilled" && rangeRes.status === "fulfilled") {
      setTodaySummary(todayRes.value);
      setWeekSessions(rangeRes.value);
    } else {
      const firstErr =
        todayRes.status === "rejected" ? todayRes.reason : rangeRes.reason;
      setError(firstErr?.message || "Failed to load study schedule.");
    }

    if (healthRes.status === "fulfilled") {
      setWorkloadHealth(healthRes.value);
    } else {
      setHealthError(
        healthRes.reason?.message || "Could not load live workload health."
      );
    }

    setLoading(false);
    setLoadingHealth(false);
  }, [weekStartKey]);

  useEffect(() => {
    loadSchedule();
  }, [loadSchedule]);

  function handleOverrideChange(setter) {
    return (event) => {
      setHasGeneratorOverrides(true);
      setter(event.target.value);
    };
  }

  function handleResetDefaults() {
    setHorizonDays(savedDefaults.horizonDays);
    setWeekdayStartHour(savedDefaults.weekdayStartHour);
    setWeekendStartHour(savedDefaults.weekendStartHour);
    setBreakMinutes(savedDefaults.breakMinutes);
    setHasGeneratorOverrides(false);
    setError("");
  }

  const isUsingCustomOverrides =
    Number(horizonDays) !== savedDefaults.horizonDays ||
    Number(weekdayStartHour) !== savedDefaults.weekdayStartHour ||
    Number(weekendStartHour) !== savedDefaults.weekendStartHour ||
    Number(breakMinutes) !== savedDefaults.breakMinutes;

  async function handleGenerate(event) {
    if (event) event.preventDefault();
    setError("");
    setNotice("");

    const rawValues = {
      horizonDays,
      weekdayStartHour,
      weekendStartHour,
      breakMinutes,
    };
    const parsedValues = {};
    for (const rule of GENERATOR_VALIDATION_RULES) {
      const rawVal = rawValues[rule.key];
      const num = Number(rawVal);
      if (
        rawVal === "" ||
        rawVal === null ||
        rawVal === undefined ||
        !Number.isInteger(num) ||
        num < rule.min ||
        num > rule.max
      ) {
        setError(
          `${rule.label} must be a whole number between ${rule.min} and ${rule.max}.`
        );
        return;
      }
      parsedValues[rule.key] = num;
    }

    setGenerating(true);

    try {
      const data = await apiRequest("/api/schedule/generate", {
        method: "POST",
        body: {
          horizon_days: parsedValues.horizonDays,
          weekday_start_hour: parsedValues.weekdayStartHour,
          weekend_start_hour: parsedValues.weekendStartHour,
          break_minutes: parsedValues.breakMinutes,
        },
      });
      setWarnings(data.warnings || []);
      setSummaryInfo(data.summary || null);
      setNeedsRebalanceHint(false);
      setNotice(
        `Generated ${data.summary.total_sessions_created} study blocks (${data.summary.total_planned_minutes} min total).`
      );
      await loadSchedule();
    } catch (err) {
      setError(err.message || "Could not generate study schedule.");
    } finally {
      setGenerating(false);
    }
  }

  async function handleExportCalendar(event) {
    event.preventDefault();
    if (exportInFlightRef.current) return;

    setExportError("");
    setExportSuccess("");

    if (!includePlanned && !includeCompleted && !includeTasks) {
      setExportError(
        "Select at least one item type (planned sessions, completed sessions, or task deadlines) before exporting."
      );
      return;
    }

    if (exportStartDate && exportEndDate && exportEndDate < exportStartDate) {
      setExportError("Export end date must be on or after the start date.");
      return;
    }

    exportInFlightRef.current = true;
    setExporting(true);

    try {
      const { blob, filename } = await downloadScheduleIcs({
        includePlanned,
        includeCompleted,
        includeTasks,
        startDate: exportStartDate,
        endDate: exportEndDate,
      });
      triggerBlobDownload(blob, filename);
      setExportSuccess(
        `Exported ${filename}. Import it into Google Calendar, Apple Calendar, or Outlook.`
      );
    } catch (err) {
      setExportError(err.message || "Could not export calendar (.ics) file.");
    } finally {
      exportInFlightRef.current = false;
      setExporting(false);
    }
  }

  async function handleSessionStatus(sessionId, newStatus) {
    setError("");
    setNotice("");
    try {
      await updateStudySession(sessionId, { status: newStatus });
      if (newStatus === "MISSED" || newStatus === "SKIPPED") {
        setNeedsRebalanceHint(true);
        setNotice(
          `Session marked ${newStatus}. Click "Generate / Rebalance Plan" to move remaining work into upcoming days.`
        );
      } else {
        setNotice(`Session marked ${newStatus}.`);
      }
      await loadSchedule();
    } catch (err) {
      setError(err.message || "Could not update session.");
    }
  }

  async function handleCompleteFromTimer(sessionId, payload) {
    setError("");
    setNotice("");
    await updateStudySession(sessionId, payload);
    setNotice("Focused study session marked COMPLETED.");
    await loadSchedule();
  }

  async function handleSaveSessionNotes(sessionId, notesText) {
    const updatedSession = await updateStudySession(sessionId, {
      notes: notesText,
    });
    setTodaySummary((prev) =>
      prev
        ? {
            ...prev,
            sessions: prev.sessions.map((item) =>
              item.id === sessionId
                ? { ...item, notes: updatedSession.notes }
                : item
            ),
          }
        : prev
    );
    setWeekSessions((prev) =>
      prev.map((item) =>
        item.id === sessionId ? { ...item, notes: updatedSession.notes } : item
      )
    );
  }

  function handleFocusSessionInTimer(session) {
    focusNonceRef.current += 1;
    setTimerFocusRequest({
      sessionId: session.id,
      nonce: focusNonceRef.current,
    });
  }

  const groupedWeek = useMemo(
    () => groupSessionsByDaySegments(weekSessions, weekDateKeys),
    [weekSessions, weekDateKeys]
  );

  const hasTimezoneMismatch = useMemo(
    () =>
      weekSessions.some(
        (s) => s.status === "PLANNED" && s.scheduled_timezone !== activeTimeZone
      ),
    [weekSessions, activeTimeZone]
  );

  const todayPct =
    todaySummary && todaySummary.daily_limit_minutes > 0
      ? Math.min(
          100,
          Math.round(
            (todaySummary.completed_minutes / todaySummary.daily_limit_minutes) * 100
          )
        )
      : 0;

  return (
    <div className="app-layout">
      <Navbar />

      <main className="container">
        <section className="page-header">
          <div>
            <h1>Smart Study Plan</h1>
            <p className="subtitle">
              Deterministic daily schedule in your saved timezone:{" "}
              <strong>{activeTimeZone}</strong>
            </p>
          </div>
          <Link to="/courses" className="secondary-button link-button">
            Manage Courses &amp; Tasks
          </Link>
        </section>

        {error && <div className="status-banner error">{error}</div>}
        {notice && <div className="status-banner success">{notice}</div>}

        {hasTimezoneMismatch && (
          <div className="status-banner warning">
            Your saved timezone changed since some future sessions were generated.
            Click <strong>Generate / Rebalance Plan</strong> to realign future
            blocks to {activeTimeZone}.
          </div>
        )}

        {needsRebalanceHint && (
          <div className="status-banner warning toolbar-row">
            <span>
              You marked a session as missed or skipped. Rebalance to reschedule
              remaining study time cleanly.
            </span>
            <button
              type="button"
              className="primary-button small-btn"
              onClick={() => handleGenerate()}
              disabled={generating}
            >
              {generating ? "Rebalancing..." : "Rebalance Now"}
            </button>
          </div>
        )}

        {/* Controls Card */}
        <section className="card section-spacer">
          <div className="toolbar-row section-spacer">
            <div>
              <h2 className="card-heading">Schedule Generator Controls</h2>
              <p className="field-hint">
                Pre-filled from your{" "}
                <Link to="/settings" className="text-link">
                  saved preferences
                </Link>
                . Editing here applies to this generation run only.
              </p>
            </div>
            {isUsingCustomOverrides && (
              <button
                type="button"
                className="secondary-button small-btn"
                onClick={handleResetDefaults}
                disabled={generating}
              >
                Reset to Saved Defaults
              </button>
            )}
          </div>
          <form className="stack-form" onSubmit={handleGenerate}>
            <div className="form-row">
              <div className="form-field">
                <label htmlFor="sched-horizon">Planning Horizon (days)</label>
                <input
                  id="sched-horizon"
                  type="number"
                  min={1}
                  max={60}
                  step={1}
                  required
                  value={horizonDays}
                  onChange={handleOverrideChange(setHorizonDays)}
                />
              </div>

              <div className="form-field">
                <label htmlFor="sched-weekday-start">
                  Weekday Start Hour (0–23)
                </label>
                <input
                  id="sched-weekday-start"
                  type="number"
                  min={0}
                  max={23}
                  step={1}
                  required
                  value={weekdayStartHour}
                  onChange={handleOverrideChange(setWeekdayStartHour)}
                />
              </div>

              <div className="form-field">
                <label htmlFor="sched-weekend-start">
                  Weekend Start Hour (0–23)
                </label>
                <input
                  id="sched-weekend-start"
                  type="number"
                  min={0}
                  max={23}
                  step={1}
                  required
                  value={weekendStartHour}
                  onChange={handleOverrideChange(setWeekendStartHour)}
                />
              </div>

              <div className="form-field">
                <label htmlFor="sched-break">Break Between Blocks (min)</label>
                <input
                  id="sched-break"
                  type="number"
                  min={0}
                  max={30}
                  step={1}
                  required
                  value={breakMinutes}
                  onChange={handleOverrideChange(setBreakMinutes)}
                />
              </div>
            </div>

            <div className="toolbar-actions">
              <button
                type="submit"
                className="primary-button"
                disabled={generating}
              >
                {generating
                  ? "Generating Plan..."
                  : "Generate / Rebalance Plan"}
              </button>
              <span className="muted-meta">
                Respects your {user?.weekday_max_minutes} min weekday /{" "}
                {user?.weekend_max_minutes} min weekend limits &amp;{" "}
                {user?.default_session_minutes} min blocks.
              </span>
            </div>
          </form>

          {summaryInfo && summaryInfo.total_sessions_created === 0 && warnings.length === 0 && (
            <p className="muted-note">
              No incomplete tasks in your active semester needed scheduling.
            </p>
          )}
        </section>

        {/* Calendar Export Card */}
        <section className="card section-spacer">
          <h2 className="card-heading">Export Calendar (.ics)</h2>
          <p className="subtitle">
            Download an RFC 5545 iCalendar file for Google Calendar, Apple
            Calendar, or Outlook.
          </p>

          {exportError && (
            <div className="status-banner error">{exportError}</div>
          )}
          {exportSuccess && (
            <div className="status-banner success">{exportSuccess}</div>
          )}

          <form className="stack-form" onSubmit={handleExportCalendar}>
            <div className="export-options-grid">
              <label className="checkbox-row export-option-item">
                <input
                  id="export-include-planned"
                  type="checkbox"
                  checked={includePlanned}
                  onChange={(e) => {
                    setIncludePlanned(e.target.checked);
                    setExportError("");
                  }}
                />
                <span>Planned study sessions</span>
              </label>

              <label className="checkbox-row export-option-item">
                <input
                  id="export-include-completed"
                  type="checkbox"
                  checked={includeCompleted}
                  onChange={(e) => {
                    setIncludeCompleted(e.target.checked);
                    setExportError("");
                  }}
                />
                <span>Completed study sessions</span>
              </label>

              <label className="checkbox-row export-option-item">
                <input
                  id="export-include-tasks"
                  type="checkbox"
                  checked={includeTasks}
                  onChange={(e) => {
                    setIncludeTasks(e.target.checked);
                    setExportError("");
                  }}
                />
                <span>Incomplete assignment &amp; exam deadlines</span>
              </label>
            </div>

            <div className="form-row">
              <div className="form-field">
                <label htmlFor="export-start-date">
                  From Date (optional, {activeTimeZone})
                </label>
                <input
                  id="export-start-date"
                  type="date"
                  value={exportStartDate}
                  onChange={(e) => setExportStartDate(e.target.value)}
                />
              </div>

              <div className="form-field">
                <label htmlFor="export-end-date">
                  To Date (optional, {activeTimeZone})
                </label>
                <input
                  id="export-end-date"
                  type="date"
                  value={exportEndDate}
                  onChange={(e) => setExportEndDate(e.target.value)}
                />
              </div>
            </div>

            {!includePlanned && !includeCompleted && !includeTasks && (
              <p className="field-hint field-hint-warning">
                Select at least one item type above to enable calendar export.
              </p>
            )}

            <div className="toolbar-actions">
              <button
                type="submit"
                className="secondary-button"
                disabled={
                  exporting ||
                  (!includePlanned && !includeCompleted && !includeTasks)
                }
              >
                {exporting ? "Exporting .ics..." : "Download .ics Calendar"}
              </button>
              <span className="muted-meta">
                Default export includes upcoming &amp; in-progress planned blocks.
              </span>
            </div>
          </form>
        </section>

        {/* Warnings & Overload Alerts */}
        {warnings.length > 0 && (
          <section className="card section-spacer">
            <h2 className="card-heading">Schedule Alerts ({warnings.length})</h2>
            <ul className="item-list">
              {warnings.map((w, idx) => (
                <li
                  key={`${w.warning_type}-${w.task_id}-${idx}`}
                  className={`item-row warning-row warning-${w.warning_type.toLowerCase()}`}
                >
                  <div>
                    <span className="warning-badge">{w.warning_type}</span>{" "}
                    <span>{w.message}</span>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        )}

        {/* Persistent Live Workload Health */}
        <WorkloadHealthCard
          health={workloadHealth}
          loading={loadingHealth}
          error={healthError}
          compact
          showActions={false}
        />

        <FocusTimerCard
          sessions={todaySummary?.sessions || []}
          focusRequest={timerFocusRequest}
          onSelectedSessionChange={setActiveTimerSessionId}
          onCompleteSession={handleCompleteFromTimer}
          onRefreshSchedule={loadSchedule}
        />

        {/* Today's Plan */}
        <section className="card section-spacer">
          <div className="toolbar-row section-spacer">
            <div>
              <h2 className="card-heading">
                Today&apos;s Study Plan ({todaySummary?.date || todayKey})
              </h2>
              <p className="muted-meta">
                Completed: {todaySummary?.completed_minutes ?? 0} min • Planned:{" "}
                {todaySummary?.planned_minutes ?? 0} min • Daily Limit:{" "}
                {todaySummary?.daily_limit_minutes ?? user?.weekday_max_minutes} min
              </p>
            </div>
          </div>

          <div className="progress-track">
            <div
              className="progress-fill"
              style={{ width: `${todayPct}%`, backgroundColor: "#059669" }}
            />
          </div>

          {loading ? (
            <p className="subtitle">Loading today&apos;s plan...</p>
          ) : !todaySummary || todaySummary.sessions.length === 0 ? (
            <p className="subtitle">
              No sessions scheduled for today. Click{" "}
              <strong>Generate / Rebalance Plan</strong> above if you have open
              assignments or exams.
            </p>
          ) : (
            <ul className="item-list">
              {todaySummary.sessions.map((session) => {
                const todaySeg =
                  session.day_segments.find((seg) => seg.local_date === todaySummary.date) ||
                  session.day_segments[0];
                return (
                  <li key={session.id} className="item-row task-item-row">
                    <div className="item-main">
                      <div className="task-title-line">
                        <span
                          className="course-code-badge"
                          style={{
                            backgroundColor: session.course_color_hex || "#2563eb",
                          }}
                        >
                          {session.course_code || "COURSE"}
                        </span>
                        <span
                          className={`session-status-pill status-${session.status.toLowerCase()}`}
                        >
                          {session.status}
                        </span>
                        <span
                          className={
                            session.status === "COMPLETED"
                              ? "strike-text"
                              : "item-title"
                          }
                        >
                          {session.title}
                        </span>
                      </div>

                      <div className="muted-meta">
                        {todaySeg
                          ? `${todaySeg.start_label} – ${todaySeg.end_label}`
                          : `${session.local_start_time} – ${session.local_end_time}`}{" "}
                        • {session.duration_minutes} min total
                        {session.crosses_midnight ? " • Spans midnight" : ""}
                      </div>

                      <SessionNotesEditor
                        session={session}
                        onSaveNotes={handleSaveSessionNotes}
                      />
                    </div>

                    <div className="task-controls">
                      {session.status === "PLANNED" && (
                        <button
                          type="button"
                          className="secondary-button small-btn"
                          disabled={activeTimerSessionId === session.id}
                          onClick={() => handleFocusSessionInTimer(session)}
                        >
                          {activeTimerSessionId === session.id
                            ? "In Timer"
                            : "Focus"}
                        </button>
                      )}
                      {session.status !== "COMPLETED" && (
                        <button
                          type="button"
                          className="primary-button small-btn"
                          onClick={() =>
                            handleSessionStatus(session.id, "COMPLETED")
                          }
                        >
                          Complete
                        </button>
                      )}
                      {session.status !== "MISSED" && (
                        <button
                          type="button"
                          className="danger-button small-btn"
                          onClick={() => handleSessionStatus(session.id, "MISSED")}
                        >
                          Missed
                        </button>
                      )}
                      {session.status !== "SKIPPED" && (
                        <button
                          type="button"
                          className="secondary-button small-btn"
                          onClick={() => handleSessionStatus(session.id, "SKIPPED")}
                        >
                          Skip
                        </button>
                      )}
                      {session.status !== "PLANNED" && (
                        <button
                          type="button"
                          className="secondary-button small-btn"
                          onClick={() => handleSessionStatus(session.id, "PLANNED")}
                        >
                          Reset
                        </button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        {/* Weekly Calendar Grid */}
        <section className="card">
          <div className="toolbar-row section-spacer">
            <h2 className="card-heading">7-Day Weekly Calendar</h2>
            <div className="toolbar-actions">
              <button
                type="button"
                className="secondary-button"
                onClick={() =>
                  setWeekStartKey(addDaysToDateKey(weekStartKey, -7))
                }
              >
                ← Prev 7 Days
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() => setWeekStartKey(todayKey)}
              >
                This Week
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() =>
                  setWeekStartKey(addDaysToDateKey(weekStartKey, 7))
                }
              >
                Next 7 Days →
              </button>
            </div>
          </div>

          <div className="weekly-grid">
            {weekDateKeys.map((dateKey) => {
              const dayItems = groupedWeek[dateKey] || [];
              const dayMinutes = dayItems.reduce(
                (acc, item) =>
                  item.session.status === "COMPLETED" ||
                  item.session.status === "PLANNED"
                    ? acc + item.segment.duration_minutes
                    : acc,
                0
              );
              const isToday = dateKey === todayKey;

              return (
                <div
                  key={dateKey}
                  className={isToday ? "week-day-col today-col" : "week-day-col"}
                >
                  <div className="week-day-header">
                    <strong>{formatDateKeyHeader(dateKey)}</strong>
                    <span className="muted-meta">{dayMinutes}m</span>
                  </div>

                  {dayItems.length === 0 ? (
                    <p className="muted-meta empty-day-note">No blocks</p>
                  ) : (
                    <div className="week-blocks-list">
                      {dayItems.map(({ session, segment }) => (
                        <div
                          key={`${session.id}-${segment.local_date}-${segment.segment_start_utc}`}
                          className={`week-session-card status-${session.status.toLowerCase()}`}
                          style={{
                            borderLeft: `4px solid ${
                              session.course_color_hex || "#2563eb"
                            }`,
                          }}
                          title={`UTC: ${segment.segment_start_utc} to ${segment.segment_end_utc}`}
                        >
                          <div className="week-block-time">
                            {segment.start_label} – {segment.end_label} (
                            {segment.duration_minutes}m)
                          </div>
                          <div className="week-block-title">{session.title}</div>
                          <div className="week-block-meta">
                            <span>{session.status}</span>
                            {segment.is_continuation && <span>← continued</span>}
                            {segment.continues_next_day && <span>continues →</span>}
                          </div>
                          {session.notes && (
                            <div className="week-block-note" title={session.notes}>
                              Note: {session.notes}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      </main>
    </div>
  );
}
