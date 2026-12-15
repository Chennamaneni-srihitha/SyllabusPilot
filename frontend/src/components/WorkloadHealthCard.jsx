import { Link } from "react-router-dom";
import { formatMinutesDuration } from "../api/analytics.js";

const STATUS_LABELS = {
  healthy: "Healthy",
  caution: "Caution",
  overloaded: "Overloaded",
};

export default function WorkloadHealthCard({
  health,
  loading = false,
  error = "",
  compact = false,
  showActions = true,
}) {
  if (loading) {
    return (
      <section className="card section-spacer" aria-label="Live Workload Health">
        <h2 className="card-heading">Live Workload Health</h2>
        <p className="subtitle">Checking schedule capacity and deadlines...</p>
      </section>
    );
  }

  if (error) {
    return (
      <section className="card section-spacer" aria-label="Live Workload Health">
        <h2 className="card-heading">Live Workload Health</h2>
        <div className="status-banner error">{error}</div>
      </section>
    );
  }

  if (!health) {
    return null;
  }

  const statusLabel = STATUS_LABELS[health.status] || "Healthy";
  const visibleAlerts = compact ? health.alerts.slice(0, 4) : health.alerts;
  const hiddenCount = Math.max(0, health.alerts.length - visibleAlerts.length);

  return (
    <section
      className={`card section-spacer health-card health-card-${health.status}`}
      aria-label="Live Workload Health"
    >
      <div className="toolbar-row health-header-row">
        <div>
          <div className="task-title-line">
            <h2 className="card-heading health-heading">Live Workload Health</h2>
            <span className={`health-pill health-${health.status}`}>
              {statusLabel}
            </span>
            <span className="health-score-badge">
              Score: {health.health_score}/100
            </span>
          </div>
          <p className="muted-meta">
            Scope: {health.scope_semester_name || "All Courses"} • Horizon:{" "}
            {health.horizon_days} days ({health.timezone})
          </p>
        </div>

        {showActions && (
          <div className="toolbar-actions">
            {health.needs_rebalance && (
              <Link to="/schedule" className="primary-button small-btn link-button">
                Open Study Plan
              </Link>
            )}
            <Link to="/analytics" className="secondary-button small-btn link-button">
              View Analytics
            </Link>
          </div>
        )}
      </div>

      {!health.has_academic_work ? (
        <p className="subtitle health-empty-note">
          {health.suggestions?.[0] ||
            "Create a course and add assignments or exams to track workload health."}{" "}
          <Link to="/courses" className="text-link">
            Manage Courses →
          </Link>
        </p>
      ) : (
        <>
          <div className="health-metrics-strip">
            <span className="health-metric-chip">
              Overloaded days: <strong>{health.overloaded_days_count}</strong>
            </span>
            <span className="health-metric-chip">
              Overdue tasks: <strong>{health.overdue_tasks_count}</strong>
            </span>
            <span className="health-metric-chip">
              Unscheduled shortfall:{" "}
              <strong>
                {health.unscheduled_tasks_count} task(s) (
                {formatMinutesDuration(health.total_shortfall_minutes)})
              </strong>
            </span>
            {health.unmarked_past_sessions_count > 0 && (
              <span className="health-metric-chip">
                Past unmarked blocks:{" "}
                <strong>{health.unmarked_past_sessions_count}</strong>
              </span>
            )}
          </div>

          {visibleAlerts.length > 0 ? (
            <ul className="item-list health-alert-list">
              {visibleAlerts.map((alert, idx) => (
                <li
                  key={`${alert.category}-${alert.task_id ?? alert.local_date ?? idx}`}
                  className={`item-row health-alert-row severity-${alert.severity}`}
                >
                  <div className="item-main">
                    <div className="task-title-line">
                      <span className={`severity-pill severity-${alert.severity}`}>
                        {alert.severity.toUpperCase()}
                      </span>
                      <span className="item-title">{alert.title}</span>
                    </div>
                    <div className="muted-meta">{alert.message}</div>
                    <div className="field-hint">{alert.suggested_action}</div>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <div className="status-banner success">
              {health.suggestions?.[0] ||
                "Your study workload is balanced within your daily study limits."}
            </div>
          )}

          {hiddenCount > 0 && (
            <p className="muted-note">
              +{hiddenCount} more alert(s).{" "}
              <Link to="/analytics" className="text-link">
                Review all on Analytics →
              </Link>
            </p>
          )}

          {health.total_shortfall_minutes > 0 && (
            <p className="muted-note">
              Tip: You can increase your daily limits in{" "}
              <Link to="/settings" className="text-link">
                Study Preferences
              </Link>{" "}
              or rebalance on{" "}
              <Link to="/schedule" className="text-link">
                Study Plan
              </Link>
              .
            </p>
          )}
        </>
      )}
    </section>
  );
}
