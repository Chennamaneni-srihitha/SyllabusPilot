import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  buildRoomWsUrl,
  closeRoom,
  controlRoomTimer,
  createRoomGoal,
  deleteRoomGoal,
  getRoomDetail,
  issueRoomWsTicket,
  leaveRoom,
  updateMemberStatus,
  updateRoomGoal,
} from "../api/rooms.js";
import ConfirmModal from "../components/ConfirmModal.jsx";
import Navbar from "../components/Navbar.jsx";
import RoomGoalsCard from "../components/RoomGoalsCard.jsx";
import RoomMembersCard from "../components/RoomMembersCard.jsx";
import RoomTimerCard from "../components/RoomTimerCard.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { createRoomWebSocketController } from "../utils/roomWebSocket.js";
import {
  canMutateRoom,
  getSafeVisibleInviteCode,
  getUserFriendlyRoomError,
  isVersionStaleConflict,
  reconcileRoomState,
} from "../utils/studyRoomState.js";

function getConnectionStatusBadge(wsStatus, room) {
  if (room?.is_read_only || wsStatus === "closed") {
    return { label: "Read-Only", className: "status-pill status-neutral" };
  }
  if (wsStatus === "live") {
    return { label: "Live Sync", className: "status-pill status-completed" };
  }
  if (wsStatus === "reconnecting") {
    return { label: "Reconnecting...", className: "status-pill status-warning" };
  }
  if (wsStatus === "connecting") {
    return { label: "Connecting...", className: "status-pill status-planned" };
  }
  return { label: "Disconnected", className: "status-pill status-missed" };
}

