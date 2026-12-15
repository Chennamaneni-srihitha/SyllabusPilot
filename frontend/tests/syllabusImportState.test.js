import assert from "node:assert/strict";
import test from "node:test";
import {
  INITIAL_IMPORT_STATE,
  addTopicToDraft,
  buildApprovedTopicsPayload,
  buildImportRequestPayload,
  createBlankDraftTopic,
  deleteTopicFromDraft,
  formatSubtopicsInput,
  moveTopicInDraft,
  parseSubtopicsInput,
  resolveImportAttempt,
  syllabusImportReducer,
  updateTopicField,
  validateReviewedTopics,
  validateSelectedPdfFile,
} from "../src/utils/syllabusImportState.js";

function makeDeterministicIdGen(prefix = "id") {
  let n = 0;
  return () => {
    n += 1;
    return `${prefix}-${n}`;
  };
}

function makeParsedState() {
  const withFile = syllabusImportReducer(INITIAL_IMPORT_STATE, {
    type: "SELECT_FILE",
    file: { name: "cs301.pdf", size: 2048 },
  });
  const parsing = syllabusImportReducer(withFile, { type: "PARSE_START" });
  return syllabusImportReducer(parsing, {
    type: "PARSE_SUCCESS",
    idGenerator: makeDeterministicIdGen("t"),
    data: {
      parse_id: "draft-uuid-1",
      course_id: 42,
      filename: "cs301.pdf",
      file_hash_sha256: "a".repeat(64),
      page_count: 5,
      extraction_method: "pypdf",
      detected_course_name: "Algorithms",
      extraction_warnings: ["Sample warning"],
      duplicate_warning: "Previously imported on 2026-12-10.",
      expires_at: "2026-12-15T10:00:00Z",
      topics: [
        {
          unit_name: "Unit 1",
          chapter_name: "Ch 1",
          title: "Asymptotic Analysis",
          subtopics: ["Big-O", "Theta"],
          week_number: 1,
          page_reference: "pp. 1-4",
          order_index: 0,
          confidence: "HIGH",
          uncertainty_note: null,
        },
        {
          unit_name: "Unit 2",
          chapter_name: "Ch 2",
          title: "Binary Search Trees",
          subtopics: ["Traversal"],
          week_number: 2,
          page_reference: "pp. 5-9",
          order_index: 1,
          confidence: "LOW",
          uncertainty_note: "Week inferred from table.",
        },
      ],
    },
  });
}

test("validateSelectedPdfFile checks presence, extension, empty file, and size limit", () => {
  assert.equal(validateSelectedPdfFile(null).valid, false);
  assert.equal(validateSelectedPdfFile({ name: "notes.docx", size: 100 }).valid, false);
  assert.equal(validateSelectedPdfFile({ name: "empty.pdf", size: 0 }).valid, false);
  assert.equal(
    validateSelectedPdfFile({ name: "huge.pdf", size: 11 * 1024 * 1024 }, 10).valid,
    false
  );
  assert.equal(validateSelectedPdfFile({ name: "SYLLABUS.PDF", size: 1024 }, 10).valid, true);
});

