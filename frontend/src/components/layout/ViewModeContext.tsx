import {
  createContext,
  useCallback,
  useContext,
  useState,
  type ReactNode,
} from "react";

export type ViewMode = "simple" | "advanced";

const VIEW_MODE_KEY = "memorax_view_mode";
const WELCOME_DISMISSED_KEY = "memorax_welcome_dismissed";

interface ViewModeContextValue {
  mode: ViewMode;
  isSimple: boolean;
  setMode: (next: ViewMode) => void;
  toggleMode: () => void;
  welcomeOpen: boolean;
  openWelcome: () => void;
  dismissWelcome: () => void;
}

const ViewModeContext = createContext<ViewModeContextValue | null>(null);

function readInitialMode(): ViewMode {
  try {
    const raw = window.localStorage.getItem(VIEW_MODE_KEY);
    return raw === "advanced" ? "advanced" : "simple";
  } catch {
    return "simple";
  }
}

function readInitialWelcomeOpen(): boolean {
  try {
    return window.localStorage.getItem(WELCOME_DISMISSED_KEY) !== "true";
  } catch {
    return false;
  }
}

export function ViewModeProvider({ children }: { children: ReactNode }) {
  const [mode, setModeState] = useState<ViewMode>(readInitialMode);
  const [welcomeOpen, setWelcomeOpen] = useState<boolean>(readInitialWelcomeOpen);

  const setMode = useCallback((next: ViewMode) => {
    setModeState(next);
    try {
      window.localStorage.setItem(VIEW_MODE_KEY, next);
    } catch {
      // Ignore storage failures
    }
  }, []);

  const toggleMode = useCallback(() => {
    setModeState((prev) => {
      const next: ViewMode = prev === "simple" ? "advanced" : "simple";
      try {
        window.localStorage.setItem(VIEW_MODE_KEY, next);
      } catch {
        // Ignore storage failures
      }
      return next;
    });
  }, []);

  const openWelcome = useCallback(() => {
    setWelcomeOpen(true);
  }, []);

  const dismissWelcome = useCallback(() => {
    setWelcomeOpen(false);
    try {
      window.localStorage.setItem(WELCOME_DISMISSED_KEY, "true");
    } catch {
      // Ignore storage failures
    }
  }, []);

  return (
    <ViewModeContext.Provider
      value={{
        mode,
        isSimple: mode === "simple",
        setMode,
        toggleMode,
        welcomeOpen,
        openWelcome,
        dismissWelcome,
      }}
    >
      {children}
    </ViewModeContext.Provider>
  );
}

export function useViewMode(): ViewModeContextValue {
  const ctx = useContext(ViewModeContext);
  if (!ctx) {
    throw new Error("useViewMode must be used inside ViewModeProvider");
  }
  return ctx;
}
