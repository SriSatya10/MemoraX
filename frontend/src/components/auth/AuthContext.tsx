import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";

import {
  AUTH_EXPIRED_EVENT,
  clearStoredAuthToken,
  getStoredAuthToken,
  normalizeApiError,
  setStoredAuthToken,
} from "@/api/client";
import {
  getAuthConfig,
  getCurrentUser,
  loginWithGoogle,
  logoutAuth,
} from "@/api/endpoints";
import type { AuthUser } from "@/api/types";

interface AuthContextValue {
  loading: boolean;
  authEnabled: boolean;
  googleClientId: string | null;
  user: AuthUser | null;
  error: string | null;
  signInWithGoogleCredential: (credential: string) => Promise<void>;
  signOut: () => Promise<void>;
  refreshAuth: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [authEnabled, setAuthEnabled] = useState(false);
  const [googleClientId, setGoogleClientId] = useState<string | null>(null);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refreshAuth = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const cfg = await getAuthConfig();
      setAuthEnabled(cfg.auth_enabled);
      setGoogleClientId(cfg.google_client_id ?? null);

      if (!cfg.auth_enabled) {
        setUser(null);
        return;
      }

      const token = getStoredAuthToken();
      if (!token) {
        setUser(null);
        return;
      }

      try {
        const me = await getCurrentUser();
        setUser(me.user ?? null);
      } catch {
        clearStoredAuthToken();
        setUser(null);
      }
    } catch (err) {
      const apiErr = normalizeApiError(err);
      // If backend is unreachable, allow the app shell to render its offline state
      if (apiErr.status === null) {
        setAuthEnabled(false);
        setUser(null);
      } else {
        setError(apiErr.message);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshAuth();
  }, [refreshAuth]);

  useEffect(() => {
    const onExpired = () => {
      setUser(null);
      setError("Your session expired. Please sign in with Google again.");
    };
    window.addEventListener(AUTH_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, onExpired);
  }, []);

  const signInWithGoogleCredential = useCallback(async (credential: string) => {
    setError(null);
    try {
      const session = await loginWithGoogle(credential);
      setStoredAuthToken(session.access_token);
      setUser(session.user);
    } catch (err) {
      const apiErr = normalizeApiError(err);
      setError(apiErr.message);
    }
  }, []);

  const signOut = useCallback(async () => {
    await logoutAuth();
    clearStoredAuthToken();
    setUser(null);
    setError(null);
    try {
      const google = (
        window as unknown as {
          google?: { accounts?: { id?: { disableAutoSelect?: () => void } } };
        }
      ).google;
      google?.accounts?.id?.disableAutoSelect?.();
    } catch {
      // Ignore GIS cleanup errors
    }
  }, []);

  return (
    <AuthContext.Provider
      value={{
        loading,
        authEnabled,
        googleClientId,
        user,
        error,
        signInWithGoogleCredential,
        signOut,
        refreshAuth,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
