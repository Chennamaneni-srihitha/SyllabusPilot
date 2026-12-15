import assert from "node:assert/strict";
import test from "node:test";
import {
  ApiError,
  apiDownloadBlob,
  extractFilenameFromContentDisposition,
  setUnauthorizedHandler,
} from "./client.js";
import {
  SCHEDULE_DEFAULTS,
  buildScheduleExportQuery,
  downloadScheduleIcs,
  resolveScheduleDefaults,
  triggerBlobDownload,
} from "./schedule.js";

function withMockedFetch(fetchImpl, token = "jwt-secret-token-abc") {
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

test("buildScheduleExportQuery uses expected defaults and never includes JWT tokens", () => {
  const query = buildScheduleExportQuery();
  const params = new URLSearchParams(query);

  assert.equal(params.get("include_planned"), "true");
  assert.equal(params.get("include_completed"), "false");
  assert.equal(params.get("include_tasks"), "false");
  assert.equal(params.has("start_date"), false);
  assert.equal(params.has("end_date"), false);
  assert.equal(params.has("course_id"), false);
  assert.equal(params.has("token"), false);
});

test("buildScheduleExportQuery serializes combined export options and optional filters", () => {
  const query = buildScheduleExportQuery({
    includePlanned: true,
    includeCompleted: true,
    includeTasks: true,
    startDate: "2026-10-12",
    endDate: "2026-10-19",
    courseId: 42,
  });
  const params = new URLSearchParams(query);

  assert.equal(params.get("include_planned"), "true");
  assert.equal(params.get("include_completed"), "true");
  assert.equal(params.get("include_tasks"), "true");
  assert.equal(params.get("start_date"), "2026-10-12");
  assert.equal(params.get("end_date"), "2026-10-19");
  assert.equal(params.get("course_id"), "42");
});

test("downloadScheduleIcs sends Authorization Bearer header, excludes JWT from URL, and extracts filename + blob", async () => {
  let capturedUrl = null;
  let capturedInit = null;
  const sampleIcs = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n";

  const restore = withMockedFetch(async (url, init) => {
    capturedUrl = url;
    capturedInit = init;
    return {
      ok: true,
      status: 200,
      headers: {
        get: (name) => {
          const lower = name.toLowerCase();
          if (lower === "content-type") return "text/calendar; charset=utf-8";
          if (lower === "content-disposition") {
            return 'attachment; filename="syllabuspilot-schedule.ics"';
          }
          return null;
        },
      },
      blob: async () => new Blob([sampleIcs], { type: "text/calendar" }),
    };
  }, "secret-jwt-999");

  try {
    const result = await downloadScheduleIcs({
      includePlanned: true,
      includeCompleted: false,
      includeTasks: true,
    });

    assert.ok(capturedUrl.startsWith("http://localhost:8000/api/schedule/export.ics?"));
    assert.equal(capturedUrl.includes("secret-jwt-999"), false);
    assert.equal(capturedUrl.includes("token="), false);
    assert.equal(capturedInit.method, "GET");
    assert.equal(capturedInit.headers.Authorization, "Bearer secret-jwt-999");

    assert.equal(result.filename, "syllabuspilot-schedule.ics");
    assert.ok(result.blob instanceof Blob);
    assert.equal(await result.blob.text(), sampleIcs);
  } finally {
    restore();
  }
});

test("extractFilenameFromContentDisposition supports RFC 5987, sanitizes traversal, and falls back safely", () => {
  assert.equal(
    extractFilenameFromContentDisposition(
      'attachment; filename="my-plan.ics"',
      "fallback.ics"
    ),
    "my-plan.ics"
  );
  assert.equal(
    extractFilenameFromContentDisposition(
      "attachment; filename*=UTF-8''fall%202026.ics",
      "fallback.ics"
    ),
    "fall 2026.ics"
  );
  assert.equal(
    extractFilenameFromContentDisposition(
      'attachment; filename="../../evil/nested.ics"',
      "fallback.ics"
    ),
    "nested.ics"
  );
  assert.equal(
    extractFilenameFromContentDisposition('attachment; filename=".."', "fallback.ics"),
    "fallback.ics"
  );
  assert.equal(
    extractFilenameFromContentDisposition("", "fallback.ics"),
    "fallback.ics"
  );
});

test("apiDownloadBlob parses JSON API errors via parseApiError and triggers unauthorized handler on 401", async () => {
  let unauthorizedCalled = 0;
  setUnauthorizedHandler(() => {
    unauthorizedCalled += 1;
  });

  const restore422 = withMockedFetch(async () => ({
    ok: false,
    status: 422,
    headers: {
      get: (name) =>
        name.toLowerCase() === "content-type" ? "application/json" : null,
    },
    json: async () => ({
      detail: "Select at least one item type to export.",
    }),
  }));

  try {
    await assert.rejects(
      () => apiDownloadBlob("/api/schedule/export.ics"),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.status, 422);
        assert.equal(err.message, "Select at least one item type to export.");
        return true;
      }
    );
    assert.equal(unauthorizedCalled, 0);
  } finally {
    restore422();
  }

  const restore401 = withMockedFetch(async () => ({
    ok: false,
    status: 401,
    headers: {
      get: (name) =>
        name.toLowerCase() === "content-type" ? "application/json" : null,
    },
    json: async () => ({ detail: "Invalid or expired token." }),
  }));

  try {
    await assert.rejects(
      () => apiDownloadBlob("/api/schedule/export.ics"),
      (err) => err instanceof ApiError && err.status === 401
    );
    assert.equal(unauthorizedCalled, 1);
  } finally {
    restore401();
    setUnauthorizedHandler(null);
  }
});

