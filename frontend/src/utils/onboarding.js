/**
 * Pure onboarding step evaluation and per-user dismissal/review persistence helpers.
 */

export const USER_PREFERENCE_DEFAULTS = Object.freeze({
  timezone: "UTC",
  weekday_max_minutes: 180,
  weekend_max_minutes: 240,
  default_session_minutes: 50,
  weekday_start_hour: 18,
  weekend_start_hour: 10,
  default_break_minutes: 10,
  default_horizon_days: 21,
});

const PREFS_REVIEWED_PREFIX = "syllabuspilot_prefs_reviewed_v1:";
const DISMISSED_PREFIX = "syllabuspilot_onboarding_dismissed_v1:";

function getSafeStorage(storageOverride = null) {
  if (storageOverride) {
    return storageOverride;
  }
  if (typeof globalThis.localStorage !== "undefined") {
    return globalThis.localStorage;
  }
  return null;
}

function normalizeUserKeySegment(userId) {
  if (userId === undefined || userId === null || userId === "") {
    return null;
  }
  return String(userId);
}

export function getPreferencesReviewedKey(userId) {
  const seg = normalizeUserKeySegment(userId);
  return seg ? `${PREFS_REVIEWED_PREFIX}${seg}` : null;
}

export function getOnboardingDismissedKey(userId) {
  const seg = normalizeUserKeySegment(userId);
  return seg ? `${DISMISSED_PREFIX}${seg}` : null;
}

export function isPreferencesReviewed(userId, storageOverride = null) {
  const key = getPreferencesReviewedKey(userId);
  const storage = getSafeStorage(storageOverride);
  if (!key || !storage) return false;
  try {
    return storage.getItem(key) === "true";
  } catch {
    return false;
  }
}

export function markPreferencesReviewed(userId, storageOverride = null) {
  const key = getPreferencesReviewedKey(userId);
  const storage = getSafeStorage(storageOverride);
  if (!key || !storage) return false;
  try {
    storage.setItem(key, "true");
    return true;
  } catch {
    return false;
  }
}

export function isOnboardingDismissed(userId, storageOverride = null) {
  const key = getOnboardingDismissedKey(userId);
  const storage = getSafeStorage(storageOverride);
  if (!key || !storage) return false;
  try {
    return storage.getItem(key) === "true";
  } catch {
    return false;
  }
}

export function setOnboardingDismissed(
  userId,
  dismissed,
  storageOverride = null
) {
  const key = getOnboardingDismissedKey(userId);
  const storage = getSafeStorage(storageOverride);
  if (!key || !storage) return false;
  try {
    if (dismissed) {
      storage.setItem(key, "true");
    } else {
      storage.removeItem(key);
    }
    return true;
  } catch {
    return false;
  }
}

export function hasCompletedPreferencesStep(user, preferencesReviewed = false) {
  if (!user || typeof user !== "object") {
    return false;
  }
  if (preferencesReviewed === true) {
    return true;
  }

  const savedTimezone =
    typeof user.timezone === "string" && user.timezone.trim()
      ? user.timezone.trim()
      : USER_PREFERENCE_DEFAULTS.timezone;
  if (savedTimezone !== USER_PREFERENCE_DEFAULTS.timezone) {
    return true;
  }

  const numericKeys = [
    "weekday_max_minutes",
    "weekend_max_minutes",
    "default_session_minutes",
    "weekday_start_hour",
    "weekend_start_hour",
    "default_break_minutes",
    "default_horizon_days",
  ];

  for (const key of numericKeys) {
    const val = user[key];
    if (
      val !== undefined &&
      val !== null &&
      Number(val) !== USER_PREFERENCE_DEFAULTS[key]
    ) {
      return true;
    }
  }

  return false;
}

export function getStrictActiveSemester(semesters = []) {
  if (!Array.isArray(semesters)) {
    return null;
  }
  return semesters.find((sem) => Boolean(sem && sem.is_active)) || null;
}

/**
 * Determine whether the active semester has evidence of an actual generated schedule.
 *
 * Intentionally does NOT treat historical `completed_minutes` alone as proof that
 * a schedule was generated for current active-semester work. Relies on upcoming
 * PLANNED sessions across active-semester tasks, today's active-semester PLANNED
 * sessions, or active-semester analytics `planned_minutes`.
 */
