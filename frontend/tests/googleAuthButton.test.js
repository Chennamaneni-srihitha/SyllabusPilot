import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  GOOGLE_BUTTON_DEFAULT_WIDTH,
  GOOGLE_BUTTON_MAX_WIDTH,
  GOOGLE_BUTTON_MIN_WIDTH,
  computeGoogleButtonWidth,
} from "../src/utils/googleAuthLayout.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.resolve(__dirname, "..", "src");

test("computeGoogleButtonWidth fits 320px, 375px, and 1280px auth card inner widths within GSI bounds", () => {
  // Desktop 1280px: 440px auth-card minus 58px padding/border = 382px -> capped at 300px
  assert.equal(computeGoogleButtonWidth(382), GOOGLE_BUTTON_MAX_WIDTH);

  // Mobile 375px (360px content width with scrollbar) minus 66px shell/card inset = 294px
  assert.equal(computeGoogleButtonWidth(294.4), 294);
  assert.equal(computeGoogleButtonWidth(309), GOOGLE_BUTTON_MAX_WIDTH);

  // Narrow mobile 320px minus 66px shell/card inset = 254px (239px with scrollbar)
  assert.equal(computeGoogleButtonWidth(254), 254);
  assert.equal(computeGoogleButtonWidth(239), 239);

  // Lower bound & invalid inputs
  assert.equal(computeGoogleButtonWidth(180), GOOGLE_BUTTON_MIN_WIDTH);
  assert.equal(computeGoogleButtonWidth(0), GOOGLE_BUTTON_DEFAULT_WIDTH);
  assert.equal(computeGoogleButtonWidth(null), GOOGLE_BUTTON_DEFAULT_WIDTH);
});

test("GoogleAuthButton dynamically measures container width and global.css prevents horizontal scrollbar", () => {
  const buttonSource = fs.readFileSync(
    path.join(srcDir, "components", "GoogleAuthButton.jsx"),
    "utf8"
  );
  const cssSource = fs.readFileSync(
    path.join(srcDir, "styles", "global.css"),
    "utf8"
  );

  assert.match(buttonSource, /computeGoogleButtonWidth/);
  assert.match(buttonSource, /ResizeObserver/);
  assert.match(buttonSource, /width=\{String\(buttonWidth\)\}/);
  assert.equal(/width="300"/.test(buttonSource), false);

  const wrapperCss = cssSource.match(/\.google-login-wrapper\s*\{[\s\S]*?\}/);
  assert.ok(wrapperCss);
  assert.equal(/overflow-x:\s*auto/.test(wrapperCss[0]), false);
  assert.match(wrapperCss[0], /overflow:\s*hidden/);
});
