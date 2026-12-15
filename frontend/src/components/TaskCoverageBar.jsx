import {
  computeCoverageSegments,
  formatMinutesDuration,
} from "../api/analytics.js";

export default function TaskCoverageBar({ task }) {
  const {
    completedMinutes,
    plannedMinutes,
    remainingMinutes,
    unscheduledRemainingMinutes,
    coveragePercent,
    completedBarPct,
    plannedBarPct,
    isCompleted,
  } = computeCoverageSegments(task);

  const labelText = isCompleted
    ? `Task completed, ${formatMinutesDuration(completedMinutes)} study time logged, 100% covered`
    : `${formatMinutesDuration(completedMinutes)} completed, ${formatMinutesDuration(
        plannedMinutes
      )} planned, ${formatMinutesDuration(
        remainingMinutes
      )} remaining (${formatMinutesDuration(
        unscheduledRemainingMinutes
      )} unscheduled), ${coveragePercent}% covered`;

  return (
    <div className="coverage-block">
      <div className="coverage-meta">
        {isCompleted ? (
          <span>
            Completed • {formatMinutesDuration(completedMinutes)} study logged
          </span>
        ) : (
          <span>
            {formatMinutesDuration(completedMinutes)} done •{" "}
            {formatMinutesDuration(plannedMinutes)} planned •{" "}
            <strong>{formatMinutesDuration(remainingMinutes)} remaining</strong>{" "}
            ({formatMinutesDuration(unscheduledRemainingMinutes)} unscheduled)
          </span>
        )}
        <span className="coverage-pct">{coveragePercent}%</span>
      </div>

      <div
        className="progress-track progress-track-multi"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={coveragePercent}
        aria-label={labelText}
        title={labelText}
      >
        {completedBarPct > 0 && (
          <div
            className="progress-segment-completed"
            style={{ width: `${completedBarPct}%` }}
          />
        )}
        {plannedBarPct > 0 && (
          <div
            className="progress-segment-planned"
            style={{ width: `${plannedBarPct}%` }}
          />
        )}
      </div>
    </div>
  );
}
