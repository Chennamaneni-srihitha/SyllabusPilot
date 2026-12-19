import assert from "node:assert/strict";
import test from "node:test";
import {
  describeSyllabusApiError,
  importApprovedSyllabus,
  listSyllabusImports,
  parseSyllabusPdf,
} from "../src/api/syllabus.js";
import {
  INITIAL_IMPORT_STATE,
  resolveImportAttempt,
  syllabusImportReducer,
} from "../src/utils/syllabusImportState.js";

function withMockedGlobals(fetchImpl) {
  const originalFetch = globalThis.fetch;
  const originalLocalStorage = globalThis.localStorage;

  globalThis.localStorage = {
    getItem: (key) => (key === "syllabuspilot_token" ? "jwt-workflow" : null),
    setItem: () => {},
    removeItem: () => {},
  };
  globalThis.fetch = fetchImpl;

  return () => {
    globalThis.fetch = originalFetch;
    globalThis.localStorage = originalLocalStorage;
  };
}

function makeIdGen() {
  let count = 0;
  return () => {
    count += 1;
    return `wf-req-id-${count}`;
  };
}

test("workflow: append import preserves review edits, handles duplicate warning, and refreshes history", async () => {
  const requestLog = [];
  let historyItems = [];

  const restore = withMockedGlobals(async (url, init) => {
    requestLog.push({ url, method: init?.method || "GET", body: init?.body });

    if (url.endsWith("/syllabus/imports")) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => historyItems,
      };
    }

    if (url.endsWith("/syllabus/parse")) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({
          parse_id: "draft-append-1",
          course_id: 12,
          filename: "cs101.pdf",
          file_hash_sha256: "a".repeat(64),
          page_count: 4,
          extraction_method: "pypdf+local",
          detected_course_name: "Intro to CS",
          extraction_warnings: ["Week 4 was inferred from schedule."],
          duplicate_warning: "This PDF was already imported on 2026-12-10.",
          expires_at: "2026-12-15T15:00:00Z",
          topics: [
            {
              unit_name: "Unit 1",
              chapter_name: "Ch 1",
              title: "Variables",
              subtopics: ["Types"],
              week_number: 1,
              page_reference: "p. 2",
              order_index: 0,
              confidence: "HIGH",
              uncertainty_note: null,
            },
            {
              unit_name: "Unit 1",
              chapter_name: "Ch 2",
              title: "Loops",
              subtopics: ["For", "While"],
              week_number: 2,
              page_reference: "p. 6",
              order_index: 1,
              confidence: "MEDIUM",
              uncertainty_note: "Check page range.",
            },
          ],
        }),
      };
    }

    if (url.endsWith("/syllabus/import")) {
      const parsedBody = JSON.parse(init.body);
      const record = {
        id: 21,
        course_id: 12,
        parse_id: parsedBody.parse_id,
        client_request_id: parsedBody.client_request_id,
        filename: "cs101.pdf",
        file_hash_sha256: "a".repeat(64),
        import_mode: parsedBody.import_mode,
        imported_topic_count: parsedBody.topics.length,
        skipped_topic_count: 0,
        created_at: "2026-12-15T13:05:00Z",
      };
      historyItems = [record];
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({
          ...record,
          import_id: record.id,
          topics: parsedBody.topics.map((t, i) => ({ id: i + 1, ...t })),
        }),
      };
    }

    throw new Error(`Unexpected URL: ${url}`);
  });

  const idGen = makeIdGen();
  try {
    let state = syllabusImportReducer(INITIAL_IMPORT_STATE, {
      type: "HISTORY_LOAD_START",
    });
    const initialHistory = await listSyllabusImports(12);
    state = syllabusImportReducer(state, {
      type: "HISTORY_LOAD_SUCCESS",
      items: initialHistory,
    });
    assert.equal(state.history.length, 0);

    // Select & parse PDF
    const fakePdf = new Blob(["%PDF-1.4 syllabus content"], {
      type: "application/pdf",
    });
    state = syllabusImportReducer(state, { type: "SELECT_FILE", file: fakePdf });
    state = syllabusImportReducer(state, { type: "PARSE_START" });
    const parseData = await parseSyllabusPdf(12, state.selectedFile);
    state = syllabusImportReducer(state, {
      type: "PARSE_SUCCESS",
      data: parseData,
      idGenerator: idGen,
    });
    assert.equal(
      state.parseDraft.duplicateWarning,
      "This PDF was already imported on 2026-12-10."
    );

    // Reorder topics, edit first, and verify preview-only fields are excluded on submit
    state = syllabusImportReducer(state, {
      type: "MOVE_TOPIC",
      index: 1,
      direction: "up",
    });
    state = syllabusImportReducer(state, {
      type: "UPDATE_TOPIC",
      localId: state.topics[0].localId,
      field: "title",
      value: "Iteration and Loops",
    });

    const attempt = resolveImportAttempt(state, {
      confirmReplace: false,
      idGenerator: idGen,
    });
    assert.equal(attempt.ok, true);
    state = syllabusImportReducer(state, {
      type: "IMPORT_START",
      clientRequestId: attempt.clientRequestId,
      signature: attempt.signature,
    });
    const importRes = await importApprovedSyllabus(12, attempt.payload);
    state = syllabusImportReducer(state, {
      type: "IMPORT_SUCCESS",
      result: importRes,
    });
    assert.equal(state.importResult.imported_topic_count, 2);

    const refreshedHistory = await listSyllabusImports(12);
    state = syllabusImportReducer(state, {
      type: "HISTORY_LOAD_SUCCESS",
      items: refreshedHistory,
    });
    assert.equal(state.history.length, 1);
    assert.equal(state.history[0].import_mode, "append");

    const importPost = requestLog.find((r) => r.url.endsWith("/syllabus/import"));
    const sent = JSON.parse(importPost.body);
    assert.equal(sent.confirm_replace, false);
    assert.deepEqual(
      sent.topics.map((t) => [t.title, t.order_index]),
      [
        ["Iteration and Loops", 0],
        ["Variables", 1],
      ]
    );
    assert.equal("confidence" in sent.topics[0], false);
  } finally {
    restore();
  }
});

