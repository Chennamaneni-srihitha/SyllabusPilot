/**
 * Computes a responsive pixel width for Google Identity Services' `renderButton`
 * within GSI's supported [200, 300] bounds so the button fits inside narrow
 * mobile auth cards (e.g. 320px and 375px viewports) without overflow.
 */

export const GOOGLE_BUTTON_MIN_WIDTH = 200;
export const GOOGLE_BUTTON_MAX_WIDTH = 300;
export const GOOGLE_BUTTON_DEFAULT_WIDTH = 280;

export function computeGoogleButtonWidth(containerWidth) {
  const numericWidth = Number(containerWidth);
  if (!Number.isFinite(numericWidth) || numericWidth <= 0) {
    return GOOGLE_BUTTON_DEFAULT_WIDTH;
  }

  return Math.max(
    GOOGLE_BUTTON_MIN_WIDTH,
    Math.min(GOOGLE_BUTTON_MAX_WIDTH, Math.floor(numericWidth))
  );
}
