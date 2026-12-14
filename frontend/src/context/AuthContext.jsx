import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import {
  apiRequest,
  clearStoredToken,
  getStoredToken,
  setStoredToken,
  setUnauthorizedHandler,
} from "../api/client.js";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [token, setToken] = useState(() => getStoredToken());
  const [initializing, setInitializing] = useState(Boolean(getStoredToken()));

  const logout = useCallback(() => {
    clearStoredToken();
    setToken(null);
    setUser(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(logout);
    return () => setUnauthorizedHandler(null);
  }, [logout]);

  useEffect(() => {
    if (!token) {
      setInitializing(false);
      return;
    }

    // Login, register, and Google sign-in already populate `user`; skip redundant /me fetch.
    if (user) {
      setInitializing(false);
      return;
    }

    const controller = new AbortController();

    async function loadCurrentUser() {
      try {
        const profile = await apiRequest("/api/auth/me", {
          signal: controller.signal,
          skipUnauthorizedHandler: true,
        });
        setUser(profile);
      } catch (error) {
        if (error.name !== "AbortError") {
          logout();
        }
      } finally {
        if (!controller.signal.aborted) {
          setInitializing(false);
        }
      }
    }

    loadCurrentUser();
    return () => controller.abort();
  }, [token, user, logout]);

  const applyAuthSession = useCallback((authResponse) => {
    setStoredToken(authResponse.access_token);
    setToken(authResponse.access_token);
    setUser(authResponse.user);
  }, []);

  const register = useCallback(
    async ({ name, email, password }) => {
      const data = await apiRequest("/api/auth/register", {
        method: "POST",
        body: { name, email, password },
        skipUnauthorizedHandler: true,
      });
      applyAuthSession(data);
      return data.user;
    },
    [applyAuthSession]
  );

  const login = useCallback(
    async ({ email, password }) => {
      const data = await apiRequest("/api/auth/login", {
        method: "POST",
        body: { email, password },
        skipUnauthorizedHandler: true,
      });
      applyAuthSession(data);
      return data.user;
    },
    [applyAuthSession]
  );

  const loginWithGoogle = useCallback(
    async (idToken) => {
      const data = await apiRequest("/api/auth/google", {
        method: "POST",
        body: { id_token: idToken },
        skipUnauthorizedHandler: true,
      });
      applyAuthSession(data);
      return data.user;
    },
    [applyAuthSession]
  );

  const updatePreferences = useCallback(async (updates) => {
    const updatedUser = await apiRequest("/api/users/me/preferences", {
      method: "PATCH",
      body: updates,
    });
    setUser(updatedUser);
    return updatedUser;
  }, []);

  const value = useMemo(
    () => ({
      user,
      token,
      initializing,
      isAuthenticated: Boolean(user),
      register,
      login,
      loginWithGoogle,
      logout,
      updatePreferences,
    }),
    [user, token, initializing, register, login, loginWithGoogle, logout, updatePreferences]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used inside an AuthProvider.");
  }
  return context;
}
