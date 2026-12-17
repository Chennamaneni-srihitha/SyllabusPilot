import { ApiError, apiRequest, buildWebSocketUrl } from "./client.js";

export const ROOM_MEMBER_STATUSES = Object.freeze(["STUDYING", "BREAK", "AWAY"]);
export const ROOM_TIMER_ACTIONS = Object.freeze([
  "start",
  "pause",
  "resume",
  "reset",
  "complete",
  "configure",
]);

function normalizeRoomId(roomId) {
  const parsed = Number(roomId);
  if (!Number.isInteger(parsed) || parsed <= 0) {
    throw new ApiError("Invalid study room ID.", {
      status: 422,
      code: "INVALID_ROOM_ID",
    });
  }
  return parsed;
}

export function listRooms(options = {}) {
  return apiRequest("/api/rooms", { signal: options.signal });
}

export function createRoom(
  {
    name,
    description = null,
    expiresInHours = null,
    defaultTimerMinutes = 25,
  },
  options = {}
) {
  const trimmedName = typeof name === "string" ? name.trim() : "";
  if (!trimmedName) {
    return Promise.reject(
      new ApiError("Room name cannot be blank.", {
        status: 422,
        code: "INVALID_ROOM_NAME",
      })
    );
  }

  const trimmedDescription =
    typeof description === "string" ? description.trim() : "";
  const body = {
    name: trimmedName,
    description: trimmedDescription || null,
    default_timer_minutes: Number(defaultTimerMinutes),
  };

  if (
    expiresInHours !== null &&
    expiresInHours !== undefined &&
    String(expiresInHours).trim() !== ""
  ) {
    body.expires_in_hours = Number(expiresInHours);
  }

  return apiRequest("/api/rooms", {
    method: "POST",
    body,
    signal: options.signal,
  });
}

export function joinRoom(inviteCode, options = {}) {
  const raw = typeof inviteCode === "string" ? inviteCode : "";
  const compact = raw.replace(/[\s-]+/g, "").toUpperCase();
  if (compact.length < 4) {
    return Promise.reject(
      new ApiError("Invitation code must contain at least 4 characters.", {
        status: 422,
        code: "INVALID_INVITE_CODE",
      })
    );
  }

  return apiRequest("/api/rooms/join", {
    method: "POST",
    body: { invite_code: compact },
    signal: options.signal,
  });
}

export function getRoomDetail(roomId, options = {}) {
  const validRoomId = normalizeRoomId(roomId);
  return apiRequest(`/api/rooms/${validRoomId}`, { signal: options.signal });
}

export function issueRoomWsTicket(roomId, options = {}) {
  const validRoomId = normalizeRoomId(roomId);
  return apiRequest(`/api/rooms/${validRoomId}/ws-ticket`, {
    method: "POST",
    signal: options.signal,
  });
}

export function buildRoomWsUrl(roomId, ticket, urlOptions = {}) {
  const validRoomId = normalizeRoomId(roomId);
  const cleanTicket = typeof ticket === "string" ? ticket.trim() : "";
  if (!cleanTicket) {
    throw new ApiError("WebSocket ticket is required.", {
      status: 422,
      code: "MISSING_WS_TICKET",
    });
  }
  return buildWebSocketUrl(
    `/api/rooms/${validRoomId}/ws`,
    { ticket: cleanTicket },
    urlOptions
  );
}

export function leaveRoom(roomId, options = {}) {
  const validRoomId = normalizeRoomId(roomId);
  return apiRequest(`/api/rooms/${validRoomId}/leave`, {
    method: "POST",
    signal: options.signal,
  });
}

export function closeRoom(roomId, options = {}) {
  const validRoomId = normalizeRoomId(roomId);
  return apiRequest(`/api/rooms/${validRoomId}/close`, {
    method: "POST",
    signal: options.signal,
  });
}

