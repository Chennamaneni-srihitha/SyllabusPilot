import { useLayoutEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { GoogleLogin } from "@react-oauth/google";
import { useAuth } from "../context/AuthContext.jsx";
import { useTheme } from "../context/ThemeContext.jsx";
import {
  GOOGLE_BUTTON_DEFAULT_WIDTH,
  computeGoogleButtonWidth,
} from "../utils/googleAuthLayout.js";

const GOOGLE_CLIENT_ID = (import.meta.env.VITE_GOOGLE_CLIENT_ID || "").trim();

export default function GoogleAuthButton({ onError }) {
  const { loginWithGoogle } = useAuth();
  const { theme } = useTheme();
  const navigate = useNavigate();
  const [loading, setLoading] = useState(false);
  const [buttonWidth, setButtonWidth] = useState(GOOGLE_BUTTON_DEFAULT_WIDTH);
  const wrapperRef = useRef(null);

  useLayoutEffect(() => {
    const wrapper = wrapperRef.current;
    if (!wrapper) {
      return undefined;
    }

    const syncWidth = () => {
      const nextWidth = computeGoogleButtonWidth(wrapper.clientWidth);
      setButtonWidth((prev) => (prev === nextWidth ? prev : nextWidth));
    };

    syncWidth();

    if (typeof ResizeObserver === "function") {
      const observer = new ResizeObserver(syncWidth);
      observer.observe(wrapper);
      return () => observer.disconnect();
    }

    window.addEventListener("resize", syncWidth);
    return () => window.removeEventListener("resize", syncWidth);
  }, []);

  if (!GOOGLE_CLIENT_ID) {
    return (
      <div className="oauth-notice">
        Google Sign-In is ready once <code>VITE_GOOGLE_CLIENT_ID</code> is added
        to <code>frontend/.env</code>.
      </div>
    );
  }

  async function handleGoogleSuccess(credentialResponse) {
    if (!credentialResponse?.credential) {
      onError?.("Google did not return an ID token.");
      return;
    }

    onError?.("");
    setLoading(true);
    try {
      await loginWithGoogle(credentialResponse.credential);
      navigate("/dashboard", { replace: true });
    } catch (err) {
      onError?.(err.message || "Google Sign-In failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div ref={wrapperRef} className="google-login-wrapper">
      {loading ? (
        <p className="subtitle oauth-loading">Verifying Google account...</p>
      ) : (
        <GoogleLogin
          key={theme}
          onSuccess={handleGoogleSuccess}
          onError={() => onError?.("Google Sign-In was cancelled or failed.")}
          width={String(buttonWidth)}
          theme={theme === "dark" ? "filled_black" : "outline"}
          text="continue_with"
        />
      )}
    </div>
  );
}
