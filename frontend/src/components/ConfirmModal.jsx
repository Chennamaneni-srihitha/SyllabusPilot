import { useEffect, useId, useRef } from "react";
import {
  getFocusableElements,
  getNextTabFocusTarget,
  restoreModalFocus,
} from "../utils/modalFocus.js";

function resolveConfirmButtonClass(variant) {
  if (variant === "primary") return "primary-button";
  if (variant === "warning") return "warning-button";
  return "danger-button";
}

export default function ConfirmModal({
  isOpen,
  title,
  description = null,
  children = null,
  confirmLabel = "Confirm",
  confirmingLabel = "",
  cancelLabel = "Cancel",
  confirmVariant = "danger",
  isConfirming = false,
  errorMessage = "",
  fallbackFocusRef = null,
  onCancel,
  onConfirm,
}) {
  const titleId = useId();
  const descriptionId = useId();

  const dialogRef = useRef(null);
  const cancelButtonRef = useRef(null);
  const previousFocusRef = useRef(null);
  const onCancelRef = useRef(onCancel);
  const capturedFallbackRef = useRef(null);

  onCancelRef.current = onCancel;
  if (isOpen && fallbackFocusRef?.current) {
    capturedFallbackRef.current = fallbackFocusRef.current;
  }

  // Capture trigger element on open and restore focus safely on close/unmount.
  useEffect(() => {
    if (!isOpen) {
      return undefined;
    }

    previousFocusRef.current = document.activeElement;
    if (cancelButtonRef.current) {
      cancelButtonRef.current.focus();
    } else {
      dialogRef.current?.focus();
    }

    return () => {
      const previous = previousFocusRef.current;
      const fallback = capturedFallbackRef.current;
      previousFocusRef.current = null;
      capturedFallbackRef.current = null;
      restoreModalFocus({
        previousElement: previous,
        fallbackElement: fallback,
      });
    };
  }, [isOpen]);

  // Trap Tab/Shift+Tab inside dialog and block Escape dismissal while confirming.
  useEffect(() => {
    if (!isOpen) {
      return undefined;
    }

    function handleKeyDown(event) {
      if (event.key === "Escape") {
        event.preventDefault();
        if (!isConfirming) {
          onCancelRef.current?.();
        }
        return;
      }

      if (event.key === "Tab" && dialogRef.current) {
        const focusableElements = getFocusableElements(dialogRef.current);
        const next = getNextTabFocusTarget({
          focusableElements,
          activeElement: document.activeElement,
          shiftKey: event.shiftKey,
        });
        if (next.shouldPreventDefault) {
          event.preventDefault();
          (next.target || dialogRef.current).focus();
        }
      }
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [isOpen, isConfirming]);

  if (!isOpen) {
    return null;
  }

  const confirmButtonClass = resolveConfirmButtonClass(confirmVariant);
  const activeConfirmLabel = isConfirming
    ? confirmingLabel || confirmLabel
    : confirmLabel;

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={() => {
        if (!isConfirming) {
          onCancel?.();
        }
      }}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="card modal-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descriptionId : undefined}
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id={titleId} className="card-heading">
          {title}
        </h2>

        {description && (
          <p id={descriptionId} className="subtitle modal-description">
            {description}
          </p>
        )}

        {children}

        {errorMessage && (
          <div className="status-banner error modal-error" role="alert">
            {errorMessage}
          </div>
        )}

        <div className="modal-actions">
          <button
            ref={cancelButtonRef}
            type="button"
            className="secondary-button"
            disabled={isConfirming}
            onClick={onCancel}
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            className={confirmButtonClass}
            disabled={isConfirming}
            aria-busy={isConfirming ? "true" : undefined}
            onClick={onConfirm}
          >
            {activeConfirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
