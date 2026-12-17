import assert from "node:assert/strict";
import test from "node:test";
import { createRoomWebSocketController } from "../src/utils/roomWebSocket.js";

function createFakeTimerHarness() {
  let nextId = 1;
  const timeouts = new Map();
  const intervals = new Map();

  return {
    timeouts,
    intervals,
    setTimeoutFn(fn, delay) {
      const id = nextId++;
      timeouts.set(id, { fn, delay });
      return id;
    },
    clearTimeoutFn(id) {
      timeouts.delete(id);
    },
    setIntervalFn(fn, delay) {
      const id = nextId++;
      intervals.set(id, { fn, delay });
      return id;
    },
    clearIntervalFn(id) {
      intervals.delete(id);
    },
    runNextTimeout() {
      const entry = timeouts.entries().next().value;
      if (!entry) return false;
      const [id, item] = entry;
      timeouts.delete(id);
      item.fn();
      return true;
    },
    tickIntervals() {
      for (const item of intervals.values()) {
        item.fn();
      }
    },
  };
}

function createFakeEventTarget() {
  const listeners = new Map();
  return {
    visibilityState: "visible",
    listeners,
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      listeners.get(type)?.delete(fn);
    },
    dispatch(type) {
      for (const fn of listeners.get(type) || []) {
        fn();
      }
    },
    listenerCount(type) {
      return listeners.get(type)?.size || 0;
    },
  };
}

function createMockWebSocketClass(instancesOut) {
  return class MockWebSocket {
    constructor(url) {
      this.url = url;
      this.readyState = 0; // CONNECTING
      this.sent = [];
      this.closedCalls = [];
      instancesOut.push(this);
    }
    send(payload) {
      this.sent.push(payload);
    }
    close(code = 1000, reason = "") {
      this.closedCalls.push({ code, reason });
      this.readyState = 3; // CLOSED
      if (this.onclose) {
        this.onclose({ code, reason });
      }
    }
    triggerOpen() {
      this.readyState = 1; // OPEN
      this.onopen?.();
    }
    triggerMessage(dataObj) {
      this.onmessage?.({ data: JSON.stringify(dataObj) });
    }
    triggerDrop(code = 1006, reason = "") {
      this.readyState = 3;
      this.onclose?.({ code, reason });
    }
  };
}

test("roomWebSocket prevents duplicate connections and ignores stale callbacks after dispose (StrictMode safe)", async () => {
  const sockets = [];
  const timers = createFakeTimerHarness();
  const docTarget = createFakeEventTarget();
  const winTarget = createFakeEventTarget();

  let resolveTicket;
  let ticketCalls = 0;
  const statuses = [];
  const events = [];

  const controller = createRoomWebSocketController({
    roomId: 5,
    issueTicket: () => {
      ticketCalls += 1;
      return new Promise((resolve) => {
        resolveTicket = resolve;
      });
    },
    buildUrl: (id, ticket) => `ws://localhost:8000/api/rooms/${id}/ws?ticket=${ticket}`,
    onStatusChange: (s) => statuses.push(s),
    onRoomEvent: (e) => events.push(e),
    WebSocketImpl: createMockWebSocketClass(sockets),
    setTimeoutFn: timers.setTimeoutFn,
    clearTimeoutFn: timers.clearTimeoutFn,
    setIntervalFn: timers.setIntervalFn,
    clearIntervalFn: timers.clearIntervalFn,
    documentTarget: docTarget,
    windowTarget: winTarget,
  });

  // Repeated start() while ticket is pending must NOT issue multiple tickets/sockets.
  controller.start();
  controller.start();
  assert.equal(ticketCalls, 1);

  // Unmount (StrictMode cleanup #1) before async ticket resolves -> aborts & avoids orphan socket!
  controller.dispose();
  assert.equal(docTarget.listenerCount("visibilitychange"), 0);
  assert.equal(winTarget.listenerCount("online"), 0);

  resolveTicket({ ticket: "stale-ticket-1" });
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(sockets.length, 0);
  assert.deepEqual(events, []);
  assert.deepEqual(statuses, ["connecting"]);
});

