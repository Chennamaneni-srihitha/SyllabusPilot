import ConfirmModal from "./ConfirmModal.jsx";

export default function ReplaceConfirmModal({
  isOpen,
  isImporting,
  topicCount,
  courseCode,
  errorMessage = "",
  fallbackFocusRef = null,
  onCancel,
  onConfirm,
}) {
  return (
    <ConfirmModal
      isOpen={isOpen}
      title="Confirm Replacing Existing Topics"
      description={
        <>
          You are about to replace all existing syllabus topics for{" "}
          <strong>{courseCode || "this course"}</strong> with{" "}
          <strong>{topicCount}</strong> reviewed topic(s).
        </>
      }
      confirmLabel="Yes, Replace Topics"
      confirmingLabel="Replacing Topics..."
      cancelLabel="Cancel"
      confirmVariant="danger"
      isConfirming={isImporting}
      errorMessage={errorMessage}
      fallbackFocusRef={fallbackFocusRef}
      onCancel={onCancel}
      onConfirm={onConfirm}
    >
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
    </ConfirmModal>
  );
}
