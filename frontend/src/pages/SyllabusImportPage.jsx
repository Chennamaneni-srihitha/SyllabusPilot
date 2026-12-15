import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { apiRequest } from "../api/client.js";
import {
  describeSyllabusApiError,
  importApprovedSyllabus,
  listSyllabusImports,
  parseSyllabusPdf,
} from "../api/syllabus.js";
import Navbar from "../components/Navbar.jsx";
import ReplaceConfirmModal from "../components/ReplaceConfirmModal.jsx";
import SyllabusImportHistory from "../components/SyllabusImportHistory.jsx";
import SyllabusReviewEditor from "../components/SyllabusReviewEditor.jsx";
import SyllabusUploadCard from "../components/SyllabusUploadCard.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { resolveValidTimeZone } from "../utils/datetime.js";
import {
  INITIAL_IMPORT_STATE,
  resolveImportAttempt,
  syllabusImportReducer,
  validateReviewedTopics,
  validateSelectedPdfFile,
} from "../utils/syllabusImportState.js";

export default function SyllabusImportPage() {
  const { courseId } = useParams();
  const { user } = useAuth();
  const activeTimeZone = resolveValidTimeZone(user?.timezone);

  const [course, setCourse] = useState(null);
  const [courseLoading, setCourseLoading] = useState(true);
  const [courseError, setCourseError] = useState("");

  const [state, dispatch] = useReducer(
    syllabusImportReducer,
    INITIAL_IMPORT_STATE
  );
  const inFlightRef = useRef(false);

  const loadCourse = useCallback(async () => {
    setCourseLoading(true);
    setCourseError("");
    try {
      const data = await apiRequest(`/api/courses/${courseId}`);
      setCourse(data);
    } catch (err) {
      setCourseError(err.message || "Could not load course details.");
    } finally {
      setCourseLoading(false);
    }
  }, [courseId]);

  const loadHistory = useCallback(async () => {
    dispatch({ type: "HISTORY_LOAD_START" });
    try {
      const items = await listSyllabusImports(courseId);
      dispatch({ type: "HISTORY_LOAD_SUCCESS", items });
    } catch (err) {
      dispatch({
        type: "HISTORY_LOAD_FAILURE",
        error: describeSyllabusApiError(err, "Could not load import history."),
      });
    }
  }, [courseId]);

  useEffect(() => {
    loadCourse();
    loadHistory();
  }, [loadCourse, loadHistory]);

  function handleSelectFile(file) {
    if (!file) {
      dispatch({ type: "SELECT_FILE", file: null });
      return true;
    }
    const check = validateSelectedPdfFile(file);
    if (!check.valid) {
      dispatch({ type: "SELECT_FILE", file: null });
      dispatch({
        type: "SET_PARSE_ERROR",
        error: {
          code: "PDF_CLIENT_INVALID",
          status: 400,
          message: check.error,
          guidance: null,
          isOcrRequired: false,
        },
      });
      return false;
    }
    dispatch({ type: "SELECT_FILE", file });
    return true;
  }

  async function handleStartParse() {
    if (inFlightRef.current || state.isParsing || state.isImporting) return;
    const check = validateSelectedPdfFile(state.selectedFile);
    if (!check.valid) {
      dispatch({
        type: "SET_PARSE_ERROR",
        error: {
          code: "PDF_CLIENT_INVALID",
          status: 400,
          message: check.error,
          guidance: null,
          isOcrRequired: false,
        },
      });
      return;
    }

    inFlightRef.current = true;
    dispatch({ type: "PARSE_START" });
    try {
      const data = await parseSyllabusPdf(courseId, state.selectedFile);
      dispatch({ type: "PARSE_SUCCESS", data });
    } catch (err) {
      dispatch({
        type: "PARSE_FAILURE",
        error: describeSyllabusApiError(err, "Could not parse the syllabus PDF."),
      });
    } finally {
      inFlightRef.current = false;
    }
  }

  async function executeImport(confirmReplace) {
    if (inFlightRef.current || state.isParsing || state.isImporting) return;

    const attempt = resolveImportAttempt(state, { confirmReplace });
    if (!attempt.ok) {
      if (attempt.reason === "VALIDATION_FAILED") {
        dispatch({
          type: "SET_VALIDATION_ERRORS",
          errors: attempt.validationErrors,
          fieldErrorsById: attempt.fieldErrorsById,
        });
      }
      return;
    }

    inFlightRef.current = true;
    dispatch({
      type: "IMPORT_START",
      clientRequestId: attempt.clientRequestId,
      signature: attempt.signature,
    });

    try {
      const result = await importApprovedSyllabus(courseId, attempt.payload);
      dispatch({ type: "IMPORT_SUCCESS", result });
      await Promise.all([loadCourse(), loadHistory()]);
    } catch (err) {
      dispatch({
        type: "IMPORT_FAILURE",
        error: describeSyllabusApiError(
          err,
          "Could not save reviewed syllabus topics."
        ),
      });
    } finally {
      inFlightRef.current = false;
    }
  }

  function handleSubmitImport() {
    if (inFlightRef.current || state.isParsing || state.isImporting) return;
    if (state.idempotencyConflict || !state.parseDraft || state.importResult) {
      return;
    }

    const validation = validateReviewedTopics(state.topics);
    if (!validation.valid) {
      dispatch({
        type: "SET_VALIDATION_ERRORS",
        errors: validation.errors,
        fieldErrorsById: validation.fieldErrorsById,
      });
      return;
    }

    if (state.importMode === "replace") {
      dispatch({ type: "OPEN_REPLACE_CONFIRM" });
      return;
    }

    executeImport(false);
  }

  return (
    <div className="app-layout">
      <Navbar />

      <main className="container">
        <div className="breadcrumb-row">
          <Link to={`/courses/${courseId}`} className="text-link">
            ← Back to Course
          </Link>
        </div>

        {courseError && (
          <div className="status-banner error" role="alert">
            {courseError}
          </div>
        )}

        {courseLoading && !course ? (
          <div className="card">
            <p className="subtitle">Loading course...</p>
          </div>
        ) : !course ? null : (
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
                  Current Topics: {course.topic_count}
                </span>
              </div>
              <h1 className="course-detail-title">
                Import Syllabus PDF — {course.title}
              </h1>
              <p className="muted-note">
                Upload a syllabus PDF, inspect AI-extracted topics, adjust
                anything you want, and explicitly approve before topics are saved.
              </p>
            </section>

            {state.importResult && (
              <section
                className="status-banner success section-spacer"
                role="status"
                aria-live="polite"
              >
                <p>
                  <strong>Syllabus Import Complete!</strong> Saved{" "}
                  <strong>{state.importResult.imported_topic_count}</strong>{" "}
                  topic(s) from <strong>{state.importResult.filename}</strong> (
                  {state.importResult.import_mode} mode
                  {state.importResult.skipped_topic_count > 0
                    ? `, ${state.importResult.skipped_topic_count} duplicate(s) skipped`
                    : ""}
                  ).
                </p>
                <div className="import-success-actions">
                  <Link
                    to={`/courses/${courseId}`}
                    className="primary-button small-btn link-button"
                  >
                    View Course Topics
                  </Link>
                  <button
                    type="button"
                    className="secondary-button small-btn"
                    onClick={() => dispatch({ type: "RESET_WORKFLOW" })}
                  >
                    Import Another PDF
                  </button>
                </div>
              </section>
            )}

            <SyllabusUploadCard
              selectedFile={state.selectedFile}
              isParsing={state.isParsing}
              isImporting={state.isImporting}
              parseError={state.parseError}
              hasDraft={Boolean(state.parseDraft)}
              onSelectFile={handleSelectFile}
              onStartParse={handleStartParse}
            />

            <SyllabusReviewEditor
              parseDraft={state.parseDraft}
              topics={state.topics}
              importMode={state.importMode}
              isImporting={state.isImporting}
              isParsing={state.isParsing}
              importError={state.importError}
              idempotencyConflict={state.idempotencyConflict}
              pendingAttempt={state.pendingAttempt}
              validationErrors={state.validationErrors}
              fieldErrorsById={state.fieldErrorsById}
              importResult={state.importResult}
              activeTimeZone={activeTimeZone}
              onUpdateTopic={(localId, field, value) =>
                dispatch({ type: "UPDATE_TOPIC", localId, field, value })
              }
              onAddTopic={() => dispatch({ type: "ADD_TOPIC" })}
              onDeleteTopic={(localId) =>
                dispatch({ type: "DELETE_TOPIC", localId })
              }
              onMoveTopic={(index, direction) =>
                dispatch({ type: "MOVE_TOPIC", index, direction })
              }
              onChangeImportMode={(mode) =>
                dispatch({ type: "SET_IMPORT_MODE", mode })
              }
              onSubmitImport={handleSubmitImport}
            />

            <SyllabusImportHistory
              history={state.history}
              loading={state.historyLoading}
              error={state.historyError}
              activeTimeZone={activeTimeZone}
              onRetry={loadHistory}
            />

            <ReplaceConfirmModal
              isOpen={state.replaceModalOpen}
              isImporting={state.isImporting}
              topicCount={state.topics.length}
              courseCode={course.code}
              onCancel={() => dispatch({ type: "CLOSE_REPLACE_CONFIRM" })}
              onConfirm={() => executeImport(true)}
            />
          </>
        )}
      </main>
    </div>
  );
}
