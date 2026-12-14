import { useMemo, useState } from "react";
import {
  TIMEZONE_GROUPS,
  buildTimeZoneOptions,
  filterTimeZoneOptions,
  normalizeTimeZone,
} from "../utils/datetime.js";

export default function TimezoneSelect({ id = "pref-timezone", value, onChange }) {
  const [searchQuery, setSearchQuery] = useState("");
  const normalizedValue = normalizeTimeZone(value) || "UTC";

  const { commonOptions, groupedSections, allOptions } = useMemo(
    () => buildTimeZoneOptions(normalizedValue),
    [normalizedValue]
  );

  const trimmedQuery = searchQuery.trim();
  const filteredOptions = useMemo(
    () => filterTimeZoneOptions(allOptions, trimmedQuery),
    [allOptions, trimmedQuery]
  );

  const filteredSections = useMemo(() => {
    if (!trimmedQuery) return [];
    const byGroup = new Map();
    for (const opt of filteredOptions) {
      if (!byGroup.has(opt.group)) {
        byGroup.set(opt.group, []);
      }
      byGroup.get(opt.group).push(opt);
    }

    const orderedGroups = ["Common Timezones", ...TIMEZONE_GROUPS];
    const sections = [];
    for (const groupName of orderedGroups) {
      const items = byGroup.get(groupName);
      if (items && items.length > 0) {
        sections.push({ label: groupName, options: items });
      }
    }
    return sections;
  }, [filteredOptions, trimmedQuery]);

  const selectedOption = useMemo(
    () =>
      allOptions.find((opt) => opt.value === normalizedValue) || {
        value: normalizedValue,
        label: normalizedValue,
      },
    [allOptions, normalizedValue]
  );

  const selectedInFiltered = filteredOptions.some(
    (opt) => opt.value === normalizedValue
  );

  return (
    <div className="timezone-picker">
      <div className="timezone-search-row">
        <input
          type="search"
          aria-label="Search timezones"
          placeholder="Search timezones (e.g. Kolkata, New York, London, GMT+5:30)..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
        />
        {trimmedQuery && (
          <button
            type="button"
            className="secondary-button"
            onClick={() => setSearchQuery("")}
          >
            Clear
          </button>
        )}
      </div>

      <select
        id={id}
        required
        value={normalizedValue}
        onChange={(e) => onChange(e.target.value)}
      >
        {!trimmedQuery ? (
          <>
            <optgroup label="Common Timezones">
              {commonOptions.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </optgroup>
            {groupedSections.map((section) => (
              <optgroup key={section.label} label={section.label}>
                {section.options.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </optgroup>
            ))}
          </>
        ) : (
          <>
            {filteredSections.map((section) => (
              <optgroup
                key={section.label}
                label={`${section.label} (${section.options.length})`}
              >
                {section.options.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </optgroup>
            ))}
            {!selectedInFiltered && normalizedValue && (
              <optgroup label="Currently Saved">
                <option value={selectedOption.value}>
                  {selectedOption.label}
                </option>
              </optgroup>
            )}
          </>
        )}
      </select>

      <p className="muted-meta">
        {trimmedQuery
          ? filteredOptions.length === 0
            ? `No timezones match "${trimmedQuery}". Keeping saved timezone (${normalizedValue}).`
            : `Showing ${filteredOptions.length} matching timezone${
                filteredOptions.length === 1 ? "" : "s"
              } across all groups.`
          : `Currently selected: ${selectedOption.label}`}
      </p>
    </div>
  );
}
