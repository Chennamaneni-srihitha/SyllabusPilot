/**
 * Pure Study Room state reconciliation, permission UI helpers, and invite safety rules.
 */

export function reconcileRoomState(currentRoom, incomingRoom) {
  if (!incomingRoom || typeof incomingRoom !== "object") {
    return currentRoom ?? null;
  }
  if (!currentRoom || Number(incomingRoom.id) !== Number(currentRoom.id)) {
    return incomingRoom;
  }

  const currentVersion = Number(currentRoom.state_version) || 0;
  const incomingVersion = Number(incomingRoom.state_version) || 0;

  if (incomingVersion < currentVersion) {
    return currentRoom;
  }

  if (incomingVersion === currentVersion) {
    // Allow read-only transitions (e.g. room expired between reads) cleanly.
    if (incomingRoom.is_read_only && !currentRoom.is_read_only) {
      return incomingRoom;
    }

    const currentNowMs = Date.parse(currentRoom.server_now_utc || "");
    const incomingNowMs = Date.parse(incomingRoom.server_now_utc || "");
    if (
      Number.isFinite(currentNowMs) &&
      Number.isFinite(incomingNowMs) &&
      incomingNowMs < currentNowMs
    ) {
      return currentRoom;
    }
  }

  return incomingRoom;
}

export function getSafeVisibleInviteCode(room) {
  if (
    !room ||
    room.is_read_only ||
    room.status === "CLOSED" ||
    room.is_expired ||
    room.has_left ||
    !room.invite_code
  ) {
    return null;
  }
  return room.invite_code;
}

export function canMutateRoom(room) {
  return Boolean(
    room &&
      !room.is_read_only &&
      room.status === "ACTIVE" &&
      !room.is_expired &&
      !room.has_left
  );
}

export function canManageGoal(room, goal, currentUserId) {
  if (!canMutateRoom(room) || !goal) {
    return false;
  }
  if (room.my_role === "OWNER") {
    return true;
  }
  return (
    goal.created_by_user_id !== null &&
    goal.created_by_user_id !== undefined &&
    Number(goal.created_by_user_id) === Number(currentUserId)
  );
}

export function normalizeInviteInput(rawValue) {
  return String(rawValue || "")
    .toUpperCase()
    .replace(/[^A-Z0-9-\s]/g, "");
}

export function getUserFriendlyRoomError(error, fallbackMessage = "Something went wrong.") {
  if (!error) {
    return fallbackMessage;
  }
  const msg = typeof error.message === "string" ? error.message.trim() : "";
  if (!msg) {
    return fallbackMessage;
  }
  // Never surface raw multi-line stack traces or bearer/ticket internals.
  if (msg.includes("Traceback") || msg.includes("Bearer ")) {
    return fallbackMessage;
  }
  return msg;
}

export function isVersionStaleConflict(error) {
  return Number(error?.status) === 409;
}