test("downloadScheduleIcs validates empty selections and invalid date ranges before calling fetch", async () => {
  let fetchCalled = false;
  const restore = withMockedFetch(async () => {
    fetchCalled = true;
    throw new Error("Should not call fetch");
  });

  try {
    await assert.rejects(
      () =>
        downloadScheduleIcs({
          includePlanned: false,
          includeCompleted: false,
          includeTasks: false,
        }),
      (err) =>
        err instanceof ApiError &&
        err.status === 422 &&
        err.code === "EMPTY_EXPORT_SELECTION"
    );

    await assert.rejects(
      () =>
        downloadScheduleIcs({
          includePlanned: true,
          startDate: "2026-10-20",
          endDate: "2026-10-10",
        }),
      (err) =>
        err instanceof ApiError &&
        err.status === 422 &&
        err.code === "INVALID_DATE_RANGE"
    );

    assert.equal(fetchCalled, false);
  } finally {
    restore();
  }
});

test("triggerBlobDownload creates object URL, clicks anchor with filename, cleans up DOM, and revokes URL", () => {
  const originalCreateObjectURL = URL.createObjectURL;
  const originalRevokeObjectURL = URL.revokeObjectURL;
  const originalDocument = globalThis.document;

  const events = [];
  const fakeAnchor = {
    href: "",
    download: "",
    style: {},
    parentNode: null,
    click: () => {
      events.push({ type: "click", href: fakeAnchor.href, download: fakeAnchor.download });
    },
  };

  URL.createObjectURL = () => "blob:http://localhost:5173/test-uuid";
  URL.revokeObjectURL = (url) => {
    events.push({ type: "revoke", url });
  };
  globalThis.document = {
    createElement: (tag) => {
      assert.equal(tag, "a");
      return fakeAnchor;
    },
    body: {
      appendChild: (node) => {
        node.parentNode = globalThis.document.body;
        events.push({ type: "append" });
      },
      removeChild: (node) => {
        node.parentNode = null;
        events.push({ type: "remove" });
      },
    },
  };

  try {
    const blob = new Blob(["BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"], {
      type: "text/calendar",
    });
    triggerBlobDownload(blob, "syllabuspilot-schedule.ics");

    assert.deepEqual(events, [
      { type: "append" },
      {
        type: "click",
        href: "blob:http://localhost:5173/test-uuid",
        download: "syllabuspilot-schedule.ics",
      },
      { type: "remove" },
      { type: "revoke", url: "blob:http://localhost:5173/test-uuid" },
    ]);
  } finally {
    URL.createObjectURL = originalCreateObjectURL;
    URL.revokeObjectURL = originalRevokeObjectURL;
    globalThis.document = originalDocument;
  }
});

test("resolveScheduleDefaults resolves saved user preferences, preserves 0 values, and falls back safely", () => {
  assert.deepEqual(resolveScheduleDefaults(null), SCHEDULE_DEFAULTS);
  assert.deepEqual(resolveScheduleDefaults({}), SCHEDULE_DEFAULTS);

  assert.deepEqual(
    resolveScheduleDefaults({
      default_horizon_days: 45,
      weekday_start_hour: 0,
      weekend_start_hour: 23,
      default_break_minutes: 0,
    }),
    {
      horizonDays: 45,
      weekdayStartHour: 0,
      weekendStartHour: 23,
      breakMinutes: 0,
    }
  );

  assert.deepEqual(
    resolveScheduleDefaults({
      default_horizon_days: 99,
      weekday_start_hour: -1,
      weekend_start_hour: null,
      default_break_minutes: 15,
    }),
    {
      horizonDays: SCHEDULE_DEFAULTS.horizonDays,
      weekdayStartHour: SCHEDULE_DEFAULTS.weekdayStartHour,
      weekendStartHour: SCHEDULE_DEFAULTS.weekendStartHour,
      breakMinutes: 15,
    }
  );
});
