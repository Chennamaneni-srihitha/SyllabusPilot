import { formatUtcInTimeZone } from "../utils/datetime.js";

export default function SyllabusImportHistory({
  history,
  loading,
  error,
  activeTimeZone,
  onRetry,
}) {
  return (
    <section className="card section-spacer" aria-labelledby="import-history-heading">
      <div className="page-header">
        <h2 id="import-history-heading" className="card-heading">
          Import History
        </h2>
        {onRetry && (
          <button
            type="button"
            className="secondary-button small-btn"
            disabled={loading}
            onClick={onRetry}
          >
            {loading ? "Refreshing..." : "Refresh"}
          </button>
        )}
      </div>

      {loading && history.length === 0 && (
        <p className="subtitle">Loading import history...</p>
      )}

      {error && (
        <div className="status-banner error" role="alert">
          <p>{error.message || "Could not load import history."}</p>
        </div>
      )}

      {!loading && !error && history.length === 0 && (
        <p className="subtitle">No syllabus imports recorded for this course yet.</p>
      )}

      {history.length > 0 && (
        <ul className="item-list">
          {history.map((item) => (
            <li key={item.id} className="item-row">
              <div className="item-main">
                <div className="item-title">
                  {item.filename}{" "}
                  <span className="phase-tag">
                    {item.import_mode.toUpperCase()}
                  </span>
                </div>
                <div className="muted-meta">
                  {formatUtcInTimeZone(item.created_at, activeTimeZone)} •{" "}
                  {item.imported_topic_count} imported
                  {item.skipped_topic_count > 0
                    ? `, ${item.skipped_topic_count} duplicate(s) skipped`
                    : ""}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
