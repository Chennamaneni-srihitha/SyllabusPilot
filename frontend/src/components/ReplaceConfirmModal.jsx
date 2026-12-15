import { useEffect, useRef } from "react";

export default function ReplaceConfirmModal({
  isOpen,
  isImporting,
  topicCount,
  courseCode,
  onCancel,
  onConfirm,
}) {
  const dialogRef = useRef(null);
  const cancelButtonRef = useRef(null);
  const previousFocusRef = useRef(null);

  useEffect(() => {
    if (!isOpen) return undefined;

    previousFocusRef.current = document.activeElement;
    cancelButtonRef.current?.focus();

    function handleKeyDown(event) {
      if (event.key === "Escape" && !isImporting) {
        event.preventDefault();
        onCancel();
        return;
      }

      if (event.key === "Tab" && dialogRef.current) {
        const focusable = Array.from(
          dialogRef.current.querySelectorAll(
            'button:not(:disabled), [href], input:not(:disabled), [tabindex]:not([tabindex="-1"])'
          )
        );
        if (focusable.length === 0) return;

        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      if (
        previousFocusRef.current &&
        typeof previousFocusRef.current.focus === "function"
      ) {
        previousFocusRef.current.focus();
      }
    };
  }, [isOpen, isImporting, onCancel]);

  if (!isOpen) {
    return null;
  }

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={() => {
        if (!isImporting) onCancel();
      }}
    >
      <div
        ref={dialogRef}
        className="card modal-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="replace-modal-title"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="replace-modal-title" className="card-heading">
          Confirm Replacing Existing Topics
        </h2>
        <p className="subtitle">
          You are about to replace all existing syllabus topics for{" "}
          <strong>{courseCode || "this course"}</strong> with{" "}
          <strong>{topicCount}</strong> reviewed topic(s).
        </p>

        <div className="status-banner warning">
          <ul>
            <li>Existing syllabus topic records for this course will be deleted.</li>
            <li>
              Academic tasks linked to deleted topics will have their topic
              reference cleared.
            </li>
            <li>
              All assignments, exams, and study-session history are preserved.
            </li>
          </ul>
        </div>

        <div className="modal-actions">
          <button
            ref={cancelButtonRef}
            type="button"
            className="secondary-button"
            disabled={isImporting}
            onClick={onCancel}
          >
            Cancel
          </button>
          <button
            type="button"
            className="danger-button"
            disabled={isImporting}
            onClick={onConfirm}
          >
            {isImporting ? "Replacing Topics..." : "Yes, Replace Topics"}
          </button>
        </div>
      </div>
    </div>
  );
}
