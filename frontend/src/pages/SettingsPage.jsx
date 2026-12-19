import { useEffect, useState } from "react";
import { SCHEDULE_DEFAULTS, resolveScheduleDefaults } from "../api/schedule.js";
import Navbar from "../components/Navbar.jsx";
import ThemeToggle from "../components/ThemeToggle.jsx";
import TimezoneSelect from "../components/TimezoneSelect.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { useTheme } from "../context/ThemeContext.jsx";
import { normalizeTimeZone } from "../utils/datetime.js";
import { markPreferencesReviewed } from "../utils/onboarding.js";

const NUMERIC_PREF_RULES = [
  { key: "weekday_max_minutes", label: "Weekday Max (minutes)", min: 30, max: 720 },
  { key: "weekend_max_minutes", label: "Weekend Max (minutes)", min: 30, max: 720 },
  { key: "default_session_minutes", label: "Default Session Length (minutes)", min: 15, max: 180 },
  { key: "weekday_start_hour", label: "Weekday Start Hour", min: 0, max: 23 },
  { key: "weekend_start_hour", label: "Weekend Start Hour", min: 0, max: 23 },
  { key: "default_break_minutes", label: "Default Break Duration (minutes)", min: 0, max: 30 },
  { key: "default_horizon_days", label: "Default Scheduling Horizon (days)", min: 1, max: 60 },
];

