export const MAX_SYLLABUS_PDF_MB = 10;
export const MAX_IMPORT_TOPICS = 150;
export const MAX_SUBTOPICS_PER_TOPIC = 15;
export const MAX_SUBTOPIC_LENGTH = 120;

let fallbackIdCounter = 0;

export function createClientRequestId() {
  if (typeof globalThis.crypto?.randomUUID === "function") {
    return globalThis.crypto.randomUUID();
  }
  fallbackIdCounter += 1;
  const randomPart = Math.random().toString(36).slice(2, 12);
  return `req-${Date.now().toString(36)}-${fallbackIdCounter}-${randomPart}`;
}

export function collapseSpaces(value) {
  return String(value ?? "")
    .replace(/\s+/g, " ")
    .trim();
}

export function parseSubtopicsInput(rawText) {
  if (Array.isArray(rawText)) {
    return rawText.map((item) => collapseSpaces(item)).filter(Boolean);
  }
  return String(rawText ?? "")
    .split(/[\n,]+/)
    .map((item) => collapseSpaces(item))
    .filter(Boolean);
}

export function formatSubtopicsInput(subtopics) {
  if (!Array.isArray(subtopics) || subtopics.length === 0) return "";
  return subtopics.join(", ");
}

export function validateSelectedPdfFile(file, maxMb = MAX_SYLLABUS_PDF_MB) {
  if (!file) {
    return { valid: false, error: "Please select a PDF syllabus file." };
  }
  const name = String(file.name || "").trim();
  if (!name.toLowerCase().endsWith(".pdf")) {
    return { valid: false, error: "Only .pdf files are supported." };
  }
  if (typeof file.size === "number") {
    if (file.size === 0) {
      return { valid: false, error: "The selected PDF file is empty." };
    }
    if (file.size > maxMb * 1024 * 1024) {
      return {
        valid: false,
        error: `PDF exceeds the maximum allowed size of ${maxMb} MB.`,
      };
    }
  }
  return { valid: true, error: null };
}

export function normalizeDraftTopic(rawTopic, index = 0, idGenerator = createClientRequestId) {
  const weekRaw = rawTopic?.week_number;
  const subtopics = Array.isArray(rawTopic?.subtopics)
    ? rawTopic.subtopics.map((item) => collapseSpaces(item)).filter(Boolean)
    : [];
  return {
    localId: rawTopic?.localId || `topic-${index}-${idGenerator()}`,
    unit_name: rawTopic?.unit_name ?? "",
    chapter_name: rawTopic?.chapter_name ?? "",
    title: rawTopic?.title ?? "",
    subtopics,
    subtopicsText:
      typeof rawTopic?.subtopicsText === "string"
        ? rawTopic.subtopicsText
        : formatSubtopicsInput(subtopics),
    week_number: weekRaw === null || weekRaw === undefined ? "" : String(weekRaw),
    page_reference: rawTopic?.page_reference ?? "",
    confidence: rawTopic?.confidence ?? null,
    uncertainty_note: rawTopic?.uncertainty_note ?? null,
  };
}

export function createBlankDraftTopic(idGenerator = createClientRequestId) {
  return {
    localId: `topic-manual-${idGenerator()}`,
    unit_name: "",
    chapter_name: "",
    title: "",
    subtopics: [],
    subtopicsText: "",
    week_number: "",
    page_reference: "",
    confidence: null,
    uncertainty_note: null,
  };
}

export function updateTopicField(topics, localId, field, value) {
  return topics.map((topic) => {
    if (topic.localId !== localId) return topic;
    if (field === "subtopics") {
      const subtopics = parseSubtopicsInput(value);
      return {
        ...topic,
        subtopics,
        subtopicsText: Array.isArray(value) ? formatSubtopicsInput(subtopics) : String(value ?? ""),
      };
    }
    if (field === "subtopicsText") {
      const subtopicsText = String(value ?? "");
      return {
        ...topic,
        subtopicsText,
        subtopics: parseSubtopicsInput(subtopicsText),
      };
    }
    return { ...topic, [field]: value };
  });
}

export function addTopicToDraft(topics, newTopic) {
  if (topics.length >= MAX_IMPORT_TOPICS) {
    return topics;
  }
  return [...topics, newTopic];
}