test("topic edit, add, delete, and reorder helpers preserve student order and strip preview fields", () => {
  const idGen = makeDeterministicIdGen("edit");
  let state = makeParsedState();
  assert.equal(state.topics.length, 2);
  assert.equal(state.parseDraft.duplicateWarning, "Previously imported on 2026-12-10.");

  // Move second topic above first topic
  state = syllabusImportReducer(state, {
    type: "MOVE_TOPIC",
    index: 1,
    direction: "up",
  });
  assert.deepEqual(
    state.topics.map((t) => t.title),
    ["Binary Search Trees", "Asymptotic Analysis"]
  );

  // Edit title and subtopics on first topic
  const firstId = state.topics[0].localId;
  state = syllabusImportReducer(state, {
    type: "UPDATE_TOPIC",
    localId: firstId,
    field: "title",
    value: "  Balanced   Search Trees ",
  });
  state = syllabusImportReducer(state, {
    type: "UPDATE_TOPIC",
    localId: firstId,
    field: "subtopicsText",
    value: "AVL Trees, ",
  });
  assert.equal(state.topics[0].subtopicsText, "AVL Trees, ");
  state = syllabusImportReducer(state, {
    type: "UPDATE_TOPIC",
    localId: firstId,
    field: "subtopicsText",
    value: "AVL Trees, Red-Black Trees\nSplay Trees",
  });

  // Add a manual topic and delete the second parsed topic
  const manual = createBlankDraftTopic(idGen);
  state = syllabusImportReducer(state, { type: "ADD_TOPIC", topic: manual });
  state = syllabusImportReducer(state, {
    type: "UPDATE_TOPIC",
    localId: manual.localId,
    field: "title",
    value: "Dynamic Programming",
  });
  state = syllabusImportReducer(state, {
    type: "DELETE_TOPIC",
    localId: state.topics[1].localId,
  });

  // Standalone helper checks
  const helperAdded = addTopicToDraft(state.topics, createBlankDraftTopic(idGen));
  assert.equal(helperAdded.length, 3);
  assert.equal(deleteTopicFromDraft(helperAdded, helperAdded[2].localId).length, 2);
  assert.deepEqual(
    moveTopicInDraft(state.topics, 0, "down").map((t) => t.title),
    ["Dynamic Programming", "  Balanced   Search Trees "]
  );
  assert.equal(formatSubtopicsInput(["A", "B"]), "A, B");
  assert.deepEqual(parseSubtopicsInput("A, B\n C "), ["A", "B", "C"]);
  const updatedStandalone = updateTopicField(state.topics, manual.localId, "week_number", "5");
  assert.equal(updatedStandalone[1].week_number, "5");

  const payloadTopics = buildApprovedTopicsPayload(updatedStandalone);
  assert.deepEqual(payloadTopics, [
    {
      unit_name: "Unit 2",
      chapter_name: "Ch 2",
      title: "Balanced Search Trees",
      subtopics: ["AVL Trees", "Red-Black Trees", "Splay Trees"],
      week_number: 2,
      page_reference: "pp. 5-9",
      order_index: 0,
    },
    {
      unit_name: null,
      chapter_name: null,
      title: "Dynamic Programming",
      subtopics: [],
      week_number: 5,
      page_reference: null,
      order_index: 1,
    },
  ]);
  assert.equal("confidence" in payloadTopics[0], false);
  assert.equal("uncertainty_note" in payloadTopics[0], false);
  assert.equal("localId" in payloadTopics[0], false);
});

test("validateReviewedTopics enforces required titles, week bounds, subtopic caps, and duplicates", () => {
  const emptyCheck = validateReviewedTopics([]);
  assert.equal(emptyCheck.valid, false);

  const badTopics = [
    {
      localId: "a",
      unit_name: "U1",
      chapter_name: "C1",
      title: "   ",
      week_number: "99",
      subtopics: [],
      page_reference: "",
    },
    {
      localId: "b",
      unit_name: "U1",
      chapter_name: "C1",
      title: "Graphs",
      week_number: "3.5",
      subtopics: Array.from({ length: 16 }, (_, i) => `Sub ${i}`),
      page_reference: "",
    },
    {
      localId: "c",
      unit_name: " u1 ",
      chapter_name: "c1",
      title: "graphs",
      week_number: "4",
      subtopics: [],
      page_reference: "",
    },
  ];
  const res = validateReviewedTopics(badTopics);
  assert.equal(res.valid, false);
  assert.ok(res.fieldErrorsById.a.title);
  assert.ok(res.fieldErrorsById.a.week_number);
  assert.ok(res.fieldErrorsById.b.week_number);
  assert.ok(res.fieldErrorsById.b.subtopics);
  assert.ok(res.fieldErrorsById.c.title);
});

