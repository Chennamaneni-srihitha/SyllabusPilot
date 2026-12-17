import assert from "node:assert/strict";
import test from "node:test";
import { buildWebSocketUrl, resolveWsBaseUrl } from "../src/api/client.js";
import {
  buildRoomWsUrl,
  closeRoom,
  controlRoomTimer,
  createRoom,
  createRoomGoal,
  deleteRoomGoal,
  getRoomDetail,
  issueRoomWsTicket,
  joinRoom,
  leaveRoom,
  listRooms,
  updateMemberStatus,
  updateRoomGoal,
} from "../src/api/rooms.js";

function withMockedFetch(fetchImpl, token = "jwt-test-token") {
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

test("resolveWsBaseUrl and buildRoomWsUrl handle dev, HTTPS, and Nginx relative origins without JWTs", () => {
  assert.equal(resolveWsBaseUrl("http://localhost:8000", null), "ws://localhost:8000");
  assert.equal(
    resolveWsBaseUrl("https://api.example.com/", null),
    "wss://api.example.com"
  );
  assert.equal(
    resolveWsBaseUrl("", { protocol: "https:", host: "app.example.com" }),
    "wss://app.example.com"
  );
  assert.equal(
    resolveWsBaseUrl("", { protocol: "http:", host: "localhost:8080" }),
    "ws://localhost:8080"
  );

  const wsUrl = buildRoomWsUrl(14, "opaque-ticket+abc/123", {
    apiBaseUrl: "http://localhost:8000",
  });
  assert.equal(
    wsUrl,
    "ws://localhost:8000/api/rooms/14/ws?ticket=opaque-ticket%2Babc%2F123"
  );
  assert.equal(wsUrl.includes("jwt"), false);

  const genericWs = buildWebSocketUrl("/api/rooms/3/ws", { ticket: "t1" }, { apiBaseUrl: "" , locationLike: { protocol: "http:", host: "localhost:8080" } });
  assert.equal(genericWs, "ws://localhost:8080/api/rooms/3/ws?ticket=t1");
});

test("rooms API wrappers serialize valid payloads, omit null fields, and surface backend errors", async () => {
  const recordedCalls = [];
  const restore = withMockedFetch(async (url, init) => {
    recordedCalls.push({
      url,
      method: init.method,
      headers: init.headers,
      body: init.body ? JSON.parse(init.body) : undefined,
    });
    return {
      ok: true,
      status: 200,
      headers: { get: () => "application/json" },
      json: async () => ({ ok: true }),
    };
  });

  try {
    await listRooms();
    await createRoom({ name: "  Finals Prep ", description: "   ", expiresInHours: 12, defaultTimerMinutes: 50 });
    await joinRoom(" ab12-cd34 ");
    await getRoomDetail(7);
    await issueRoomWsTicket(7);
    await leaveRoom(7);
    await closeRoom(7);
    await updateMemberStatus(7, "BREAK");
    await controlRoomTimer(7, { action: "start" });
    await controlRoomTimer(7, { action: "configure", durationMinutes: 45 });
    await createRoomGoal(7, "  Finish Chapter 6  ");
    await updateRoomGoal(7, 9, { is_completed: true });
    await updateRoomGoal(7, 9, { title: "  Updated Title  " });
    await deleteRoomGoal(7, 9);

    assert.equal(recordedCalls.length, 14);
    assert.equal(recordedCalls[0].headers.Authorization, "Bearer jwt-test-token");

    assert.deepEqual(recordedCalls[1].body, {
      name: "Finals Prep",
      description: null,
      default_timer_minutes: 50,
      expires_in_hours: 12,
    });
    assert.deepEqual(recordedCalls[2].body, { invite_code: "AB12CD34" });

    // Non-configure timer action must NOT send duration_minutes: null
    assert.deepEqual(recordedCalls[8].body, { action: "start" });
    assert.equal("duration_minutes" in recordedCalls[8].body, false);
    assert.deepEqual(recordedCalls[9].body, { action: "configure", duration_minutes: 45 });

    // Goal PATCH sends only the modified field without null values
    assert.deepEqual(recordedCalls[11].body, { is_completed: true });
    assert.equal("title" in recordedCalls[11].body, false);
    assert.deepEqual(recordedCalls[12].body, { title: "Updated Title" });
    assert.equal("is_completed" in recordedCalls[12].body, false);
  } finally {
    restore();
  }
});

test("rooms API wrappers validate inputs locally and propagate 409/410 ApiErrors cleanly", async () => {
  await assert.rejects(() => joinRoom("ab"), { status: 422, code: "INVALID_INVITE_CODE" });
  await assert.rejects(() => controlRoomTimer(1, { action: "configure", durationMinutes: 0 }), {
    status: 422,
    code: "INVALID_TIMER_DURATION",
  });
  await assert.rejects(() => updateRoomGoal(1, 2, {}), {
    status: 422,
    code: "EMPTY_GOAL_UPDATE",
  });

  const restore = withMockedFetch(async () => ({
    ok: false,
    status: 410,
    headers: { get: () => "application/json" },
    json: async () => ({ detail: "This invitation code has expired." }),
  }));

  try {
    await assert.rejects(() => joinRoom("EXPIRED1"), (err) => {
      assert.equal(err.status, 410);
      assert.equal(err.message, "This invitation code has expired.");
      return true;
    });
  } finally {
    restore();
  }
});
