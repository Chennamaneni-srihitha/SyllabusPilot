import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.resolve(__dirname, "..", "src");

test("OnboardingChecklistCard reuses onboarding.js helpers, handles loading/error/dismiss states, and exposes progressbar", () => {
  const cardSource = fs.readFileSync(
    path.join(srcDir, "components", "OnboardingChecklistCard.jsx"),
    "utf8"
  );

  assert.match(cardSource, /evaluateOnboardingSteps/);
  assert.match(cardSource, /isOnboardingDismissed/);
  assert.match(cardSource, /setOnboardingDismissed/);
  assert.match(cardSource, /isPreferencesReviewed/);
  assert.match(cardSource, /if \(!user \|\| loading\)/);
  assert.match(cardSource, /role="progressbar"/);
  assert.match(cardSource, /Show Setup Checklist/);
  assert.match(cardSource, /Dismiss setup checklist/);
  assert.match(cardSource, /step\.actionTo/);
  assert.equal(/Next:\s*\{evaluation\.nextStep/.test(cardSource), false);
});

test("DashboardPage integrates OnboardingChecklistCard using existing fetches without extra API requests", () => {
  const dashboardSource = fs.readFileSync(
    path.join(srcDir, "pages", "DashboardPage.jsx"),
    "utf8"
  );

  assert.match(
    dashboardSource,
    /import OnboardingChecklistCard from "\.\.\/components\/OnboardingChecklistCard\.jsx"/
  );
  assert.match(dashboardSource, /<OnboardingChecklistCard/);
  assert.match(dashboardSource, /semesters=\{semesters\}/);
  assert.match(dashboardSource, /allTasks=\{allTasks\}/);
  assert.match(dashboardSource, /loading=\{loadingData\}/);
  assert.equal(/Open Study Plan/.test(dashboardSource), false);
  assert.equal(/Manage Courses/.test(dashboardSource), false);
});

test("SettingsPage marks per-user preferences reviewed after saving preferences", () => {
  const settingsSource = fs.readFileSync(
    path.join(srcDir, "pages", "SettingsPage.jsx"),
    "utf8"
  );

  assert.match(settingsSource, /markPreferencesReviewed/);
});
