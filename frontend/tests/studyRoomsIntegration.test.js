import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_SRC = path.resolve(__dirname, "../src");

function readSrc(relPath) {
  return fs.readFileSync(path.join(FRONTEND_SRC, relPath), "utf8");
}

test("App.jsx and Navbar.jsx wire protected Study Rooms routes and navigation", () => {
  const appSource = readSrc("App.jsx");
  const navbarSource = readSrc("components/Navbar.jsx");

  assert.match(appSource, /path="\/rooms"/);
  assert.match(appSource, /path="\/rooms\/:roomId"/);
  assert.match(appSource, /<StudyRoomsPage\s*\/>/);
  assert.match(appSource, /<StudyRoomDetailPage\s*\/>/);
  assert.match(navbarSource, /to="\/rooms"/);
  assert.match(navbarSource, /Study Rooms/);
});

test("StudyRoomsPage and StudyRoomDetailPage uphold security, ConfirmModal, and no-localStorage rules", () => {
  const roomsPage = readSrc("pages/StudyRoomsPage.jsx");
  const detailPage = readSrc("pages/StudyRoomDetailPage.jsx");
  const timerCard = readSrc("components/RoomTimerCard.jsx");

  // Invite codes must never be stored in localStorage or sessionStorage.
  assert.equal(
    /\b(?:localStorage|sessionStorage)\s*\.\s*(?:getItem|setItem|removeItem)\b/.test(
      roomsPage
    ),
    false
  );
  assert.equal(
    /\b(?:localStorage|sessionStorage)\s*\.\s*(?:getItem|setItem|removeItem)\b/.test(
      detailPage
    ),
    false
  );

  // StudyRoomDetailPage reuses ConfirmModal, reconcileRoomState, and WS controller dispose cleanup.
  assert.match(detailPage, /ConfirmModal/);
  assert.match(detailPage, /reconcileRoomState/);
  assert.match(detailPage, /controller\.dispose\(\)/);
  assert.match(detailPage, /getSafeVisibleInviteCode/);

  // Shared RoomTimerCard never triggers automatic completion at zero.
  assert.equal(/onTimerAction\(\s*\{\s*action:\s*"complete"\s*\}\s*\)/.test(timerCard), true);
  assert.equal(/hasReachedZero[\s\S]{0,120}onTimerAction/.test(timerCard), false);
});

test("Stage 6D UI defect regressions stay fixed (stack-form/form-field, goal action loading, single read-only banner)", () => {
  const roomsPage = readSrc("pages/StudyRoomsPage.jsx");
  const detailPage = readSrc("pages/StudyRoomDetailPage.jsx");
  const goalsCard = readSrc("components/RoomGoalsCard.jsx");

  // Defect 1: StudyRoomsPage uses stack-form and form-field classes rather than undefined auth-form.
  assert.equal(/auth-form/.test(roomsPage), false);
  assert.match(roomsPage, /className="stack-form"/);
  assert.match(roomsPage, /className="form-field"/);

  // Defect 2: Goal actions distinguish toggle, rename, and delete loading indicators.
  assert.match(detailPage, /action:\s*"toggle"/);
  assert.match(detailPage, /action:\s*"rename"/);
  assert.match(detailPage, /action:\s*"delete"/);
  assert.match(goalsCard, /isDeleting\s*\?\s*"Removing\.\.\."\s*:\s*"Delete"/);
  assert.match(goalsCard, /isRenaming\s*\?\s*"Saving\.\.\."\s*:\s*"Save"/);
  assert.match(goalsCard, /isToggling\s*\?/);

  // Defect 3: Read-only rooms do not render a duplicate info-banner alongside room-readonly-banner.
  assert.match(detailPage, /\{notice\s*&&\s*!room\.is_read_only\s*&&/);
});
