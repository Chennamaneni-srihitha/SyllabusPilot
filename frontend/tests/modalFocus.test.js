import assert from "node:assert/strict";
import test from "node:test";
import {
  FOCUSABLE_SELECTOR,
  getFocusableElements,
  getNextTabFocusTarget,
  isFocusableCandidate,
  resolveRestoreFocusTarget,
  restoreModalFocus,
} from "../src/utils/modalFocus.js";

test("FOCUSABLE_SELECTOR and isFocusableCandidate filter disabled, hidden, and tabindex=-1 elements", () => {
  assert.match(FOCUSABLE_SELECTOR, /button:not\(:disabled\)/);
  assert.match(FOCUSABLE_SELECTOR, /select:not\(:disabled\)/);
  assert.match(FOCUSABLE_SELECTOR, /textarea:not\(:disabled\)/);

  const okBtn = { focus() {}, disabled: false, hidden: false, tabIndex: 0 };
  const disabledBtn = { focus() {}, disabled: true, hidden: false, tabIndex: 0 };
  const hiddenBtn = { focus() {}, disabled: false, hidden: true, tabIndex: 0 };
  const ariaHiddenBtn = {
    focus() {},
    disabled: false,
    getAttribute: (name) => (name === "aria-hidden" ? "true" : null),
  };
  const negTabIndex = { focus() {}, disabled: false, tabIndex: -1 };
  const invisibleRect = {
    focus() {},
    disabled: false,
    getClientRects: () => [],
  };

  assert.equal(isFocusableCandidate(okBtn), true);
  assert.equal(isFocusableCandidate(disabledBtn), false);
  assert.equal(isFocusableCandidate(hiddenBtn), false);
  assert.equal(isFocusableCandidate(ariaHiddenBtn), false);
  assert.equal(isFocusableCandidate(negTabIndex), false);
  assert.equal(isFocusableCandidate(invisibleRect), false);

  const mockContainer = {
    querySelectorAll(selector) {
      assert.equal(selector, FOCUSABLE_SELECTOR);
      return [okBtn, disabledBtn, invisibleRect];
    },
  };
  assert.deepEqual(getFocusableElements(mockContainer), [okBtn]);
});

test("getNextTabFocusTarget wraps Tab and Shift+Tab cleanly within modal boundaries", () => {
  const first = { id: "cancel-btn" };
  const middle = { id: "notes-input" };
  const last = { id: "confirm-btn" };
  const items = [first, middle, last];

  // Forward Tab on last element wraps to first
  assert.deepEqual(
    getNextTabFocusTarget({
      focusableElements: items,
      activeElement: last,
      shiftKey: false,
    }),
    { shouldPreventDefault: true, target: first }
  );

  // Backward Shift+Tab on first element wraps to last
  assert.deepEqual(
    getNextTabFocusTarget({
      focusableElements: items,
      activeElement: first,
      shiftKey: true,
    }),
    { shouldPreventDefault: true, target: last }
  );

  // Middle element allows normal browser Tab traversal
  assert.deepEqual(
    getNextTabFocusTarget({
      focusableElements: items,
      activeElement: middle,
      shiftKey: false,
    }),
    { shouldPreventDefault: false, target: null }
  );

  // Focus outside dialog moves back inside
  assert.deepEqual(
    getNextTabFocusTarget({
      focusableElements: items,
      activeElement: { id: "outside" },
      shiftKey: false,
    }),
    { shouldPreventDefault: true, target: first }
  );
  assert.deepEqual(
    getNextTabFocusTarget({
      focusableElements: items,
      activeElement: { id: "outside" },
      shiftKey: true,
    }),
    { shouldPreventDefault: true, target: last }
  );

  // Single focusable element traps focus onto itself
  assert.deepEqual(
    getNextTabFocusTarget({
      focusableElements: [first],
      activeElement: first,
      shiftKey: false,
    }),
    { shouldPreventDefault: true, target: first }
  );
});

test("resolveRestoreFocusTarget and restoreModalFocus restore trigger element or safe fallback when trigger was deleted", () => {
  let focusedId = null;
  const triggerBtn = {
    id: "delete-topic-5",
    disabled: false,
    tabIndex: 0,
    focus() {
      focusedId = this.id;
    },
  };
  const fallbackSection = {
    id: "topics-heading",
    tabIndex: -1,
    focus() {
      focusedId = this.id;
    },
  };

  // Trigger still in DOM -> focuses triggerBtn
  const mountedSet = new Set([triggerBtn, fallbackSection]);
  const restored = restoreModalFocus({
    previousElement: triggerBtn,
    fallbackElement: fallbackSection,
    containsElement: (el) => mountedSet.has(el),
  });
  assert.equal(restored, triggerBtn);
  assert.equal(focusedId, "delete-topic-5");

  // Trigger was deleted from DOM -> focuses fallbackSection (even with tabIndex=-1)
  focusedId = null;
  mountedSet.delete(triggerBtn);
  assert.equal(
    resolveRestoreFocusTarget({
      previousElement: triggerBtn,
      fallbackElement: fallbackSection,
      containsElement: (el) => mountedSet.has(el),
    }),
    fallbackSection
  );
  const fallbackRestored = restoreModalFocus({
    previousElement: triggerBtn,
    fallbackElement: fallbackSection,
    containsElement: (el) => mountedSet.has(el),
  });
  assert.equal(fallbackRestored, fallbackSection);
  assert.equal(focusedId, "topics-heading");

  // Neither mounted -> safely returns null without throwing
  assert.equal(
    restoreModalFocus({
      previousElement: triggerBtn,
      fallbackElement: fallbackSection,
      containsElement: () => false,
    }),
    null
  );
});

test("getNextTabFocusTarget blocks focus escape when all dialog controls are disabled during async confirmation", () => {
  assert.deepEqual(
    getNextTabFocusTarget({
      focusableElements: [],
      activeElement: { id: "dialog-root" },
      shiftKey: false,
    }),
    { shouldPreventDefault: true, target: null }
  );
  assert.deepEqual(
    getNextTabFocusTarget({
      focusableElements: [],
      activeElement: { id: "dialog-root" },
      shiftKey: true,
    }),
    { shouldPreventDefault: true, target: null }
  );
});
