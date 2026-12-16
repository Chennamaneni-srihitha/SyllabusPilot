import assert from "node:assert/strict";
import test from "node:test";
import { ApiError, setUnauthorizedHandler } from "../src/api/client.js";
import {
  SESSION_NOTES_MAX_LENGTH,
  buildSessionUpdatePayload,
  updateStudySession,
} from "../src/api/schedule.js";

function withMockedGlobals(fetchImpl, token = "jwt-session-token-123") {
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

test("buildSessionUpdatePayload constructs sparse PATCH bodies and enforces validation", () => {
  // Status-only update omits notes
  assert.deepEqual(buildSessionUpdatePayload({ status: "COMPLETED" }), {
    status: "COMPLETED",
  });

  // Notes-only update omits status (including explicit empty string for Clear Note)
  assert.deepEqual(buildSessionUpdatePayload({ notes: "Reviewed Ch 4" }), {
    notes: "Reviewed Ch 4",
  });
  assert.deepEqual(buildSessionUpdatePayload({ notes: "" }), {
    notes: "",
  });

  // Combined update
  assert.deepEqual(
    buildSessionUpdatePayload({ status: "COMPLETED", notes: "Done" }),
    { status: "COMPLETED", notes: "Done" }
  );

  // Rejects null status, unknown status, empty payload, non-string notes, >2000 chars
  assert.throws(
    () => buildSessionUpdatePayload({ status: null }),
    (err) => err instanceof ApiError && err.code === "INVALID_SESSION_STATUS"
  );
  assert.throws(
    () => buildSessionUpdatePayload({ status: "DONE" }),
    (err) => err instanceof ApiError && err.code === "INVALID_SESSION_STATUS"
  );
  assert.throws(
    () => buildSessionUpdatePayload({}),
    (err) => err instanceof ApiError && err.code === "EMPTY_SESSION_UPDATE"
  );
  assert.throws(
    () => buildSessionUpdatePayload({ notes: null }),
    (err) => err instanceof ApiError && err.code === "INVALID_SESSION_NOTES"
  );
  assert.throws(
    () => buildSessionUpdatePayload({ notes: "a".repeat(SESSION_NOTES_MAX_LENGTH + 1) }),
    (err) => err instanceof ApiError && err.code === "SESSION_NOTES_TOO_LONG"
  );
});

test("updateStudySession sends authenticated PATCH and surfaces 404/401 errors properly", async () => {
  const requests = [];
  const restore = withMockedGlobals(async (url, init) => {
    requests.push({ url, init });
    return {
      ok: true,
      status: 200,
      headers: { get: () => "application/json" },
      json: async () => ({
        id: 42,
        status: "COMPLETED",
        notes: "Completed practice problems",
      }),
    };
  }, "session-jwt-abc");

  try {
    const updated = await updateStudySession(42, {
      status: "COMPLETED",
      notes: "Completed practice problems",
    });
    assert.equal(updated.status, "COMPLETED");
    assert.equal(requests.length, 1);
    assert.match(requests[0].url, /\/api\/sessions\/42$/);
    assert.equal(requests[0].init.method, "PATCH");
    assert.equal(requests[0].init.headers.Authorization, "Bearer session-jwt-abc");
    assert.equal(
      requests[0].init.body,
      JSON.stringify({
        status: "COMPLETED",
        notes: "Completed practice problems",
      })
    );
  } finally {
    restore();
  }

  // Invalid sessionId fails before fetch
  await assert.rejects(
    () => updateStudySession(0, { status: "COMPLETED" }),
    (err) => err instanceof ApiError && err.code === "INVALID_SESSION_ID"
  );

  // 404 deleted session and 401 unauthorized handler
  let unauthorizedCount = 0;
  setUnauthorizedHandler(() => {
    unauthorizedCount += 1;
  });

  const restoreErr = withMockedGlobals(async () => ({
    ok: false,
    status: 404,
    headers: { get: () => "application/json" },
    json: async () => ({ detail: "Study session not found." }),
  }));
  try {
    await assert.rejects(
      () => updateStudySession(999, { status: "COMPLETED" }),
      (err) =>
        err instanceof ApiError &&
        err.status === 404 &&
        err.message === "Study session not found."
    );
  } finally {
    restoreErr();
  }

  const restore401 = withMockedGlobals(async () => ({
    ok: false,
    status: 401,
    headers: { get: () => "application/json" },
    json: async () => ({ detail: "Token expired" }),
  }));
  try {
    await assert.rejects(
      () => updateStudySession(42, { notes: "Test" }),
      (err) => err instanceof ApiError && err.status === 401
    );
    assert.equal(unauthorizedCount, 1);
  } finally {
    setUnauthorizedHandler(null);
    restore401();
  }
});
