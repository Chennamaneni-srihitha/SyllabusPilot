import assert from "node:assert/strict";
import test from "node:test";
import {
  canManageGoal,
  canMutateRoom,
  getSafeVisibleInviteCode,
  getUserFriendlyRoomError,
  isVersionStaleConflict,
  reconcileRoomState,
} from "../src/utils/studyRoomState.js";

test("reconcileRoomState ignores stale REST/WS snapshots with older state_version or timestamps", () => {
  const v5 = {
    id: 10,
    state_version: 5,
    is_read_only: false,
    server_now_utc: "2026-12-16T12:00:05Z",
    name: "Updated Room",
  };
  const staleV4 = {
    id: 10,
    state_version: 4,
    is_read_only: false,
    server_now_utc: "2026-12-16T12:00:06Z",
    name: "Older Version",
  };
  const staleSameVersionEarlierTime = {
    id: 10,
    state_version: 5,
    is_read_only: false,
    server_now_utc: "2026-12-16T12:00:04Z",
    name: "Earlier Timestamp",
  };
  const expiredSameVersion = {
    id: 10,
    state_version: 5,
    is_read_only: true,
    server_now_utc: "2026-12-16T12:00:05Z",
    invite_code: null,
  };
  const newerV6 = {
    id: 10,
    state_version: 6,
    is_read_only: false,
    server_now_utc: "2026-12-16T12:00:07Z",
    name: "Newest Version",
  };

  assert.equal(reconcileRoomState(v5, staleV4), v5);
  assert.equal(reconcileRoomState(v5, staleSameVersionEarlierTime), v5);
  assert.equal(reconcileRoomState(v5, expiredSameVersion), expiredSameVersion);
  assert.equal(reconcileRoomState(v5, newerV6), newerV6);
});

test("getSafeVisibleInviteCode, canMutateRoom, and canManageGoal enforce privacy & permission rules", () => {
  const activeOwnerRoom = {
    id: 1,
    status: "ACTIVE",
    is_expired: false,
    is_read_only: false,
    has_left: false,
    my_role: "OWNER",
    invite_code: "ABCD1234",
  };
  const activeMemberRoom = { ...activeOwnerRoom, my_role: "MEMBER" };
  const closedRoom = { ...activeOwnerRoom, status: "CLOSED", is_read_only: true };
  const expiredRoom = { ...activeOwnerRoom, is_expired: true, is_read_only: true };
  const leftRoom = { ...activeOwnerRoom, has_left: true };

  assert.equal(getSafeVisibleInviteCode(activeOwnerRoom), "ABCD1234");
  assert.equal(getSafeVisibleInviteCode(closedRoom), null);
  assert.equal(getSafeVisibleInviteCode(expiredRoom), null);
  assert.equal(getSafeVisibleInviteCode(leftRoom), null);

  assert.equal(canMutateRoom(activeMemberRoom), true);
  assert.equal(canMutateRoom(closedRoom), false);
  assert.equal(canMutateRoom(expiredRoom), false);

  const bobsGoal = { id: 9, created_by_user_id: 22 };
  assert.equal(canManageGoal(activeMemberRoom, bobsGoal, 22), true);
  assert.equal(canManageGoal(activeMemberRoom, bobsGoal, 99), false);
  assert.equal(canManageGoal(activeOwnerRoom, bobsGoal, 99), true);
  assert.equal(canManageGoal(closedRoom, bobsGoal, 22), false);
});

test("friendly error formatting suppresses tracebacks/tokens and detects 409 conflicts", () => {
  assert.equal(isVersionStaleConflict({ status: 409 }), true);
  assert.equal(isVersionStaleConflict({ status: 404 }), false);
  assert.equal(
    getUserFriendlyRoomError(new Error("Traceback (most recent call last)..."), "Safe fallback"),
    "Safe fallback"
  );
  assert.equal(
    getUserFriendlyRoomError(new Error("This study room is closed."), "Safe fallback"),
    "This study room is closed."
  );
});
