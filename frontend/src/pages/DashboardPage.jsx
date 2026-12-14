import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiRequest } from "../api/client.js";
import Navbar from "../components/Navbar.jsx";
import { useAuth } from "../context/AuthContext.jsx";

export default function DashboardPage() {
  const { user } = useAuth();
  const [health, setHealth] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest("/api/health", {
      signal: controller.signal,
      skipUnauthorizedHandler: true,
    })
      .then((data) => setHealth(data))
      .catch(() => setHealth(null));

    return () => controller.abort();
  }, []);

  return (
    <div className="app-layout">
      <Navbar />

      <main className="container">
        <section className="page-header">
          <div>
            <h1>Welcome back, {user?.name}</h1>
            <p className="subtitle">
              Your account is active and isolated under JWT authentication.
            </p>
          </div>
          <Link to="/settings" className="primary-button link-button">
            Edit Study Preferences
          </Link>
        </section>

        <div className="dashboard-grid">
          <section className="card">
            <h2 className="card-heading">Account Summary</h2>
            <ul className="details-list">
              <li className="details-row">
                <span className="details-label">Email</span>
                <span className="details-value">{user?.email}</span>
              </li>
              <li className="details-row">
                <span className="details-label">Auth Provider</span>
                <span className="details-value">{user?.auth_provider}</span>
              </li>
              <li className="details-row">
                <span className="details-label">Timezone</span>
                <span className="details-value">{user?.timezone}</span>
              </li>
              <li className="details-row">
                <span className="details-label">Backend Status</span>
                <span className="details-value">
                  {health ? `${health.status} (${health.database})` : "Checking..."}
                </span>
              </li>
            </ul>
          </section>

          <section className="card">
            <h2 className="card-heading">Daily Study Capacity</h2>
            <ul className="details-list">
              <li className="details-row">
                <span className="details-label">Weekday Limit</span>
                <span className="details-value">
                  {user?.weekday_max_minutes} min / day
                </span>
              </li>
              <li className="details-row">
                <span className="details-label">Weekend Limit</span>
                <span className="details-value">
                  {user?.weekend_max_minutes} min / day
                </span>
              </li>
              <li className="details-row">
                <span className="details-label">Default Study Block</span>
                <span className="details-value">
                  {user?.default_session_minutes} min
                </span>
              </li>
            </ul>
            <p className="muted-note">
              These limits will control your daily study schedule in Phase 3.
            </p>
          </section>
        </div>
      </main>
    </div>
  );
}