export function hasActiveSemesterScheduleEvidence({
  activeSemester = null,
  activeSemesterCourses = [],
  activeSemesterTasks = [],
  todayPlan = null,
  analyticsSummary = null,
} = {}) {
  if (!activeSemester || !activeSemester.is_active) {
    return false;
  }

  const activeCourseIds = new Set(
    (Array.isArray(activeSemesterCourses) ? activeSemesterCourses : [])
      .map((c) => Number(c?.id))
      .filter((id) => Number.isInteger(id) && id > 0)
  );

  const hasTaskPlannedMinutes = (
    Array.isArray(activeSemesterTasks) ? activeSemesterTasks : []
  ).some((task) => Number(task?.planned_minutes ?? 0) > 0);
  if (hasTaskPlannedMinutes) {
    return true;
  }

  const hasTodayActivePlannedSession = (
    Array.isArray(todayPlan?.sessions) ? todayPlan.sessions : []
  ).some(
    (session) =>
      session?.status === "PLANNED" &&
      activeCourseIds.has(Number(session?.course_id))
  );
  if (hasTodayActivePlannedSession) {
    return true;
  }

  if (
    analyticsSummary &&
    Number(analyticsSummary.scope_semester_id) === Number(activeSemester.id)
  ) {
    const summaryPlanned = Number(analyticsSummary.planned_minutes ?? 0);
    const taskSummaryPlanned = Number(
      analyticsSummary.task_summary?.planned_minutes ?? 0
    );
    if (summaryPlanned > 0 || taskSummaryPlanned > 0) {
      return true;
    }
  }

  return false;
}

export function evaluateOnboardingSteps({
  user = null,
  semesters = [],
  activeSemesterCourses = [],
  allTasks = [],
  todayPlan = null,
  analyticsSummary = null,
  preferencesReviewed = false,
} = {}) {
  const safeSemesters = Array.isArray(semesters) ? semesters : [];
  const activeSemester = getStrictActiveSemester(safeSemesters);

  const scopedCourses = activeSemester
    ? (Array.isArray(activeSemesterCourses) ? activeSemesterCourses : []).filter(
        (course) =>
          course?.semester_id === undefined ||
          Number(course.semester_id) === Number(activeSemester.id)
      )
    : [];

  const activeCourseIds = new Set(
    scopedCourses
      .map((course) => Number(course?.id))
      .filter((id) => Number.isInteger(id) && id > 0)
  );

  const activeSemesterTasks = activeSemester
    ? (Array.isArray(allTasks) ? allTasks : []).filter((task) =>
        activeCourseIds.has(Number(task?.course_id))
      )
    : [];

  const preferencesDone = hasCompletedPreferencesStep(user, preferencesReviewed);
  const semesterDone = Boolean(activeSemester);
  const courseDone = semesterDone && scopedCourses.length > 0;
  const taskDone =
    courseDone &&
    (activeSemesterTasks.length > 0 ||
      scopedCourses.some((course) => Number(course?.task_count ?? 0) > 0));
  const scheduleDone = hasActiveSemesterScheduleEvidence({
    activeSemester,
    activeSemesterCourses: scopedCourses,
    activeSemesterTasks,
    todayPlan,
    analyticsSummary,
  });

  const firstCourseId = scopedCourses.length > 0 ? scopedCourses[0].id : null;
  const hasInactiveSemestersOnly = !semesterDone && safeSemesters.length > 0;

  const steps = [
    {
      id: "preferences",
      title: "Review timezone & study limits",
      description:
        "Confirm your saved IANA timezone and daily study availability in Preferences.",
      completed: preferencesDone,
      actionLabel: preferencesDone ? "Review Preferences" : "Open Preferences",
      actionTo: "/settings",
    },
    {
      id: "semester",
      title: "Create & activate a semester",
      description: hasInactiveSemestersOnly
        ? "Set one of your semesters as Active to scope courses and schedule generation."
        : "Add your current academic term dates and mark it active.",
      completed: semesterDone,
      actionLabel: hasInactiveSemestersOnly
        ? "Activate Semester"
        : "Create Semester",
      actionTo: "/courses",
    },
    {
      id: "course",
      title: "Add a course to your active semester",
      description:
        "Create at least one course (and optionally import syllabus topics from PDF).",
      completed: courseDone,
      actionLabel: courseDone ? "Manage Courses" : "Add Course",
      actionTo: "/courses",
      secondaryAction: firstCourseId
        ? {
            label: "Import Syllabus PDF",
            to: `/courses/${firstCourseId}/syllabus-import`,
          }
        : null,
    },
    {
      id: "task",
      title: "Add an assignment or exam deadline",
      description:
        "Add deadlines and estimated study minutes inside an active-semester course.",
      completed: taskDone,
      actionLabel: firstCourseId ? "Add Task" : "Open Courses",
      actionTo: firstCourseId ? `/courses/${firstCourseId}` : "/courses",
    },
    {
      id: "schedule",
      title: "Generate your study plan",
      description:
        "Run the deterministic scheduler to place upcoming study blocks across your horizon.",
      completed: scheduleDone,
      actionLabel: scheduleDone ? "View Study Plan" : "Generate Plan",
      actionTo: "/schedule",
    },
  ];

  const totalCount = steps.length;
  const completedCount = steps.filter((step) => step.completed).length;
  const progressPercent =
    totalCount > 0 ? Math.round((completedCount / totalCount) * 100) : 0;
  const isAllComplete = completedCount === totalCount;
  const nextStep = steps.find((step) => !step.completed) || null;

  return {
    steps,
    activeSemester,
    completedCount,
    totalCount,
    progressPercent,
    isAllComplete,
    nextStep,
  };
}
