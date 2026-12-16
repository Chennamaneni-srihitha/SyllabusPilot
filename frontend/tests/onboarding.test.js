import assert from "node:assert/strict";
import test from "node:test";
import {
  USER_PREFERENCE_DEFAULTS,
  evaluateOnboardingSteps,
  getStrictActiveSemester,
  hasActiveSemesterScheduleEvidence,
  hasCompletedPreferencesStep,
  isOnboardingDismissed,
  isPreferencesReviewed,
  markPreferencesReviewed,
  setOnboardingDismissed,
} from "../src/utils/onboarding.js";

function createMemoryStorage() {
  const store = new Map();
  return {
    getItem: (key) => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: (key) => store.delete(key),
  };
}

test("new user with default preferences and no data starts at 0/5", () => {
  const defaultUser = { id: 1, ...USER_PREFERENCE_DEFAULTS };
  const result = evaluateOnboardingSteps({
    user: defaultUser,
    semesters: [],
    activeSemesterCourses: [],
    allTasks: [],
    todayPlan: null,
    analyticsSummary: null,
    preferencesReviewed: false,
  });

  assert.equal(result.completedCount, 0);
  assert.equal(result.totalCount, 5);
  assert.equal(result.progressPercent, 0);
  assert.equal(result.isAllComplete, false);
  assert.equal(result.nextStep?.id, "preferences");
});

test("UTC user with default numeric preferences completes step 1 once preferences are explicitly reviewed", () => {
  const storage = createMemoryStorage();
  const utcUser = { id: 7, ...USER_PREFERENCE_DEFAULTS };

  assert.equal(hasCompletedPreferencesStep(utcUser, false), false);
  assert.equal(isPreferencesReviewed(7, storage), false);

  markPreferencesReviewed(7, storage);
  assert.equal(isPreferencesReviewed(7, storage), true);
  assert.equal(
    hasCompletedPreferencesStep(utcUser, isPreferencesReviewed(7, storage)),
    true
  );

  // Separate user remains unreviewed
  assert.equal(isPreferencesReviewed(8, storage), false);
});

test("course and task completion checks strictly use the active semester rather than inactive semesters", () => {
  const user = { id: 2, ...USER_PREFERENCE_DEFAULTS, timezone: "Asia/Kolkata" };
  const inactiveSemester = { id: 10, name: "Past Spring", is_active: false };
  const activeSemester = { id: 11, name: "Fall 2026", is_active: true };

  // Only inactive semester exists -> semester/course/task steps must remain false
  const inactiveOnly = evaluateOnboardingSteps({
    user,
    semesters: [inactiveSemester],
    activeSemesterCourses: [{ id: 100, semester_id: 10, task_count: 2 }],
    allTasks: [{ id: 500, course_id: 100, planned_minutes: 60, completed_minutes: 60 }],
  });
  assert.equal(getStrictActiveSemester([inactiveSemester]), null);
  assert.equal(inactiveOnly.steps.find((s) => s.id === "semester").completed, false);
  assert.equal(inactiveOnly.steps.find((s) => s.id === "course").completed, false);
  assert.equal(inactiveOnly.steps.find((s) => s.id === "task").completed, false);
  assert.equal(inactiveOnly.steps.find((s) => s.id === "schedule").completed, false);

  // Active semester exists without courses/tasks yet, while inactive semester has tasks -> still incomplete!
  const activeEmpty = evaluateOnboardingSteps({
    user,
    semesters: [inactiveSemester, activeSemester],
    activeSemesterCourses: [],
    allTasks: [{ id: 500, course_id: 100, planned_minutes: 60, completed_minutes: 60 }],
  });
  assert.equal(activeEmpty.steps.find((s) => s.id === "semester").completed, true);
  assert.equal(activeEmpty.steps.find((s) => s.id === "course").completed, false);
  assert.equal(activeEmpty.steps.find((s) => s.id === "task").completed, false);
  assert.equal(activeEmpty.steps.find((s) => s.id === "schedule").completed, false);
  assert.equal(activeEmpty.nextStep?.id, "course");
});

test("schedule completion detects future planned blocks across days and does NOT count historical completed minutes alone", () => {
  const user = { id: 3, ...USER_PREFERENCE_DEFAULTS, timezone: "America/New_York" };
  const activeSemester = { id: 20, name: "Fall 2026", is_active: true };
  const activeCourse = { id: 201, semester_id: 20, task_count: 1 };

  // Historical completed minutes ONLY (planned_minutes === 0) must NOT mark schedule generated
  const historicalOnlyTask = {
    id: 901,
    course_id: 201,
    completed_minutes: 120,
    planned_minutes: 0,
  };
  const historicalOnly = evaluateOnboardingSteps({
    user,
    semesters: [activeSemester],
    activeSemesterCourses: [activeCourse],
    allTasks: [historicalOnlyTask],
    todayPlan: { date: "2026-10-01", sessions: [] },
    analyticsSummary: {
      scope_semester_id: 20,
      completed_minutes: 120,
      planned_minutes: 0,
      task_summary: { planned_minutes: 0 },
    },
  });
  assert.equal(historicalOnly.steps.find((s) => s.id === "task").completed, true);
  assert.equal(historicalOnly.steps.find((s) => s.id === "schedule").completed, false);
  assert.equal(historicalOnly.completedCount, 4);

  // Empty todayPlan, but upcoming PLANNED minutes exist tomorrow/next week -> step 5 complete
  const futurePlanned = evaluateOnboardingSteps({
    user,
    semesters: [activeSemester],
    activeSemesterCourses: [activeCourse],
    allTasks: [{ id: 902, course_id: 201, completed_minutes: 0, planned_minutes: 90 }],
    todayPlan: { date: "2026-10-01", sessions: [] },
    analyticsSummary: null,
  });
  assert.equal(futurePlanned.steps.find((s) => s.id === "schedule").completed, true);
  assert.equal(futurePlanned.isAllComplete, true);
  assert.equal(futurePlanned.progressPercent, 100);
  assert.equal(futurePlanned.nextStep, null);

  // Analytics summary from an unrelated semester must not satisfy active semester schedule
  assert.equal(
    hasActiveSemesterScheduleEvidence({
      activeSemester,
      activeSemesterCourses: [activeCourse],
      activeSemesterTasks: [],
      todayPlan: { sessions: [] },
      analyticsSummary: { scope_semester_id: 999, planned_minutes: 180 },
    }),
    false
  );
});

test("dismissing onboarding checklist persists per user and can be reopened", () => {
  const storage = createMemoryStorage();

  assert.equal(isOnboardingDismissed(11, storage), false);
  setOnboardingDismissed(11, true, storage);
  assert.equal(isOnboardingDismissed(11, storage), true);
  assert.equal(isOnboardingDismissed(12, storage), false);

  setOnboardingDismissed(11, false, storage);
  assert.equal(isOnboardingDismissed(11, storage), false);
});