test("stable client_request_id reuses ID on identical retry, rotates on payload edit, and clears on success or conflict", () => {
  const idGen = makeDeterministicIdGen("req");
  let state = makeParsedState();

  // Attempt 1 -> fails with network/503 error
  const attempt1 = resolveImportAttempt(state, { idGenerator: idGen });
  assert.equal(attempt1.ok, true);
  assert.equal(attempt1.clientRequestId, "req-1");
  state = syllabusImportReducer(state, {
    type: "IMPORT_START",
    clientRequestId: attempt1.clientRequestId,
    signature: attempt1.signature,
  });
  state = syllabusImportReducer(state, {
    type: "IMPORT_FAILURE",
    error: { code: "AI_UNAVAILABLE", status: 503, message: "Temporary failure" },
  });
  assert.equal(state.pendingAttempt.clientRequestId, "req-1");

  // Retry exact same payload -> MUST reuse "req-1"
  const retrySame = resolveImportAttempt(state, { idGenerator: idGen });
  assert.equal(retrySame.ok, true);
  assert.equal(retrySame.clientRequestId, "req-1");

  // Editing any topic clears pending attempt and generates a NEW client_request_id ("req-2")
  state = syllabusImportReducer(state, {
    type: "UPDATE_TOPIC",
    localId: state.topics[0].localId,
    field: "title",
    value: "Asymptotic Bounds",
  });
  assert.equal(state.pendingAttempt, null);

  const attemptEdited = resolveImportAttempt(state, { idGenerator: idGen });
  assert.equal(attemptEdited.ok, true);
  assert.equal(attemptEdited.clientRequestId, "req-2");

  // IDEMPOTENCY_CONFLICT clears pendingAttempt and blocks blind unchanged retries
  state = syllabusImportReducer(state, {
    type: "IMPORT_START",
    clientRequestId: attemptEdited.clientRequestId,
    signature: attemptEdited.signature,
  });
  state = syllabusImportReducer(state, {
    type: "IMPORT_FAILURE",
    error: { code: "IDEMPOTENCY_CONFLICT", status: 409, message: "Conflict" },
  });
  assert.equal(state.idempotencyConflict, true);
  assert.equal(state.pendingAttempt, null);

  const blindRetryBlocked = resolveImportAttempt(state, { idGenerator: idGen });
  assert.equal(blindRetryBlocked.ok, false);
  assert.equal(blindRetryBlocked.reason, "IDEMPOTENCY_CONFLICT_REVIEW_REQUIRED");
  assert.equal(
    syllabusImportReducer(state, {
      type: "IMPORT_START",
      clientRequestId: "should-not-start",
      signature: "any",
    }),
    state
  );

  // Changing importMode (or editing a topic) clears idempotencyConflict and allows a fresh ID
  state = syllabusImportReducer(state, { type: "SET_IMPORT_MODE", mode: "replace" });
  assert.equal(state.idempotencyConflict, false);

  const afterConflictModeChange = resolveImportAttempt(state, {
    confirmReplace: true,
    idGenerator: idGen,
  });
  assert.equal(afterConflictModeChange.ok, true);
  assert.equal(afterConflictModeChange.clientRequestId, "req-3");

  // Also confirm terminal draft errors (e.g. PARSE_DRAFT_EXPIRED) clear pendingAttempt
  state = syllabusImportReducer(state, {
    type: "IMPORT_START",
    clientRequestId: afterConflictModeChange.clientRequestId,
    signature: afterConflictModeChange.signature,
  });
  state = syllabusImportReducer(state, {
    type: "IMPORT_FAILURE",
    error: { code: "PARSE_DRAFT_EXPIRED", status: 410, message: "Expired" },
  });
  assert.equal(state.pendingAttempt, null);
  assert.equal(state.idempotencyConflict, false);

  // New attempt after non-conflict failure uses next fresh ID ("req-4")
  const freshAfterExpiry = resolveImportAttempt(state, {
    confirmReplace: true,
    idGenerator: idGen,
  });
  assert.equal(freshAfterExpiry.ok, true);
  assert.equal(freshAfterExpiry.clientRequestId, "req-4");

  // Successful import clears pendingAttempt and marks draft consumed in UI
  state = syllabusImportReducer(state, {
    type: "IMPORT_START",
    clientRequestId: freshAfterExpiry.clientRequestId,
    signature: freshAfterExpiry.signature,
  });
  state = syllabusImportReducer(state, {
    type: "IMPORT_SUCCESS",
    result: { import_id: 99, imported_topic_count: 2 },
  });
  assert.equal(state.pendingAttempt, null);
  assert.equal(state.importResult.import_id, 99);

  // Consumed draft cannot be edited or re-submitted without a new parse
  const blockedRetry = resolveImportAttempt(state, { idGenerator: idGen });
  assert.equal(blockedRetry.ok, false);
  assert.equal(blockedRetry.reason, "NO_ACTIVE_DRAFT");
});

