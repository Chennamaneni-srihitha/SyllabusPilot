import { useEffect, useId, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  evaluateOnboardingSteps,
  isOnboardingDismissed,
  isPreferencesReviewed,
  setOnboardingDismissed,
} from "../utils/onboarding.js";

export default function OnboardingChecklistCard({
  user,
  semesters = [],
  courses = [],
  allTasks = [],
  todayPlan = null,
  analyticsSummary = null,
  loading = false,
  error = "",
}) {
  const headingId = useId();
  const userId = user?.id ?? null;

  const [dismissed, setDismissed] = useState(() => isOnboardingDismissed(userId));

  useEffect(() => {
    setDismissed(isOnboardingDismissed(userId));
  }, [userId]);

  const preferencesReviewed = useMemo(
    () => isPreferencesReviewed(userId),
    [userId, user]
  );

  if (!user || loading) {
    return null;
  }

  if (error) {
    return (
      <section
        className="card section-spacer onboarding-card"
        aria-labelledby={headingId}
      >
        <h2 id={headingId} className="card-heading">
          Getting Started Checklist
        </h2>
        <div className="status-banner error modal-error" role="alert">
          Could not evaluate setup progress right now ({error}).
        </div>
      </section>
    );
  }

  const evaluation = evaluateOnboardingSteps({
    user,
    semesters,
    activeSemesterCourses: courses,
    allTasks,
    todayPlan,
    analyticsSummary,
    preferencesReviewed,
  });

  function handleDismissToggle(nextDismissed) {
    setOnboardingDismissed(userId, nextDismissed);
    setDismissed(nextDismissed);
  }

  if (dismissed) {
    return (
      <section
        className="onboarding-reopen-bar section-spacer"
        aria-label="Setup checklist minimized"
      >
        <span className="muted-meta">
          Setup checklist hidden ({evaluation.completedCount} of{" "}
          {evaluation.totalCount} complete)
        </span>
        <button
          type="button"
          className="secondary-button small-btn"
          onClick={() => handleDismissToggle(false)}
        >
          Show Setup Checklist
        </button>
      </section>
    );
  }

  return (
    <section
      className="card section-spacer onboarding-card"
      aria-labelledby={headingId}
    >
      <div className="onboarding-header">
        <div>
          <h2 id={headingId} className="card-heading">
            Getting Started Checklist
          </h2>
          <p className="muted-meta">
            {evaluation.isAllComplete
              ? "All 5 setup steps are complete. You are ready to plan and track your semester."
              : `${evaluation.completedCount} of ${evaluation.totalCount} steps complete (${evaluation.progressPercent}%)`}
          </p>
        </div>

        <div className="onboarding-header-actions">
          {evaluation.nextStep && (
            <Link
              to={evaluation.nextStep.actionTo}
              className="primary-button small-btn link-button"
            >
              Next: {evaluation.nextStep.actionLabel}
            </Link>
          )}
          <button
            type="button"
            className="secondary-button small-btn"
            aria-label="Dismiss setup checklist"
            onClick={() => handleDismissToggle(true)}
          >
            Dismiss
          </button>
        </div>
      </div>

      <div
        className="progress-track onboarding-progress-track"
        role="progressbar"
        aria-valuenow={evaluation.progressPercent}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label="Onboarding setup progress"
      >
        <div
          className="progress-fill"
          style={{
            width: `${evaluation.progressPercent}%`,
            backgroundColor: evaluation.isAllComplete ? "#059669" : "#2563eb",
          }}
        />
      </div>

      <ol className="onboarding-steps">
        {evaluation.steps.map((step, index) => (
          <li
            key={step.id}
            className={
              step.completed
                ? "onboarding-step onboarding-step-done"
                : "onboarding-step"
            }
          >
            <span
              className={
                step.completed
                  ? "onboarding-step-badge done"
                  : "onboarding-step-badge"
              }
              aria-hidden="true"
            >
              {step.completed ? "✓" : index + 1}
            </span>

            <div className="onboarding-step-content">
              <div className="onboarding-step-title">
                <span>{step.title}</span>
                <span
                  className={
                    step.completed
                      ? "onboarding-status-pill done"
                      : "onboarding-status-pill"
                  }
                >
                  {step.completed ? "Done" : "Pending"}
                </span>
              </div>
              <p className="muted-meta onboarding-step-desc">
                {step.description}
              </p>
            </div>

            <div className="onboarding-step-actions">
              <Link
                to={step.actionTo}
                className={
                  step.completed
                    ? "secondary-button small-btn link-button"
                    : "primary-button small-btn link-button"
                }
              >
                {step.actionLabel}
              </Link>
              {step.secondaryAction && (
                <Link
                  to={step.secondaryAction.to}
                  className="secondary-button small-btn link-button"
                >
                  {step.secondaryAction.label}
                </Link>
              )}
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
