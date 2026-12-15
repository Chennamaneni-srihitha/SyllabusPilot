import assert from "node:assert/strict";
import test from "node:test";
import {
  COMMON_TIMEZONES,
  TIMEZONE_GROUPS,
  addDaysToDateKey,
  buildTimeZoneOptions,
  filterTimeZoneOptions,
  formatUtcInTimeZone,
  getLocalDateKey,
  getSupportedTimeZones,
  getTimeZoneGroup,
  groupSessionsByDaySegments,
  localInputToUtcIso,
  resolveValidTimeZone,
  utcIsoToLocalInput,
} from "../src/utils/datetime.js";

test("converts America/New_York winter EST and summer EDT accurately to UTC", () => {
  // Winter Standard Time (EST = UTC-5)
  assert.equal(
    localInputToUtcIso("2026-01-15T14:30", "America/New_York"),
    "2026-01-15T19:30:00.000Z"
  );

  // Summer Daylight Saving Time (EDT = UTC-4)
  assert.equal(
    localInputToUtcIso("2026-07-15T14:30", "America/New_York"),
    "2026-07-15T18:30:00.000Z"
  );
});

test("handles DST spring-forward and fall-back transitions in America/New_York", () => {
  // 2026-03-08: 01:30 EST (-5h) -> 06:30Z; at 02:00 clocks jump to 03:00 EDT (-4h) -> 07:00Z
  assert.equal(
    localInputToUtcIso("2026-03-08T01:30", "America/New_York"),
    "2026-03-08T06:30:00.000Z"
  );
  assert.equal(
    localInputToUtcIso("2026-03-08T03:00", "America/New_York"),
    "2026-03-08T07:00:00.000Z"
  );

  // 2026-11-01: 00:30 EDT (-4h) -> 04:30Z; 02:30 EST (-5h) -> 07:30Z
  assert.equal(
    localInputToUtcIso("2026-11-01T00:30", "America/New_York"),
    "2026-11-01T04:30:00.000Z"
  );
  assert.equal(
    localInputToUtcIso("2026-11-01T02:30", "America/New_York"),
    "2026-11-01T07:30:00.000Z"
  );
});

test("converts Asia/Kolkata (+05:30) and round-trips UTC <-> datetime-local", () => {
  const utcIso = localInputToUtcIso("2026-10-15T23:59", "Asia/Kolkata");
  assert.equal(utcIso, "2026-10-15T18:29:00.000Z");
  assert.equal(utcIsoToLocalInput(utcIso, "Asia/Kolkata"), "2026-10-15T23:59");
});

test("formats UTC deadlines in user saved timezone and falls back safely on invalid timezone", () => {
  assert.equal(resolveValidTimeZone("Invalid/Zone"), "UTC");
  const formatted = formatUtcInTimeZone("2026-07-15T18:30:00.000Z", "America/New_York");
  assert.match(formatted, /Jul 15, 2026/);
  assert.match(formatted, /2:30\s*PM/);
  assert.match(formatted, /EDT/);
});

test("populates common and IANA timezone options with readable labels and search filtering", () => {
  const zones = getSupportedTimeZones();
  for (const requiredTz of COMMON_TIMEZONES) {
    assert.ok(zones.includes(requiredTz), `Missing common timezone ${requiredTz}`);
  }

  const { commonOptions, allOptions } = buildTimeZoneOptions("Asia/Kolkata");
  assert.equal(commonOptions.length, COMMON_TIMEZONES.length);

  const kolkata = commonOptions.find((opt) => opt.value === "Asia/Kolkata");
  assert.ok(kolkata);
  assert.match(kolkata.label, /Asia\/Kolkata/);
  assert.match(kolkata.label, /India|GMT\+5:30/i);

  const nyMatches = filterTimeZoneOptions(allOptions, "New York");
  assert.ok(nyMatches.some((opt) => opt.value === "America/New_York"));

  const tokyoMatches = filterTimeZoneOptions(allOptions, "tokyo");
  assert.ok(tokyoMatches.some((opt) => opt.value === "Asia/Tokyo"));
});