test("reducer blocks duplicate submissions, invalid transitions, and unconfirmed replace imports", () => {
  const idGen = makeDeterministicIdGen("lock");

  // Cannot start parse without a file
  assert.equal(
    syllabusImportReducer(INITIAL_IMPORT_STATE, { type: "PARSE_START" }),
    INITIAL_IMPORT_STATE
  );

  // While parsing is in flight, file selection and duplicate PARSE_START are ignored
  let state = syllabusImportReducer(INITIAL_IMPORT_STATE, {
    type: "SELECT_FILE",
    file: { name: "a.pdf", size: 500 },
  });
  state = syllabusImportReducer(state, { type: "PARSE_START" });
  assert.equal(
    syllabusImportReducer(state, {
      type: "SELECT_FILE",
      file: { name: "b.pdf", size: 500 },
    }),
    state
  );
  assert.equal(resolveImportAttempt(state).reason, "REQUEST_IN_FLIGHT");

  // Replace mode requires explicit confirmReplace=true
  state = makeParsedState();
  state = syllabusImportReducer(state, { type: "SET_IMPORT_MODE", mode: "replace" });
  assert.equal(
    resolveImportAttempt(state, { confirmReplace: false, idGenerator: idGen }).reason,
    "CONFIRM_REPLACE_REQUIRED"
  );

  state = syllabusImportReducer(state, { type: "OPEN_REPLACE_CONFIRM" });
  assert.equal(state.replaceModalOpen, true);

  const confirmedAttempt = resolveImportAttempt(state, {
    confirmReplace: true,
    idGenerator: idGen,
  });
  assert.equal(confirmedAttempt.ok, true);
  assert.equal(confirmedAttempt.payload.confirm_replace, true);

  // In-flight import blocks edits, modal close, and duplicate IMPORT_START
  const importing = syllabusImportReducer(state, {
    type: "IMPORT_START",
    clientRequestId: confirmedAttempt.clientRequestId,
    signature: confirmedAttempt.signature,
  });
  assert.equal(importing.isImporting, true);
  assert.equal(importing.replaceModalOpen, false);
  assert.equal(resolveImportAttempt(importing, { confirmReplace: true }).reason, "REQUEST_IN_FLIGHT");
  assert.equal(
    syllabusImportReducer(importing, {
      type: "UPDATE_TOPIC",
      localId: importing.topics[0].localId,
      field: "title",
      value: "Should Ignore",
    }),
    importing
  );

  // Standalone buildImportRequestPayload keeps confirm_replace false in append mode
  const appendPayload = buildImportRequestPayload({
    parseId: "p1",
    clientRequestId: "req-append-1",
    importMode: "append",
    confirmReplace: true,
    topics: state.topics,
  });
  assert.equal(appendPayload.confirm_replace, false);
});

test("PARSE_START clears stale draft, validation errors, import results, and pending attempt", () => {
  let state = makeParsedState();
  state = syllabusImportReducer(state, {
    type: "SET_VALIDATION_ERRORS",
    errors: ["Topic #1: title cannot be empty."],
    fieldErrorsById: { x: { title: "Required" } },
  });
  const attempt = resolveImportAttempt(state, {
    idGenerator: makeDeterministicIdGen("r"),
  });
  state = syllabusImportReducer(state, {
    type: "IMPORT_START",
    clientRequestId: attempt.clientRequestId,
    signature: attempt.signature,
  });
  state = syllabusImportReducer(state, {
    type: "IMPORT_SUCCESS",
    result: { import_id: 55, imported_topic_count: 2 },
  });

  state = syllabusImportReducer(state, {
    type: "SELECT_FILE",
    file: { name: "next.pdf", size: 2048 },
  });
  state = syllabusImportReducer(state, { type: "PARSE_START" });

  assert.equal(state.isParsing, true);
  assert.equal(state.parseDraft, null);
  assert.deepEqual(state.topics, []);
  assert.deepEqual(state.validationErrors, []);
  assert.deepEqual(state.fieldErrorsById, {});
  assert.equal(state.importResult, null);
  assert.equal(state.importError, null);
  assert.equal(state.pendingAttempt, null);
  assert.equal(state.idempotencyConflict, false);

  state = syllabusImportReducer(state, {
    type: "PARSE_FAILURE",
    error: { code: "OCR_REQUIRED", status: 422, message: "Scanned PDF" },
  });
  assert.equal(state.isParsing, false);
  assert.equal(state.parseDraft, null);
  assert.equal(state.importResult, null);
});
