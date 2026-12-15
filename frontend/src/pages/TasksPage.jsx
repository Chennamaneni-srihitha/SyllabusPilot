import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { isTaskOverdue } from "../api/analytics.js";
import { apiRequest } from "../api/client.js";
import Navbar from "../components/Navbar.jsx";
import TaskCoverageBar from "../components/TaskCoverageBar.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { formatUtcInTimeZone, resolveValidTimeZone } from "../utils/datetime.js";

export default function TasksPage() {
  const { user } = useAuth();
  const activeTimeZone = resolveValidTimeZone(user?.timezone);

  const [tasks, setTasks] = useState([]);
  const [courses, setCourses] = useState([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [courseFilter, setCourseFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadData = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams();
      if (statusFilter) params.set("status", statusFilter);
      if (courseFilter) params.set("course_id", courseFilter);
      const query = params.toString() ? `?${params.toString()}` : "";

      const [taskList, courseList] = await Promise.all([
        apiRequest(`/api/tasks${query}`),
        apiRequest("/api/courses"),
      ]);
      setTasks(taskList);
      setCourses(courseList);
    } catch (err) {
      setError(err.message || "Failed to load tasks.");
    } finally {
      setLoading(false);
    }
  }, [statusFilter, courseFilter]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  async function handleStatusChange(taskId, newStatus) {
    setError("");
    try {
      await apiRequest(`/api/tasks/${taskId}`, {
        method: "PATCH",
        body: { status: newStatus },
      });
      await loadData();
    } catch (err) {
      setError(err.message || "Could not update task status.");
    }
  }

  return (
    <div className="app-layout">
      <Navbar />

      <main className="container">
        <section className="page-header">
          <div>
            <h1>Academic Tasks &amp; Deadlines</h1>
            <p className="subtitle">
              All upcoming deliverables across your courses, displayed in{" "}
              <strong>{activeTimeZone}</strong>.
            </p>
          </div>
          <Link to="/courses" className="primary-button link-button">
            Manage Courses
          </Link>
        </section>

        {error && <div className="status-banner error">{error}</div>}

        <section className="card section-spacer">
          <div className="form-row">
            <div className="form-field">
              <label htmlFor="filter-status">Filter by Status</label>
              <select
                id="filter-status"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                <option value="">All Statuses</option>
                <option value="TODO">To Do</option>
                <option value="IN_PROGRESS">In Progress</option>
                <option value="COMPLETED">Completed</option>
              </select>
            </div>

            <div className="form-field">
              <label htmlFor="filter-course">Filter by Course</label>
              <select
                id="filter-course"
                value={courseFilter}
                onChange={(e) => setCourseFilter(e.target.value)}
              >
                <option value="">All Courses</option>
                {courses.map((course) => (
                  <option key={course.id} value={course.id}>
                    {course.code} — {course.title}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </section>

        <section className="card">
          {loading ? (
            <p className="subtitle">Loading tasks...</p>
          ) : tasks.length === 0 ? (
            <div>
              <h2 className="card-heading">No Matching Tasks</h2>
              <p className="subtitle">
                Open a course on the{" "}
                <Link to="/courses" className="text-link">
                  Courses page
                </Link>{" "}
                to add assignments and exams.
              </p>
            </div>
          ) : (
            <ul className="item-list">
              {tasks.map((task) => (
                <li key={task.id} className="item-row task-item-row">
                  <div className="item-main">
                    <div className="task-title-line">
                      {task.course_code && (
                        <Link
                          to={`/courses/${task.course_id}`}
                          className="course-code-badge link-badge"
                          style={{
                            backgroundColor: task.course_color_hex || "#2563eb",
                          }}
                        >
                          {task.course_code}
                        </Link>
                      )}
                      <span className={`type-pill type-${task.task_type.toLowerCase()}`}>
                        {task.task_type}
                      </span>
                      {isTaskOverdue(task) && (
                        <span className="overdue-pill">OVERDUE</span>
                      )}
                      <span
                        className={
                          task.status === "COMPLETED"
                            ? "strike-text"
                            : "item-title"
                        }
                      >
                        {task.title}
                      </span>
                    </div>
                    <div className="muted-meta">
                      Due: {formatUtcInTimeZone(task.due_date, activeTimeZone)} •{" "}
                      {task.estimated_minutes} min • {task.weight_percent}% weight
                    </div>
                    <TaskCoverageBar task={task} />
                  </div>

                  <div className="task-controls">
                    <select
                      aria-label={`Status for ${task.title}`}
                      value={task.status}
                      onChange={(e) =>
                        handleStatusChange(task.id, e.target.value)
                      }
                    >
                      <option value="TODO">To Do</option>
                      <option value="IN_PROGRESS">In Progress</option>
                      <option value="COMPLETED">Completed</option>
                    </select>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </main>
    </div>
  );
}
