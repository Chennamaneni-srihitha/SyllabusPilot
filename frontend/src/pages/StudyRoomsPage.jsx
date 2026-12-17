import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { createRoom, joinRoom, listRooms } from "../api/rooms.js";
import Navbar from "../components/Navbar.jsx";
import {
  DEFAULT_ROOM_TIMER_MINUTES,
  MAX_ROOM_TIMER_MINUTES,
  MIN_ROOM_TIMER_MINUTES,
  validateRoomTimerMinutes,
} from "../utils/sharedRoomTimer.js";
import {
  getSafeVisibleInviteCode,
  getUserFriendlyRoomError,
  normalizeInviteInput,
} from "../utils/studyRoomState.js";

const EXPIRY_OPTIONS = [
  { value: "", label: "No automatic expiration" },
  { value: "2", label: "Expire in 2 hours" },
  { value: "6", label: "Expire in 6 hours" },
  { value: "24", label: "Expire in 24 hours" },
  { value: "72", label: "Expire in 3 days" },
];

function getRoomBadge(room) {
  if (room.status === "CLOSED") {
    return { label: "Closed", className: "status-pill status-missed" };
  }
  if (room.is_expired || room.is_read_only) {
    return { label: "Expired (Read-Only)", className: "status-pill status-warning" };
  }
  return { label: "Active", className: "status-pill status-completed" };
}

