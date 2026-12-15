export const COMMON_TIMEZONES = [
  "Asia/Kolkata",
  "UTC",
  "America/New_York",
  "America/Los_Angeles",
  "Europe/London",
  "Asia/Dubai",
  "Asia/Singapore",
  "Asia/Tokyo",
  "Australia/Sydney",
];

const TIMEZONE_ALIASES = {
  "Asia/Calcutta": "Asia/Kolkata",
};

export function normalizeTimeZone(timeZone) {
  const candidate = (timeZone || "").trim();
  if (!candidate) return "";
  return TIMEZONE_ALIASES[candidate] || candidate;
}

const FALLBACK_TIMEZONES = [
  ...COMMON_TIMEZONES,
  "America/Chicago",
  "America/Denver",
  "America/Toronto",
  "America/Sao_Paulo",
  "Europe/Paris",
  "Europe/Berlin",
  "Europe/Amsterdam",
  "Asia/Shanghai",
  "Asia/Seoul",
  "Pacific/Auckland",
];

export function resolveValidTimeZone(timeZone) {
  const candidate = normalizeTimeZone(timeZone);
  if (!candidate) return "UTC";
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: candidate });
    return candidate;
  } catch {
    return "UTC";
  }
}

function getZonedParts(date, timeZone) {
  const tz = resolveValidTimeZone(timeZone);
  const formatter = new Intl.DateTimeFormat("en-US", {
    timeZone: tz,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });

  const parts = {};
  for (const part of formatter.formatToParts(date)) {
    if (part.type !== "literal") {
      parts[part.type] = Number(part.value);
    }
  }
  return parts;
}

function getTimeZoneOffsetMs(utcMs, timeZone) {
  const parts = getZonedParts(new Date(utcMs), timeZone);
  const zonedAsUtcMs = Date.UTC(
    parts.year,
    parts.month - 1,
    parts.day,
    parts.hour,
    parts.minute,
    parts.second,
    0
  );
  return zonedAsUtcMs - utcMs;
}

/**
 * Convert a datetime-local string ("YYYY-MM-DDTHH:mm") interpreted in the
 * student's saved `user.timezone` into a UTC ISO-8601 string ("...Z").
 */
export function localInputToUtcIso(localDateTimeStr, timeZone) {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(
    (localDateTimeStr || "").trim()
  );
  if (!match) {
    throw new Error("Please enter a valid date and time.");
  }

  const [, yearStr, monthStr, dayStr, hourStr, minuteStr] = match;
  const year = Number(yearStr);
  const month = Number(monthStr);
  const day = Number(dayStr);
  const hour = Number(hourStr);
  const minute = Number(minuteStr);

  const tz = resolveValidTimeZone(timeZone);
  const targetLocalAsUtc = Date.UTC(year, month - 1, day, hour, minute, 0, 0);

  let candidateUtcMs = targetLocalAsUtc;
  for (let i = 0; i < 3; i += 1) {
    const offsetMs = getTimeZoneOffsetMs(candidateUtcMs, tz);
    candidateUtcMs = targetLocalAsUtc - offsetMs;
  }

  return new Date(candidateUtcMs).toISOString();
}

/**
 * Convert a UTC ISO timestamp from the API into "YYYY-MM-DDTHH:mm" in `timeZone`
 * so <input type="datetime-local"> displays the student's saved timezone.
 */
export function utcIsoToLocalInput(utcIso, timeZone) {
  if (!utcIso) return "";
  const date = new Date(utcIso);
  if (Number.isNaN(date.getTime())) return "";

  const parts = getZonedParts(date, timeZone);
  const pad = (n) => String(n).padStart(2, "0");
  return `${parts.year}-${pad(parts.month)}-${pad(parts.day)}T${pad(parts.hour)}:${pad(parts.minute)}`;
}

/**
 * Format a UTC ISO timestamp for readable display in the student's saved timezone.
 */
export function formatUtcInTimeZone(utcIso, timeZone) {
  if (!utcIso) return "—";
  const date = new Date(utcIso);
  if (Number.isNaN(date.getTime())) return "—";

  const tz = resolveValidTimeZone(timeZone);
  return new Intl.DateTimeFormat("en-US", {
    timeZone: tz,
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  }).format(date);
}

export function getSupportedTimeZones() {
  let supported = FALLBACK_TIMEZONES;
  if (typeof Intl.supportedValuesOf === "function") {
    try {
      const intlZones = Intl.supportedValuesOf("timeZone");
      if (Array.isArray(intlZones) && intlZones.length > 0) {
        supported = intlZones;
      }
    } catch {
      supported = FALLBACK_TIMEZONES;
    }
  }

  const seen = new Set();
  const ordered = [];

  for (const rawTz of [...COMMON_TIMEZONES, ...supported]) {
    const tz = normalizeTimeZone(rawTz);
    if (tz && !seen.has(tz)) {
      seen.add(tz);
      ordered.push(tz);
    }
  }

  return ordered;
}

export function formatTimeZoneLabel(timeZone, referenceDate = new Date()) {
  try {
    const longParts = new Intl.DateTimeFormat("en-US", {
      timeZone,
      timeZoneName: "long",
    }).formatToParts(referenceDate);
    const offsetParts = new Intl.DateTimeFormat("en-US", {
      timeZone,
      timeZoneName: "shortOffset",
    }).formatToParts(referenceDate);

    const longName =
      longParts.find((p) => p.type === "timeZoneName")?.value || "";
    const offsetName =
      offsetParts.find((p) => p.type === "timeZoneName")?.value || "";

    if (longName && offsetName) {
      return `${timeZone} — ${longName} (${offsetName})`;
    }
    if (longName) {
      return `${timeZone} — ${longName}`;
    }
    return timeZone;
  } catch {
    return timeZone;
  }
}

