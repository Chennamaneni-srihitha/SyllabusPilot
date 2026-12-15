import assert from "node:assert/strict";
import test from "node:test";
import {
  buildAnalyticsQuery,
  computeCoverageSegments,
  computeWeeklyBarScale,
  formatMinutesDuration,
  getStudyAnalytics,
  getWorkloadHealth,
  isTaskOverdue,
} from "../src/api/analytics.js";
import { ApiError, setUnauthorizedHandler } from "../src/api/client.js";

function withMockedGlobals(fetchImpl, token = "jwt-analytics-123") {
  const originalFetch = globalThis.fetch;
  const originalLocalStorage = globalThis.localStorage;

  globalThis.localStorage = {
    getItem: (key) => (key === "syllabuspilot_token" ? token : null),
    setItem: () => {},
    removeItem: () => {},
  };
  globalThis.fetch = fetchImpl;

  return () => {
    globalThis.fetch = originalFetch;
    globalThis.localStorage = originalLocalStorage;
  };
}

test("buildAnalyticsQuery, getWorkloadHealth, and getStudyAnalytics build correct URLs with Bearer auth", async () => {
  assert.equal(buildAnalyticsQuery(), "");
  assert.equal(buildAnalyticsQuery({ weeks: 8 }), "?weeks=8");
  assert.equal(
    buildAnalyticsQuery({ weeks: 4, semesterId: 12 }),
    "?weeks=4&semester_id=12"
  );

  const calls = [];
  const restore = withMockedGlobals(async (url, init) => {
    calls.push({ url, init });
    return {
      ok: true,
      status: 200,
      headers: { get: () => "application/json" },
      json: async () => ({ ok: true }),
    };
  }, "token-abc");

  try {
    await getWorkloadHealth({ semesterId: 5 });
    await getStudyAnalytics({ weeks: 6, semesterId: 5 });

    assert.equal(
      calls[0].url,
      "http://localhost:8000/api/analytics/workload-health?semester_id=5"
    );
    assert.equal(calls[0].init.headers.Authorization, "Bearer token-abc");
    assert.equal(calls[0].url.includes("token-abc"), false);

    assert.equal(
      calls[1].url,
      "http://localhost:8000/api/analytics/summary?weeks=6&semester_id=5"
    );
    assert.equal(calls[1].init.headers.Authorization, "Bearer token-abc");
  } finally {
    restore();
  }
});

test("analytics API calls parse 404/422 ApiErrors and trigger 401 unauthorized handler", async () => {
  let unauthorizedCalls = 0;
  setUnauthorizedHandler(() => {
    unauthorizedCalls += 1;
  });

  const restore404 = withMockedGlobals(async () => ({
    ok: false,
    status: 404,
    headers: { get: () => "application/json" },
    json: async () => ({ detail: "Semester not found." }),
  }));

  try {
    await assert.rejects(
      () => getWorkloadHealth({ semesterId: 999 }),
      (err) => err instanceof ApiError && err.status === 404 && err.message === "Semester not found."
    );
    assert.equal(unauthorizedCalls, 0);
  } finally {
    restore404();
  }

  const restore401 = withMockedGlobals(async () => ({
    ok: false,
    status: 401,
    headers: { get: () => "application/json" },
    json: async () => ({ detail: "Expired token." }),
  }));

  try {
    await assert.rejects(
      () => getStudyAnalytics(),
      (err) => err instanceof ApiError && err.status === 401
    );
    assert.equal(unauthorizedCalls, 1);
  } finally {
    restore401();
    setUnauthorizedHandler(null);
  }
});

