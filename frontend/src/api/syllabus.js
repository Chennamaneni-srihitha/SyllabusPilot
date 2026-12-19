import { apiRequest } from "./client.js";

export function parseSyllabusPdf(courseId, file, options = {}) {
  const formData = new FormData();
  formData.append("file", file);
  return apiRequest(`/api/courses/${courseId}/syllabus/parse`, {
    method: "POST",
    body: formData,
    signal: options.signal,
  });
}

export function importApprovedSyllabus(courseId, payload, options = {}) {
  return apiRequest(`/api/courses/${courseId}/syllabus/import`, {
    method: "POST",
    body: payload,
    signal: options.signal,
  });
}

export function listSyllabusImports(courseId, options = {}) {
  return apiRequest(`/api/courses/${courseId}/syllabus/imports`, {
    signal: options.signal,
  });
}

const CODE_HINTS = {
  OCR_REQUIRED:
    "This PDF appears to be scanned or image-only. Automatic OCR is not enabled yet—please upload a text-based PDF or add syllabus topics manually on the course page.",
  NO_TOPICS_EXTRACTED:
    "No structured syllabus headings or topic items could be detected in this PDF (for example, it may only contain grading or policy pages). Upload a syllabus outline or add topics manually on the course page.",
  PDF_ENCRYPTED:
    "This PDF is password-protected or encrypted. Export an unlocked PDF and try again.",
  PDF_CORRUPTED:
    "The uploaded file could not be read as a valid PDF. Try re-exporting it and uploading again.",
  PDF_TOO_LARGE:
    "This PDF exceeds the server upload size limit. Please upload a smaller syllabus PDF.",
  PDF_TOO_MANY_PAGES:
    "This PDF exceeds the 60-page limit. Trim extra pages or split the syllabus before uploading.",
  AI_UNAVAILABLE:
    "Optional Gemini syllabus parsing is currently unavailable or not configured on this server. Use local parsing mode or add syllabus topics manually on the course page.",
  AI_RATE_LIMITED:
    "Too many Gemini requests right now. Wait a moment and try parsing again.",
  AI_TIMEOUT:
    "Gemini took too long to respond while in Gemini mode. Retry parsing, check your PDF size, or switch to local mode.",
  PARSE_DRAFT_EXPIRED:
    "This review draft expired before importing. Re-upload the PDF to create a fresh draft.",
  PARSE_DRAFT_ALREADY_CONSUMED:
    "This parsed draft has already been imported. Re-upload the PDF if you want to import again.",
  IDEMPOTENCY_CONFLICT:
    "This request ID was already used with different topic data. Submit as a fresh import attempt if you edited the topics.",
};

export function describeSyllabusApiError(err, fallbackMessage) {
  if (!err) {
    return {
      code: null,
      status: 0,
      message: fallbackMessage,
      isOcrRequired: false,
    };
  }

  const code = err.code || null;
  const status = err.status || 0;
  const message =
    err.message ||
    (code && CODE_HINTS[code]) ||
    fallbackMessage ||
    "Something went wrong.";

  const guidance =
    code && CODE_HINTS[code] && message !== CODE_HINTS[code]
      ? CODE_HINTS[code]
      : null;

  return {
    code,
    status,
    message,
    guidance,
    isOcrRequired: code === "OCR_REQUIRED",
  };
}