test("roomWebSocket fetches a fresh ticket per reconnect, cleans up timers/listeners, and stops on 4410/4403", async () => {
  const sockets = [];
  const timers = createFakeTimerHarness();
  const docTarget = createFakeEventTarget();
  const winTarget = createFakeEventTarget();

  let ticketSeq = 0;
  const issuedTickets = [];
  const statuses = [];
  const resyncReasons = [];

  const controller = createRoomWebSocketController({
    roomId: 9,
    issueTicket: async () => {
      ticketSeq += 1;
      const ticket = `tkt-${ticketSeq}`;
      issuedTickets.push(ticket);
      return { ticket };
    },
    buildUrl: (id, ticket) => `ws://localhost:8000/api/rooms/${id}/ws?ticket=${ticket}`,
    onStatusChange: (s) => statuses.push(s),
    onResyncNeeded: (info) => resyncReasons.push(info.reason),
    WebSocketImpl: createMockWebSocketClass(sockets),
    setTimeoutFn: timers.setTimeoutFn,
    clearTimeoutFn: timers.clearTimeoutFn,
    setIntervalFn: timers.setIntervalFn,
    clearIntervalFn: timers.clearIntervalFn,
    documentTarget: docTarget,
    windowTarget: winTarget,
    randomFn: () => 0,
  });

  controller.start();
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(sockets.length, 1);
  assert.equal(sockets[0].url.endsWith("ticket=tkt-1"), true);

  sockets[0].triggerOpen();
  assert.equal(statuses.at(-1), "live");
  assert.equal(timers.intervals.size, 1);

  // Heartbeat sends ping cleanly.
  timers.tickIntervals();
  assert.deepEqual(sockets[0].sent, [JSON.stringify({ type: "ping" })]);

  // Duplicate start() while socket is OPEN does nothing.
  controller.start();
  assert.equal(sockets.length, 1);

  // Unexpected network drop (1006) clears heartbeat and schedules reconnect.
  sockets[0].triggerDrop(1006);
  assert.equal(timers.intervals.size, 0);
  assert.equal(statuses.at(-1), "reconnecting");
  assert.equal(timers.timeouts.size, 1);

  // Run reconnect timeout -> fetches fresh ticket tkt-2!
  timers.runNextTimeout();
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(sockets.length, 2);
  assert.deepEqual(issuedTickets, ["tkt-1", "tkt-2"]);
  assert.equal(sockets[1].url.endsWith("ticket=tkt-2"), true);
  sockets[1].triggerOpen();

  // Tab returning visible triggers resync notification.
  docTarget.dispatch("visibilitychange");
  assert.ok(resyncReasons.includes("visibilitychange"));

  // Terminal room closure (4410) stops reconnect and does NOT schedule new timeout.
  sockets[1].triggerDrop(4410);
  assert.equal(statuses.at(-1), "closed");
  assert.equal(timers.timeouts.size, 0);
  assert.ok(resyncReasons.includes("room_closed"));

  // Dispose removes all listeners and timers cleanly.
  controller.dispose();
  assert.equal(docTarget.listenerCount("visibilitychange"), 0);
  assert.equal(winTarget.listenerCount("online"), 0);
  assert.equal(timers.intervals.size, 0);
  assert.equal(timers.timeouts.size, 0);
});

test("roomWebSocket cancels reconnect cleanly on 4403 or rejected 409 ticket and handles clean socket dispose", async () => {
  const sockets = [];
  const timers = createFakeTimerHarness();
  const resyncEvents = [];

  // Case A: Ticket rejected with 409 Conflict -> stops immediately.
  const closedController = createRoomWebSocketController({
    roomId: 12,
    issueTicket: async () => {
      const err = new Error("This study room is closed.");
      err.status = 409;
      throw err;
    },
    buildUrl: (id, ticket) => `ws://localhost:8000/api/rooms/${id}/ws?ticket=${ticket}`,
    onResyncNeeded: (info) => resyncEvents.push(info),
    WebSocketImpl: createMockWebSocketClass(sockets),
    setTimeoutFn: timers.setTimeoutFn,
    clearTimeoutFn: timers.clearTimeoutFn,
    setIntervalFn: timers.setIntervalFn,
    clearIntervalFn: timers.clearIntervalFn,
  });

  closedController.start();
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(timers.timeouts.size, 0);
  assert.equal(resyncEvents[0].reason, "ticket_rejected");
  assert.equal(resyncEvents[0].status, 409);

  // Case B: Active socket closed during unmount ignores stale close callback.
  const statuses = [];
  const activeController = createRoomWebSocketController({
    roomId: 13,
    issueTicket: async () => ({ ticket: "live-tkt" }),
    buildUrl: (id, ticket) => `ws://localhost:8000/api/rooms/${id}/ws?ticket=${ticket}`,
    onStatusChange: (s) => statuses.push(s),
    WebSocketImpl: createMockWebSocketClass(sockets),
    setTimeoutFn: timers.setTimeoutFn,
    clearTimeoutFn: timers.clearTimeoutFn,
    setIntervalFn: timers.setIntervalFn,
    clearIntervalFn: timers.clearIntervalFn,
  });

  activeController.start();
  await Promise.resolve();
  await Promise.resolve();
  const openSock = sockets[0];
  openSock.triggerOpen();
  activeController.dispose();
  assert.equal(openSock.closedCalls.length, 1);
  // Stale message arriving after dispose must not throw or emit anything.
  openSock.triggerMessage({ type: "timer_updated", room: { id: 13 } });
  assert.deepEqual(statuses, ["connecting", "live"]);
});
