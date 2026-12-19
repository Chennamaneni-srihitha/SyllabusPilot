import { Link, NavLink } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import ThemeToggle from "./ThemeToggle.jsx";

export default function Navbar() {
  const { user, logout } = useAuth();

  return (
    <header className="top-nav">
      <div className="top-nav-inner">
        <Link to="/dashboard" className="nav-brand">
          SyllabusPilot
        </Link>

        <nav className="nav-links" aria-label="Main navigation">
          <NavLink
            to="/dashboard"
            className={({ isActive }) =>
              isActive ? "nav-link active" : "nav-link"
            }
          >
            Dashboard
          </NavLink>
          <NavLink
            to="/schedule"
            className={({ isActive }) =>
              isActive ? "nav-link active" : "nav-link"
            }
          >
            Study Plan
          </NavLink>
          <NavLink
            to="/courses"
            className={({ isActive }) =>
              isActive ? "nav-link active" : "nav-link"
            }
          >
            Courses
          </NavLink>
          <NavLink
            to="/tasks"
            className={({ isActive }) =>
              isActive ? "nav-link active" : "nav-link"
            }
          >
            Tasks
          </NavLink>
          <NavLink
            to="/analytics"
            className={({ isActive }) =>
              isActive ? "nav-link active" : "nav-link"
            }
          >
            Analytics
          </NavLink>
          <NavLink
            to="/rooms"
            className={({ isActive }) =>
              isActive ? "nav-link active" : "nav-link"
            }
          >
            Study Rooms
          </NavLink>
          <NavLink
            to="/settings"
            className={({ isActive }) =>
              isActive ? "nav-link active" : "nav-link"
            }
          >
            Preferences
          </NavLink>
        </nav>

        <div className="nav-user-area">
          <ThemeToggle />
          <span className="nav-user-name">{user?.name}</span>
          <button type="button" className="secondary-button" onClick={logout}>
            Log Out
          </button>
        </div>
      </div>
    </header>
  );
}