export default function StudyRoomsPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const roomNameInputId = useId();
  const roomDescriptionInputId = useId();
  const defaultMinutesInputId = useId();
  const expiresInputId = useId();
  const inviteCodeInputId = useId();

  const [rooms, setRooms] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [bannerNotice, setBannerNotice] = useState(
    () => location.state?.roomNotice || ""
  );

  // Create room form state
  const [roomName, setRoomName] = useState("");
  const [roomDescription, setRoomDescription] = useState("");
  const [defaultMinutes, setDefaultMinutes] = useState(
    String(DEFAULT_ROOM_TIMER_MINUTES)
  );
  const [expiresInHours, setExpiresInHours] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState("");

  // Join room form state (kept strictly in component memory, never localStorage)
  const [inviteCode, setInviteCode] = useState("");
  const [joining, setJoining] = useState(false);
  const [joinError, setJoinError] = useState("");

  // Copy feedback for room cards
  const [copiedRoomId, setCopiedRoomId] = useState(null);
  const copyTimerRef = useRef(null);
  const isMountedRef = useRef(true);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      if (copyTimerRef.current) {
        clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const fetchRooms = useCallback(async (signal = undefined) => {
    setLoading(true);
    setLoadError("");
    try {
      const data = await listRooms({ signal });
      if (!isMountedRef.current) return;
      setRooms(Array.isArray(data) ? data : []);
    } catch (error) {
      if (error?.name === "AbortError" || !isMountedRef.current) return;
      setLoadError(
        getUserFriendlyRoomError(error, "Unable to load your study rooms right now.")
      );
    } finally {
      if (isMountedRef.current && !signal?.aborted) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void fetchRooms(controller.signal);
    return () => controller.abort();
  }, [fetchRooms]);

  async function handleCreateSubmit(event) {
    event.preventDefault();
    setCreateError("");
    setBannerNotice("");

    const trimmedName = roomName.trim();
    if (!trimmedName) {
      setCreateError("Please enter a study room name.");
      return;
    }

    const durationCheck = validateRoomTimerMinutes(defaultMinutes);
    if (!durationCheck.valid) {
      setCreateError(durationCheck.error);
      return;
    }

    setCreating(true);
    try {
      const created = await createRoom({
        name: trimmedName,
        description: roomDescription,
        expiresInHours: expiresInHours || null,
        defaultTimerMinutes: durationCheck.minutes,
      });
      if (!isMountedRef.current) return;
      navigate(`/rooms/${created.id}`);
    } catch (error) {
      if (!isMountedRef.current) return;
      setCreateError(
        getUserFriendlyRoomError(error, "Could not create study room.")
      );
    } finally {
      if (isMountedRef.current) {
        setCreating(false);
      }
    }
  }

  async function handleJoinSubmit(event) {
    event.preventDefault();
    setJoinError("");
    setBannerNotice("");

    const compact = inviteCode.replace(/[\s-]+/g, "").toUpperCase();
    if (compact.length < 4) {
      setJoinError("Enter an invitation code with at least 4 characters.");
      return;
    }

    setJoining(true);
    try {
      const joined = await joinRoom(compact);
      if (!isMountedRef.current) return;
      setInviteCode("");
      navigate(`/rooms/${joined.id}`);
    } catch (error) {
      if (!isMountedRef.current) return;
      setJoinError(
        getUserFriendlyRoomError(
          error,
          "Could not join room. Check the invitation code and try again."
        )
      );
    } finally {
      if (isMountedRef.current) {
        setJoining(false);
      }
    }
  }

  async function handleCopyInvite(roomId, visibleCode) {
    if (!visibleCode || !navigator?.clipboard?.writeText) return;
    try {
      await navigator.clipboard.writeText(visibleCode);
      if (!isMountedRef.current) return;
      setCopiedRoomId(roomId);
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
      copyTimerRef.current = setTimeout(() => {
        if (isMountedRef.current) {
          setCopiedRoomId(null);
        }
      }, 2000);
    } catch {
      // Clipboard permissions may be blocked; code remains visible to copy manually.
    }
  }

  return (
    <div className="app-layout">
      <Navbar />
      <main className="container">
        <section className="page-header">
          <div>
            <h1>Collaborative Study Rooms</h1>
            <p className="muted-text">
              Create a private study room or join classmates with an invitation code
              to synchronize focus rounds, live presence, and group goals.
            </p>
          </div>
        </section>

        {bannerNotice && (
          <div className="success-banner" role="status" aria-live="polite">
            {bannerNotice}
          </div>
        )}

        <section className="rooms-lobby-grid" aria-label="Create or join a study room">
          <div className="card">
            <h2>Create a Study Room</h2>
            <p className="muted-text room-card-subtitle">
              Start a private room and share its invitation code with your study group.
            </p>

            {createError && (
              <div className="error-banner" role="alert">
                {createError}
              </div>
            )}

            <form className="stack-form" onSubmit={handleCreateSubmit}>
              <div className="form-field">
                <label htmlFor={roomNameInputId}>Room Name</label>
                <input
                  id={roomNameInputId}
                  type="text"
                  maxLength={120}
                  value={roomName}
                  onChange={(e) => setRoomName(e.target.value)}
                  placeholder="e.g., CS 201 Midterm Sprint"
                  required
                />
              </div>

              <div className="form-field">
                <label htmlFor={roomDescriptionInputId}>
                  Description (Optional)
                </label>
                <textarea
                  id={roomDescriptionInputId}
                  className="session-notes-textarea"
                  rows={2}
                  maxLength={500}
                  value={roomDescription}
                  onChange={(e) => setRoomDescription(e.target.value)}
                  placeholder="What are you working on together?"
                />
              </div>

              <div className="rooms-form-split">
                <div className="form-field">
                  <label htmlFor={defaultMinutesInputId}>
                    Default Timer (Minutes)
                  </label>
                  <input
                    id={defaultMinutesInputId}
                    type="number"
                    min={MIN_ROOM_TIMER_MINUTES}
                    max={MAX_ROOM_TIMER_MINUTES}
                    step={1}
                    value={defaultMinutes}
                    onChange={(e) => setDefaultMinutes(e.target.value)}
                    required
                  />
                </div>

                <div className="form-field">
                  <label htmlFor={expiresInputId}>Room Expiration</label>
                  <select
                    id={expiresInputId}
                    value={expiresInHours}
                    onChange={(e) => setExpiresInHours(e.target.value)}
                  >
                    {EXPIRY_OPTIONS.map((opt) => (
                      <option key={opt.value || "never"} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <button
                type="submit"
                className="primary-button"
                disabled={creating}
              >
                {creating ? "Creating Room..." : "Create Study Room"}
              </button>
            </form>
          </div>

          <div className="card">
            <h2>Join with Invitation Code</h2>
            <p className="muted-text room-card-subtitle">
              Rooms are private and accessible only with an active invitation code.
            </p>

            {joinError && (
              <div className="error-banner" role="alert">
                {joinError}
              </div>
            )}

            <form className="stack-form" onSubmit={handleJoinSubmit}>
              <div className="form-field">
                <label htmlFor={inviteCodeInputId}>Invitation Code</label>
                <input
                  id={inviteCodeInputId}
                  type="text"
                  maxLength={32}
                  value={inviteCode}
                  onChange={(e) => {
                    setInviteCode(normalizeInviteInput(e.target.value));
                    setJoinError("");
                  }}
                  placeholder="e.g., AB12CD34"
                  autoComplete="off"
                  spellCheck={false}
                  required
                />
              </div>

              <button type="submit" className="primary-button" disabled={joining}>
                {joining ? "Joining..." : "Join Study Room"}
              </button>
            </form>
          </div>
        </section>

        <section className="card" aria-labelledby="my-rooms-heading">
          <div className="section-title-row">
            <div>
              <h2 id="my-rooms-heading">My Study Rooms</h2>
              <p className="muted-text room-card-subtitle">
                Active rooms you belong to and closed rooms from past sessions.
              </p>
            </div>
            <button
              type="button"
              className="secondary-button small-btn"
              disabled={loading}
              onClick={() => void fetchRooms()}
            >
              {loading ? "Refreshing..." : "Refresh"}
            </button>
          </div>

          {loadError && (
            <div className="error-banner" role="alert">
              {loadError}
            </div>
          )}

          {loading ? (
            <p className="muted-text">Loading study rooms...</p>
          ) : rooms.length === 0 ? (
            <div className="rooms-empty-state">
              <p className="muted-text">
                You are not in any study rooms yet. Create one above or enter a
                classmate&apos;s invitation code to get started.
              </p>
            </div>
          ) : (
            <div className="rooms-list-grid">
              {rooms.map((room) => {
                const badge = getRoomBadge(room);
                const visibleCode = getSafeVisibleInviteCode(room);

                return (
                  <article key={room.id} className="room-summary-card">
                    <div className="room-summary-header">
                      <div className="room-summary-titles">
                        <h3>{room.name}</h3>
                        <div className="room-summary-badges">
                          <span className={badge.className}>{badge.label}</span>
                          <span className="room-role-badge">
                            {room.my_role === "OWNER" ? "Owner" : "Member"}
                          </span>
                          {room.has_left && (
                            <span className="status-pill status-neutral">
                              Past Member
                            </span>
                          )}
                        </div>
                      </div>
                    </div>

                    {room.description && (
                      <p className="muted-text room-summary-desc">
                        {room.description}
                      </p>
                    )}

                    <div className="room-summary-metrics">
                      <span>Owner: {room.owner_name}</span>
                      <span>
                        {room.active_member_count}{" "}
                        {room.active_member_count === 1 ? "member" : "members"}
                      </span>
                      <span>Goals: {room.goal_completion_pct}%</span>
                      <span>
                        {room.completed_rounds}{" "}
                        {room.completed_rounds === 1 ? "round" : "rounds"}
                      </span>
                    </div>

                    <div className="room-summary-footer">
                      {visibleCode ? (
                        <div className="invite-code-pill-group">
                          <code className="invite-code-chip">{visibleCode}</code>
                          <button
                            type="button"
                            className="secondary-button small-btn"
                            onClick={() => void handleCopyInvite(room.id, visibleCode)}
                          >
                            {copiedRoomId === room.id ? "Copied!" : "Copy Code"}
                          </button>
                        </div>
                      ) : (
                        <span className="muted-text">
                          {room.is_read_only
                            ? "Read-only archive (invite disabled)"
                            : "Invite unavailable"}
                        </span>
                      )}

                      <Link
                        to={`/rooms/${room.id}`}
                        className="primary-button small-btn link-button"
                      >
                        {room.is_read_only ? "View Summary" : "Open Room"}
                      </Link>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
