import { useId } from "react";
import { canMutateRoom } from "../utils/studyRoomState.js";

const STATUS_OPTIONS = [
  { value: "STUDYING", label: "Studying" },
  { value: "BREAK", label: "Taking a Break" },
  { value: "AWAY", label: "Away" },
];

function formatStudyStatusLabel(statusValue) {
  const match = STATUS_OPTIONS.find((item) => item.value === statusValue);
  return match ? match.label : "Away";
}

function getStudyStatusBadgeClass(statusValue) {
  if (statusValue === "STUDYING") {
    return "status-pill status-completed";
  }
  if (statusValue === "BREAK") {
    return "status-pill status-warning";
  }
  return "status-pill status-neutral";
}

function getInitials(displayName) {
  const parts = String(displayName || "Student")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (parts.length === 0) return "ST";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

export default function RoomMembersCard({
  room,
  currentUserId,
  onStatusChange,
  updatingStatus = false,
}) {
  const headingId = useId();
  const members = Array.isArray(room?.members) ? room.members : [];
  const editable = canMutateRoom(room);
  const myMember = members.find(
    (member) => Number(member.user_id) === Number(currentUserId)
  );
  const onlineCount = members.filter((member) => member.is_connected).length;

  return (
    <section className="card room-members-card" aria-labelledby={headingId}>
      <div className="section-title-row">
        <div>
          <h2 id={headingId}>Room Members</h2>
          <p className="muted-text room-card-subtitle">
            {members.length} active {members.length === 1 ? "member" : "members"} ·{" "}
            {onlineCount} online
          </p>
        </div>
      </div>

      {myMember && (
        <div className="room-my-status-box">
          <span className="room-status-label">Your Status</span>
          <div
            className="room-status-switcher"
            role="group"
            aria-label="Update your study status"
          >
            {STATUS_OPTIONS.map((option) => {
              const isSelected = myMember.study_status === option.value;
              return (
                <button
                  key={option.value}
                  type="button"
                  className={`secondary-button small-btn ${
                    isSelected ? "preset-active" : ""
                  }`}
                  aria-pressed={isSelected}
                  disabled={!editable || updatingStatus}
                  onClick={() => onStatusChange(option.value)}
                >
                  {option.label}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {members.length === 0 ? (
        <p className="muted-text">No active members in this room.</p>
      ) : (
        <ul className="room-members-list">
          {members.map((member) => {
            const isSelf = Number(member.user_id) === Number(currentUserId);
            return (
              <li key={member.id} className="room-member-row">
                <div className="room-member-identity">
                  <span className="room-member-avatar" aria-hidden="true">
                    {getInitials(member.display_name)}
                  </span>
                  <div className="room-member-text">
                    <div className="room-member-name-row">
                      <span className="room-member-name">
                        {member.display_name}
                        {isSelf ? " (You)" : ""}
                      </span>
                      {member.role === "OWNER" && (
                        <span className="room-role-badge">Owner</span>
                      )}
                    </div>
                    <span className="room-presence-text">
                      <span
                        className={`presence-dot ${
                          member.is_connected ? "online" : "offline"
                        }`}
                        aria-hidden="true"
                      />
                      {member.is_connected ? "Online" : "Offline"}
                    </span>
                  </div>
                </div>

                <span className={getStudyStatusBadgeClass(member.study_status)}>
                  {formatStudyStatusLabel(member.study_status)}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
