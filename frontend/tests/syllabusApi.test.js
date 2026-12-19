import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  ApiError,
  apiRequest,
  setUnauthorizedHandler,
} from "../src/api/client.js";
import {
  describeSyllabusApiError,
  importApprovedSyllabus,
  listSyllabusImports,
  parseSyllabusPdf,
} from "../src/api/syllabus.js";

function withMockedGlobals(fetchImpl, token = "jwt-token-123") {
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

test("parseSyllabusPdf sends multipart FormData with Bearer auth without forcing JSON Content-Type", async () => {
  let capturedUrl = null;
  let capturedInit = null;

  const restore = withMockedGlobals(async (url, init) => {
    capturedUrl = url;
    capturedInit = init;
    return {
      ok: true,
      status: 200,
      headers: { get: () => "application/json" },
      json: async () => ({
        parse_id: "draft-1",
        course_id: 7,
        filename: "cs301.pdf",
        topics: [{ title: "Graphs", order_index: 0, confidence: "HIGH" }],
      }),
    };
  });

  try {
    const fakePdf = new Blob(["%PDF-1.4 test"], { type: "application/pdf" });
    const data = await parseSyllabusPdf(7, fakePdf);

    assert.equal(capturedUrl, "http://localhost:8000/api/courses/7/syllabus/parse");
    assert.equal(capturedInit.method, "POST");
    assert.equal(capturedInit.headers.Authorization, "Bearer jwt-token-123");
    assert.equal(capturedInit.headers["Content-Type"], undefined);
    assert.ok(capturedInit.body instanceof FormData);
    assert.equal(data.parse_id, "draft-1");
  } finally {
    restore();
  }
});

test("apiRequest parses structured {code, message} detail into ApiError", async () => {
  const restore = withMockedGlobals(async () => ({
    ok: false,
    status: 422,
    headers: { get: () => "application/json" },
    json: async () => ({
      detail: {
        code: "OCR_REQUIRED",
        message: "This PDF appears to be scanned.",
      },
    }),
  }));

  try {
    await assert.rejects(
      () => apiRequest("/api/courses/7/syllabus/parse", { method: "POST" }),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.status, 422);
        assert.equal(err.code, "OCR_REQUIRED");
        assert.equal(err.message, "This PDF appears to be scanned.");

        const described = describeSyllabusApiError(err, "Fallback");
        assert.equal(described.isOcrRequired, true);
        assert.match(described.guidance, /text-based PDF/i);
        return true;
      }
    );
  } finally {
    restore();
  }
});

test("importApprovedSyllabus and listSyllabusImports serialize payloads and preserve 409 conflict codes", async () => {
  const calls = [];
  const restore = withMockedGlobals(async (url, init) => {
    calls.push({ url, init });
    if (url.endsWith("/imports")) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => [{ id: 10, filename: "cs301.pdf", import_mode: "append" }],
      };
    }
    return {
      ok: false,
      status: 409,
      headers: { get: () => "application/json" },
      json: async () => ({
        detail: {
          code: "IDEMPOTENCY_CONFLICT",
          message: "Different payload for same client_request_id.",
        },
      }),
    };
  });

  try {
    const history = await listSyllabusImports(7);
    assert.equal(history.length, 1);
    assert.equal(calls[0].url, "http://localhost:8000/api/courses/7/syllabus/imports");

    await assert.rejects(
      () =>
        importApprovedSyllabus(7, {
          parse_id: "draft-1",
          client_request_id: "req-12345678",
          import_mode: "append",
          topics: [{ title: "Trees", order_index: 0 }],
        }),
      (err) => err instanceof ApiError && err.status === 409 && err.code === "IDEMPOTENCY_CONFLICT"
    );
    assert.equal(calls[1].init.headers["Content-Type"], "application/json");
  } finally {
    restore();
  }
});

test("importApprovedSyllabus returns committed result and listSyllabusImports surfaces API errors", async () => {
  let step = 0;
  const restore = withMockedGlobals(async () => {
    step += 1;
    if (step === 1) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({
          import_id: 14,
          parse_id: "draft-1",
          course_id: 7,
          client_request_id: "req-12345678",
          filename: "cs301.pdf",
          file_hash_sha256: "b".repeat(64),
          import_mode: "append",
          imported_topic_count: 2,
          skipped_topic_count: 1,
          topics: [{ id: 101, title: "Trees", order_index: 0 }],
          created_at: "2026-12-15T10:00:00Z",
        }),
      };
    }
    return {
      ok: false,
      status: 500,
      headers: { get: () => "application/json" },
      json: async () => ({ detail: "Database unavailable" }),
    };
  });

  try {
    const imported = await importApprovedSyllabus(7, {
      parse_id: "draft-1",
      client_request_id: "req-12345678",
      import_mode: "append",
      confirm_replace: false,
      topics: [{ title: "Trees", order_index: 0 }],
    });
    assert.equal(imported.import_id, 14);
    assert.equal(imported.imported_topic_count, 2);
    assert.equal(imported.skipped_topic_count, 1);

    await assert.rejects(
      () => listSyllabusImports(7),
      (err) =>
        err instanceof ApiError &&
        err.status === 500 &&
        err.message === "Database unavailable"
    );
  } finally {
    restore();
  }
});

