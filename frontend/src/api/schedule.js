import { ApiError, apiDownloadBlob } from "./client.js";

export const SCHEDULE_DEFAULTS = Object.freeze({
  horizonDays: 21,
  weekdayStartHour: 18,
  weekendStartHour: 10,
  breakMinutes: 10,
});

function resolveBoundedInt(value, fallback, min, max) {
  if (value === null || value === undefined || value === "") {
    return fallback;
  }
  const num = Number(value);
  if (!Number.isInteger(num) || num < min || num > max) {
    return fallback;
  }
  return num;
}

export function resolveScheduleDefaults(user) {
  return {
    horizonDays: resolveBoundedInt(
      user?.default_horizon_days,
      SCHEDULE_DEFAULTS.horizonDays,
      1,
      60
    ),
    weekdayStartHour: resolveBoundedInt(
      user?.weekday_start_hour,
      SCHEDULE_DEFAULTS.weekdayStartHour,
      0,
      23
    ),
    weekendStartHour: resolveBoundedInt(
      user?.weekend_start_hour,
      SCHEDULE_DEFAULTS.weekendStartHour,
      0,
      23
    ),
    breakMinutes: resolveBoundedInt(
      user?.default_break_minutes,
      SCHEDULE_DEFAULTS.breakMinutes,
      0,
      30
    ),
  };
}

export function buildScheduleExportQuery(options = {}) {
  const {
    includePlanned = true,
    includeCompleted = false,
    includeTasks = false,
    startDate = "",
    endDate = "",
    courseId = null,
  } = options;

  const params = new URLSearchParams();
  params.set("include_planned", String(Boolean(includePlanned)));
  params.set("include_completed", String(Boolean(includeCompleted)));
  params.set("include_tasks", String(Boolean(includeTasks)));

  const cleanStart = typeof startDate === "string" ? startDate.trim() : "";
  const cleanEnd = typeof endDate === "string" ? endDate.trim() : "";
  if (cleanStart) {
    params.set("start_date", cleanStart);
  }
  if (cleanEnd) {
    params.set("end_date", cleanEnd);
  }

  if (courseId !== null && courseId !== undefined && String(courseId).trim() !== "") {
    const parsedCourseId = Number(courseId);
    if (Number.isInteger(parsedCourseId) && parsedCourseId > 0) {
      params.set("course_id", String(parsedCourseId));
    }
  }

  return `?${params.toString()}`;
}

export async function downloadScheduleIcs(options = {}, fetchOptions = {}) {
  const {
    includePlanned = true,
    includeCompleted = false,
    includeTasks = false,
    startDate = "",
    endDate = "",
  } = options;

  if (!includePlanned && !includeCompleted && !includeTasks) {
    throw new ApiError(
      "Select at least one item type to export (planned sessions, completed sessions, or task deadlines).",
      { status: 422, code: "EMPTY_EXPORT_SELECTION" }
    );
  }

  const cleanStart = typeof startDate === "string" ? startDate.trim() : "";
  const cleanEnd = typeof endDate === "string" ? endDate.trim() : "";
  if (cleanStart && cleanEnd && cleanEnd < cleanStart) {
    throw new ApiError("End date must be on or after start date.", {
      status: 422,
      code: "INVALID_DATE_RANGE",
    });
  }

  const query = buildScheduleExportQuery(options);
  return apiDownloadBlob(`/api/schedule/export.ics${query}`, {
    signal: fetchOptions.signal,
    skipUnauthorizedHandler: fetchOptions.skipUnauthorizedHandler,
    fallbackFilename: "syllabuspilot-schedule.ics",
  });
}

export function triggerBlobDownload(blob, filename = "syllabuspilot-schedule.ics") {
  if (!blob) {
    throw new Error("A file Blob is required to trigger a download.");
  }
  if (
    typeof URL === "undefined" ||
    typeof URL.createObjectURL !== "function" ||
    typeof document === "undefined"
  ) {
    throw new Error("Browser download APIs are not available in this environment.");
  }

  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = filename || "syllabuspilot-schedule.ics";
  link.style.display = "none";

  try {
    document.body?.appendChild(link);
    link.click();
  } finally {
    if (link.parentNode) {
      link.parentNode.removeChild(link);
    }
    if (typeof URL.revokeObjectURL === "function") {
      URL.revokeObjectURL(objectUrl);
    }
  }
}
