import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  DEFAULT_THEME,
  THEME_STORAGE_KEY,
  applyThemeToDocument,
  getNextTheme,
  normalizeTheme,
  persistTheme,
  readStoredTheme,
} from "../src/utils/theme.js";

const testDir = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(testDir, "..");

function readFrontendFile(relPath) {
  return fs.readFileSync(path.join(frontendRoot, relPath), "utf8");
}

test("normalizeTheme defaults first-time or invalid values to light mode", () => {
  assert.equal(DEFAULT_THEME, "light");
  assert.equal(normalizeTheme(undefined), "light");
  assert.equal(normalizeTheme(null), "light");
  assert.equal(normalizeTheme(""), "light");
  assert.equal(normalizeTheme("sepia"), "light");
  assert.equal(normalizeTheme("DARK"), "dark");
  assert.equal(normalizeTheme(" dark "), "dark");
  assert.equal(normalizeTheme("light"), "light");
});

test("getNextTheme toggles cleanly between light and dark", () => {
  assert.equal(getNextTheme("light"), "dark");
  assert.equal(getNextTheme("dark"), "light");
  assert.equal(getNextTheme("unexpected"), "dark");
});

test("readStoredTheme and persistTheme round-trip safely and tolerate storage errors", () => {
  const store = new Map();
  const mockStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, v),
  };

  assert.equal(readStoredTheme(mockStorage), "light");
  persistTheme("dark", mockStorage);
  assert.equal(store.get(THEME_STORAGE_KEY), "dark");
  assert.equal(readStoredTheme(mockStorage), "dark");

  persistTheme("invalid", mockStorage);
  assert.equal(readStoredTheme(mockStorage), "light");

  const brokenStorage = {
    getItem: () => {
      throw new Error("Blocked");
    },
    setItem: () => {
      throw new Error("Quota exceeded");
    },
  };
  assert.equal(readStoredTheme(brokenStorage), "light");
  assert.equal(persistTheme("dark", brokenStorage), "dark");
});

test("applyThemeToDocument sets data-theme and colorScheme for light and dark modes", () => {
  const attrs = {};
  const mockRoot = {
    setAttribute: (name, value) => {
      attrs[name] = value;
    },
    style: {},
  };

  applyThemeToDocument("dark", mockRoot);
  assert.equal(attrs["data-theme"], "dark");
  assert.equal(mockRoot.style.colorScheme, "dark");

  applyThemeToDocument("light", mockRoot);
  assert.equal(attrs["data-theme"], "light");
  assert.equal(mockRoot.style.colorScheme, "light");
});

test("index.html initializes saved theme before first paint without flashing light mode", () => {
  const html = readFrontendFile("index.html");
  assert.match(html, /syllabuspilot_theme/);
  assert.match(html, /data-theme/);
  assert.match(html, /colorScheme/);
});

test("AuthContext logout never clears the user's saved theme preference", () => {
  const authSource = readFrontendFile("src/context/AuthContext.jsx");
  assert.doesNotMatch(authSource, /syllabuspilot_theme/);
  assert.doesNotMatch(authSource, /localStorage\.clear/);
});

test("ThemeToggle exposes accessible button semantics and ThemeContext syncs document & storage", () => {
  const toggleSource = readFrontendFile("src/components/ThemeToggle.jsx");
  assert.match(toggleSource, /type="button"/);
  assert.match(toggleSource, /aria-pressed=/);
  assert.match(toggleSource, /aria-label=/);

  const contextSource = readFrontendFile("src/context/ThemeContext.jsx");
  assert.match(contextSource, /applyThemeToDocument/);
  assert.match(contextSource, /persistTheme/);
  assert.match(contextSource, /storage/);
});

test("Theme toggle is wired into App, Navbar, LoginPage, RegisterPage, SettingsPage, and GoogleAuthButton", () => {
  const appSource = readFrontendFile("src/App.jsx");
  assert.match(appSource, /ThemeProvider/);

  for (const filePath of [
    "src/components/Navbar.jsx",
    "src/pages/LoginPage.jsx",
    "src/pages/RegisterPage.jsx",
    "src/pages/SettingsPage.jsx",
  ]) {
    const content = readFrontendFile(filePath);
    assert.match(content, /ThemeToggle/, `${filePath} should render ThemeToggle`);
  }

  const googleBtnSource = readFrontendFile("src/components/GoogleAuthButton.jsx");
  assert.match(googleBtnSource, /useTheme/);
  assert.match(googleBtnSource, /filled_black/);
});

test("global.css defines dark theme tokens, color-scheme, reduced-motion guard, and avoids light card/input leaks", () => {
  const css = readFrontendFile("src/styles/global.css");
  assert.match(css, /\[data-theme="dark"\]/);
  assert.match(css, /color-scheme:\s*dark/);
  assert.match(css, /prefers-reduced-motion:\s*reduce/);
  assert.doesNotMatch(css, /\*\s*\{[^}]*transition\s*:/);

  // Check outside :root default variable block that surfaces/inputs do not hardcode white backgrounds.
  const darkBlockIndex = css.indexOf("[data-theme=\"dark\"]");
  assert.ok(darkBlockIndex > 0);
  const afterRoot = css.slice(darkBlockIndex);
  assert.doesNotMatch(afterRoot, /background-color:\s*#ffffff/i);
  assert.doesNotMatch(afterRoot, /background-color:\s*#f8fafc/i);
  assert.doesNotMatch(afterRoot, /background-color:\s*#fafcff/i);
});
