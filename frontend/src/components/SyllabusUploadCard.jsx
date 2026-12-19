function formatBytes(bytes) {
  if (typeof bytes !== "number" || Number.isNaN(bytes) || bytes < 0) {
    return "";
  }
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function SyllabusUploadCard({
  selectedFile,
  isParsing,
  isImporting,
  parseError,
  hasDraft,
  onSelectFile,
  onStartParse,
}) {
  const busy = isParsing || isImporting;

  function handleFileChange(event) {
    const file = event.target.files?.[0] || null;
    const accepted = onSelectFile(file);
    if (accepted === false) {
      event.target.value = "";
    }
  }

  function handleSubmit(event) {
    event.preventDefault();
    onStartParse();
  }

  return (
    <section className="card section-spacer" aria-labelledby="upload-card-heading">
      <h2 id="upload-card-heading" className="card-heading">
        1. Upload Syllabus PDF
      </h2>
      <p className="subtitle">
        Upload a text-based syllabus PDF (up to 10 MB, 60 pages). SyllabusPilot
        detects units, chapters, and topics locally without requiring an API key,
        into a temporary preview—you can review, edit, rename, add, or remove
        topics before anything is saved.
      </p>

      <form className="stack-form" onSubmit={handleSubmit}>
        <div className="form-field">
          <label htmlFor="syllabus-pdf-input">Syllabus PDF file</label>
          <input
            id="syllabus-pdf-input"
            type="file"
            accept=".pdf,application/pdf"
            disabled={busy}
            onChange={handleFileChange}
          />
          {selectedFile && (
            <div className="muted-meta">
              Selected: <strong>{selectedFile.name}</strong>{" "}
              {typeof selectedFile.size === "number"
                ? `(${formatBytes(selectedFile.size)})`
                : ""}
            </div>
          )}
        </div>

        {isParsing && (
          <div className="status-banner" role="status" aria-live="polite">
            Uploading PDF and detecting units, chapters, and topics... Please
            wait.
          </div>
        )}

        {parseError && (
          <div
            className="status-banner error"
            role="alert"
            aria-live="assertive"
          >
            <div>
              <strong>
                {parseError.isOcrRequired
                  ? "Scanned PDF Detected (OCR Required)"
                  : "Could Not Parse Syllabus PDF"}
              </strong>
            </div>
            <p>{parseError.message}</p>
            {parseError.guidance && (
              <p className="muted-note">{parseError.guidance}</p>
            )}
          </div>
        )}

        <div>
          <button
            type="submit"
            className="primary-button"
            disabled={!selectedFile || busy}
          >
            {isParsing
              ? "Parsing Syllabus..."
              : hasDraft
                ? "Parse Selected PDF (Replace Draft)"
                : "Upload & Extract Topics"}
          </button>
        </div>
      </form>
    </section>
  );
}