test("organizes remaining IANA timezones into geographical groups without duplicates", () => {
  const { commonOptions, groupedSections, allOptions } =
    buildTimeZoneOptions("UTC");

  assert.ok(commonOptions.some((opt) => opt.value === "Asia/Kolkata"));
  assert.deepEqual(
    groupedSections.map((s) => s.label),
    TIMEZONE_GROUPS
  );

  // Prefix-based group assignment
  assert.equal(getTimeZoneGroup("Asia/Seoul"), "Asia");
  assert.equal(getTimeZoneGroup("Europe/Paris"), "Europe");
  assert.equal(getTimeZoneGroup("Africa/Cairo"), "Africa");
  assert.equal(getTimeZoneGroup("America/Chicago"), "North America");
  assert.equal(getTimeZoneGroup("America/Sao_Paulo"), "South America");
  assert.equal(
    getTimeZoneGroup("America/Argentina/Salta"),
    "South America"
  );
  assert.equal(
    getTimeZoneGroup("Australia/Melbourne"),
    "Australia & Pacific"
  );
  assert.equal(getTimeZoneGroup("Pacific/Auckland"), "Australia & Pacific");
  assert.equal(getTimeZoneGroup("Atlantic/Reykjavik"), "Atlantic");
  assert.equal(getTimeZoneGroup("Indian/Mauritius"), "Indian Ocean");
  assert.equal(getTimeZoneGroup("Antarctica/McMurdo"), "Other");

  // No duplicates across Common Timezones and geographical groups
  const seen = new Set();
  for (const opt of allOptions) {
    assert.equal(seen.has(opt.value), false, `Duplicate timezone: ${opt.value}`);
    seen.add(opt.value);
  }

  // Alphabetical order within each geographical group
  for (const section of groupedSections) {
    const values = section.options.map((o) => o.value);
    const sorted = [...values].sort((a, b) => a.localeCompare(b));
    assert.deepEqual(values, sorted);
  }

  // Searching spans across all groups (e.g. Sao_Paulo in South America)
  const saoMatches = filterTimeZoneOptions(allOptions, "Sao_Paulo");
  assert.equal(saoMatches.length, 1);
  assert.equal(saoMatches[0].group, "South America");
});

test("prefers Asia/Kolkata, excludes separate Asia/Calcutta, and resolves both identically", () => {
  const zones = getSupportedTimeZones();
  assert.ok(zones.includes("Asia/Kolkata"));
  assert.equal(zones.includes("Asia/Calcutta"), false);

  const built = buildTimeZoneOptions("Asia/Calcutta");
  assert.equal(
    built.allOptions.some((opt) => opt.value === "Asia/Calcutta"),
    false
  );
  const kolkata = built.commonOptions.find((opt) => opt.value === "Asia/Kolkata");
  assert.ok(kolkata);
  assert.equal(kolkata.label, "Asia/Kolkata — India Standard Time (GMT+5:30)");

  assert.equal(resolveValidTimeZone("Asia/Calcutta"), "Asia/Kolkata");
  assert.equal(
    localInputToUtcIso("2026-10-15T23:59", "Asia/Calcutta"),
    localInputToUtcIso("2026-10-15T23:59", "Asia/Kolkata")
  );
});

test("groups cross-midnight day_segments onto both calendar days without duplicating sessions", () => {
  const dateKeys = ["2026-07-15", "2026-07-16"];
  assert.equal(addDaysToDateKey("2026-07-15", 1), "2026-07-16");
  assert.equal(
    getLocalDateKey(new Date("2026-07-15T18:45:00.000Z"), "Asia/Kolkata"),
    "2026-07-16"
  );

  const sessions = [
    {
      id: 42,
      title: "CS 301: Late Review",
      status: "COMPLETED",
      duration_minutes: 60,
      day_segments: [
        {
          local_date: "2026-07-15",
          segment_start_utc: "2026-07-15T18:00:00+00:00",
          segment_end_utc: "2026-07-15T18:30:00+00:00",
          start_label: "23:30",
          end_label: "24:00",
          duration_minutes: 30,
          is_continuation: false,
          continues_next_day: true,
        },
        {
          local_date: "2026-07-16",
          segment_start_utc: "2026-07-15T18:30:00+00:00",
          segment_end_utc: "2026-07-15T19:00:00+00:00",
          start_label: "00:00",
          end_label: "00:30",
          duration_minutes: 30,
          is_continuation: true,
          continues_next_day: false,
        },
      ],
    },
  ];

  const grouped = groupSessionsByDaySegments(sessions, dateKeys);
  assert.equal(grouped["2026-07-15"].length, 1);
  assert.equal(grouped["2026-07-16"].length, 1);
  assert.equal(grouped["2026-07-15"][0].session.id, 42);
  assert.equal(grouped["2026-07-16"][0].session.id, 42);
  assert.equal(grouped["2026-07-15"][0].segment.end_label, "24:00");
  assert.equal(grouped["2026-07-16"][0].segment.is_continuation, true);
});