export default function SettingsPage() {
  const { user, updatePreferences } = useAuth();
  const { isDark } = useTheme();
  const initialSchedule = resolveScheduleDefaults(user);

  const [name, setName] = useState(user?.name || "");
  const [timezone, setTimezone] = useState(
    normalizeTimeZone(user?.timezone) || "UTC"
  );
  const [weekdayMaxMinutes, setWeekdayMaxMinutes] = useState(
    user?.weekday_max_minutes ?? 180
  );
  const [weekendMaxMinutes, setWeekendMaxMinutes] = useState(
    user?.weekend_max_minutes ?? 240
  );
  const [defaultSessionMinutes, setDefaultSessionMinutes] = useState(
    user?.default_session_minutes ?? 50
  );
  const [weekdayStartHour, setWeekdayStartHour] = useState(
    initialSchedule.weekdayStartHour
  );
  const [weekendStartHour, setWeekendStartHour] = useState(
    initialSchedule.weekendStartHour
  );
  const [defaultBreakMinutes, setDefaultBreakMinutes] = useState(
    initialSchedule.breakMinutes
  );
  const [defaultHorizonDays, setDefaultHorizonDays] = useState(
    initialSchedule.horizonDays
  );

  useEffect(() => {
    if (!user) return;
    const syncedSchedule = resolveScheduleDefaults(user);
    setName(user.name || "");
    setTimezone(normalizeTimeZone(user.timezone) || "UTC");
    setWeekdayMaxMinutes(user.weekday_max_minutes ?? 180);
    setWeekendMaxMinutes(user.weekend_max_minutes ?? 240);
    setDefaultSessionMinutes(user.default_session_minutes ?? 50);
    setWeekdayStartHour(syncedSchedule.weekdayStartHour);
    setWeekendStartHour(syncedSchedule.weekendStartHour);
    setDefaultBreakMinutes(syncedSchedule.breakMinutes);
    setDefaultHorizonDays(syncedSchedule.horizonDays);
  }, [user]);

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setSuccess("");

    const trimmedName = name.trim();
    if (!trimmedName) {
      setError("Display Name cannot be blank.");
      return;
    }

    const rawNumeric = {
      weekday_max_minutes: weekdayMaxMinutes,
      weekend_max_minutes: weekendMaxMinutes,
      default_session_minutes: defaultSessionMinutes,
      weekday_start_hour: weekdayStartHour,
      weekend_start_hour: weekendStartHour,
      default_break_minutes: defaultBreakMinutes,
      default_horizon_days: defaultHorizonDays,
    };

    const parsedNumeric = {};
    for (const rule of NUMERIC_PREF_RULES) {
      const rawVal = rawNumeric[rule.key];
      const num = Number(rawVal);
      if (
        rawVal === "" ||
        rawVal === null ||
        rawVal === undefined ||
        !Number.isInteger(num) ||
        num < rule.min ||
        num > rule.max
      ) {
        setError(
          `${rule.label} must be a whole number between ${rule.min} and ${rule.max}.`
        );
        return;
      }
      parsedNumeric[rule.key] = num;
    }

    setSaving(true);
    try {
      const updatedUser = await updatePreferences({
        name: trimmedName,
        timezone,
        ...parsedNumeric,
      });
      const reviewedUserId = updatedUser?.id ?? user?.id;
      if (reviewedUserId) {
        markPreferencesReviewed(reviewedUserId);
      }
      setSuccess("Study preferences saved.");
    } catch (err) {
      setError(err.message || "Failed to update preferences.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="app-layout">
      <Navbar />

      <main className="container narrow-container">
        <section className="card section-spacer">
          <div className="section-header-row">
            <div>
              <h2 className="card-heading">Appearance</h2>
              <p className="muted-meta">
                Current theme: <strong>{isDark ? "Dark Mode" : "Light Mode"}</strong>. Saved locally in this browser.
              </p>
            </div>
            <ThemeToggle variant="full" />
          </div>
        </section>

        <section className="card">
          <h1 className="card-heading">Study Preferences</h1>
          <p className="subtitle">
            Set your daily capacity, timezone, and default scheduling preferences.
          </p>

          {error && <div className="status-banner error">{error}</div>}
          {success && <div className="status-banner success">{success}</div>}

          <form className="stack-form" onSubmit={handleSubmit}>
            <div className="form-field">
              <label htmlFor="pref-name">Display Name</label>
              <input
                id="pref-name"
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>

            <div className="form-field">
              <label htmlFor="pref-timezone">Timezone</label>
              <TimezoneSelect
                id="pref-timezone"
                value={timezone}
                onChange={setTimezone}
              />
            </div>

            <div className="form-row">
              <div className="form-field">
                <label htmlFor="pref-weekday">Weekday Max (minutes)</label>
                <input
                  id="pref-weekday"
                  type="number"
                  min={30}
                  max={720}
                  step={1}
                  required
                  value={weekdayMaxMinutes}
                  onChange={(e) => setWeekdayMaxMinutes(e.target.value)}
                />
              </div>

              <div className="form-field">
                <label htmlFor="pref-weekend">Weekend Max (minutes)</label>
                <input
                  id="pref-weekend"
                  type="number"
                  min={30}
                  max={720}
                  step={1}
                  required
                  value={weekendMaxMinutes}
                  onChange={(e) => setWeekendMaxMinutes(e.target.value)}
                />
              </div>
            </div>

            <div className="form-field">
              <label htmlFor="pref-session">Default Session Length (minutes)</label>
              <input
                id="pref-session"
                type="number"
                min={15}
                max={180}
                step={1}
                required
                value={defaultSessionMinutes}
                onChange={(e) => setDefaultSessionMinutes(e.target.value)}
              />
            </div>

            <div className="pref-subsection">
              <h2 className="pref-subsection-title">Default Schedule Generator Settings</h2>
              <p className="field-hint">
                These defaults pre-fill the Smart Study Plan generator. You can still
                override them temporarily for a single plan run.
              </p>

              <div className="form-row">
                <div className="form-field">
                  <label htmlFor="pref-weekday-start">
                    Weekday Start Hour (0–23)
                  </label>
                  <input
                    id="pref-weekday-start"
                    type="number"
                    min={0}
                    max={23}
                    step={1}
                    required
                    value={weekdayStartHour}
                    onChange={(e) => setWeekdayStartHour(e.target.value)}
                  />
                  <span className="field-hint">
                    Default: {SCHEDULE_DEFAULTS.weekdayStartHour}:00
                  </span>
                </div>

                <div className="form-field">
                  <label htmlFor="pref-weekend-start">
                    Weekend Start Hour (0–23)
                  </label>
                  <input
                    id="pref-weekend-start"
                    type="number"
                    min={0}
                    max={23}
                    step={1}
                    required
                    value={weekendStartHour}
                    onChange={(e) => setWeekendStartHour(e.target.value)}
                  />
                  <span className="field-hint">
                    Default: {SCHEDULE_DEFAULTS.weekendStartHour}:00
                  </span>
                </div>
              </div>

              <div className="form-row">
                <div className="form-field">
                  <label htmlFor="pref-break-minutes">
                    Default Break Duration (minutes)
                  </label>
                  <input
                    id="pref-break-minutes"
                    type="number"
                    min={0}
                    max={30}
                    step={1}
                    required
                    value={defaultBreakMinutes}
                    onChange={(e) => setDefaultBreakMinutes(e.target.value)}
                  />
                  <span className="field-hint">Range: 0–30 minutes</span>
                </div>

                <div className="form-field">
                  <label htmlFor="pref-horizon-days">
                    Default Scheduling Horizon (days)
                  </label>
                  <input
                    id="pref-horizon-days"
                    type="number"
                    min={1}
                    max={60}
                    step={1}
                    required
                    value={defaultHorizonDays}
                    onChange={(e) => setDefaultHorizonDays(e.target.value)}
                  />
                  <span className="field-hint">Range: 1–60 days</span>
                </div>
              </div>
            </div>

            <button type="submit" className="primary-button" disabled={saving}>
              {saving ? "Saving..." : "Save Preferences"}
            </button>
          </form>
        </section>
      </main>
    </div>
  );
}