test("workflow: replace mode requires modal confirmation, respects cancellation, and submits on confirm", async () => {
  let importCalls = 0;
  let lastSentBody = null;

  const restore = withMockedGlobals(async (url, init) => {
    if (url.endsWith("/syllabus/parse")) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({
          parse_id: "draft-replace-1",
          course_id: 9,
          filename: "new.pdf",
          file_hash_sha256: "c".repeat(64),
          page_count: 2,
          extraction_method: "pypdf",
          topics: [{ title: "Graphs", order_index: 0, confidence: "HIGH" }],
          extraction_warnings: [],
          expires_at: "2026-12-15T15:00:00Z",
        }),
      };
    }
    if (url.endsWith("/syllabus/import")) {
      importCalls += 1;
      lastSentBody = JSON.parse(init.body);
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({
          import_id: 33,
          parse_id: "draft-replace-1",
          course_id: 9,
          client_request_id: lastSentBody.client_request_id,
          filename: "new.pdf",
          file_hash_sha256: "c".repeat(64),
          import_mode: "replace",
          imported_topic_count: 1,
          skipped_topic_count: 0,
          topics: [{ id: 5, title: "Graphs", order_index: 0 }],
          created_at: "2026-12-15T13:10:00Z",
        }),
      };
    }
    throw new Error(`Unexpected URL: ${url}`);
  });

  const idGen = makeIdGen();
  try {
    let state = syllabusImportReducer(INITIAL_IMPORT_STATE, {
      type: "SELECT_FILE",
      file: new Blob(["%PDF-1.4 replace test"], { type: "application/pdf" }),
    });
    state = syllabusImportReducer(state, { type: "PARSE_START" });
    const parseData = await parseSyllabusPdf(9, state.selectedFile);
    state = syllabusImportReducer(state, {
      type: "PARSE_SUCCESS",
      data: parseData,
      idGenerator: idGen,
    });

    state = syllabusImportReducer(state, { type: "SET_IMPORT_MODE", mode: "replace" });
    state = syllabusImportReducer(state, { type: "OPEN_REPLACE_CONFIRM" });
    assert.equal(state.replaceModalOpen, true);

    // User cancels confirmation modal -> zero import calls made
    state = syllabusImportReducer(state, { type: "CLOSE_REPLACE_CONFIRM" });
    assert.equal(state.replaceModalOpen, false);
    assert.equal(importCalls, 0);

    // Re-open and confirm replace -> sends confirm_replace: true
    state = syllabusImportReducer(state, { type: "OPEN_REPLACE_CONFIRM" });
    const attempt = resolveImportAttempt(state, {
      confirmReplace: true,
      idGenerator: idGen,
    });
    assert.equal(attempt.ok, true);
    state = syllabusImportReducer(state, {
      type: "IMPORT_START",
      clientRequestId: attempt.clientRequestId,
      signature: attempt.signature,
    });
    const res = await importApprovedSyllabus(9, attempt.payload);
    state = syllabusImportReducer(state, { type: "IMPORT_SUCCESS", result: res });

    assert.equal(importCalls, 1);
    assert.equal(lastSentBody.import_mode, "replace");
    assert.equal(lastSentBody.confirm_replace, true);
    assert.equal(state.replaceModalOpen, false);
  } finally {
    restore();
  }
});