test("apiRequest preserves existing auth 401 handling, validation arrays, and 204 responses", async () => {
  let unauthorizedCalls = 0;
  setUnauthorizedHandler(() => {
    unauthorizedCalls += 1;
  });

  const restore = withMockedGlobals(async (url) => {
    if (url.endsWith("/api/topics/9")) {
      return {
        ok: true,
        status: 204,
        headers: { get: () => "" },
      };
    }
    if (url.endsWith("/api/courses/7/topics")) {
      return {
        ok: false,
        status: 422,
        headers: { get: () => "application/json" },
        json: async () => ({
          detail: [{ msg: "Title required." }, { msg: "Week out of range." }],
        }),
      };
    }
    if (url.endsWith("/api/auth/login")) {
      return {
        ok: false,
        status: 401,
        headers: { get: () => "application/json" },
        json: async () => ({ detail: "Invalid email or password." }),
      };
    }
    return {
      ok: false,
      status: 401,
      headers: { get: () => "application/json" },
      json: async () => ({ detail: "Token expired." }),
    };
  });

  try {
    // 204 DELETE topic returns null cleanly
    const deleted = await apiRequest("/api/topics/9", { method: "DELETE" });
    assert.equal(deleted, null);

    // FastAPI 422 validation array formatting preserved
    await assert.rejects(
      () => apiRequest("/api/courses/7/topics", { method: "POST", body: {} }),
      (err) =>
        err instanceof ApiError &&
        err.status === 422 &&
        err.code === "VALIDATION_ERROR" &&
        err.message === "Title required. Week out of range."
    );

    // skipUnauthorizedHandler does not log out on login 401
    await assert.rejects(
      () =>
        apiRequest("/api/auth/login", {
          method: "POST",
          body: {},
          skipUnauthorizedHandler: true,
        }),
      (err) => err.status === 401 && err.message === "Invalid email or password."
    );
    assert.equal(unauthorizedCalls, 0);

    // Protected route 401 triggers unauthorizedHandler
    await assert.rejects(() => apiRequest("/api/courses/7"));
    assert.equal(unauthorizedCalls, 1);

    // Network rejection error produces helpful fallback description
    const describedNet = describeSyllabusApiError(
      new TypeError("Failed to fetch"),
      "Fallback error"
    );
    assert.equal(describedNet.code, null);
    assert.equal(describedNet.message, "Failed to fetch");
    assert.equal(describedNet.isOcrRequired, false);
  } finally {
    setUnauthorizedHandler(null);
    restore();
  }
});

test("describeSyllabusApiError formats OCR_REQUIRED, NO_TOPICS_EXTRACTED, and optional AI_UNAVAILABLE clearly", () => {
  const ocr = describeSyllabusApiError(
    new ApiError("Scanned PDF detected.", { status: 422, code: "OCR_REQUIRED" }),
    "Fallback"
  );
  assert.equal(ocr.code, "OCR_REQUIRED");
  assert.equal(ocr.isOcrRequired, true);
  assert.match(ocr.guidance, /text-based PDF/i);

  const noTopics = describeSyllabusApiError(
    new ApiError("No structured syllabus topics could be extracted from this PDF.", {
      status: 422,
      code: "NO_TOPICS_EXTRACTED",
    }),
    "Fallback"
  );
  assert.equal(noTopics.code, "NO_TOPICS_EXTRACTED");
  assert.equal(noTopics.isOcrRequired, false);
  assert.match(noTopics.guidance, /No structured syllabus headings/i);

  const aiUnavailable = describeSyllabusApiError(
    new ApiError("Gemini syllabus parsing is not configured on this server.", {
      status: 503,
      code: "AI_UNAVAILABLE",
    }),
    "Fallback"
  );
  assert.equal(aiUnavailable.code, "AI_UNAVAILABLE");
  assert.equal(aiUnavailable.isOcrRequired, false);
  assert.match(aiUnavailable.guidance, /Optional Gemini syllabus parsing/i);
  assert.match(aiUnavailable.guidance, /local parsing mode/i);
});

test("SyllabusUploadCard explains local PDF parsing without an API key and review before save", () => {
  const testDir = path.dirname(fileURLToPath(import.meta.url));
  const uploadCardPath = path.resolve(
    testDir,
    "../src/components/SyllabusUploadCard.jsx"
  );
  const source = fs.readFileSync(uploadCardPath, "utf8");

  assert.match(source, /without requiring an API key/i);
  assert.match(source, /review, edit, rename, add, or remove\s+topics/i);
  assert.match(source, /detecting units, chapters, and topics/i);
  assert.doesNotMatch(source, /\bGemini\b/);
});
