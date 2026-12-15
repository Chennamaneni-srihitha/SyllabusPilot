import { apiRequest } from "./client.js";

function roundOneDecimal(value) {
  return Math.round(value * 10) / 10;
}

export function buildAnalyticsQuery({ weeks = null, semesterId = null } = {}) {
  const params = new URLSearchParams();

  if (weeks !== null && weeks !== undefined && String(weeks).trim() !== "") {
    const parsedWeeks = Number(weeks);
    if (Number.isInteger(parsedWeeks) && parsedWeeks >= 1) {
      params.set("weeks", String(parsedWeeks));
    }
  }

  if (
    semesterId !== null &&
    semesterId !== undefined &&
    String(semesterId).trim() !== ""
  ) {
    const parsedSem = Number(semesterId);
    if (Number.isInteger(parsedSem) && parsedSem > 0) {
      params.set("semester_id", String(parsedSem));
    }
  }

  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

export function getWorkloadHealth(options = {}, fetchOptions = {}) {
  const query = buildAnalyticsQuery({ semesterId: options.semesterId });
  return apiRequest(`/api/analytics/workload-health${query}`, {
    signal: fetchOptions.signal,
    skipUnauthorizedHandler: fetchOptions.skipUnauthorizedHandler,
  });
}

export function getStudyAnalytics(options = {}, fetchOptions = {}) {
  const query = buildAnalyticsQuery({
    weeks: options.weeks ?? 6,
    semesterId: options.semesterId,
  });
  return apiRequest(`/api/analytics/summary${query}`, {
    signal: fetchOptions.signal,
    skipUnauthorizedHandler: fetchOptions.skipUnauthorizedHandler,
  });
}

export function formatMinutesDuration(minutes) {
  const total = Math.max(0, Math.round(Number(minutes) || 0));
  if (total < 60) {
    return `${total}m`;
  }
  const hours = Math.floor(total / 60);
  const rem = total % 60;
  return rem === 0 ? `${hours}h` : `${hours}h ${rem}m`;
}

export function isTaskOverdue(task, referenceNowMs = Date.now()) {
  if (!task || task.status === "COMPLETED" || !task.due_date) {
    return false;
  }
  const dueMs = Date.parse(task.due_date);
  return Number.isFinite(dueMs) && dueMs < referenceNowMs;
}

export function computeCoverageSegments(task, referenceNowMs = Date.now()) {
  const estimatedMinutes = Math.max(0, Number(task?.estimated_minutes ?? 0));
  const completedMinutes = Math.max(0, Number(task?.completed_minutes ?? 0));
  const plannedMinutes = Math.max(0, Number(task?.planned_minutes ?? 0));
  const isCompleted = task?.status === "COMPLETED";

  // Preserve backend remaining_minutes verbatim; planned_minutes never reduces remaining work.
  const fallbackRemaining = Math.max(0, estimatedMinutes - completedMinutes);
  const remainingMinutes = isCompleted
    ? 0
    : Math.max(0, Number(task?.remaining_minutes ?? fallbackRemaining));

  const unscheduledRemainingMinutes = isCompleted
    ? 0
    : Math.max(0, remainingMinutes - plannedMinutes);

  const fallbackCoverage =
    estimatedMinutes > 0
      ? ((completedMinutes + plannedMinutes) / estimatedMinutes) * 100
      : 100;
  const rawCoverage = isCompleted
    ? 100
    : Number(task?.coverage_percent ?? fallbackCoverage);
  const coveragePercent = Math.min(100, Math.max(0, Math.round(rawCoverage)));

  let completedBarPct = 100;
  let plannedBarPct = 0;
  if (!isCompleted) {
    if (estimatedMinutes <= 0) {
      completedBarPct = 100;
      plannedBarPct = 0;
    } else {
      completedBarPct = Math.min(
        100,
        roundOneDecimal((completedMinutes / estimatedMinutes) * 100)
      );
      plannedBarPct = Math.min(
        roundOneDecimal(100 - completedBarPct),
        roundOneDecimal((plannedMinutes / estimatedMinutes) * 100)
      );
    }
  }

  return {
    estimatedMinutes,
    completedMinutes,
    plannedMinutes,
    remainingMinutes,
    unscheduledRemainingMinutes,
    coveragePercent,
    completedBarPct,
    plannedBarPct,
    isCompleted,
    isOverdue: isTaskOverdue(task, referenceNowMs),
  };
}

export function computeWeeklyBarScale(weeklyActivity = []) {
  const rows = Array.isArray(weeklyActivity) ? weeklyActivity : [];
  const totals = rows.map((w) => {
    const completed = Math.max(0, Number(w?.completed_minutes || 0));
    const planned = Math.max(0, Number(w?.planned_minutes || 0));
    const stale = Math.max(0, Number(w?.stale_planned_minutes || 0));
    const missed = Math.max(0, Number(w?.missed_minutes || 0));
    const skipped = Math.max(0, Number(w?.skipped_minutes || 0));
    return completed + planned + stale + missed + skipped;
  });

  const maxTotalMinutes = Math.max(60, ...totals);
  const buckets = rows.map((w, idx) => {
    const completed = Math.max(0, Number(w?.completed_minutes || 0));
    const planned = Math.max(0, Number(w?.planned_minutes || 0));
    const stale = Math.max(0, Number(w?.stale_planned_minutes || 0));
    const missed = Math.max(0, Number(w?.missed_minutes || 0));
    const skipped = Math.max(0, Number(w?.skipped_minutes || 0));
    const total = totals[idx];
    return {
      ...w,
      totalMinutes: total,
      completedHeightPct: roundOneDecimal((completed / maxTotalMinutes) * 100),
      plannedHeightPct: roundOneDecimal((planned / maxTotalMinutes) * 100),
      otherPastHeightPct: roundOneDecimal(
        ((stale + missed + skipped) / maxTotalMinutes) * 100
      ),
    };
  });

  return { maxTotalMinutes, buckets };
}