export const TIMEZONE_GROUPS = [
  "Asia",
  "Europe",
  "Africa",
  "North America",
  "South America",
  "Australia & Pacific",
  "Atlantic",
  "Indian Ocean",
  "Other",
];

const SOUTH_AMERICA_ZONES = new Set([
  "America/Araguaina",
  "America/Asuncion",
  "America/Bahia",
  "America/Belem",
  "America/Boa_Vista",
  "America/Bogota",
  "America/Buenos_Aires",
  "America/Campo_Grande",
  "America/Caracas",
  "America/Catamarca",
  "America/Cayenne",
  "America/Cordoba",
  "America/Coyhaique",
  "America/Cuiaba",
  "America/Eirunepe",
  "America/Fortaleza",
  "America/Guayaquil",
  "America/Guyana",
  "America/Jujuy",
  "America/La_Paz",
  "America/Lima",
  "America/Maceio",
  "America/Manaus",
  "America/Mendoza",
  "America/Montevideo",
  "America/Noronha",
  "America/Paramaribo",
  "America/Porto_Velho",
  "America/Punta_Arenas",
  "America/Recife",
  "America/Rio_Branco",
  "America/Santarem",
  "America/Santiago",
  "America/Sao_Paulo",
]);

export function getTimeZoneGroup(timeZone) {
  if (timeZone.startsWith("Asia/")) return "Asia";
  if (timeZone.startsWith("Europe/")) return "Europe";
  if (timeZone.startsWith("Africa/")) return "Africa";
  if (timeZone.startsWith("America/")) {
    if (
      timeZone.startsWith("America/Argentina/") ||
      SOUTH_AMERICA_ZONES.has(timeZone)
    ) {
      return "South America";
    }
    return "North America";
  }
  if (
    timeZone.startsWith("Australia/") ||
    timeZone.startsWith("Pacific/")
  ) {
    return "Australia & Pacific";
  }
  if (timeZone.startsWith("Atlantic/")) return "Atlantic";
  if (timeZone.startsWith("Indian/")) return "Indian Ocean";
  return "Other";
}

export function buildTimeZoneOptions(savedTimeZone = "") {
  const allZones = getSupportedTimeZones();
  const saved = normalizeTimeZone(savedTimeZone);
  if (saved && !allZones.includes(saved)) {
    allZones.unshift(saved);
  }

  const referenceDate = new Date();
  const commonSet = new Set(COMMON_TIMEZONES);
  const commonOptions = [];
  const groupedMap = new Map(TIMEZONE_GROUPS.map((group) => [group, []]));

  for (const tz of allZones) {
    const label = formatTimeZoneLabel(tz, referenceDate);
    const isCommon = commonSet.has(tz);
    const group = isCommon ? "Common Timezones" : getTimeZoneGroup(tz);
    const option = {
      value: tz,
      label,
      group,
      searchText: `${tz} ${tz.replaceAll("_", " ")} ${group} ${label}`.toLowerCase(),
    };

    if (isCommon) {
      commonOptions.push(option);
    } else {
      groupedMap.get(group).push(option);
    }
  }

  const groupedSections = [];
  for (const groupName of TIMEZONE_GROUPS) {
    const items = groupedMap.get(groupName);
    if (items.length > 0) {
      items.sort((a, b) => a.value.localeCompare(b.value));
      groupedSections.push({ label: groupName, options: items });
    }
  }

  const otherOptions = groupedSections.flatMap((section) => section.options);

  return {
    commonOptions,
    groupedSections,
    otherOptions,
    allOptions: [...commonOptions, ...otherOptions],
  };
}

export function filterTimeZoneOptions(options, searchQuery) {
  const query = (searchQuery || "").trim().toLowerCase();
  if (!query) return options;
  return options.filter((opt) => opt.searchText.includes(query));
}

export function getLocalDateKey(dateObj, timeZone) {
  const parts = getZonedParts(dateObj, timeZone);
  const pad = (n) => String(n).padStart(2, "0");
  return `${parts.year}-${pad(parts.month)}-${pad(parts.day)}`;
}

export function addDaysToDateKey(dateKey, deltaDays) {
  const [y, m, d] = dateKey.split("-").map(Number);
  const shifted = new Date(Date.UTC(y, m - 1, d + deltaDays));
  const pad = (n) => String(n).padStart(2, "0");
  return `${shifted.getUTCFullYear()}-${pad(shifted.getUTCMonth() + 1)}-${pad(
    shifted.getUTCDate()
  )}`;
}

export function formatDateKeyHeader(dateKey) {
  const [y, m, d] = dateKey.split("-").map(Number);
  const utcMidday = new Date(Date.UTC(y, m - 1, d, 12, 0, 0));
  return new Intl.DateTimeFormat("en-US", {
    timeZone: "UTC",
    weekday: "short",
    month: "short",
    day: "numeric",
  }).format(utcMidday);
}

/**
 * Group backend StudySession objects into per-day buckets using `day_segments`,
 * so cross-midnight sessions render continuously across both calendar days
 * without duplicating the underlying database session.
 */
export function groupSessionsByDaySegments(sessions, dateKeys) {
  const grouped = Object.fromEntries(dateKeys.map((key) => [key, []]));

  for (const session of sessions) {
    const segments = Array.isArray(session.day_segments)
      ? session.day_segments
      : [];
    for (const segment of segments) {
      if (grouped[segment.local_date]) {
        grouped[segment.local_date].push({ session, segment });
      }
    }
  }

  for (const key of dateKeys) {
    grouped[key].sort((a, b) =>
      a.segment.segment_start_utc.localeCompare(b.segment.segment_start_utc)
    );
  }

  return grouped;
}