export function updateMemberStatus(roomId, studyStatus, options = {}) {
  const validRoomId = normalizeRoomId(roomId);
  if (!ROOM_MEMBER_STATUSES.includes(studyStatus)) {
    return Promise.reject(
      new ApiError("Invalid study status.", {
        status: 422,
        code: "INVALID_STUDY_STATUS",
      })
    );
  }
  return apiRequest(`/api/rooms/${validRoomId}/status`, {
    method: "PATCH",
    body: { study_status: studyStatus },
    signal: options.signal,
  });
}

export function controlRoomTimer(roomId, { action, durationMinutes } = {}, options = {}) {
  const validRoomId = normalizeRoomId(roomId);
  if (!ROOM_TIMER_ACTIONS.includes(action)) {
    return Promise.reject(
      new ApiError("Unsupported shared timer action.", {
        status: 422,
        code: "INVALID_TIMER_ACTION",
      })
    );
  }

  // Omit duration_minutes unless configuring; backend rejects explicit null.
  const body = { action };
  if (action === "configure") {
    const minutes = Number(durationMinutes);
    if (!Number.isInteger(minutes) || minutes < 1 || minutes > 240) {
      return Promise.reject(
        new ApiError("Timer duration must be a whole number between 1 and 240 minutes.", {
          status: 422,
          code: "INVALID_TIMER_DURATION",
        })
      );
    }
    body.duration_minutes = minutes;
  }

  return apiRequest(`/api/rooms/${validRoomId}/timer`, {
    method: "POST",
    body,
    signal: options.signal,
  });
}

export function createRoomGoal(roomId, title, options = {}) {
  const validRoomId = normalizeRoomId(roomId);
  const trimmedTitle = typeof title === "string" ? title.trim() : "";
  if (!trimmedTitle) {
    return Promise.reject(
      new ApiError("Goal title cannot be blank.", {
        status: 422,
        code: "INVALID_GOAL_TITLE",
      })
    );
  }
  return apiRequest(`/api/rooms/${validRoomId}/goals`, {
    method: "POST",
    body: { title: trimmedTitle },
    signal: options.signal,
  });
}

export function updateRoomGoal(roomId, goalId, updates = {}, options = {}) {
  const validRoomId = normalizeRoomId(roomId);
  const validGoalId = Number(goalId);
  if (!Number.isInteger(validGoalId) || validGoalId <= 0) {
    return Promise.reject(
      new ApiError("Invalid goal ID.", { status: 422, code: "INVALID_GOAL_ID" })
    );
  }

  const body = {};
  if (Object.prototype.hasOwnProperty.call(updates, "title")) {
    const trimmed = typeof updates.title === "string" ? updates.title.trim() : "";
    if (!trimmed) {
      return Promise.reject(
        new ApiError("Goal title cannot be blank.", {
          status: 422,
          code: "INVALID_GOAL_TITLE",
        })
      );
    }
    body.title = trimmed;
  }

  if (Object.prototype.hasOwnProperty.call(updates, "is_completed")) {
    if (typeof updates.is_completed !== "boolean") {
      return Promise.reject(
        new ApiError("Goal completion status must be boolean.", {
          status: 422,
          code: "INVALID_GOAL_COMPLETION",
        })
      );
    }
    body.is_completed = updates.is_completed;
  }

  if (Object.keys(body).length === 0) {
    return Promise.reject(
      new ApiError("At least one goal update field is required.", {
        status: 422,
        code: "EMPTY_GOAL_UPDATE",
      })
    );
  }

  return apiRequest(`/api/rooms/${validRoomId}/goals/${validGoalId}`, {
    method: "PATCH",
    body,
    signal: options.signal,
  });
}

export function deleteRoomGoal(roomId, goalId, options = {}) {
  const validRoomId = normalizeRoomId(roomId);
  const validGoalId = Number(goalId);
  if (!Number.isInteger(validGoalId) || validGoalId <= 0) {
    return Promise.reject(
      new ApiError("Invalid goal ID.", { status: 422, code: "INVALID_GOAL_ID" })
    );
  }

  return apiRequest(`/api/rooms/${validRoomId}/goals/${validGoalId}`, {
    method: "DELETE",
    signal: options.signal,
  });
}