test("workflow: network failure retains same client_request_id for idempotent replay, while expired draft clears attempt", async () => {
  const sentIds = [];
  let attemptCount = 0;

  const restore = withMockedGlobals(async (url, init) => {
    if (url.endsWith("/syllabus/parse")) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({
          parse_id: "draft-retry-1",
          course_id: 5,
          filename: "retry.pdf",
          file_hash_sha256: "d".repeat(64),
          page_count: 1,
          extraction_method: "pypdf",
          topics: [{ title: "Hashing", order_index: 0, confidence: "HIGH" }],
          extraction_warnings: [],
          expires_at: "2026-12-15T15:00:00Z",
        }),
      };
    }

    if (url.endsWith("/syllabus/import")) {
      const body = JSON.parse(init.body);
      sentIds.push(body.client_request_id);
      attemptCount += 1;

      if (attemptCount === 1) {
        throw new TypeError("Network connection lost");
      }
      if (attemptCount === 2) {
        return {
          ok: true,
          status: 200,
          headers: { get: () => "application/json" },
          json: async () => ({
            import_id: 44,
            parse_id: "draft-retry-1",
            course_id: 5,
            client_request_id: body.client_request_id,
            filename: "retry.pdf",
            file_hash_sha256: "d".repeat(64),
            import_mode: "append",
            imported_topic_count: 1,
            skipped_topic_count: 0,
            topics: [{ id: 8, title: "Hashing", order_index: 0 }],
            created_at: "2026-12-15T13:12:00Z",
          }),
        };
      }
      return {
        ok: false,
        status: 410,
        headers: { get: () => "application/json" },
        json: async () => ({
          detail: {
            code: "PARSE_DRAFT_EXPIRED",
            message: "This parsed syllabus draft has expired.",
          },
        }),
      };
    }

    throw new Error(`Unexpected URL: ${url}`);
  });

  const idGen = makeIdGen();
  try {
    let state = syllabusImportReducer(INITIAL_IMPORT_STATE, {
      type: "SELECT_FILE",
      file: new Blob(["%PDF-1.4 retry test"], { type: "application/pdf" }),
    });
    state = syllabusImportReducer(state, { type: "PARSE_START" });
    const parseData = await parseSyllabusPdf(5, state.selectedFile);
    state = syllabusImportReducer(state, {
      type: "PARSE_SUCCESS",
      data: parseData,
      idGenerator: idGen,
    });

    // First import call drops due to network error
    const first = resolveImportAttempt(state, { idGenerator: idGen });
    state = syllabusImportReducer(state, {
      type: "IMPORT_START",
      clientRequestId: first.clientRequestId,
      signature: first.signature,
    });
    try {
      await importApprovedSyllabus(5, first.payload);
      assert.fail("Expected network rejection");
    } catch (err) {
      state = syllabusImportReducer(state, {
        type: "IMPORT_FAILURE",
        error: describeSyllabusApiError(err, "Import failed"),
      });
    }
    assert.ok(state.pendingAttempt);

    // Retry reuses the EXACT same client_request_id
    const retry = resolveImportAttempt(state, { idGenerator: idGen });
    assert.equal(retry.clientRequestId, first.clientRequestId);
    state = syllabusImportReducer(state, {
      type: "IMPORT_START",
      clientRequestId: retry.clientRequestId,
      signature: retry.signature,
    });
    const replayed = await importApprovedSyllabus(5, retry.payload);
    state = syllabusImportReducer(state, {
      type: "IMPORT_SUCCESS",
      result: replayed,
    });
    assert.deepEqual(sentIds, [first.clientRequestId, first.clientRequestId]);

    // Separate expired-draft check clears pendingAttempt
    state = syllabusImportReducer(state, { type: "RESET_WORKFLOW" });
    state = syllabusImportReducer(state, {
      type: "SELECT_FILE",
      file: new Blob(["%PDF-1.4 expired test"], { type: "application/pdf" }),
    });
    state = syllabusImportReducer(state, { type: "PARSE_START" });
    state = syllabusImportReducer(state, {
      type: "PARSE_SUCCESS",
      data: await parseSyllabusPdf(5, state.selectedFile),
      idGenerator: idGen,
    });
    const expAttempt = resolveImportAttempt(state, { idGenerator: idGen });
    state = syllabusImportReducer(state, {
      type: "IMPORT_START",
      clientRequestId: expAttempt.clientRequestId,
      signature: expAttempt.signature,
    });
    try {
      await importApprovedSyllabus(5, expAttempt.payload);
      assert.fail("Expected 410 PARSE_DRAFT_EXPIRED");
    } catch (err) {
      state = syllabusImportReducer(state, {
        type: "IMPORT_FAILURE",
        error: describeSyllabusApiError(err, "Import failed"),
      });
    }
    assert.equal(state.importError.code, "PARSE_DRAFT_EXPIRED");
    assert.equal(state.pendingAttempt, null);
  } finally {
    restore();
  }
});
