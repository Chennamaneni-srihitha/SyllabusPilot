import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { apiRequest } from "../api/client.js";
import ConfirmModal from "../components/ConfirmModal.jsx";
import Navbar from "../components/Navbar.jsx";

const COLOR_PRESETS = [
  "#2563eb",
  "#059669",
  "#d97706",
  "#dc2626",
  "#7c3aed",
  "#0891b2",
];

const EMPTY_COURSE_FORM = {
  code: "",
  title: "",
  color_hex: "#2563eb",
  credits: 3,
  difficulty_level: 3,
};

export default function CoursesPage() {
  const [semesters, setSemesters] = useState([]);
  const [selectedSemesterId, setSelectedSemesterId] = useState("");
  const [courses, setCourses] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // New semester form state
  const [showSemesterForm, setShowSemesterForm] = useState(false);
  const [semName, setSemName] = useState("");
  const [semStart, setSemStart] = useState("");
  const [semEnd, setSemEnd] = useState("");
  const [semActive, setSemActive] = useState(true);
  const [savingSemester, setSavingSemester] = useState(false);

  // Add / edit course form state
  const [editingCourseId, setEditingCourseId] = useState(null);
  const [courseForm, setCourseForm] = useState(EMPTY_COURSE_FORM);
  const [savingCourse, setSavingCourse] = useState(false);

  // Accessible delete confirmation modal state
  const [pendingDelete, setPendingDelete] = useState(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const pageHeadingRef = useRef(null);
  const coursesListRef = useRef(null);

  const loadSemestersAndCourses = useCallback(async (preferredSemesterId) => {
    setLoading(true);
    setError("");
    try {
      const semList = await apiRequest("/api/semesters");
      setSemesters(semList);

      let targetId = preferredSemesterId || selectedSemesterId;
      const exists = semList.some((s) => String(s.id) === String(targetId));
      if (!exists) {
        const active = semList.find((s) => s.is_active) || semList[0];
        targetId = active ? String(active.id) : "";
      }
      setSelectedSemesterId(targetId);

      if (targetId) {
        const courseList = await apiRequest(`/api/courses?semester_id=${targetId}`);
        setCourses(courseList);
      } else {
        setCourses([]);
      }
    } catch (err) {
      setError(err.message || "Failed to load semesters and courses.");
    } finally {
      setLoading(false);
    }
  }, [selectedSemesterId]);

  useEffect(() => {
    loadSemestersAndCourses();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function handleSelectSemester(newId) {
    setSelectedSemesterId(newId);
    setError("");
    setNotice("");
    if (!newId) {
      setCourses([]);
      return;
    }
    try {
      const courseList = await apiRequest(`/api/courses?semester_id=${newId}`);
      setCourses(courseList);
    } catch (err) {
      setError(err.message || "Failed to load courses.");
    }
  }

  async function handleCreateSemester(event) {
    event.preventDefault();
    setError("");
    setNotice("");
    setSavingSemester(true);
    try {
      const created = await apiRequest("/api/semesters", {
        method: "POST",
        body: {
          name: semName,
          start_date: semStart,
          end_date: semEnd,
          is_active: semActive,
        },
      });
      setSemName("");
      setSemStart("");
      setSemEnd("");
      setSemActive(true);
      setShowSemesterForm(false);
      setNotice(`Created semester "${created.name}".`);
      await loadSemestersAndCourses(String(created.id));
    } catch (err) {
      setError(err.message || "Could not create semester.");
    } finally {
      setSavingSemester(false);
    }
  }

  async function handleActivateSemester(semesterId) {
    setError("");
    setNotice("");
    try {
      await apiRequest(`/api/semesters/${semesterId}`, {
        method: "PATCH",
        body: { is_active: true },
      });
      setNotice("Active semester updated.");
      await loadSemestersAndCourses(String(semesterId));
    } catch (err) {
      setError(err.message || "Failed to activate semester.");
    }
  }

  function requestDeleteSemester(semester) {
    setDeleteError("");
    setPendingDelete({ type: "semester", item: semester });
  }

  async function handleSubmitCourse(event) {
    event.preventDefault();
    if (!selectedSemesterId) {
      setError("Please create or select a semester first.");
      return;
    }
    setError("");
    setNotice("");
    setSavingCourse(true);

    try {
      const payload = {
        semester_id: Number(selectedSemesterId),
        code: courseForm.code,
        title: courseForm.title,
        color_hex: courseForm.color_hex,
        credits: Number(courseForm.credits),
        difficulty_level: Number(courseForm.difficulty_level),
      };

      if (editingCourseId) {
        await apiRequest(`/api/courses/${editingCourseId}`, {
          method: "PATCH",
          body: payload,
        });
        setNotice("Course updated.");
      } else {
        await apiRequest("/api/courses", {
          method: "POST",
          body: payload,
        });
        setNotice("Course added.");
      }

      setEditingCourseId(null);
      setCourseForm(EMPTY_COURSE_FORM);
      await handleSelectSemester(selectedSemesterId);
    } catch (err) {
      setError(err.message || "Could not save course.");
    } finally {
      setSavingCourse(false);
    }
  }

  function startEditCourse(course) {
    setEditingCourseId(course.id);
    setCourseForm({
      code: course.code,
      title: course.title,
      color_hex: course.color_hex,
      credits: course.credits,
      difficulty_level: course.difficulty_level,
    });
  }

  function requestDeleteCourse(course) {
    setDeleteError("");
    setPendingDelete({ type: "course", item: course });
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
      if (pendingDelete.type === "semester") {
        await apiRequest(`/api/semesters/${pendingDelete.item.id}`, {
          method: "DELETE",
        });
        await loadSemestersAndCourses("");
        setNotice(`Deleted semester "${pendingDelete.item.name}".`);
        setPendingDelete(null);
      } else {
        await apiRequest(`/api/courses/${pendingDelete.item.id}`, {
          method: "DELETE",
        });
        if (editingCourseId === pendingDelete.item.id) {
          setEditingCourseId(null);
          setCourseForm(EMPTY_COURSE_FORM);
        }
        await handleSelectSemester(selectedSemesterId);
        setNotice(`Deleted course "${pendingDelete.item.code}".`);
        setPendingDelete(null);
      }
    } catch (err) {
      setDeleteError(
        err.message ||
          (pendingDelete.type === "semester"
            ? "Failed to delete semester."
            : "Failed to delete course.")
      );
    } finally {
      setIsDeleting(false);
    }
  }

  const selectedSemester = semesters.find(
    (s) => String(s.id) === String(selectedSemesterId)
  );

  return (
    <div className="app-layout">
      <Navbar />

      <main className="container">
        <section className="page-header">
          <div>
            <h1 ref={pageHeadingRef} tabIndex={-1}>
              Semesters &amp; Courses
            </h1>
            <p className="subtitle">
              Organize your academic terms, course difficulty levels, and syllabi.
            </p>
          </div>
          <button
            type="button"
            className="primary-button"
            onClick={() => setShowSemesterForm((prev) => !prev)}
          >
            {showSemesterForm ? "Cancel" : "+ New Semester"}
          </button>
        </section>

        {error && <div className="status-banner error">{error}</div>}
        {notice && <div className="status-banner success">{notice}</div>}

        {showSemesterForm && (
          <section className="card section-spacer">
            <h2 className="card-heading">Create Semester</h2>
            <form className="stack-form" onSubmit={handleCreateSemester}>
              <div className="form-row">
                <div className="form-field">
                  <label htmlFor="sem-name">Semester Name</label>
                  <input
                    id="sem-name"
                    type="text"
                    required
                    placeholder="e.g. Fall 2026"
                    value={semName}
                    onChange={(e) => setSemName(e.target.value)}
                  />
                </div>
                <div className="form-field">
                  <label htmlFor="sem-start">Start Date</label>
                  <input
                    id="sem-start"
                    type="date"
                    required
                    value={semStart}
                    onChange={(e) => setSemStart(e.target.value)}
                  />
                </div>
                <div className="form-field">
                  <label htmlFor="sem-end">End Date</label>
                  <input
                    id="sem-end"
                    type="date"
                    required
                    value={semEnd}
                    onChange={(e) => setSemEnd(e.target.value)}
                  />
                </div>
              </div>

              <label className="checkbox-row">
                <input
                  type="checkbox"
                  checked={semActive}
                  onChange={(e) => setSemActive(e.target.checked)}
                />
                <span>Set as my active semester</span>
              </label>

              <div>
                <button
                  type="submit"
                  className="primary-button"
                  disabled={savingSemester}
                >
                  {savingSemester ? "Creating..." : "Create Semester"}
                </button>
              </div>
            </form>
          </section>
        )}

        <section className="card section-spacer">
          <div className="toolbar-row">
            <div className="form-field inline-select-field">
              <label htmlFor="semester-select">Viewing Semester</label>
              <select
                id="semester-select"
                value={selectedSemesterId}
                onChange={(e) => handleSelectSemester(e.target.value)}
                disabled={semesters.length === 0}
              >
                {semesters.length === 0 && <option value="">No semesters yet</option>}
                {semesters.map((sem) => (
                  <option key={sem.id} value={sem.id}>
                    {sem.name} ({sem.start_date} to {sem.end_date})
                    {sem.is_active ? " — Active" : ""}
                  </option>
                ))}
              </select>
            </div>

            {selectedSemester && (
              <div className="toolbar-actions">
                {selectedSemester.is_active ? (
                  <span className="phase-tag">Active Semester</span>
                ) : (
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() => handleActivateSemester(selectedSemester.id)}
                  >
                    Set Active
                  </button>
                )}
                <button
                  type="button"
                  className="danger-button"
                  onClick={() => requestDeleteSemester(selectedSemester)}
                >
                  Delete Semester
                </button>
              </div>
            )}
          </div>
        </section>

        {selectedSemesterId && (
          <div className="two-col-layout">
            <section className="card">
              <h2 className="card-heading">
                {editingCourseId ? "Edit Course" : "Add Course"}
              </h2>
              <form className="stack-form" onSubmit={handleSubmitCourse}>
                <div className="form-row">
                  <div className="form-field">
                    <label htmlFor="course-code">Course Code</label>
                    <input
                      id="course-code"
                      type="text"
                      required
                      placeholder="CS 201"
                      value={courseForm.code}
                      onChange={(e) =>
                        setCourseForm({ ...courseForm, code: e.target.value })
                      }
                    />
                  </div>
                  <div className="form-field">
                    <label htmlFor="course-credits">Credits</label>
                    <input
                      id="course-credits"
                      type="number"
                      min={1}
                      max={10}
                      required
                      value={courseForm.credits}
                      onChange={(e) =>
                        setCourseForm({ ...courseForm, credits: e.target.value })
                      }
                    />
                  </div>
                </div>

                <div className="form-field">
                  <label htmlFor="course-title">Course Title</label>
                  <input
                    id="course-title"
                    type="text"
                    required
                    placeholder="Data Structures & Algorithms"
                    value={courseForm.title}
                    onChange={(e) =>
                      setCourseForm({ ...courseForm, title: e.target.value })
                    }
                  />
                </div>

                <div className="form-field">
                  <label htmlFor="course-difficulty">
                    Difficulty Level (1 = Easy, 5 = Very Hard)
                  </label>
                  <select
                    id="course-difficulty"
                    value={courseForm.difficulty_level}
                    onChange={(e) =>
                      setCourseForm({
                        ...courseForm,
                        difficulty_level: e.target.value,
                      })
                    }
                  >
                    <option value={1}>1 — Very Easy</option>
                    <option value={2}>2 — Easy</option>
                    <option value={3}>3 — Moderate</option>
                    <option value={4}>4 — Hard</option>
                    <option value={5}>5 — Very Hard</option>
                  </select>
                </div>

                <div className="form-field">
                  <label>Course Color</label>
                  <div className="color-picker-row">
                    {COLOR_PRESETS.map((hex) => (
                      <button
                        key={hex}
                        type="button"
                        className={
                          courseForm.color_hex === hex
                            ? "color-swatch selected"
                            : "color-swatch"
                        }
                        style={{ backgroundColor: hex }}
                        aria-label={`Choose ${hex}`}
                        onClick={() =>
                          setCourseForm({ ...courseForm, color_hex: hex })
                        }
                      />
                    ))}
                  </div>
                </div>

                <div className="toolbar-actions">
                  <button
                    type="submit"
                    className="primary-button"
                    disabled={savingCourse}
                  >
                    {savingCourse
                      ? "Saving..."
                      : editingCourseId
                      ? "Save Changes"
                      : "Add Course"}
                  </button>
                  {editingCourseId && (
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() => {
                        setEditingCourseId(null);
                        setCourseForm(EMPTY_COURSE_FORM);
                      }}
                    >
                      Cancel Edit
                    </button>
                  )}
                </div>
              </form>
            </section>

            <section ref={coursesListRef} tabIndex={-1}>
              {loading ? (
                <div className="card">
                  <p className="subtitle">Loading courses...</p>
                </div>
              ) : courses.length === 0 ? (
                <div className="card">
                  <h2 className="card-heading">No Courses Yet</h2>
                  <p className="subtitle">
                    Add your first course for {selectedSemester?.name} using the form
                    on the left.
                  </p>
                </div>
              ) : (
                <div className="course-cards-grid">
                  {courses.map((course) => {
                    const taskPct = course.task_count
                      ? Math.round(
                          (course.completed_task_count / course.task_count) * 100
                        )
                      : 0;
                    return (
                      <article
                        key={course.id}
                        className="card course-card"
                        style={{ borderTop: `5px solid ${course.color_hex}` }}
                      >
                        <div className="course-card-top">
                          <span
                            className="course-code-badge"
                            style={{ backgroundColor: course.color_hex }}
                          >
                            {course.code}
                          </span>
                          <span className="muted-meta">
                            {course.credits} cr • Diff {course.difficulty_level}/5
                          </span>
                        </div>

                        <h3 className="course-card-title">{course.title}</h3>

                        <div className="progress-meta">
                          <span>
                            Tasks: {course.completed_task_count}/{course.task_count}
                          </span>
                          <span>
                            Topics: {course.completed_topic_count}/{course.topic_count}
                          </span>
                        </div>
                        <div className="progress-track">
                          <div
                            className="progress-fill"
                            style={{
                              width: `${taskPct}%`,
                              backgroundColor: course.color_hex,
                            }}
                          />
                        </div>

                        <div className="course-card-actions">
                          <Link
                            to={`/courses/${course.id}`}
                            className="primary-button link-button small-btn"
                          >
                            Open Course
                          </Link>
                          <button
                            type="button"
                            className="secondary-button"
                            onClick={() => startEditCourse(course)}
                          >
                            Edit
                          </button>
                          <button
                            type="button"
                            className="danger-button"
                            onClick={() => requestDeleteCourse(course)}
                          >
                            Delete
                          </button>
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
            </section>
          </div>
        )}
      </main>

      <ConfirmModal
        isOpen={Boolean(pendingDelete)}
        title={
          pendingDelete?.type === "semester"
            ? "Delete Semester"
            : "Delete Course"
        }
        description={
          pendingDelete?.type === "semester" ? (
            <>
              Delete semester <strong>{pendingDelete.item.name}</strong> and all
              of its courses, syllabus topics, and tasks? This action cannot be
              undone.
            </>
          ) : pendingDelete?.type === "course" ? (
            <>
              Delete{" "}
              <strong>
                {pendingDelete.item.code} — {pendingDelete.item.title}
              </strong>{" "}
              and all of its syllabus topics and tasks? This action cannot be
              undone.
            </>
          ) : null
        }
        confirmLabel={
          pendingDelete?.type === "semester"
            ? "Yes, Delete Semester"
            : "Yes, Delete Course"
        }
        confirmingLabel="Deleting..."
        cancelLabel="Cancel"
        confirmVariant="danger"
        isConfirming={isDeleting}
        errorMessage={deleteError}
        fallbackFocusRef={
          pendingDelete?.type === "semester" ? pageHeadingRef : coursesListRef
        }
        onCancel={closeDeleteModal}
        onConfirm={confirmDelete}
      />
    </div>
  );
}
