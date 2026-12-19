export const THEME_STORAGE_KEY = "syllabuspilot_theme";
export const DEFAULT_THEME = "light";
export const SUPPORTED_THEMES = new Set(["light", "dark"]);

export function normalizeTheme(value) {
  const cleaned = typeof value === "string" ? value.trim().toLowerCase() : "";
  return SUPPORTED_THEMES.has(cleaned) ? cleaned : DEFAULT_THEME;
}

export function getNextTheme(currentTheme) {
  return normalizeTheme(currentTheme) === "dark" ? "light" : "dark";
}

function getSafeStorage(storage) {
  if (storage !== undefined) {
    return storage;
  }
  if (typeof globalThis !== "undefined" && "localStorage" in globalThis) {
    return globalThis.localStorage;
  }
  return null;
}

export function readStoredTheme(storage) {
  const target = getSafeStorage(storage);
  if (!target || typeof target.getItem !== "function") {
    return DEFAULT_THEME;
  }
  try {
    return normalizeTheme(target.getItem(THEME_STORAGE_KEY));
  } catch {
    return DEFAULT_THEME;
  }
}

export function persistTheme(theme, storage) {
  const normalized = normalizeTheme(theme);
  const target = getSafeStorage(storage);
  if (!target || typeof target.setItem !== "function") {
    return normalized;
  }
  try {
    target.setItem(THEME_STORAGE_KEY, normalized);
  } catch {
    // Ignore storage quota or private-browsing write errors without breaking theme state.
  }
  return normalized;
}

export function applyThemeToDocument(theme, rootElement) {
  const normalized = normalizeTheme(theme);
  const target =
    rootElement !== undefined
      ? rootElement
      : typeof document !== "undefined"
        ? document.documentElement
        : null;
  if (!target) {
    return normalized;
  }
  if (typeof target.setAttribute === "function") {
    target.setAttribute("data-theme", normalized);
  } else if (target.dataset) {
    target.dataset.theme = normalized;
  }
  if (target.style) {
    target.style.colorScheme = normalized;
  }
  return normalized;
}
