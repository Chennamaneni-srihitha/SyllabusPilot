import { useEffect, useId, useState } from "react";
import { SESSION_NOTES_MAX_LENGTH } from "../api/schedule.js";

export default function SessionNotesEditor({ session, onSaveNotes }) {
  const textareaId = useId();
  const existingNote = typeof session?.notes === "string" ? session.notes : "";

  const [isEditing, setIsEditing] = useState(false);
  const [draft, setDraft] = useState(existingNote);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  // Sync incoming session note updates cleanly when not actively editing.
  useEffect(() => {
    if (!isEditing) {
      setDraft(existingNote);
    }
  }, [existingNote, isEditing]);

  function openEditor() {
    setDraft(existingNote);
    setError("");
    setIsEditing(true);
  }

  function handleCancel() {
    if (saving) return;
    setDraft(existingNote);
    setError("");
    setIsEditing(false);
  }

  async function handleSave(event) {
    event.preventDefault();
    if (saving) return;

    const trimmed = draft.trim();
    if (trimmed.length > SESSION_NOTES_MAX_LENGTH) {
      setError(
        `Session notes must be ${SESSION_NOTES_MAX_LENGTH} characters or fewer.`
      );
      return;
    }

    if (trimmed.length === 0) {
      setError(
        existingNote
          ? 'Use "Clear Note" to intentionally remove an existing note.'
          : "Enter a note before saving."
      );
      return;
    }

    setSaving(true);
    setError("");
    try {
      await onSaveNotes(session.id, trimmed);
      setIsEditing(false);
    } catch (err) {
      setError(err?.message || "Could not save session note.");
    } finally {
      setSaving(false);
    }
  }

  async function handleClearNote() {
    if (saving || !existingNote) return;

    setSaving(true);
    setError("");
    try {
      await onSaveNotes(session.id, "");
      setDraft("");
      setIsEditing(false);
    } catch (err) {
      setError(err?.message || "Could not clear session note.");
    } finally {
      setSaving(false);
    }
  }

  const trimmedLength = draft.trim().length;
  const tooLong = draft.length > SESSION_NOTES_MAX_LENGTH;
  const cannotSaveEmpty = trimmedLength === 0;

  if (!isEditing) {
    return (
      <div className="session-notes-block">
        {existingNote ? (
          <div className="session-note-display">
            <span className="session-note-label">Notes:</span>
            <p className="session-note-text">{existingNote}</p>
          </div>
        ) : null}

        {error && (
          <div className="status-banner error modal-error" role="alert">
            {error}
          </div>
        )}

        <div className="session-note-actions">
          <button
            type="button"
            className="secondary-button small-btn"
            disabled={saving}
            onClick={openEditor}
          >
            {existingNote ? "Edit Note" : "Add Note"}
          </button>
          {existingNote && (
            <button
              type="button"
              className="secondary-button small-btn"
              disabled={saving}
              onClick={handleClearNote}
            >
              {saving ? "Clearing..." : "Clear Note"}
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <form className="session-notes-editor" onSubmit={handleSave}>
      <div className="notes-label-row">
        <label htmlFor={textareaId}>Session Notes</label>
        <span className={tooLong ? "char-counter char-counter-error" : "char-counter"}>
          {draft.length} / {SESSION_NOTES_MAX_LENGTH}
        </span>
      </div>

      <textarea
        id={textareaId}
        rows={3}
        className="session-notes-textarea"
        placeholder="Summarize what you practiced, formulas to review, or next steps..."
        value={draft}
        onChange={(e) => {
          setDraft(e.target.value);
          if (error) setError("");
        }}
        disabled={saving}
      />

      {existingNote && cannotSaveEmpty && !error && (
        <span className="field-hint">
          To remove existing notes intentionally, click Clear Note.
        </span>
      )}

      {error && (
        <div className="status-banner error modal-error" role="alert">
          {error}
        </div>
      )}

      <div className="session-note-actions">
        <button
          type="submit"
          className="primary-button small-btn"
          disabled={saving || tooLong || cannotSaveEmpty}
        >
          {saving ? "Saving..." : "Save Note"}
        </button>
        {existingNote && (
          <button
            type="button"
            className="secondary-button small-btn"
            disabled={saving}
            onClick={handleClearNote}
          >
            Clear Note
          </button>
        )}
        <button
          type="button"
          className="secondary-button small-btn"
          disabled={saving}
          onClick={handleCancel}
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
