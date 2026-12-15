import { formatUtcInTimeZone } from "../utils/datetime.js";
import { formatSubtopicsInput } from "../utils/syllabusImportState.js";

function confidenceLabel(confidence) {
  if (confidence === "HIGH") return "High confidence";
  if (confidence === "MEDIUM") return "Medium confidence";
  if (confidence === "LOW") return "Low confidence — check carefully";
  return "Added manually";
}

export default function SyllabusReviewEditor({
  parseDraft,
  topics,
  importMode,
  isImporting,
  isParsing,
  importError,
  idempotencyConflict,
  pendingAttempt,
  validationErrors,
  fieldErrorsById,
  importResult,
  activeTimeZone,
  onUpdateTopic,
  onAddTopic,
  onDeleteTopic,
  onMoveTopic,
  onChangeImportMode,
  onSubmitImport,
}) {
  if (!parseDraft) {
    return null;
  }

  const readOnly = isImporting || isParsing || Boolean(importResult);
  const canRetrySameAttempt =
    Boolean(pendingAttempt) && !idempotencyConflict && !importResult;

  const submitLabel = isImporting
    ? "Saving Approved Topics..."
    : canRetrySameAttempt
      ? "Retry Saving Approved Topics"
      : importMode === "replace"
        ? "Review & Replace Existing Topics..."
        : "Approve & Append Topics";

  return (
    <section className="card section-spacer" aria-labelledby="review-editor-heading">
      <div className="page-header">
        <div>
          <h2 id="review-editor-heading" className="card-heading">
            2. Review &amp; Edit Extracted Topics ({topics.length})
          </h2>
          <p className="muted-meta">
            Source: <strong>{parseDraft.filename}</strong> • {parseDraft.pageCount}{" "}
            page(s)
            {parseDraft.detectedCourseName
              ? ` • Detected: ${parseDraft.detectedCourseName}`
              : ""}
            {" • Draft expires "}
            {formatUtcInTimeZone(parseDraft.expiresAt, activeTimeZone)}
          </p>
        </div>

        <button
          type="button"
          className="secondary-button small-btn"
          disabled={readOnly}
          onClick={onAddTopic}
        >
          + Add Topic
        </button>
      </div>

      {parseDraft.duplicateWarning && (
        <div className="status-banner warning" role="status">
          <strong>Duplicate PDF Notice:</strong> {parseDraft.duplicateWarning}
        </div>
      )}

      {parseDraft.extractionWarnings.length > 0 && (
        <div className="status-banner warning" role="status">
          <strong>Extraction Notes:</strong>
          <ul>
            {parseDraft.extractionWarnings.map((warning, idx) => (
              <li key={idx}>{warning}</li>
            ))}
          </ul>
        </div>
      )}

      {validationErrors.length > 0 && (
        <div className="status-banner error" role="alert">
          <strong>Please fix the following before importing:</strong>
          <ul>
            {validationErrors.map((msg, idx) => (
              <li key={idx}>{msg}</li>
            ))}
          </ul>
        </div>
      )}

      {importError && (
        <div className="status-banner error" role="alert">
          <div>
            <strong>Import Failed</strong>
            {importError.code ? ` (${importError.code})` : ""}
          </div>
          <p>{importError.message}</p>
          {importError.guidance && (
            <p className="muted-note">{importError.guidance}</p>
          )}
          {idempotencyConflict && (
            <p className="muted-note">
              Edit at least one topic or switch the import mode above to submit
              with a new request ID.
            </p>
          )}
        </div>
      )}

      {topics.length === 0 ? (
        <div className="status-banner warning">
          All extracted topics were removed. Click <strong>+ Add Topic</strong>{" "}
          to add one or parse a new PDF above.
        </div>
      ) : (
        <ol className="review-topic-list">
          {topics.map((topic, index) => {
            const rowErrors = fieldErrorsById[topic.localId] || {};
            const subtopicsValue =
              typeof topic.subtopicsText === "string"
                ? topic.subtopicsText
                : formatSubtopicsInput(topic.subtopics);

            return (
              <li key={topic.localId} className="card review-topic-card">
                <div className="review-topic-header">
                  <div className="review-topic-badges">
                    <span className="topic-order-pill">#{index + 1}</span>
                    <span
                      className={`confidence-badge confidence-${(
                        topic.confidence || "manual"
                      ).toLowerCase()}`}
                    >
                      {confidenceLabel(topic.confidence)}
                    </span>
                  </div>

                  <div className="review-topic-actions">
                    <button
                      type="button"
                      className="secondary-button small-btn"
                      disabled={readOnly || index === 0}
                      aria-label={`Move topic ${index + 1} up`}
                      onClick={() => onMoveTopic(index, "up")}
                    >
                      ↑ Up
                    </button>
                    <button
                      type="button"
                      className="secondary-button small-btn"
                      disabled={readOnly || index === topics.length - 1}
                      aria-label={`Move topic ${index + 1} down`}
                      onClick={() => onMoveTopic(index, "down")}
                    >
                      ↓ Down
                    </button>
                    <button
                      type="button"
                      className="danger-button small-btn"
                      disabled={readOnly}
                      aria-label={`Delete topic ${topic.title || index + 1}`}
                      onClick={() => onDeleteTopic(topic.localId)}
                    >
                      Delete
                    </button>
                  </div>
                </div>

                {topic.uncertainty_note && (
                  <p className="uncertainty-note">
                    <strong>Note:</strong> {topic.uncertainty_note}
                  </p>
                )}

                <div className="stack-form">
                  <div className="form-field">
                    <label htmlFor={`topic-title-${topic.localId}`}>
                      Topic Title *
                    </label>
                    <input
                      id={`topic-title-${topic.localId}`}
                      type="text"
                      maxLength={200}
                      required
                      disabled={readOnly}
                      aria-invalid={Boolean(rowErrors.title)}
                      value={topic.title}
                      onChange={(e) =>
                        onUpdateTopic(topic.localId, "title", e.target.value)
                      }
                    />
                    {rowErrors.title && (
                      <span className="field-error-text">{rowErrors.title}</span>
                    )}
                  </div>

                  <div className="form-row">
                    <div className="form-field">
                      <label htmlFor={`topic-unit-${topic.localId}`}>
                        Unit / Module
                      </label>
                      <input
                        id={`topic-unit-${topic.localId}`}
                        type="text"
                        maxLength={160}
                        disabled={readOnly}
                        value={topic.unit_name}
                        onChange={(e) =>
                          onUpdateTopic(topic.localId, "unit_name", e.target.value)
                        }
                      />
                      {rowErrors.unit_name && (
                        <span className="field-error-text">
                          {rowErrors.unit_name}
                        </span>
                      )}
                    </div>

                    <div className="form-field">
                      <label htmlFor={`topic-chapter-${topic.localId}`}>
                        Chapter
                      </label>
                      <input
                        id={`topic-chapter-${topic.localId}`}
                        type="text"
                        maxLength={160}
                        disabled={readOnly}
                        value={topic.chapter_name}
                        onChange={(e) =>
                          onUpdateTopic(
                            topic.localId,
                            "chapter_name",
                            e.target.value
                          )
                        }
                      />
                      {rowErrors.chapter_name && (
                        <span className="field-error-text">
                          {rowErrors.chapter_name}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="form-row">
                    <div className="form-field">
                      <label htmlFor={`topic-week-${topic.localId}`}>
                        Week # (1–52)
                      </label>
                      <input
                        id={`topic-week-${topic.localId}`}
                        type="number"
                        min={1}
                        max={52}
                        disabled={readOnly}
                        aria-invalid={Boolean(rowErrors.week_number)}
                        value={topic.week_number}
                        onChange={(e) =>
                          onUpdateTopic(
                            topic.localId,
                            "week_number",
                            e.target.value
                          )
                        }
                      />
                      {rowErrors.week_number && (
                        <span className="field-error-text">
                          {rowErrors.week_number}
                        </span>
                      )}
                    </div>

                    <div className="form-field">
                      <label htmlFor={`topic-page-${topic.localId}`}>
                        Page Reference
                      </label>
                      <input
                        id={`topic-page-${topic.localId}`}
                        type="text"
                        maxLength={40}
                        placeholder="e.g., pp. 12-18"
                        disabled={readOnly}
                        value={topic.page_reference}
                        onChange={(e) =>
                          onUpdateTopic(
                            topic.localId,
                            "page_reference",
                            e.target.value
                          )
                        }
                      />
                      {rowErrors.page_reference && (
                        <span className="field-error-text">
                          {rowErrors.page_reference}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="form-field">
                    <label htmlFor={`topic-subtopics-${topic.localId}`}>
                      Subtopics (comma-separated, max 15)
                    </label>
                    <input
                      id={`topic-subtopics-${topic.localId}`}
                      type="text"
                      placeholder="e.g., AVL Rotations, Red-Black Trees"
                      disabled={readOnly}
                      aria-invalid={Boolean(rowErrors.subtopics)}
                      value={subtopicsValue}
                      onChange={(e) =>
                        onUpdateTopic(
                          topic.localId,
                          "subtopicsText",
                          e.target.value
                        )
                      }
                    />
                    {rowErrors.subtopics && (
                      <span className="field-error-text">
                        {rowErrors.subtopics}
                      </span>
                    )}
                  </div>
                </div>
              </li>
            );
          })}
        </ol>
      )}

      <fieldset className="import-mode-fieldset" disabled={readOnly}>
        <legend>3. Choose Import Mode</legend>

        <label className="import-mode-option">
          <input
            type="radio"
            name="import_mode"
            value="append"
            checked={importMode === "append"}
            onChange={() => onChangeImportMode("append")}
          />
          <div>
            <strong>Append to existing syllabus</strong>
            <p className="muted-meta">
              Keeps all current topics in this course, skips duplicates, and
              adds new approved topics after them.
            </p>
          </div>
        </label>

        <label className="import-mode-option">
          <input
            type="radio"
            name="import_mode"
            value="replace"
            checked={importMode === "replace"}
            onChange={() => onChangeImportMode("replace")}
          />
          <div>
            <strong>Replace existing syllabus topics</strong>
            <p className="muted-meta">
              Removes existing topics for this course and saves this reviewed
              list instead (requires explicit confirmation). Assignments, exams,
              and study sessions remain preserved.
            </p>
          </div>
        </label>
      </fieldset>

      <div className="import-submit-row">
        <button
          type="button"
          className={
            importMode === "replace" ? "danger-button" : "primary-button"
          }
          disabled={readOnly || topics.length === 0 || idempotencyConflict}
          onClick={onSubmitImport}
        >
          {submitLabel}
        </button>
      </div>
    </section>
  );
}
