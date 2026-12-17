/**
 * Lifecycle-safe Study Room WebSocket controller.
 *
 * Key guarantees:
 * - Single active connection guard prevents duplicate sockets across React re-renders.
 * - AbortController + `disposed` + generation guard prevent React StrictMode orphan sockets.
 * - Fetches a fresh single-use opaque ticket before every connect/reconnect.
 * - Stops reconnecting cleanly on terminal close codes (1000, 4403, 4410) or 404/409/410 tickets.
 * - Cleans up sockets, intervals, timeouts, and visibility/online listeners on `dispose()`.
 */

export const WS_HEARTBEAT_INTERVAL_MS = 25_000;
export const WS_RECONNECT_BASE_MS = 1000;
export const WS_RECONNECT_MAX_MS = 15_000;
export const WS_TERMINAL_CLOSE_CODES = new Set([1000, 4403, 4410]);

export function computeReconnectDelayMs(attempt, randomFn = Math.random) {
  const safeAttempt = Math.max(0, Math.min(6, Number(attempt) || 0));
  const exponential = Math.min(
    WS_RECONNECT_MAX_MS,
    WS_RECONNECT_BASE_MS * 2 ** safeAttempt
  );
  const jitter = Math.floor((typeof randomFn === "function" ? randomFn() : 0) * 300);
  return exponential + jitter;
}