test("computeCoverageSegments preserves exact semantics: 120 est, 40 done, 30 planned -> 80 remaining, 50 unscheduled, 58%", () => {
  const nowMs = Date.parse("2026-10-12T10:00:00Z");
  const segs = computeCoverageSegments(
    {
      estimated_minutes: 120,
      completed_minutes: 40,
      planned_minutes: 30,
      remaining_minutes: 80,
      coverage_percent: 58.3,
      status: "IN_PROGRESS",
      due_date: "2026-10-15T23:59:00Z",
    },
    nowMs
  );

  assert.equal(segs.completedMinutes, 40);
  assert.equal(segs.plannedMinutes, 30);
  assert.equal(segs.remainingMinutes, 80);
  assert.equal(segs.unscheduledRemainingMinutes, 50);
  assert.equal(segs.coveragePercent, 58);
  assert.equal(segs.completedBarPct, 33.3);
  assert.equal(segs.plannedBarPct, 25);
  assert.equal(segs.isOverdue, false);
});

test("isTaskOverdue and computeCoverageSegments handle COMPLETED past-due tasks, over-100% cap, and zero estimates", () => {
  const nowMs = Date.parse("2026-10-12T10:00:00Z");

  // Past-due COMPLETED task must NEVER be flagged overdue and shows 0 remaining/unscheduled
  const completedPast = {
    estimated_minutes: 120,
    completed_minutes: 60,
    planned_minutes: 0,
    remaining_minutes: 0,
    coverage_percent: 100.0,
    status: "COMPLETED",
    due_date: "2026-10-10T10:00:00Z",
  };
  assert.equal(isTaskOverdue(completedPast, nowMs), false);
  const doneSegs = computeCoverageSegments(completedPast, nowMs);
  assert.equal(doneSegs.isCompleted, true);
  assert.equal(doneSegs.isOverdue, false);
  assert.equal(doneSegs.remainingMinutes, 0);
  assert.equal(doneSegs.unscheduledRemainingMinutes, 0);
  assert.equal(doneSegs.coveragePercent, 100);
  assert.equal(doneSegs.completedBarPct, 100);
  assert.equal(doneSegs.plannedBarPct, 0);

  // Past-due TODO task IS flagged overdue
  const todoPast = {
    estimated_minutes: 60,
    completed_minutes: 90,
    planned_minutes: 20,
    remaining_minutes: 0,
    coverage_percent: 100.0,
    status: "TODO",
    due_date: "2026-10-11T10:00:00Z",
  };
  assert.equal(isTaskOverdue(todoPast, nowMs), true);
  const overCapSegs = computeCoverageSegments(todoPast, nowMs);
  assert.equal(overCapSegs.completedBarPct, 100);
  assert.equal(overCapSegs.plannedBarPct, 0);
  assert.equal(overCapSegs.coveragePercent, 100);
});

test("formatMinutesDuration and computeWeeklyBarScale handle zero and multi-week data cleanly", () => {
  assert.equal(formatMinutesDuration(0), "0m");
  assert.equal(formatMinutesDuration(45), "45m");
  assert.equal(formatMinutesDuration(120), "2h");
  assert.equal(formatMinutesDuration(95), "1h 35m");

  const emptyScale = computeWeeklyBarScale([
    { label: "Oct 5", completed_minutes: 0, planned_minutes: 0, stale_planned_minutes: 0, missed_minutes: 0, skipped_minutes: 0 },
  ]);
  assert.equal(emptyScale.maxTotalMinutes, 60);
  assert.equal(emptyScale.buckets[0].totalMinutes, 0);

  const activeScale = computeWeeklyBarScale([
    { label: "Oct 5", completed_minutes: 60, planned_minutes: 30, stale_planned_minutes: 0, missed_minutes: 30, skipped_minutes: 0 },
    { label: "Oct 12", completed_minutes: 30, planned_minutes: 30, stale_planned_minutes: 0, missed_minutes: 0, skipped_minutes: 0 },
  ]);
  assert.equal(activeScale.maxTotalMinutes, 120);
  assert.equal(activeScale.buckets[0].completedHeightPct, 50);
  assert.equal(activeScale.buckets[0].plannedHeightPct, 25);
  assert.equal(activeScale.buckets[0].otherPastHeightPct, 25);
  assert.equal(activeScale.buckets[1].completedHeightPct, 25);
});