export default function StudyRoomDetailPage() {
  const { roomId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();

  const parsedRoomId = Number(roomId);
  const validRoomId =
    Number.isInteger(parsedRoomId) && parsedRoomId > 0 ? parsedRoomId : null;

  const [room, setRoom] = useState(null);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState("");
  const [notice, setNotice] = useState("");
  const [wsStatus, setWsStatus] = useState("connecting");
  const [copiedInvite, setCopiedInvite] = useState(false);

  // Action busy/error states
  const [busyTimerAction, setBusyTimerAction] = useState("");
  const [timerError, setTimerError] = useState("");
  const [updatingStatus, setUpdatingStatus] = useState(false);
  const [creatingGoal, setCreatingGoal] = useState(false);
  const [busyGoalAction, setBusyGoalAction] = useState(null); // { goalId, action } | null

  // Modal state (leave / close)
  const [modalKind, setModalKind] = useState(null); // "leave" | "close" | null
  const [modalSubmitting, setModalSubmitting] = useState(false);
  const [modalError, setModalError] = useState("");

  const isMountedRef = useRef(true);
  const wsControllerRef = useRef(null);
  const copyTimerRef = useRef(null);
  const pageHeadingRef = useRef(null);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      if (copyTimerRef.current) {
        clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const applyAuthoritativeRoom = useCallback((incomingRoom) => {
    if (!isMountedRef.current || !incomingRoom) return;
    setRoom((prev) => reconcileRoomState(prev, incomingRoom));
  }, []);

  const refreshLatestRoom = useCallback(
    async (signal = undefined) => {
      if (!validRoomId) return;
      try {
        const latest = await getRoomDetail(validRoomId, { signal });
        if (!isMountedRef.current) return;
        applyAuthoritativeRoom(latest);
        setPageError("");
      } catch (error) {
        if (error?.name === "AbortError" || !isMountedRef.current) return;
        if (error?.status === 404) {
          setPageError(
            "This study room was not found or you are no longer an active member."
          );
          setRoom(null);
        } else {
          setNotice(
            getUserFriendlyRoomError(error, "Unable to refresh room state.")
          );
        }
      }
    },
    [applyAuthoritativeRoom, validRoomId]
  );

  // Initial HTTP snapshot load on mount or roomId change.
  useEffect(() => {
    if (!validRoomId) {
      setLoading(false);
      setRoom(null);
      setPageError("Invalid study room ID.");
      return undefined;
    }

    const controller = new AbortController();
    setLoading(true);
    setPageError("");
    setNotice("");
    setRoom(null);

    async function loadInitial() {
      try {
        const data = await getRoomDetail(validRoomId, {
          signal: controller.signal,
        });
        if (!isMountedRef.current) return;
        setRoom(data);
        if (data.is_read_only) {
          setWsStatus("closed");
        }
      } catch (error) {
        if (error?.name === "AbortError" || !isMountedRef.current) return;
        setPageError(
          getUserFriendlyRoomError(
            error,
            "Unable to open this study room right now."
          )
        );
      } finally {
        if (isMountedRef.current && !controller.signal.aborted) {
          setLoading(false);
        }
      }
    }

    void loadInitial();
    return () => controller.abort();
  }, [validRoomId]);

  const canUseLiveWs = canMutateRoom(room);

  // Stable refs so WS callbacks always access current handlers without recreating socket.
  const wsCallbacksRef = useRef({});
  wsCallbacksRef.current = {
    onRoomEvent: (message) => {
      if (!isMountedRef.current) return;
      if (message?.room) {
        applyAuthoritativeRoom(message.room);
      }
      if (message?.type === "member_left" && message.new_owner_name) {
        setNotice(
          `${message.actor_name || "The owner"} left. ${message.new_owner_name} is now the room owner.`
        );
      }
    },
    onRoomClosed: (message) => {
      if (!isMountedRef.current) return;
      if (message?.room) {
        applyAuthoritativeRoom(message.room);
      }
      // Clear transient info notices so only the single authoritative read-only banner displays.
      setNotice("");
    },
    onStatusChange: (nextStatus) => {
      if (!isMountedRef.current) return;
      setWsStatus(nextStatus);
    },
    onResyncNeeded: (info) => {
      if (!isMountedRef.current) return;
      if (info?.reason === "membership_revoked") {
        setPageError("You are no longer an active member of this study room.");
        setRoom(null);
        return;
      }
      if (info?.reason === "ticket_rejected") {
        setNotice("");
      }
      void refreshLatestRoom();
    },
  };

  // Live WebSocket lifecycle — only opens when room is loaded & active; cleans up strictly on unmount.
  useEffect(() => {
    if (!validRoomId || !canUseLiveWs) {
      wsControllerRef.current = null;
      return undefined;
    }

    const controller = createRoomWebSocketController({
      roomId: validRoomId,
      issueTicket: issueRoomWsTicket,
      buildUrl: (id, ticket) => buildRoomWsUrl(id, ticket),
      onRoomEvent: (msg) => wsCallbacksRef.current.onRoomEvent?.(msg),
      onRoomClosed: (msg) => wsCallbacksRef.current.onRoomClosed?.(msg),
      onStatusChange: (status) => wsCallbacksRef.current.onStatusChange?.(status),
      onResyncNeeded: (info) => wsCallbacksRef.current.onResyncNeeded?.(info),
    });

    wsControllerRef.current = controller;
    controller.start();

    return () => {
      if (wsControllerRef.current === controller) {
        wsControllerRef.current = null;
      }
      controller.dispose();
    };
  }, [validRoomId, canUseLiveWs]);

  async function handleCopyInvite(code) {
    if (!code || !navigator?.clipboard?.writeText) return;
    try {
      await navigator.clipboard.writeText(code);
      if (!isMountedRef.current) return;
      setCopiedInvite(true);
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
      copyTimerRef.current = setTimeout(() => {
        if (isMountedRef.current) setCopiedInvite(false);
      }, 2000);
    } catch {
      // Clipboard write unavailable; invite code stays readable on screen.
    }
  }

  async function handleStatusChange(nextStatus) {
    if (!validRoomId || !canUseLiveWs) return;
    setUpdatingStatus(true);
    setNotice("");
    try {
      const updated = await updateMemberStatus(validRoomId, nextStatus);
      applyAuthoritativeRoom(updated);
    } catch (error) {
      if (!isMountedRef.current) return;
      setNotice(
        getUserFriendlyRoomError(error, "Could not update your study status.")
      );
      if (isVersionStaleConflict(error)) {
        void refreshLatestRoom();
      }
    } finally {
      if (isMountedRef.current) {
        setUpdatingStatus(false);
      }
    }
  }

  async function handleTimerAction({ action, durationMinutes }) {
    if (!validRoomId || !canUseLiveWs) return;
    setBusyTimerAction(action);
    setTimerError("");
    setNotice("");
    try {
      const updated = await controlRoomTimer(validRoomId, {
        action,
        durationMinutes,
      });
      applyAuthoritativeRoom(updated);
      if (action === "complete") {
        setNotice("Shared focus round recorded for the group.");
      }
    } catch (error) {
      if (!isMountedRef.current) return;
      const friendly = getUserFriendlyRoomError(
        error,
        "Unable to update shared timer."
      );
      setTimerError(friendly);
      if (isVersionStaleConflict(error)) {
        void refreshLatestRoom();
      }
    } finally {
      if (isMountedRef.current) {
        setBusyTimerAction("");
      }
    }
  }

  async function handleCreateGoal(title) {
    if (!validRoomId || !canUseLiveWs) return false;
    setCreatingGoal(true);
    setNotice("");
    try {
      const updated = await createRoomGoal(validRoomId, title);
      applyAuthoritativeRoom(updated);
      return true;
    } catch (error) {
      if (!isMountedRef.current) return false;
      setNotice(getUserFriendlyRoomError(error, "Could not add group goal."));
      if (isVersionStaleConflict(error)) {
        void refreshLatestRoom();
      }
      return false;
    } finally {
      if (isMountedRef.current) {
        setCreatingGoal(false);
      }
    }
  }

  async function handleToggleGoal(goalId, nextCompleted) {
    if (
      !validRoomId ||
      !canUseLiveWs ||
      Number(busyGoalAction?.goalId) === Number(goalId)
    ) {
      return;
    }
    setBusyGoalAction({ goalId, action: "toggle" });
    setNotice("");
    try {
      const updated = await updateRoomGoal(validRoomId, goalId, {
        is_completed: nextCompleted,
      });
      applyAuthoritativeRoom(updated);
    } catch (error) {
      if (!isMountedRef.current) return;
      setNotice(getUserFriendlyRoomError(error, "Could not update goal."));
      if (isVersionStaleConflict(error)) {
        void refreshLatestRoom();
      }
    } finally {
      if (isMountedRef.current) {
        setBusyGoalAction(null);
      }
    }
  }

  async function handleRenameGoal(goalId, nextTitle) {
    if (
      !validRoomId ||
      !canUseLiveWs ||
      Number(busyGoalAction?.goalId) === Number(goalId)
    ) {
      return false;
    }
    setBusyGoalAction({ goalId, action: "rename" });
    setNotice("");
    try {
      const updated = await updateRoomGoal(validRoomId, goalId, {
        title: nextTitle,
      });
      applyAuthoritativeRoom(updated);
      return true;
    } catch (error) {
      if (!isMountedRef.current) return false;
      setNotice(getUserFriendlyRoomError(error, "Could not rename goal."));
      if (isVersionStaleConflict(error)) {
        void refreshLatestRoom();
      }
      return false;
    } finally {
      if (isMountedRef.current) {
        setBusyGoalAction(null);
      }
    }
  }

  async function handleDeleteGoal(goalId) {
    if (
      !validRoomId ||
      !canUseLiveWs ||
      Number(busyGoalAction?.goalId) === Number(goalId)
    ) {
      return;
    }
    setBusyGoalAction({ goalId, action: "delete" });
    setNotice("");
    try {
      const updated = await deleteRoomGoal(validRoomId, goalId);
      applyAuthoritativeRoom(updated);
    } catch (error) {
      if (!isMountedRef.current) return;
      setNotice(getUserFriendlyRoomError(error, "Could not delete goal."));
      if (isVersionStaleConflict(error)) {
        void refreshLatestRoom();
      }
    } finally {
      if (isMountedRef.current) {
        setBusyGoalAction(null);
      }
    }
  }

  async function handleConfirmModalSubmit() {
    if (!validRoomId || !modalKind) return;
    setModalSubmitting(true);
    setModalError("");

    try {
      if (modalKind === "leave") {
        const result = await leaveRoom(validRoomId);
        wsControllerRef.current?.dispose();
        if (!isMountedRef.current) return;
        setModalKind(null);
        navigate("/rooms", { state: { roomNotice: result.message } });
      } else if (modalKind === "close") {
        const updated = await closeRoom(validRoomId);
        wsControllerRef.current?.dispose();
        if (!isMountedRef.current) return;
        applyAuthoritativeRoom(updated);
        setWsStatus("closed");
        setModalKind(null);
        setNotice("");
      }
    } catch (error) {
      if (!isMountedRef.current) return;
      setModalError(
        getUserFriendlyRoomError(error, "Could not complete room action.")
      );
      if (isVersionStaleConflict(error)) {
        void refreshLatestRoom();
      }
    } finally {
      if (isMountedRef.current) {
        setModalSubmitting(false);
      }
    }
  }

  const visibleInviteCode = getSafeVisibleInviteCode(room);
  const wsBadge = getConnectionStatusBadge(wsStatus, room);

  return (
    <div className="app-layout">
      <Navbar />
      <main className="container">
        <div className="detail-breadcrumb">
          <Link to="/rooms" className="text-link">
            ← Back to Study Rooms
          </Link>
        </div>

        {loading ? (
          <section className="card">
            <p className="muted-text">Loading study room...</p>
          </section>
        ) : pageError || !room ? (
          <section className="card">
            <h1 ref={pageHeadingRef} tabIndex={-1}>
              Study Room Unavailable
            </h1>
            <div className="error-banner" role="alert">
              {pageError || "Unable to load this study room."}
            </div>
            <Link to="/rooms" className="primary-button link-button">
              Return to Study Rooms
            </Link>
          </section>
        ) : (
          <>
            <section className="card room-header-card">
              <div className="room-header-top">
                <div className="room-header-title-block">
                  <div className="room-title-badges-row">
                    <h1 ref={pageHeadingRef} tabIndex={-1}>
                      {room.name}
                    </h1>
                    <span className={wsBadge.className}>{wsBadge.label}</span>
                    {room.my_role === "OWNER" && (
                      <span className="room-role-badge">Owner</span>
                    )}
                  </div>
                  {room.description && (
                    <p className="muted-text">{room.description}</p>
                  )}
                </div>

                <div className="room-header-actions">
                  {wsStatus === "disconnected" && canUseLiveWs && (
                    <button
                      type="button"
                      className="secondary-button small-btn"
                      onClick={() => wsControllerRef.current?.reconnectNow()}
                    >
                      Reconnect
                    </button>
                  )}

                  {canUseLiveWs && (
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() => {
                        setModalError("");
                        setModalKind("leave");
                      }}
                    >
                      Leave Room
                    </button>
                  )}

                  {canUseLiveWs && room.my_role === "OWNER" && (
                    <button
                      type="button"
                      className="danger-button"
                      onClick={() => {
                        setModalError("");
                        setModalKind("close");
                      }}
                    >
                      Close Room
                    </button>
                  )}
                </div>
              </div>

              {visibleInviteCode && (
                <div className="room-invite-bar">
                  <span className="muted-text">Invitation Code:</span>
                  <code className="invite-code-chip">{visibleInviteCode}</code>
                  <button
                    type="button"
                    className="secondary-button small-btn"
                    onClick={() => void handleCopyInvite(visibleInviteCode)}
                  >
                    {copiedInvite ? "Copied!" : "Copy Code"}
                  </button>
                </div>
              )}

              {room.is_read_only && (
                <div className="warning-banner room-readonly-banner" role="status">
                  {room.status === "CLOSED"
                    ? "This study room is closed. Timer controls, status updates, and goal edits are disabled, and the invitation code has been retired."
                    : "This study room has expired and is now read-only."}
                </div>
              )}

              {notice && !room.is_read_only && (
                <div className="info-banner" role="status" aria-live="polite">
                  {notice}
                </div>
              )}
            </section>

            <div className="room-workspace-grid">
              <div className="room-workspace-primary">
                <RoomTimerCard
                  room={room}
                  onTimerAction={handleTimerAction}
                  busyAction={busyTimerAction}
                  timerError={timerError}
                />

                <RoomGoalsCard
                  room={room}
                  currentUserId={user?.id}
                  onCreateGoal={handleCreateGoal}
                  onToggleGoal={handleToggleGoal}
                  onRenameGoal={handleRenameGoal}
                  onDeleteGoal={handleDeleteGoal}
                  busyGoalAction={busyGoalAction}
                  creatingGoal={creatingGoal}
                />
              </div>

              <aside className="room-workspace-sidebar">
                <RoomMembersCard
                  room={room}
                  currentUserId={user?.id}
                  onStatusChange={handleStatusChange}
                  updatingStatus={updatingStatus}
                />
              </aside>
            </div>
          </>
        )}

        <ConfirmModal
          isOpen={modalKind !== null}
          title={
            modalKind === "close"
              ? "Close Study Room?"
              : "Leave Study Room?"
          }
          description={
            modalKind === "close"
              ? "Closing this room stops the shared timer, ends live connections for all members, and prevents new joins or changes."
              : room?.my_role === "OWNER"
              ? "Because you are the current owner, leaving will automatically transfer ownership to the earliest remaining member — or close the room if nobody else remains."
              : "You will be removed from this room's active member list. You can rejoin later using the invitation code while the room remains active."
          }
          confirmLabel={modalKind === "close" ? "Close Room" : "Leave Room"}
          confirmingLabel={modalKind === "close" ? "Closing..." : "Leaving..."}
          confirmVariant={modalKind === "close" ? "danger" : "warning"}
          isConfirming={modalSubmitting}
          errorMessage={modalError}
          fallbackFocusRef={pageHeadingRef}
          onCancel={() => {
            if (!modalSubmitting) {
              setModalKind(null);
              setModalError("");
            }
          }}
          onConfirm={handleConfirmModalSubmit}
        />
      </main>
    </div>
  );
}
