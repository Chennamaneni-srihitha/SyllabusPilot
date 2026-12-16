import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { isTaskOverdue } from "../api/analytics.js";
import { apiRequest } from "../api/client.js";
import ConfirmModal from "../components/ConfirmModal.jsx";
import Navbar from "../components/Navbar.jsx";
import TaskCoverageBar from "../components/TaskCoverageBar.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import {
  formatUtcInTimeZone,
  localInputToUtcIso,
  resolveValidTimeZone,
  utcIsoToLocalInput,
} from "../utils/datetime.js";

const EMPTY_TASK_FORM = {
  title: "",
  task_type: "ASSIGNMENT",
  topic_id: "",
  due_local: "",
  estimated_minutes: 60,
  weight_percent: 10,
  difficulty_override: "",
  status: "TODO",
};

export default function CourseDetailPage() {
  const { courseId } = useParams();
  const { user } = useAuth();
  const activeTimeZone = resolveValidTimeZone(user?.timezone);

  const [course, setCourse] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Topic creation state
  const [chapterName, setChapterName] = useState("");
  const [topicTitle, setTopicTitle] = useState("");
  const [weekNumber, setWeekNumber] = useState("");
  const [savingTopic, setSavingTopic] = useState(false);

  // Task creation / editing state
  const [editingTaskId, setEditingTaskId] = useState(null);
  const [taskForm, setTaskForm] = useState(EMPTY_TASK_FORM);
  const [savingTask, setSavingTask] = useState(false);

  // Accessible delete confirmation modal state
  const [pendingDelete, setPendingDelete] = useState(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const topicsHeadingRef = useRef(null);
  const tasksHeadingRef = useRef(null);

  const loadCourse = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await apiRequest(`/api/courses/${courseId}`);
      setCourse(data);
    } catch (err) {
      setError(err.message || "Could not load course details.");
    } finally {
      setLoading(false);
    }
  }, [courseId]);

  useEffect(() => {
    loadCourse();
  }, [loadCourse]);

  async function handleAddTopic(event) {
    event.preventDefault();
    setError("");
    setNotice("");
    setSavingTopic(true);

    try {
      await apiRequest(`/api/courses/${courseId}/topics`, {
        method: "POST",
        body: {
          chapter_name: chapterName || null,
          title: topicTitle,
          week_number: weekNumber ? Number(weekNumber) : null,
          order_index: course?.topics?.length || 0,
        },
      });
      setChapterName("");
      setTopicTitle("");
      setWeekNumber("");
      setNotice("Syllabus topic added.");
      await loadCourse();
    } catch (err) {
      setError(err.message || "Failed to add topic.");
    } finally {
      setSavingTopic(false);
    }
  }

  async function handleToggleTopic(topic) {
    setError("");
    try {
      await apiRequest(`/api/topics/${topic.id}`, {
        method: "PATCH",
        body: { is_completed: !topic.is_completed },
      });
      await loadCourse();
    } catch (err) {
      setError(err.message || "Failed to update topic.");
    }
  }

  function requestDeleteTopic(topic) {
    setDeleteError("");
    setPendingDelete({ type: "topic", item: topic });
  }

  async function handleSubmitTask(event) {
    event.preventDefault();
    setError("");
    setNotice("");
    setSavingTask(true);

    try {
      const dueDateUtcIso = localInputToUtcIso(taskForm.due_local, activeTimeZone);

      const payload = {
        course_id: Number(courseId),
        topic_id: taskForm.topic_id ? Number(taskForm.topic_id) : null,
        title: taskForm.title,
        task_type: taskForm.task_type,
        due_date: dueDateUtcIso,
        estimated_minutes: Number(taskForm.estimated_minutes),
        weight_percent: Number(taskForm.weight_percent),
        difficulty_override: taskForm.difficulty_override
          ? Number(taskForm.difficulty_override)
          : null,
        status: taskForm.status,
      };

      if (editingTaskId) {
        await apiRequest(`/api/tasks/${editingTaskId}`, {
          method: "PATCH",
          body: payload,
        });
        setNotice("Task updated.");
      } else {
        await apiRequest("/api/tasks", {
          method: "POST",
          body: payload,
        });
        setNotice("Task added.");
      }

      setEditingTaskId(null);
      setTaskForm(EMPTY_TASK_FORM);
      await loadCourse();
    } catch (err) {
      setError(err.message || "Could not save task.");
    } finally {
      setSavingTask(false);
    }
  }

  function startEditTask(task) {
    setEditingTaskId(task.id);
    setTaskForm({
      title: task.title,
      task_type: task.task_type,
      topic_id: task.topic_id ? String(task.topic_id) : "",
      due_local: utcIsoToLocalInput(task.due_date, activeTimeZone),
      estimated_minutes: task.estimated_minutes,
      weight_percent: task.weight_percent,
      difficulty_override: task.difficulty_override
        ? String(task.difficulty_override)
        : "",
      status: task.status,
    });
  }

  async function handleStatusChange(taskId, newStatus) {
    setError("");
    try {
      await apiRequest(`/api/tasks/${taskId}`, {
        method: "PATCH",
        body: { status: newStatus },
      });
      await loadCourse();
    } catch (err) {
      setError(err.message || "Failed to update task status.");
    }
  }

  function requestDeleteTask(task) {
    setDeleteError("");
    setPendingDelete({ type: "task", item: task });
  }

  function closeDeleteModal() {
    if (isDeleting) {
      return;
    }
    setPendingDelete(null);
    setDeleteError("");
  }

  async function confirmDelete() {
    if (!pendingDelete || isDeleting) {
      return;
    }
    setDeleteError("");
    setIsDeleting(true);
    setError("");
    setNotice("");

    try {
      if (pendingDelete.type === "topic") {
        await apiRequest(`/api/topics/${pendingDelete.item.id}`, {
          method: "DELETE",
        });
        await loadCourse();
        setNotice("Topic deleted. Linked tasks were preserved.");
        setPendingDelete(null);
      } else {
        await apiRequest(`/api/tasks/${pendingDelete.item.id}`, {
          method: "DELETE",
        });
        if (editingTaskId === pendingDelete.item.id) {
          setEditingTaskId(null);
          setTaskForm(EMPTY_TASK_FORM);
        }
        await loadCourse();
        setNotice("Task deleted.");
        setPendingDelete(null);
      }
    } catch (err) {
      setDeleteError(
        err.message ||
          (pendingDelete.type === "topic"
            ? "Failed to delete topic."
            : "Failed to delete task.")
      );
    } finally {
      setIsDeleting(false);
    }
  }

  return (
    <div className="app-layout">
      <Navbar />

      <main className="container">
        <div className="breadcrumb-row">
          <Link to="/courses" className="text-link">
            ← Back to Courses
          </Link>
        </div>

        {error && <div className="status-banner error">{error}</div>}
        {notice && <div className="status-banner success">{notice}</div>}

        {loading || !course ? (
          <div className="card">
            <p className="subtitle">
              {loading ? "Loading course..." : "Course not found."}
            </p>
          </div>
        ) : (
          <>
            <section
              className="card section-spacer"
              style={{ borderLeft: `6px solid ${course.color_hex}` }}
            >
              <div className="course-card-top">
                <span
                  className="course-code-badge"
                  style={{ backgroundColor: course.color_hex }}
                >
                  {course.code}
                </span>
                <span className="muted-meta">
                  {course.credits} Credits • Difficulty {course.difficulty_level}/5
                </span>
              </div>
              <h1 className="course-detail-title">{course.title}</h1>
              <p className="muted-note">
                Deadlines on this page are entered and displayed in your saved
                timezone: <strong>{activeTimeZone}</strong>
              </p>
            </section>

            <div className="two-col-layout">
              {/* Left Column: Syllabus Topics */}
              <section className="card">
                <div className="section-header-row">
                  <h2 ref={topicsHeadingRef} tabIndex={-1} className="card-heading">
                    Syllabus Topics ({course.completed_topic_count}/
                    {course.topic_count})
                  </h2>
                  <Link
                    to={`/courses/${courseId}/syllabus-import`}
                    className="secondary-button small-btn link-button"
                  >
                    Import Syllabus PDF
                  </Link>
                </div>

                <form className="stack-form section-spacer" onSubmit={handleAddTopic}>
                  <div className="form-row">
                    <div className="form-field">
                      <label htmlFor="topic-chapter">Chapter (optional)</label>
                      <input
                        id="topic-chapter"
                        type="text"
                        placeholder="Chapter 3: Trees"
                        value={chapterName}
                        onChange={(e) => setChapterName(e.target.value)}
                      />
                    </div>
                    <div className="form-field">
                      <label htmlFor="topic-week">Week # (optional)</label>
                      <input
                        id="topic-week"
                        type="number"
                        min={1}
                        max={52}
                        placeholder="3"
                        value={weekNumber}
                        onChange={(e) => setWeekNumber(e.target.value)}
                      />
                    </div>
                  </div>

                  <div className="form-field">
                    <label htmlFor="topic-title">Topic Title</label>
                    <input
                      id="topic-title"
                      type="text"
                      required
                      placeholder="Binary Search Trees"
                      value={topicTitle}
                      onChange={(e) => setTopicTitle(e.target.value)}
                    />
                  </div>

                  <button
                    type="submit"
                    className="primary-button"
                    disabled={savingTopic}
                  >
                    {savingTopic ? "Adding..." : "Add Topic"}
                  </button>
                </form>

                {course.topics.length === 0 ? (
                  <p className="subtitle">No syllabus topics added yet.</p>
                ) : (
                  <ul className="item-list">
                    {course.topics.map((topic) => (
                      <li key={topic.id} className="item-row">
                        <label className="checkbox-row item-main">
                          <input
                            type="checkbox"
                            checked={topic.is_completed}
                            onChange={() => handleToggleTopic(topic)}
                          />
                          <div>
                            <div
                              className={
                                topic.is_completed ? "strike-text" : "item-title"
                              }
                            >
                              {topic.title}
                            </div>
                            <div className="muted-meta">
                              {[
                                topic.unit_name,
                                topic.chapter_name ||
                                  (!topic.unit_name ? "General" : null),
                                topic.week_number
                                  ? `Week ${topic.week_number}`
                                  : null,
                                topic.page_reference
                                  ? `Pages: ${topic.page_reference}`
                                  : null,
                              ]
                                .filter(Boolean)
                                .join(" • ")}
                            </div>
                            {Array.isArray(topic.subtopics) &&
                              topic.subtopics.length > 0 && (
                                <ul
                                  className="topic-subtopics-chips"
                                  aria-label="Subtopics"
                                >
                                  {topic.subtopics.map((subtopic, idx) => (
                                    <li
                                      key={`${topic.id}-sub-${idx}`}
                                      className="topic-subtopic-chip"
                                    >
                                      {subtopic}
                                    </li>
                                  ))}
                                </ul>
                              )}
                          </div>
                        </label>
                        <button
                          type="button"
                          className="danger-button small-btn"
                          onClick={() => requestDeleteTopic(topic)}
                        >
                          Delete
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              {/* Right Column: Academic Tasks */}
              <section className="card">
                <h2 className="card-heading">
                  {editingTaskId ? "Edit Task" : "Add Assignment / Exam"}
                </h2>

                <form className="stack-form section-spacer" onSubmit={handleSubmitTask}>
                  <div className="form-field">
                    <label htmlFor="task-title">Title</label>
                    <input
                      id="task-title"
                      type="text"
                      required
                      placeholder="Midterm Exam 1"
                      value={taskForm.title}
                      onChange={(e) =>
                        setTaskForm({ ...taskForm, title: e.target.value })
                      }
                    />
                  </div>

                  <div className="form-row">
                    <div className="form-field">
                      <label htmlFor="task-type">Type</label>
                      <select
                        id="task-type"
                        value={taskForm.task_type}
                        onChange={(e) =>
                          setTaskForm({ ...taskForm, task_type: e.target.value })
                        }
                      >
                        <option value="ASSIGNMENT">Assignment</option>
                        <option value="EXAM">Exam</option>
                        <option value="QUIZ">Quiz</option>
                        <option value="PROJECT">Project</option>
                        <option value="READING">Reading</option>
                      </select>
                    </div>

                    <div className="form-field">
                      <label htmlFor="task-topic">Linked Topic (optional)</label>
                      <select
                        id="task-topic"
                        value={taskForm.topic_id}
                        onChange={(e) =>
                          setTaskForm({ ...taskForm, topic_id: e.target.value })
                        }
                      >
                        <option value="">None</option>
                        {course.topics.map((topic) => (
                          <option key={topic.id} value={topic.id}>
                            {topic.chapter_name ? `${topic.chapter_name}: ` : ""}
                            {topic.title}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  <div className="form-field">
                    <label htmlFor="task-due">
                      Due Date &amp; Time ({activeTimeZone})
                    </label>
                    <input
                      id="task-due"
                      type="datetime-local"
                      required
                      value={taskForm.due_local}
                      onChange={(e) =>
                        setTaskForm({ ...taskForm, due_local: e.target.value })
                      }
                    />
                  </div>

                  <div className="form-row">
                    <div className="form-field">
                      <label htmlFor="task-est">Estimated Study (min)</label>
                      <input
                        id="task-est"
                        type="number"
                        min={15}
                        max={6000}
                        required
                        value={taskForm.estimated_minutes}
                        onChange={(e) =>
                          setTaskForm({
                            ...taskForm,
                            estimated_minutes: e.target.value,
                          })
                        }
                      />
                    </div>

                    <div className="form-field">
                      <label htmlFor="task-weight">Grade Weight (%)</label>
                      <input
                        id="task-weight"
                        type="number"
                        min={0}
                        max={100}
                        step="0.5"
                        required
                        value={taskForm.weight_percent}
                        onChange={(e) =>
                          setTaskForm({
                            ...taskForm,
                            weight_percent: e.target.value,
                          })
                        }
                      />
                    </div>
                  </div>

                  <div className="form-row">
                    <div className="form-field">
                      <label htmlFor="task-diff">Difficulty Override</label>
                      <select
                        id="task-diff"
                        value={taskForm.difficulty_override}
                        onChange={(e) =>
                          setTaskForm({
                            ...taskForm,
                            difficulty_override: e.target.value,
                          })
                        }
                      >
                        <option value="">
                          Use Course Default ({course.difficulty_level}/5)
                        </option>
                        <option value="1">1 — Very Easy</option>
                        <option value="2">2 — Easy</option>
                        <option value="3">3 — Moderate</option>
                        <option value="4">4 — Hard</option>
                        <option value="5">5 — Very Hard</option>
                      </select>
                    </div>

                    <div className="form-field">
                      <label htmlFor="task-status">Status</label>
                      <select
                        id="task-status"
                        value={taskForm.status}
                        onChange={(e) =>
                          setTaskForm({ ...taskForm, status: e.target.value })
                        }
                      >
                        <option value="TODO">To Do</option>
                        <option value="IN_PROGRESS">In Progress</option>
                        <option value="COMPLETED">Completed</option>
                      </select>
                    </div>
                  </div>

                  <div className="toolbar-actions">
                    <button
                      type="submit"
                      className="primary-button"
                      disabled={savingTask}
                    >
                      {savingTask
                        ? "Saving..."
                        : editingTaskId
                        ? "Save Task"
                        : "Add Task"}
                    </button>
                    {editingTaskId && (
                      <button
                        type="button"
                        className="secondary-button"
                        onClick={() => {
                          setEditingTaskId(null);
                          setTaskForm(EMPTY_TASK_FORM);
                        }}
                      >
                        Cancel
                      </button>
                    )}
                  </div>
                </form>

                <h3 ref={tasksHeadingRef} tabIndex={-1} className="subheading">
                  Tasks ({course.completed_task_count}/{course.task_count} done)
                </h3>

                {course.tasks.length === 0 ? (
                  <p className="subtitle">No assignments or exams added yet.</p>
                ) : (
                  <ul className="item-list">
                    {course.tasks.map((task) => (
                      <li key={task.id} className="item-row task-item-row">
                        <div className="item-main">
                          <div className="task-title-line">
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
                            Due: {formatUtcInTimeZone(task.due_date, activeTimeZone)}
                          </div>
                          <div className="muted-meta">
                            {task.estimated_minutes} min est •{" "}
                            {task.weight_percent}% weight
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
                          <button
                            type="button"
                            className="secondary-button small-btn"
                            onClick={() => startEditTask(task)}
                          >
                            Edit
                          </button>
                          <button
                            type="button"
                            className="danger-button small-btn"
                            onClick={() => requestDeleteTask(task)}
                          >
                            Delete
                          </button>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>
          </>
        )}
      </main>

      <ConfirmModal
        isOpen={Boolean(pendingDelete)}
        title={
          pendingDelete?.type === "topic"
            ? "Delete Syllabus Topic"
            : "Delete Academic Task"
        }
        description={
          pendingDelete?.type === "topic" ? (
            <>
              Delete topic <strong>{pendingDelete.item.title}</strong>? Any
              linked assignments or exams will remain intact (unlinked).
            </>
          ) : pendingDelete?.type === "task" ? (
            <>
              Delete task <strong>{pendingDelete.item.title}</strong>? This
              action cannot be undone.
            </>
          ) : null
        }
        confirmLabel={
          pendingDelete?.type === "topic"
            ? "Yes, Delete Topic"
            : "Yes, Delete Task"
        }
        confirmingLabel="Deleting..."
        cancelLabel="Cancel"
        confirmVariant="danger"
        isConfirming={isDeleting}
        errorMessage={deleteError}
        fallbackFocusRef={
          pendingDelete?.type === "topic" ? topicsHeadingRef : tasksHeadingRef
        }
        onCancel={closeDeleteModal}
        onConfirm={confirmDelete}
      />
    </div>
  );
}
