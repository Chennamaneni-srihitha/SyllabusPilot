import { useEffect, useState } from "react";
import Navbar from "../components/Navbar.jsx";
import TimezoneSelect from "../components/TimezoneSelect.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { normalizeTimeZone } from "../utils/datetime.js";

export default function SettingsPage() {
  const { user, updatePreferences } = useAuth();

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

  useEffect(() => {
    if (!user) return;
    setName(user.name || "");
    setTimezone(normalizeTimeZone(user.timezone) || "UTC");
    setWeekdayMaxMinutes(user.weekday_max_minutes ?? 180);
    setWeekendMaxMinutes(user.weekend_max_minutes ?? 240);
    setDefaultSessionMinutes(user.default_session_minutes ?? 50);
  }, [user]);

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setSuccess("");
    setSaving(true);

    try {
      await updatePreferences({
        name,
        timezone,
        weekday_max_minutes: Number(weekdayMaxMinutes),
        weekend_max_minutes: Number(weekendMaxMinutes),
        default_session_minutes: Number(defaultSessionMinutes),
      });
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
        <section className="card">
          <h1 className="card-heading">Study Preferences</h1>
          <p className="subtitle">
            Set how much time SyllabusPilot can schedule for you each day.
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
                required
                value={defaultSessionMinutes}
                onChange={(e) => setDefaultSessionMinutes(e.target.value)}
              />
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