export function deleteTopicFromDraft(topics, localId) {
  return topics.filter((topic) => topic.localId !== localId);
}

export function reorderTopicByIndex(topics, fromIndex, toIndex) {
  if (
    fromIndex < 0 ||
    fromIndex >= topics.length ||
    toIndex < 0 ||
    toIndex >= topics.length ||
    fromIndex === toIndex
  ) {
    return topics;
  }
  const next = [...topics];
  const [moved] = next.splice(fromIndex, 1);
  next.splice(toIndex, 0, moved);
  return next;
}

export function moveTopicInDraft(topics, index, direction) {
  const targetIndex = direction === "up" ? index - 1 : index + 1;
  return reorderTopicByIndex(topics, index, targetIndex);
}

function parseOptionalWeek(rawWeek) {
  if (rawWeek === null || rawWeek === undefined) {
    return { valid: true, value: null };
  }
  const trimmed = String(rawWeek).trim();
  if (!trimmed) {
    return { valid: true, value: null };
  }
  if (!/^-?\d+$/.test(trimmed)) {
    return { valid: false, value: null };
  }
  const num = Number(trimmed);
  if (!Number.isInteger(num) || num < 1 || num > 52) {
    return { valid: false, value: null };
  }
  return { valid: true, value: num };
}

export function validateReviewedTopics(topics) {
  const errors = [];
  const fieldErrorsById = {};

  if (!Array.isArray(topics) || topics.length === 0) {
    errors.push("Add or keep at least one topic before importing.");
    return { valid: false, errors, fieldErrorsById };
  }

  if (topics.length > MAX_IMPORT_TOPICS) {
    errors.push(`Cannot import more than ${MAX_IMPORT_TOPICS} topics at once.`);
  }

  const seenKeys = new Set();

  topics.forEach((topic, idx) => {
    const rowErrors = {};
    const label = `Topic #${idx + 1}`;
    const title = collapseSpaces(topic.title);
    const unit = collapseSpaces(topic.unit_name);
    const chapter = collapseSpaces(topic.chapter_name);
    const pageRef = collapseSpaces(topic.page_reference);
    const subtopics = parseSubtopicsInput(
      typeof topic.subtopicsText === "string"
        ? topic.subtopicsText
        : topic.subtopics
    );

    if (!title) {
      rowErrors.title = "Title is required.";
      errors.push(`${label}: title cannot be empty.`);
    } else if (title.length > 200) {
      rowErrors.title = "Title must be 200 characters or fewer.";
      errors.push(`${label}: title exceeds 200 characters.`);
    }

    if (unit.length > 160) {
      rowErrors.unit_name = "Unit name must be 160 characters or fewer.";
      errors.push(`${label}: unit name exceeds 160 characters.`);
    }

    if (chapter.length > 160) {
      rowErrors.chapter_name = "Chapter name must be 160 characters or fewer.";
      errors.push(`${label}: chapter name exceeds 160 characters.`);
    }

    if (pageRef.length > 40) {
      rowErrors.page_reference = "Page reference must be 40 characters or fewer.";
      errors.push(`${label}: page reference exceeds 40 characters.`);
    }

    const weekCheck = parseOptionalWeek(topic.week_number);
    if (!weekCheck.valid) {
      rowErrors.week_number = "Week must be an integer between 1 and 52.";
      errors.push(`${label}: week number must be between 1 and 52.`);
    }

    if (subtopics.length > MAX_SUBTOPICS_PER_TOPIC) {
      rowErrors.subtopics = `At most ${MAX_SUBTOPICS_PER_TOPIC} subtopics allowed.`;
      errors.push(`${label}: at most ${MAX_SUBTOPICS_PER_TOPIC} subtopics allowed.`);
    } else if (subtopics.some((s) => s.length > MAX_SUBTOPIC_LENGTH)) {
      rowErrors.subtopics = `Each subtopic must be ${MAX_SUBTOPIC_LENGTH} characters or fewer.`;
      errors.push(
        `${label}: each subtopic must be ${MAX_SUBTOPIC_LENGTH} characters or fewer.`
      );
    }

    if (title) {
      const dedupKey = `${unit.toLowerCase()}||${chapter.toLowerCase()}||${title.toLowerCase()}`;
      if (seenKeys.has(dedupKey)) {
        rowErrors.title = "Duplicate topic in this list.";
        errors.push(`${label} ("${title}") duplicates another topic in the list.`);
      } else {
        seenKeys.add(dedupKey);
      }
    }

    if (Object.keys(rowErrors).length > 0) {
      fieldErrorsById[topic.localId] = rowErrors;
    }
  });

  return {
    valid: errors.length === 0,
    errors,
    fieldErrorsById,
  };
}