export function createRoomWebSocketController({
  roomId,
  issueTicket,
  buildUrl,
  onRoomEvent = null,
  onRoomClosed = null,
  onStatusChange = null,
  onResyncNeeded = null,
  WebSocketImpl = typeof globalThis.WebSocket === "function"
    ? globalThis.WebSocket
    : null,
  setTimeoutFn = globalThis.setTimeout.bind(globalThis),
  clearTimeoutFn = globalThis.clearTimeout.bind(globalThis),
  setIntervalFn = globalThis.setInterval.bind(globalThis),
  clearIntervalFn = globalThis.clearInterval.bind(globalThis),
  documentTarget = typeof document !== "undefined" ? document : null,
  windowTarget = typeof window !== "undefined" ? window : null,
  randomFn = Math.random,
} = {}) {
  let disposed = false;
  let connecting = false;
  let socket = null;
  let ticketAbortController = null;
  let heartbeatTimerId = null;
  let reconnectTimerId = null;
  let reconnectAttempt = 0;
  let generation = 0;
  let listenersAttached = false;
  let receivedTerminalCloseEvent = false;

  function emitStatus(nextStatus) {
    if (!disposed) {
      onStatusChange?.(nextStatus);
    }
  }

  function clearHeartbeat() {
    if (heartbeatTimerId !== null) {
      clearIntervalFn(heartbeatTimerId);
      heartbeatTimerId = null;
    }
  }

  function clearReconnectTimer() {
    if (reconnectTimerId !== null) {
      clearTimeoutFn(reconnectTimerId);
      reconnectTimerId = null;
    }
  }

  function startHeartbeat(targetSocket) {
    clearHeartbeat();
    heartbeatTimerId = setIntervalFn(() => {
      if (disposed || socket !== targetSocket || targetSocket.readyState !== 1) {
        return;
      }
      try {
        targetSocket.send(JSON.stringify({ type: "ping" }));
      } catch {
        // Socket close handler will transition into reconnect if needed.
      }
    }, WS_HEARTBEAT_INTERVAL_MS);
  }

  function scheduleReconnect() {
    if (disposed || receivedTerminalCloseEvent || reconnectTimerId !== null) {
      return;
    }
    const delayMs = computeReconnectDelayMs(reconnectAttempt, randomFn);
    reconnectAttempt += 1;
    emitStatus("reconnecting");
    reconnectTimerId = setTimeoutFn(() => {
      reconnectTimerId = null;
      if (!disposed) {
        void connectOnce();
      }
    }, delayMs);
  }

  function detachLifecycleListeners() {
    if (!listenersAttached) {
      return;
    }
    documentTarget?.removeEventListener?.("visibilitychange", handleVisibilityChange);
    windowTarget?.removeEventListener?.("online", handleOnline);
    listenersAttached = false;
  }

  function handleVisibilityChange() {
    if (disposed) {
      return;
    }
    if (documentTarget && documentTarget.visibilityState !== "visible") {
      return;
    }
    onResyncNeeded?.({ reason: "visibilitychange" });
    if (!connecting && (!socket || socket.readyState > 1) && !receivedTerminalCloseEvent) {
      reconnectNow();
    }
  }

  function handleOnline() {
    if (disposed || receivedTerminalCloseEvent) {
      return;
    }
    onResyncNeeded?.({ reason: "online" });
    if (!connecting && (!socket || socket.readyState > 1)) {
      reconnectNow();
    }
  }

  function attachLifecycleListeners() {
    if (listenersAttached) {
      return;
    }
    documentTarget?.addEventListener?.("visibilitychange", handleVisibilityChange);
    windowTarget?.addEventListener?.("online", handleOnline);
    listenersAttached = true;
  }

  async function connectOnce() {
    if (disposed || receivedTerminalCloseEvent || connecting) {
      return;
    }
    if (socket && (socket.readyState === 0 || socket.readyState === 1)) {
      return;
    }
    if (typeof WebSocketImpl !== "function") {
      emitStatus("disconnected");
      return;
    }

    clearReconnectTimer();
    connecting = true;
    generation += 1;
    const myGen = generation;
    emitStatus(reconnectAttempt > 0 ? "reconnecting" : "connecting");

    const abortController =
      typeof AbortController !== "undefined" ? new AbortController() : null;
    ticketAbortController = abortController;

    let ticketResponse;
    try {
      ticketResponse = await issueTicket(roomId, {
        signal: abortController ? abortController.signal : undefined,
      });
    } catch (error) {
      if (ticketAbortController === abortController) {
        ticketAbortController = null;
      }
      connecting = false;
      if (disposed || myGen !== generation || abortController?.signal?.aborted) {
        return;
      }
      const errStatus = Number(error?.status);
      if (errStatus === 404 || errStatus === 409 || errStatus === 410) {
        receivedTerminalCloseEvent = true;
        emitStatus("closed");
        onResyncNeeded?.({
          reason: "ticket_rejected",
          status: errStatus,
          message: error?.message,
        });
        return;
      }
      if (errStatus === 401) {
        receivedTerminalCloseEvent = true;
        emitStatus("disconnected");
        return;
      }
      scheduleReconnect();
      return;
    }

    if (ticketAbortController === abortController) {
      ticketAbortController = null;
    }

    // StrictMode cleanup / unmount guard: abort before opening an orphan socket.
    if (disposed || myGen !== generation || abortController?.signal?.aborted) {
      connecting = false;
      return;
    }

    const ticket = ticketResponse?.ticket;
    if (!ticket) {
      connecting = false;
      scheduleReconnect();
      return;
    }

    let ws;
    try {
      const wsUrl = buildUrl(roomId, ticket);
      ws = new WebSocketImpl(wsUrl);
    } catch {
      connecting = false;
      scheduleReconnect();
      return;
    }

    socket = ws;

    ws.onopen = () => {
      if (disposed || socket !== ws) {
        return;
      }
      connecting = false;
      reconnectAttempt = 0;
      emitStatus("live");
      startHeartbeat(ws);
    };

    ws.onmessage = (event) => {
      if (disposed || socket !== ws) {
        return;
      }
      let message;
      try {
        message = JSON.parse(event?.data);
      } catch {
        return;
      }
      if (!message || typeof message !== "object") {
        return;
      }
      if (message.type === "pong") {
        return;
      }
      if (message.type === "room_closed") {
        receivedTerminalCloseEvent = true;
        clearReconnectTimer();
        onRoomClosed?.(message);
        emitStatus("closed");
        return;
      }
      onRoomEvent?.(message);
    };

    ws.onerror = () => {
      // Browsers always emit `onclose` after `onerror`; let `onclose` drive retry cleanly.
    };

    ws.onclose = (event) => {
      if (socket === ws) {
        socket = null;
      }
      connecting = false;
      clearHeartbeat();
      if (disposed) {
        return;
      }

      const closeCode = Number(event?.code);
      if (closeCode === 4403) {
        receivedTerminalCloseEvent = true;
        clearReconnectTimer();
        emitStatus("disconnected");
        onResyncNeeded?.({ reason: "membership_revoked", code: 4403 });
        return;
      }
      if (closeCode === 4410 || receivedTerminalCloseEvent) {
        receivedTerminalCloseEvent = true;
        clearReconnectTimer();
        emitStatus("closed");
        onResyncNeeded?.({ reason: "room_closed", code: 4410 });
        return;
      }
      if (WS_TERMINAL_CLOSE_CODES.has(closeCode)) {
        emitStatus("disconnected");
        return;
      }

      scheduleReconnect();
    };
  }

  function start() {
    if (disposed) {
      return;
    }
    attachLifecycleListeners();
    void connectOnce();
  }

  function reconnectNow() {
    if (disposed || receivedTerminalCloseEvent) {
      return;
    }
    clearReconnectTimer();
    void connectOnce();
  }

  function dispose() {
    if (disposed) {
      return;
    }
    disposed = true;
    generation += 1;
    connecting = false;

    if (ticketAbortController) {
      ticketAbortController.abort();
      ticketAbortController = null;
    }
    clearHeartbeat();
    clearReconnectTimer();
    detachLifecycleListeners();

    if (socket) {
      const closingSocket = socket;
      socket = null;
      closingSocket.onopen = null;
      closingSocket.onmessage = null;
      closingSocket.onerror = null;
      closingSocket.onclose = null;
      try {
        closingSocket.close(1000, "Client unmounted");
      } catch {
        // Ignore close errors on already-closed sockets.
      }
    }
  }

  return {
    start,
    reconnectNow,
    dispose,
    getState: () => ({
      disposed,
      connecting,
      reconnectAttempt,
      hasActiveSocket: Boolean(socket && (socket.readyState === 0 || socket.readyState === 1)),
    }),
  };
}
