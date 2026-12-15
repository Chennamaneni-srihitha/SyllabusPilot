import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  computeWeeklyBarScale,
  formatMinutesDuration,
  getStudyAnalytics,
  getWorkloadHealth,
} from "../api/analytics.js";
import { apiRequest } from "../api/client.js";
import Navbar from "../components/Navbar.jsx";
import WorkloadHealthCard from "../components/WorkloadHealthCard.jsx";

export default function AnalyticsPage() {
  const [weeks, setWeeks] = useState(6);
  const [semesterId, setSemesterId] = useState("");
  const [semesters, setSemesters] = useState([]);

  const [analytics, setAnalytics] = useState(null);
  const [health, setHealth] = useState(null);
  const [loadingAnalytics, setLoadingAnalytics] = useState(true);
  const [loadingHealth, setLoadingHealth] = useState(true);
  const [analyticsError, setAnalyticsError] = useState("");
  const [healthError, setHealthError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    apiRequest("/api/semesters", { signal: controller.signal })
      .then((list) => setSemesters(Array.isArray(list) ? list : []))
      .catch(() => {
        // Non-fatal: analytics works with default active-semester scope.
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();

    async function loadAnalyticsPage() {
      setLoadingAnalytics(true);
      setLoadingHealth(true);
      setAnalyticsError("");
      setHealthError("");

      const scopeArg = semesterId ? Number(semesterId) : null;

      const [summaryRes, healthRes] = await Promise.allSettled([
        getStudyAnalytics(
          { weeks: Number(weeks), semesterId: scopeArg },
          { signal: controller.signal }
        ),
        getWorkloadHealth(
          { semesterId: scopeArg },
          { signal: controller.signal }
        ),
      ]);

      if (controller.signal.aborted) return;

      if (summaryRes.status === "fulfilled") {
        setAnalytics(summaryRes.value);
      } else if (summaryRes.reason?.name !== "AbortError") {
        setAnalytics(null);
        setAnalyticsError(
          summaryRes.reason?.message || "Failed to load study analytics."
        );
      }

      if (healthRes.status === "fulfilled") {
        setHealth(healthRes.value);
      } else if (healthRes.reason?.name !== "AbortError") {
        setHealth(null);
        setHealthError(
          healthRes.reason?.message || "Failed to load workload health."
        );
      }

      setLoadingAnalytics(false);
      setLoadingHealth(false);
    }

    loadAnalyticsPage();
    return () => controller.abort();
  }, [weeks, semesterId]);

  const weeklyChart = useMemo(
    () => computeWeeklyBarScale(analytics?.weekly_activity || []),
    [analytics]
  );

  return (
    <div className="app-layout">
      <Navbar />

      <main className="container">
        <section className="page-header">
          <div>
            <h1>Study Analytics &amp; Progress</h1>
            <p className="subtitle">
              {analytics
                ? `Window: ${analytics.window_start_date} to ${analytics.window_end_date} • Timezone: ${analytics.timezone}`
                : "Timezone-aware weekly study progress, adherence, and task coverage."}
            </p>
          </div>
          <div className="toolbar-actions">
            <Link to="/schedule" className="primary-button link-button">
              Open Study Plan
            </Link>
            <Link to="/tasks" className="secondary-button link-button">
              View Tasks
            </Link>
          </div>
        </section>

        {/* Scope & Window Controls */}
        <section className="card section-spacer">
          <div className="form-row">
            <div className="form-field">
              <label htmlFor="analytics-weeks">Analytics Window</label>
              <select
                id="analytics-weeks"
                value={weeks}
                onChange={(e) => setWeeks(Number(e.target.value))}
              >
                <option value={4}>Last 4 weeks</option>
                <option value={6}>Last 6 weeks</option>
                <option value={8}>Last 8 weeks</option>
                <option value={12}>Last 12 weeks</option>
              </select>
            </div>

            <div className="form-field">
              <label htmlFor="analytics-semester">Semester Scope</label>
              <select
                id="analytics-semester"
                value={semesterId}
                onChange={(e) => setSemesterId(e.target.value)}
              >
                <option value="">Default (Active Semester or All)</option>
                {semesters.map((sem) => (
                  <option key={sem.id} value={sem.id}>
                    {sem.name}
                    {sem.is_active ? " (Active)" : ""}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </section>

        {/* Independent Live Workload Health */}
        <WorkloadHealthCard
          health={health}
          loading={loadingHealth}
          error={healthError}
        />

        {analyticsError && (
          <div className="status-banner error section-spacer">
            {analyticsError}
          </div>
        )}

        {loadingAnalytics ? (
          <section className="card">
            <p className="subtitle">Loading study analytics...</p>
          </section>
        ) : !analytics ? null : !analytics.has_academic_work ? (
          <section className="card">
            <h2 className="card-heading">No Academic Activity in Scope</h2>
            <p className="subtitle section-spacer">
              Add a course, create assignments or exams, and generate a study plan
              to unlock weekly study charts and course breakdowns.
            </p>
            {(analytics.streak.current_streak_days > 0 ||
              analytics.streak.longest_streak_days > 0) && (
              <p className="muted-meta section-spacer">
                Overall Study Streak (all semesters):{" "}
                <strong>{analytics.streak.current_streak_days} day(s)</strong>{" "}
                current •{" "}
                <strong>{analytics.streak.longest_streak_days} day(s)</strong>{" "}
                best.
              </p>
            )}
            <Link to="/courses" className="primary-button link-button">
              Manage Courses &amp; Tasks
            </Link>
          </section>
        ) : (
          <>
            {/* Top KPI Summary Cards */}
            <section className="kpi-grid section-spacer" aria-label="Key Study Metrics">
              <div className="card kpi-card">
                <div className="kpi-label">Completed Study Time</div>
                <div className="kpi-value">
                  {formatMinutesDuration(analytics.completed_minutes)}
                </div>
                <div className="muted-meta">
                  {formatMinutesDuration(analytics.planned_minutes)} upcoming planned
                </div>
              </div>

              <div className="card kpi-card">
                <div className="kpi-label">Weekly Adherence</div>
                <div className="kpi-value">{analytics.adherence_percent}%</div>
                <div className="muted-meta">
                  {formatMinutesDuration(analytics.missed_minutes)} missed •{" "}
                  {formatMinutesDuration(analytics.skipped_minutes)} skipped
                </div>
              </div>

              <div className="card kpi-card">
                <div className="kpi-label">Study Streak (All Terms)</div>
                <div className="kpi-value">
                  {analytics.streak.current_streak_days} day(s)
                </div>
                <div className="muted-meta">
                  Best: {analytics.streak.longest_streak_days} day(s) •{" "}
                  {analytics.streak.active_days_in_window}/
                  {analytics.streak.days_elapsed_in_window} days active (
                  {analytics.streak.consistency_percent}%)
                </div>
              </div>

              <div className="card kpi-card">
                <div className="kpi-label">Task Completion</div>
                <div className="kpi-value">
                  {analytics.task_summary.completed_tasks}/
                  {analytics.task_summary.total_tasks} (
                  {analytics.task_summary.completion_percent}%)
                </div>
                <div className="muted-meta">
                  {analytics.task_summary.overdue_tasks} overdue •{" "}
                  {formatMinutesDuration(analytics.task_summary.remaining_minutes)}{" "}
                  remaining
                </div>
              </div>
            </section>

            {/* Weekly Study Activity & Task Cohort Chart */}
            <section className="card section-spacer" aria-label="Weekly Study Time">
              <div className="toolbar-row section-spacer">
                <div>
                  <h2 className="card-heading">
                    Weekly Study Activity (Monday–Sunday, {analytics.timezone})
                  </h2>
                  <p className="muted-meta">
                    Completed, upcoming planned, and missed/skipped/unmarked past
                    study minutes per week.
                  </p>
                </div>
                <div className="chart-legend">
                  <span className="legend-item">
                    <span className="legend-dot legend-completed" /> Completed
                  </span>
                  <span className="legend-item">
                    <span className="legend-dot legend-planned" /> Planned
                  </span>
                  <span className="legend-item">
                    <span className="legend-dot legend-other" /> Missed / Past Unmarked
                  </span>
                </div>
              </div>

              <div
                className="weekly-chart-grid"
                role="region"
                aria-label="Weekly study minutes bar chart"
              >
                {weeklyChart.buckets.map((week) => {
                  const summaryLabel = `${week.label} (${week.week_start} to ${
                    week.week_end
                  }): ${formatMinutesDuration(
                    week.completed_minutes
                  )} completed, ${formatMinutesDuration(
                    week.planned_minutes
                  )} planned, ${week.adherence_percent}% adherence, ${
                    week.tasks_due_completed
                  }/${week.tasks_due_total} due tasks done`;

                  return (
                    <div
                      key={week.week_start}
                      className="weekly-bar-col"
                      title={summaryLabel}
                    >
                      <div className="weekly-bar-total muted-meta">
                        {formatMinutesDuration(week.totalMinutes)}
                      </div>
                      <div
                        className="weekly-bar-track"
                        aria-label={summaryLabel}
                      >
                        <div className="weekly-bar-stack">
                          {week.otherPastHeightPct > 0 && (
                            <div
                              className="bar-segment-other"
                              style={{ height: `${week.otherPastHeightPct}%` }}
                            />
                          )}
                          {week.plannedHeightPct > 0 && (
                            <div
                              className="bar-segment-planned"
                              style={{ height: `${week.plannedHeightPct}%` }}
                            />
                          )}
                          {week.completedHeightPct > 0 && (
                            <div
                              className="bar-segment-completed"
                              style={{ height: `${week.completedHeightPct}%` }}
                            />
                          )}
                        </div>
                      </div>
                      <div className="weekly-bar-label">{week.label}</div>
                      <div className="muted-meta weekly-bar-sub">
                        {week.adherence_percent}% adh.
                      </div>
                      <div className="muted-meta weekly-bar-sub">
                        Due: {week.tasks_due_completed}/{week.tasks_due_total}
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>

            {/* Course Distribution & Task Type Progress */}
            <div className="dashboard-grid section-spacer">
              <section className="card" aria-label="Course Study Distribution">
                <h2 className="card-heading">Course-Wise Study Distribution</h2>
                {analytics.course_distribution.length === 0 ? (
                  <p className="subtitle">No courses in this semester scope.</p>
                ) : (
                  <ul className="distribution-list">
                    {analytics.course_distribution.map((course) => (
                      <li key={course.course_id} className="distribution-item">
                        <div className="toolbar-row">
                          <div>
                            <span
                              className="course-code-badge"
                              style={{ backgroundColor: course.color_hex }}
                            >
                              {course.code}
                            </span>{" "}
                            <Link
                              to={`/courses/${course.course_id}`}
                              className="text-link"
                            >
                              {course.title}
                            </Link>
                          </div>
                          <span className="muted-meta">
                            {formatMinutesDuration(course.total_active_minutes)} (
                            {course.share_percent}%)
                          </span>
                        </div>

                        <div
                          className="progress-track"
                          role="progressbar"
                          aria-valuemin={0}
                          aria-valuemax={100}
                          aria-valuenow={Math.round(course.share_percent)}
                          aria-label={`${course.code} study share ${course.share_percent}%`}
                        >
                          <div
                            className="progress-fill"
                            style={{
                              width: `${course.share_percent}%`,
                              backgroundColor: course.color_hex,
                            }}
                          />
                        </div>

                        <div className="muted-meta">
                          {formatMinutesDuration(course.completed_minutes)} done •{" "}
                          {formatMinutesDuration(course.planned_minutes)} planned •{" "}
                          {course.completed_task_count}/{course.task_count} tasks •{" "}
                          {course.completed_topic_count}/{course.topic_count} topics
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section className="card" aria-label="Assignment and Exam Progress">
                <h2 className="card-heading">Assignment &amp; Exam Progress</h2>
                {analytics.task_type_breakdown.length === 0 ? (
                  <p className="subtitle">No tasks in this semester scope.</p>
                ) : (
                  <ul className="distribution-list">
                    {analytics.task_type_breakdown.map((item) => {
                      const coveragePct =
                        item.estimated_minutes > 0
                          ? Math.min(
                              100,
                              Math.round(
                                ((item.completed_minutes + item.planned_minutes) /
                                  item.estimated_minutes) *
                                  100
                              )
                            )
                          : 0;
                      return (
                        <li key={item.task_type} className="distribution-item">
                          <div className="toolbar-row">
                            <span
                              className={`type-pill type-${item.task_type.toLowerCase()}`}
                            >
                              {item.task_type}
                            </span>
                            <span className="muted-meta">
                              {item.completed_tasks}/{item.total_tasks} completed (
                              {item.completion_percent}%)
                            </span>
                          </div>

                          <div
                            className="progress-track"
                            role="progressbar"
                            aria-valuemin={0}
                            aria-valuemax={100}
                            aria-valuenow={Math.round(item.completion_percent)}
                            aria-label={`${item.task_type} completion ${item.completion_percent}%`}
                          >
                            <div
                              className="progress-fill"
                              style={{
                                width: `${item.completion_percent}%`,
                                backgroundColor: "#059669",
                              }}
                            />
                          </div>

                          <div className="muted-meta">
                            Study coverage: {formatMinutesDuration(item.completed_minutes)}{" "}
                            done + {formatMinutesDuration(item.planned_minutes)} planned /{" "}
                            {formatMinutesDuration(item.estimated_minutes)} est ({coveragePct}%)
                            {item.overdue_tasks > 0
                              ? ` • ${item.overdue_tasks} overdue`
                              : ""}
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </section>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
