import { useId, useState } from "react";
import { canManageGoal, canMutateRoom } from "../utils/studyRoomState.js";

function formatFocusedTime(progress) {
  const totalSeconds = Number(progress?.total_focused_seconds) || 0;
  const totalMinutes = Number(progress?.total_focused_minutes) || 0;
  if (totalSeconds > 0 && totalMinutes === 0) {
    return `${totalSeconds}s focused`;
  }
  return `${totalMinutes} min focused`;
}

export default function RoomGoalsCard({
  room,
  currentUserId,
  onCreateGoal,
  onToggleGoal,
  onRenameGoal,
  onDeleteGoal,
  busyGoalAction = null,
  creatingGoal = false,
}) {
  const headingId = useId();
  const addGoalInputId = useId();

  const [newGoalTitle, setNewGoalTitle] = useState("");
  const [goalFormError, setGoalFormError] = useState("");

  const [editingGoalId, setEditingGoalId] = useState(null);
  const [editingTitle, setEditingTitle] = useState("");
  const [editError, setEditError] = useState("");

  const editable = canMutateRoom(room);
  const goals = Array.isArray(room?.goals) ? room.goals : [];
  const progress = room?.progress || {
    total_goals: 0,
    completed_goals: 0,
    remaining_goals: 0,
    goal_completion_pct: 0,
    completed_rounds: 0,
    total_focused_seconds: 0,
    total_focused_minutes: 0,
  };

  async function handleAddSubmit(event) {
    event.preventDefault();
    const cleaned = newGoalTitle.trim();
    if (!cleaned) {
      setGoalFormError("Enter a goal title before adding.");
      return;
    }
    setGoalFormError("");
    const succeeded = await onCreateGoal(cleaned);
    if (succeeded) {
      setNewGoalTitle("");
    }
  }

  function startEditing(goal) {
    setEditingGoalId(goal.id);
    setEditingTitle(goal.title);
    setEditError("");
  }

  async function handleSaveRename(event, goalId) {
    event.preventDefault();
    const cleaned = editingTitle.trim();
    if (!cleaned) {
      setEditError("Goal title cannot be blank.");
      return;
    }
    setEditError("");
    const succeeded = await onRenameGoal(goalId, cleaned);
    if (succeeded) {
      setEditingGoalId(null);
      setEditingTitle("");
    }
  }

  return (
    <section className="card room-goals-card" aria-labelledby={headingId}>
      <div className="section-title-row">
        <div>
          <h2 id={headingId}>Group Goals &amp; Progress</h2>
          <p className="muted-text room-card-subtitle">
            Track shared milestones and completed focus rounds together.
          </p>
        </div>
        <span className="status-pill status-planned">
          {progress.goal_completion_pct}% Complete
        </span>
      </div>

      <div className="room-progress-summary">
        <div
          className="coverage-progress-track"
          role="progressbar"
          aria-label="Group goal completion progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={progress.goal_completion_pct}
        >
          <div
            className="coverage-progress-fill"
            style={{ width: `${progress.goal_completion_pct}%` }}
          />
        </div>
        <div className="room-progress-metrics">
          <span>
            {progress.completed_goals} of {progress.total_goals} goals completed
          </span>
          <span>{progress.remaining_goals} remaining</span>
          <span>
            {progress.completed_rounds}{" "}
            {progress.completed_rounds === 1 ? "round" : "rounds"} (
            {formatFocusedTime(progress)})
          </span>
        </div>
      </div>

      {editable && (
        <form className="room-add-goal-form" onSubmit={handleAddSubmit}>
          <label htmlFor={addGoalInputId} className="sr-only">
            New group study goal
          </label>
          <input
            id={addGoalInputId}
            type="text"
            maxLength={200}
            value={newGoalTitle}
            onChange={(e) => {
              setNewGoalTitle(e.target.value);
              setGoalFormError("");
            }}
            placeholder="Add a shared goal (e.g., Finish Ch 5 practice set)"
            disabled={creatingGoal}
          />
          <button
            type="submit"
            className="primary-button"
            disabled={creatingGoal || !newGoalTitle.trim()}
          >
            {creatingGoal ? "Adding..." : "Add Goal"}
          </button>
        </form>
      )}

      {goalFormError && (
        <div className="field-error-text" role="alert">
          {goalFormError}
        </div>
      )}

      {goals.length === 0 ? (
        <p className="muted-text room-empty-goals">
          No group goals yet. Add one above so everyone can track progress.
        </p>
      ) : (
        <ul className="room-goals-list">
          {goals.map((goal) => {
            const isRowBusy =
              busyGoalAction !== null &&
              Number(busyGoalAction.goalId) === Number(goal.id);
            const isToggling = isRowBusy && busyGoalAction.action === "toggle";
            const isRenaming = isRowBusy && busyGoalAction.action === "rename";
            const isDeleting = isRowBusy && busyGoalAction.action === "delete";
            const canManage = canManageGoal(room, goal, currentUserId);
            const isEditing = editingGoalId === goal.id;

            return (
              <li
                key={goal.id}
                className={`room-goal-item ${goal.is_completed ? "completed" : ""}`}
              >
                {isEditing ? (
                  <form
                    className="room-goal-edit-form"
                    onSubmit={(e) => handleSaveRename(e, goal.id)}
                  >
                    <input
                      type="text"
                      maxLength={200}
                      value={editingTitle}
                      onChange={(e) => {
                        setEditingTitle(e.target.value);
                        setEditError("");
                      }}
                      aria-label="Edit goal title"
                      disabled={isRowBusy}
                    />
                    <div className="room-goal-actions">
                      <button
                        type="submit"
                        className="primary-button small-btn"
                        disabled={isRowBusy}
                      >
                        {isRenaming ? "Saving..." : "Save"}
                      </button>
                      <button
                        type="button"
                        className="secondary-button small-btn"
                        disabled={isRowBusy}
                        onClick={() => {
                          setEditingGoalId(null);
                          setEditError("");
                        }}
                      >
                        Cancel
                      </button>
                    </div>
                    {editError && (
                      <div className="field-error-text" role="alert">
                        {editError}
                      </div>
                    )}
                  </form>
                ) : (
                  <>
                    <label className="room-goal-check-label">
                      <input
                        type="checkbox"
                        checked={goal.is_completed}
                        disabled={!editable || isRowBusy}
                        onChange={() => onToggleGoal(goal.id, !goal.is_completed)}
                      />
                      <span className="room-goal-content">
                        <span className="room-goal-title">{goal.title}</span>
                        <span className="room-goal-meta">
                          {goal.created_by_name
                            ? `Added by ${goal.created_by_name}`
                            : "Group goal"}
                          {goal.is_completed && goal.completed_by_name
                            ? ` · Completed by ${goal.completed_by_name}`
                            : ""}
                          {isToggling ? " · Updating..." : ""}
                        </span>
                      </span>
                    </label>

                    {canManage && (
                      <div className="room-goal-actions">
                        <button
                          type="button"
                          className="secondary-button small-btn"
                          disabled={isRowBusy}
                          onClick={() => startEditing(goal)}
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          className="danger-button small-btn"
                          disabled={isRowBusy}
                          onClick={() => onDeleteGoal(goal.id)}
                        >
                          {isDeleting ? "Removing..." : "Delete"}
                        </button>
                      </div>
                    )}
                  </>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