/**
 * Serialize reviewed topics into the backend's ApprovedTopicItem[] contract,
 * preserving student ordering with dense 0..N-1 order_index and stripping
 * preview-only fields such as confidence and uncertainty_note.
 */
export function buildApprovedTopicsPayload(topics) {
  return topics.map((topic, index) => {
    const unitName = collapseSpaces(topic.unit_name) || null;
    const chapterName = collapseSpaces(topic.chapter_name) || null;
    const title = collapseSpaces(topic.title);
    const subtopics = parseSubtopicsInput(
      typeof topic.subtopicsText === "string"
        ? topic.subtopicsText
        : topic.subtopics
    );
    const pageReference = collapseSpaces(topic.page_reference) || null;
    const weekCheck = parseOptionalWeek(topic.week_number);

    return {
      unit_name: unitName,
      chapter_name: chapterName,
      title,
      subtopics,
      week_number: weekCheck.valid ? weekCheck.value : null,
      page_reference: pageReference,
      order_index: index,
    };
  });
}

export function computeAttemptSignature({ parseId, importMode, topics }) {
  return JSON.stringify({
    parse_id: parseId,
    import_mode: importMode,
    topics: buildApprovedTopicsPayload(topics),
  });
}

export function buildImportRequestPayload({
  parseId,
  clientRequestId,
  importMode,
  confirmReplace = false,
  topics,
}) {
  return {
    parse_id: parseId,
    client_request_id: clientRequestId,
    import_mode: importMode,
    confirm_replace: importMode === "replace" ? Boolean(confirmReplace) : false,
    topics: buildApprovedTopicsPayload(topics),
  };
}

const TERMINAL_ATTEMPT_ERROR_CODES = new Set([
  "IDEMPOTENCY_CONFLICT",
  "PARSE_DRAFT_EXPIRED",
  "PARSE_DRAFT_ALREADY_CONSUMED",
  "PARSE_DRAFT_NOT_FOUND",
]);

export function resolveImportAttempt(
  state,
  { confirmReplace = false, idGenerator = createClientRequestId } = {}
) {
  if (state.isParsing || state.isImporting) {
    return {
      ok: false,
      reason: "REQUEST_IN_FLIGHT",
      validationErrors: [],
      fieldErrorsById: {},
    };
  }
  if (!state.parseDraft || state.importResult) {
    return {
      ok: false,
      reason: "NO_ACTIVE_DRAFT",
      validationErrors: [],
      fieldErrorsById: {},
    };
  }
  if (state.idempotencyConflict) {
    return {
      ok: false,
      reason: "IDEMPOTENCY_CONFLICT_REVIEW_REQUIRED",
      validationErrors: [],
      fieldErrorsById: {},
    };
  }
  if (state.importMode === "replace" && !confirmReplace) {
    return {
      ok: false,
      reason: "CONFIRM_REPLACE_REQUIRED",
      validationErrors: [],
      fieldErrorsById: {},
    };
  }

  const validation = validateReviewedTopics(state.topics);
  if (!validation.valid) {
    return {
      ok: false,
      reason: "VALIDATION_FAILED",
      validationErrors: validation.errors,
      fieldErrorsById: validation.fieldErrorsById,
    };
  }

  const signature = computeAttemptSignature({
    parseId: state.parseDraft.parseId,
    importMode: state.importMode,
    topics: state.topics,
  });

  // Only reuse the pending clientRequestId when retrying the exact same payload.
  const canReusePending =
    state.pendingAttempt &&
    state.pendingAttempt.signature === signature;

  const clientRequestId = canReusePending
    ? state.pendingAttempt.clientRequestId
    : idGenerator();

  const payload = buildImportRequestPayload({
    parseId: state.parseDraft.parseId,
    clientRequestId,
    importMode: state.importMode,
    confirmReplace,
    topics: state.topics,
  });

  return {
    ok: true,
    clientRequestId,
    signature,
    payload,
  };
}

