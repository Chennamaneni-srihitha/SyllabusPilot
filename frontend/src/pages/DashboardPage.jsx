import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  formatMinutesDuration,
  getStudyAnalytics,
  getWorkloadHealth,
} from "../api/analytics.js";
import { apiRequest } from "../api/client.js";
import Navbar from "../components/Navbar.jsx";
import OnboardingChecklistCard from "../components/OnboardingChecklistCard.jsx";
import WorkloadHealthCard from "../components/WorkloadHealthCard.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { formatUtcInTimeZone, resolveValidTimeZone } from "../utils/datetime.js";

export default function DashboardPage() {
  const { user } = useAuth();
  const activeTimeZone = resolveValidTimeZone(user?.timezone);

  const [semesters, setSemesters] = useState([]);
  const [activeSemester, setActiveSemester] = useState(null);
  const [courses, setCourses] = useState([]);
  const [allTasks, setAllTasks] = useState([]);
  const [upcomingTasks, setUpcomingTasks] = useState([]);
  const [todayPlan, setTodayPlan] = useState(null);
  const [loadingData, setLoadingData] = useState(true);
  const [coreError, setCoreError] = useState("");

  const [workloadHealth, setWorkloadHealth] = useState(null);
  const [analyticsSummary, setAnalyticsSummary] = useState(null);
  const [loadingAnalytics, setLoadingAnalytics] = useState(true);
  const [healthError, setHealthError] = useState("");
  const [summaryError, setSummaryError] = useState("");

  useEffect(() => {
    const controller = new AbortController();

    async function loadCoreDashboard() {
      setLoadingData(true);
      setCoreError("");
      try {
        const [semList, taskList, todaySchedule] = await Promise.all([
          apiRequest("/api/semesters", { signal: controller.signal }),
          apiRequest("/api/tasks", { signal: controller.signal }),
          apiRequest("/api/schedule/today", { signal: controller.signal }),
        ]);

        const active = semList.find((s) => s.is_active) || semList[0] || null;
        setSemesters(semList);
        setActiveSemester(active);
        setAllTasks(taskList);
        setTodayPlan(todaySchedule);

        if (active) {
          const courseList = await apiRequest(
            `/api/courses?semester_id=${active.id}`,
            { signal: controller.signal }
          );
          setCourses(courseList);
        } else {
          setCourses([]);
        }

        setUpcomingTasks(
          taskList.filter((t) => t.status !== "COMPLETED").slice(0, 5)
        );
      } catch (err) {
        if (err.name !== "AbortError") {
          setSemesters([]);
          setActiveSemester(null);
          setCourses([]);
          setAllTasks([]);
          setUpcomingTasks([]);
          setTodayPlan(null);
          setCoreError(err?.message || "Failed to load dashboard data.");
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoadingData(false);
        }
      }
    }

    async function loadAnalyticsOverview() {
      setLoadingAnalytics(true);
      setHealthError("");
      setSummaryError("");
      const [healthRes, summaryRes] = await Promise.allSettled([
        getWorkloadHealth({}, { signal: controller.signal }),
        getStudyAnalytics({ weeks: 4 }, { signal: controller.signal }),
      ]);

      if (controller.signal.aborted) return;

      if (healthRes.status === "fulfilled") {
        setWorkloadHealth(healthRes.value);
      } else if (healthRes.reason?.name !== "AbortError") {
        setWorkloadHealth(null);
        setHealthError(
          healthRes.reason?.message || "Could not load workload health."
        );
      }

      if (summaryRes.status === "fulfilled") {
        setAnalyticsSummary(summaryRes.value);
      } else if (summaryRes.reason?.name !== "AbortError") {
        setAnalyticsSummary(null);
        setSummaryError(
          summaryRes.reason?.message || "Could not load study summary."
        );
      }

      setLoadingAnalytics(false);
    }

    loadCoreDashboard();
    loadAnalyticsOverview();
    return () => controller.abort();
  }, []);

  return (
    <div className="app-layout">
      <Navbar />

      <main className="container">
        <section className="page-header">
          <div>
            <h1>Welcome back, {user?.name}</h1>
            <p className="subtitle">
              {activeSemester
                ? `Active Semester: ${activeSemester.name} (${activeSemester.start_date} to ${activeSemester.end_date})`
                : "Create your first semester and courses to start planning."}
            </p>
          </div>
          <div className="toolbar-actions">
            <Link to="/schedule" className="primary-button link-button">
              Open Study Plan
            </Link>
            <Link to="/courses" className="secondary-button link-button">
              Manage Courses
            </Link>
            <Link to="/settings" className="secondary-button link-button">
              Preferences
            </Link>
          </div>
        </section>

        <OnboardingChecklistCard
          user={user}
          semesters={semesters}
          courses={courses}
          allTasks={allTasks}
          todayPlan={todayPlan}
          analyticsSummary={analyticsSummary}
          loading={loadingData}
          error={coreError}
        />

        <WorkloadHealthCard
          health={workloadHealth}
          loading={loadingAnalytics}
          error={healthError}
        />

        {(analyticsSummary || summaryError) && (
          <section className="card section-spacer" aria-label="Study and Task Overview">
            <div className="toolbar-row section-spacer">
              <div>
                <h2 className="card-heading">Task &amp; Study Progress (Last 4 Weeks)</h2>
                <p className="muted-meta">
                  {analyticsSummary?.scope_semester_name
                    ? `Scoped to ${analyticsSummary.scope_semester_name}`
                    : "All courses"}
                </p>
              </div>
              <Link to="/analytics" className="text-link">
                View full analytics →
              </Link>
            </div>

            {summaryError ? (
              <div className="status-banner error">{summaryError}</div>
            ) : (
              <div className="kpi-grid">
                <div className="kpi-tile">
                  <div className="kpi-label">Tasks Completed</div>
                  <div className="kpi-value">
                    {analyticsSummary.task_summary.completed_tasks}/
                    {analyticsSummary.task_summary.total_tasks}
                  </div>
                  <div className="muted-meta">
                    {analyticsSummary.task_summary.pending_tasks} pending •{" "}
                    {analyticsSummary.task_summary.overdue_tasks} overdue
                  </div>
                </div>

                <div className="kpi-tile">
                  <div className="kpi-label">Study Time (4w)</div>
                  <div className="kpi-value">
                    {formatMinutesDuration(analyticsSummary.completed_minutes)}
                  </div>
                  <div className="muted-meta">
                    {formatMinutesDuration(analyticsSummary.planned_minutes)} planned •{" "}
                    {analyticsSummary.adherence_percent}% adherence
                  </div>
                </div>

                <div className="kpi-tile">
                  <div className="kpi-label">Study Streak</div>
                  <div className="kpi-value">
                    {analyticsSummary.streak.current_streak_days} day(s)
                  </div>
                  <div className="muted-meta">
                    Best: {analyticsSummary.streak.longest_streak_days} day(s) •{" "}
                    {analyticsSummary.streak.consistency_percent}% active
                  </div>
                </div>
              </div>
            )}
          </section>
        )}

        <section className="card section-spacer">
          <div className="toolbar-row section-spacer">
            <div>
              <h2 className="card-heading">
                Today&apos;s Study Plan ({todayPlan?.date || "Today"})
              </h2>
              <p className="muted-meta">
                {todayPlan
                  ? `${todayPlan.completed_minutes} min completed • ${todayPlan.planned_minutes} min planned • ${todayPlan.daily_limit_minutes} min daily limit (${activeTimeZone})`
                  : `Timezone: ${activeTimeZone}`}
              </p>
            </div>
            <Link to="/schedule" className="text-link">
              View full weekly plan →
            </Link>
          </div>

          {loadingData ? (
            <p className="subtitle">Loading today&apos;s schedule...</p>
          ) : !todayPlan || todayPlan.sessions.length === 0 ? (
            <p className="subtitle">
              No study blocks scheduled for today yet.{" "}
              <Link to="/schedule" className="text-link">
                Generate your study plan
              </Link>
              .
            </p>
          ) : (
            <ul className="item-list">
              {todayPlan.sessions.slice(0, 4).map((session) => {
                const seg =
                  session.day_segments.find((s) => s.local_date === todayPlan.date) ||
                  session.day_segments[0];
                return (
                  <li key={session.id} className="item-row">
                    <div>
                      <span
                        className="course-code-badge"
                        style={{
                          backgroundColor: session.course_color_hex || "#2563eb",
                        }}
                      >
                        {session.course_code}
                      </span>{" "}
                      <span className="item-title">{session.title}</span>
                      <div className="muted-meta">
                        {seg
                          ? `${seg.start_label} – ${seg.end_label}`
                          : `${session.local_start_time} – ${session.local_end_time}`}{" "}
                        • {session.duration_minutes} min
                      </div>
                    </div>
                    <span
                      className={`session-status-pill status-${session.status.toLowerCase()}`}
                    >
                      {session.status}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <div className="dashboard-grid section-spacer">
          <section className="card">
            <h2 className="card-heading">Courses ({courses.length})</h2>
            {loadingData ? (
              <p className="subtitle">Loading courses...</p>
            ) : courses.length === 0 ? (
              <p className="subtitle">
                No courses in your active semester yet.{" "}
                <Link to="/courses" className="text-link">
                  Add a course
                </Link>
                .
              </p>
            ) : (
              <ul className="item-list">
                {courses.map((course) => (
                  <li key={course.id} className="item-row">
                    <div>
                      <span
                        className="course-code-badge"
                        style={{ backgroundColor: course.color_hex }}
                      >
                        {course.code}
                      </span>{" "}
                      <Link to={`/courses/${course.id}`} className="text-link">
                        {course.title}
                      </Link>
                    </div>
                    <span className="muted-meta">
                      {course.completed_task_count}/{course.task_count} tasks •{" "}
                      {course.completed_topic_count}/{course.topic_count} topics
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="card">
            <h2 className="card-heading">
              Upcoming Deadlines ({activeTimeZone})
            </h2>
            {loadingData ? (
              <p className="subtitle">Loading deadlines...</p>
            ) : upcomingTasks.length === 0 ? (
              <p className="subtitle">
                No open deadlines! Add assignments or exams inside a course.
              </p>
            ) : (
              <ul className="item-list">
                {upcomingTasks.map((task) => (
                  <li key={task.id} className="item-row">
                    <div>
                      <div className="item-title">
                        {task.course_code ? `${task.course_code}: ` : ""}
                        {task.title}
                      </div>
                      <div className="muted-meta">
                        {formatUtcInTimeZone(task.due_date, activeTimeZone)}
                      </div>
                    </div>
                    <span className={`type-pill type-${task.task_type.toLowerCase()}`}>
                      {task.task_type}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            <p className="muted-note">
              <Link to="/tasks" className="text-link">
                View all tasks →
              </Link>
            </p>
          </section>
        </div>

        <section className="card">
          <h2 className="card-heading">Daily Study Capacity</h2>
          <ul className="details-list">
            <li className="details-row">
              <span className="details-label">Saved Timezone</span>
              <span className="details-value">{activeTimeZone}</span>
            </li>
            <li className="details-row">
              <span className="details-label">Weekday Limit</span>
              <span className="details-value">
                {user?.weekday_max_minutes} min / day
              </span>
            </li>
            <li className="details-row">
              <span className="details-label">Weekend Limit</span>
              <span className="details-value">
                {user?.weekend_max_minutes} min / day
              </span>
            </li>
            <li className="details-row">
              <span className="details-label">Default Study Block</span>
              <span className="details-value">
                {user?.default_session_minutes} min
              </span>
            </li>
          </ul>
        </section>
      </main>
    </div>
  );
}
