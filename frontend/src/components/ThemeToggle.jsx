import { useTheme } from "../context/ThemeContext.jsx";

function SunIcon() {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2" />
      <path d="M12 20v2" />
      <path d="m4.93 4.93 1.41 1.41" />
      <path d="m17.66 17.66 1.41 1.41" />
      <path d="M2 12h2" />
      <path d="M20 12h2" />
      <path d="m6.34 17.66-1.41 1.41" />
      <path d="m19.07 4.93-1.41 1.41" />
    </svg>
  );
}

function MoonIcon() {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z" />
    </svg>
  );
}

export default function ThemeToggle({ className = "", variant = "compact" }) {
  const { isDark, toggleTheme } = useTheme();
  const nextLabel = isDark ? "Light Mode" : "Dark Mode";
  const compactLabel = isDark ? "Light" : "Dark";
  const actionDescription = isDark
    ? "Switch to light mode"
    : "Switch to dark mode";

  return (
    <button
      type="button"
      className={`secondary-button theme-toggle-btn ${className}`.trim()}
      onClick={toggleTheme}
      aria-pressed={isDark}
      aria-label={actionDescription}
      title={actionDescription}
    >
      {isDark ? <SunIcon /> : <MoonIcon />}
      <span>{variant === "full" ? `Switch to ${nextLabel}` : compactLabel}</span>
    </button>
  );
}