export const INITIAL_IMPORT_STATE = {
  selectedFile: null,
  isParsing: false,
  parseError: null,
  parseDraft: null,
  topics: [],
  importMode: "append",
  replaceModalOpen: false,
  isImporting: false,
  importError: null,
  validationErrors: [],
  fieldErrorsById: {},
  pendingAttempt: null,
  idempotencyConflict: false,
  importResult: null,
  history: [],
  historyLoading: false,
  historyError: null,
};

function clearAttemptIfPayloadChanged(state, nextTopics, nextMode) {
  if (!state.parseDraft || !state.pendingAttempt) {
    return state.pendingAttempt;
  }
  const nextSignature = computeAttemptSignature({
    parseId: state.parseDraft.parseId,
    importMode: nextMode,
    topics: nextTopics,
  });
  return nextSignature === state.pendingAttempt.signature
    ? state.pendingAttempt
    : null;
}

export function syllabusImportReducer(state, action) {
  switch (action.type) {
    case "SELECT_FILE": {
      if (state.isParsing || state.isImporting) return state;
      return {
        ...state,
        selectedFile: action.file ?? null,
        parseError: null,
      };
    }

    case "SET_PARSE_ERROR": {
      if (state.isParsing || state.isImporting) return state;
      return {
        ...state,
        parseError: action.error,
      };
    }

    case "PARSE_START": {
      if (state.isParsing || state.isImporting || !state.selectedFile) {
        return state;
      }
      return {
        ...state,
        isParsing: true,
        parseError: null,
        parseDraft: null,
        topics: [],
        importMode: "append",
        importError: null,
        validationErrors: [],
        fieldErrorsById: {},
        replaceModalOpen: false,
        pendingAttempt: null,
        idempotencyConflict: false,
        importResult: null,
      };
    }

    case "PARSE_SUCCESS": {
      const payload = action.data;
      const topics = (payload.topics || []).map((topic, index) =>
        normalizeDraftTopic(topic, index, action.idGenerator || createClientRequestId)
      );
      return {
        ...state,
        isParsing: false,
        parseError: null,
        parseDraft: {
          parseId: payload.parse_id,
          courseId: payload.course_id,
          filename: payload.filename,
          fileHashSha256: payload.file_hash_sha256,
          pageCount: payload.page_count,
          extractionMethod: payload.extraction_method,
          detectedCourseName: payload.detected_course_name ?? null,
          extractionWarnings: payload.extraction_warnings || [],
          duplicateWarning: payload.duplicate_warning ?? null,
          expiresAt: payload.expires_at,
        },
        topics,
        importMode: "append",
        replaceModalOpen: false,
        importError: null,
        validationErrors: [],
        fieldErrorsById: {},
        pendingAttempt: null,
        idempotencyConflict: false,
        importResult: null,
      };
    }

    case "PARSE_FAILURE": {
      return {
        ...state,
        isParsing: false,
        parseError: action.error,
      };
    }

    case "UPDATE_TOPIC": {
      if (state.isParsing || state.isImporting || !state.parseDraft || state.importResult) {
        return state;
      }
      const topics = updateTopicField(
        state.topics,
        action.localId,
        action.field,
        action.value
      );
      return {
        ...state,
        topics,
        validationErrors: [],
        fieldErrorsById: {},
        importError: null,
        idempotencyConflict: false,
        pendingAttempt: clearAttemptIfPayloadChanged(state, topics, state.importMode),
      };
    }

    case "ADD_TOPIC": {
      if (state.isParsing || state.isImporting || !state.parseDraft || state.importResult) {
        return state;
      }
      const nextTopic =
        action.topic ||
        createBlankDraftTopic(action.idGenerator || createClientRequestId);
      const topics = addTopicToDraft(state.topics, nextTopic);
      return {
        ...state,
        topics,
        validationErrors: [],
        fieldErrorsById: {},
        importError: null,
        idempotencyConflict: false,
        pendingAttempt: clearAttemptIfPayloadChanged(state, topics, state.importMode),
      };
    }

    case "DELETE_TOPIC": {
      if (state.isParsing || state.isImporting || !state.parseDraft || state.importResult) {
        return state;
      }
      const topics = deleteTopicFromDraft(state.topics, action.localId);
      return {
        ...state,
        topics,
        validationErrors: [],
        fieldErrorsById: {},
        importError: null,
        idempotencyConflict: false,
        pendingAttempt: clearAttemptIfPayloadChanged(state, topics, state.importMode),
      };
    }

    case "MOVE_TOPIC": {
      if (state.isParsing || state.isImporting || !state.parseDraft || state.importResult) {
        return state;
      }
      const topics = moveTopicInDraft(state.topics, action.index, action.direction);
      return {
        ...state,
        topics,
        validationErrors: [],
        fieldErrorsById: {},
        importError: null,
        idempotencyConflict: false,
        pendingAttempt: clearAttemptIfPayloadChanged(state, topics, state.importMode),
      };
    }

    case "SET_IMPORT_MODE": {
      if (state.isParsing || state.isImporting || !state.parseDraft || state.importResult) {
        return state;
      }
      const importMode = action.mode === "replace" ? "replace" : "append";
      return {
        ...state,
        importMode,
        replaceModalOpen: false,
        importError: null,
        idempotencyConflict: false,
        pendingAttempt: clearAttemptIfPayloadChanged(state, state.topics, importMode),
      };
    }

    case "OPEN_REPLACE_CONFIRM": {
      if (
        state.isParsing ||
        state.isImporting ||
        !state.parseDraft ||
        state.importResult ||
        state.importMode !== "replace"
      ) {
        return state;
      }
      return {
        ...state,
        replaceModalOpen: true,
      };
    }

    case "CLOSE_REPLACE_CONFIRM": {
      if (state.isImporting) return state;
      return {
        ...state,
        replaceModalOpen: false,
      };
    }

    case "SET_VALIDATION_ERRORS": {
      return {
        ...state,
        validationErrors: action.errors || [],
        fieldErrorsById: action.fieldErrorsById || {},
      };
    }

    case "IMPORT_START": {
      if (
        state.isParsing ||
        state.isImporting ||
        !state.parseDraft ||
        state.importResult ||
        state.idempotencyConflict
      ) {
        return state;
      }
      return {
        ...state,
        isImporting: true,
        replaceModalOpen: false,
        importError: null,
        validationErrors: [],
        fieldErrorsById: {},
        idempotencyConflict: false,
        pendingAttempt: {
          clientRequestId: action.clientRequestId,
          signature: action.signature,
        },
      };
    }

    case "IMPORT_SUCCESS": {
      return {
        ...state,
        isImporting: false,
        replaceModalOpen: false,
        importError: null,
        validationErrors: [],
        fieldErrorsById: {},
        pendingAttempt: null,
        idempotencyConflict: false,
        importResult: action.result,
      };
    }

    case "IMPORT_FAILURE": {
      const errorCode = action.error?.code || null;
      const isConflict = errorCode === "IDEMPOTENCY_CONFLICT";
      const clearPending = TERMINAL_ATTEMPT_ERROR_CODES.has(errorCode);
      return {
        ...state,
        isImporting: false,
        replaceModalOpen: false,
        importError: action.error,
        idempotencyConflict: isConflict,
        pendingAttempt: clearPending ? null : state.pendingAttempt,
      };
    }

    case "HISTORY_LOAD_START": {
      return {
        ...state,
        historyLoading: true,
        historyError: null,
      };
    }

    case "HISTORY_LOAD_SUCCESS": {
      return {
        ...state,
        historyLoading: false,
        historyError: null,
        history: Array.isArray(action.items) ? action.items : [],
      };
    }

    case "HISTORY_LOAD_FAILURE": {
      return {
        ...state,
        historyLoading: false,
        historyError: action.error,
      };
    }

    case "RESET_WORKFLOW": {
      return {
        ...INITIAL_IMPORT_STATE,
        history: state.history,
      };
    }

    default:
      return state;
  }
}
