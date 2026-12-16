/**
 * Pure modal focus-management utilities.
 *
 * Designed so focus selection, wrapping, and safe restoration logic can be tested
 * cleanly in Node without DOM-testing dependencies, while browser tests verify
 * real DOM focus movement and screen-reader behavior end to end.
 */

export const FOCUSABLE_SELECTOR =
  'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])';

export function isFocusableCandidate(element) {
  if (!element || typeof element !== "object") {
    return false;
  }
  if (element.disabled === true || element.hidden === true) {
    return false;
  }
  if (typeof element.getAttribute === "function") {
    if (element.getAttribute("aria-hidden") === "true") {
      return false;
    }
    const rawTabIndex = element.getAttribute("tabindex");
    if (rawTabIndex !== null && Number(rawTabIndex) < 0) {
      return false;
    }
  }
  if (typeof element.tabIndex === "number" && element.tabIndex < 0) {
    return false;
  }
  if (typeof element.getClientRects === "function") {
    const rects = element.getClientRects();
    if (!rects || rects.length === 0) {
      return false;
    }
  }
  return true;
}

export function getFocusableElements(container) {
  if (!container || typeof container.querySelectorAll !== "function") {
    return [];
  }
  return Array.from(container.querySelectorAll(FOCUSABLE_SELECTOR)).filter(
    isFocusableCandidate
  );
}

export function getNextTabFocusTarget({
  focusableElements = [],
  activeElement = null,
  shiftKey = false,
} = {}) {
  if (!Array.isArray(focusableElements) || focusableElements.length === 0) {
    return {
      shouldPreventDefault: true,
      target: null,
    };
  }

  if (focusableElements.length === 1) {
    return {
      shouldPreventDefault: true,
      target: focusableElements[0],
    };
  }

  const currentIndex = focusableElements.indexOf(activeElement);
  const first = focusableElements[0];
  const last = focusableElements[focusableElements.length - 1];

  if (currentIndex === -1) {
    return {
      shouldPreventDefault: true,
      target: shiftKey ? last : first,
    };
  }

  if (!shiftKey && currentIndex === focusableElements.length - 1) {
    return {
      shouldPreventDefault: true,
      target: first,
    };
  }

  if (shiftKey && currentIndex === 0) {
    return {
      shouldPreventDefault: true,
      target: last,
    };
  }

  return {
    shouldPreventDefault: false,
    target: null,
  };
}

function defaultContainsElement(element) {
  if (
    typeof document !== "undefined" &&
    typeof document.contains === "function"
  ) {
    return document.contains(element);
  }
  return Boolean(element);
}

function isProgrammaticallyFocusableElement(element, containsFn) {
  if (!element || typeof element.focus !== "function") {
    return false;
  }
  if (element.disabled === true || element.hidden === true) {
    return false;
  }
  return Boolean(containsFn(element));
}

export function resolveRestoreFocusTarget({
  previousElement = null,
  fallbackElement = null,
  containsElement = null,
} = {}) {
  const containsFn =
    typeof containsElement === "function" ? containsElement : defaultContainsElement;

  if (
    previousElement &&
    isProgrammaticallyFocusableElement(previousElement, containsFn) &&
    isFocusableCandidate(previousElement)
  ) {
    return previousElement;
  }

  if (
    fallbackElement &&
    isProgrammaticallyFocusableElement(fallbackElement, containsFn)
  ) {
    return fallbackElement;
  }

  return null;
}

export function restoreModalFocus(options = {}) {
  const target = resolveRestoreFocusTarget(options);
  if (!target) {
    return null;
  }
  try {
    target.focus();
    return target;
  } catch {
    return null;
  }
}
