import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { apiRequest } from "../api/client.js";
import Navbar from "../components/Navbar.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import {
  addDaysToDateKey,
  formatDateKeyHeader,
  getLocalDateKey,
  groupSessionsByDaySegments,
  resolveValidTimeZone,
} from "../utils/datetime.js";

export default function SchedulePage() {
  const { user } = useAuth();
  const activeTimeZone = resolveValidTimeZone(user?.timezone);

  const todayKey = useMemo(
    () => getLocalDateKey(new Date(), activeTimeZone),
    [activeTimeZone]
  );

  const [weekStartKey, setWeekStartKey] = useState(todayKey);
  const [todaySummary, setTodaySummary] = useState(null);
  const [weekSessions, setWeekSessions] = useState([]);
  const [warnings, setWarnings] = useState([]);
  const [summaryInfo, setSummaryInfo] = useState(null);

  const [horizonDays, setHorizonDays] = useState(21);
  const [weekdayStartHour, setWeekdayStartHour] = useState(18);
  const [weekendStartHour, setWeekendStartHour] = useState(10);
  const [breakMinutes, setBreakMinutes] = useState(10);

  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [needsRebalanceHint, setNeedsRebalanceHint] = useState(false);

  useEffect(() => {
    setWeekStartKey(todayKey);
  }, [todayKey]);

  const weekDateKeys = useMemo(
    () => Array.from({ length: 7 }, (_, idx) => addDaysToDateKey(weekStartKey, idx)),
    [weekStartKey]
  );

  const loadSchedule = useCallback(async () => {
    setLoading(true);
    setError("");
    const weekEndKey = addDaysToDateKey(weekStartKey, 6);

    try {
      const [todayData, rangeData] = await Promise.all([
        apiRequest("/api/schedule/today"),
        apiRequest(
          `/api/schedule?start_date=${weekStartKey}&end_date=${weekEndKey}`
        ),
      ]);
      setTodaySummary(todayData);
      setWeekSessions(rangeData);
    } catch (err) {
      setError(err.message || "Failed to load study schedule.");
    } finally {
      setLoading(false);
    }
  }, [weekStartKey]);

  useEffect(() => {
    loadSchedule();
  }, [loadSchedule]);

  async function handleGenerate(event) {
    if (event) event.preventDefault();
    setError("");
    setNotice("");
    setGenerating(true);

    try {
      const data = await apiRequest("/api/schedule/generate", {
        method: "POST",
        body: {
          horizon_days: Number(horizonDays),
          weekday_start_hour: Number(weekdayStartHour),
          weekend_start_hour: Number(weekendStartHour),
          break_minutes: Number(breakMinutes),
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

  async function handleSessionStatus(sessionId, newStatus) {
    setError("");
    setNotice("");
    try {
      await apiRequest(`/api/sessions/${sessionId}`, {
        method: "PATCH",
        body: { status: newStatus },
      });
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
          <h2 className="card-heading">Schedule Generator Controls</h2>
          <form className="stack-form" onSubmit={handleGenerate}>
            <div className="form-row">
              <div className="form-field">
                <label htmlFor="sched-horizon">Planning Horizon (days)</label>
                <select
                  id="sched-horizon"
                  value={horizonDays}
                  onChange={(e) => setHorizonDays(e.target.value)}
                >
                  <option value={7}>7 days</option>
                  <option value={14}>14 days</option>
                  <option value={21}>21 days (Recommended)</option>
                  <option value={30}>30 days</option>
                </select>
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
                  value={weekdayStartHour}
                  onChange={(e) => setWeekdayStartHour(e.target.value)}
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
                  value={weekendStartHour}
                  onChange={(e) => setWeekendStartHour(e.target.value)}
                />
              </div>

              <div className="form-field">
                <label htmlFor="sched-break">Break Between Blocks (min)</label>
                <input
                  id="sched-break"
                  type="number"
                  min={0}
                  max={30}
                  value={breakMinutes}
                  onChange={(e) => setBreakMinutes(e.target.value)}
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
                    </div>

                    <div className="task-controls">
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
