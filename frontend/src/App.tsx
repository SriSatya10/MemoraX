import { Suspense, lazy } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { AuthProvider } from "@/components/auth/AuthContext";
import { GoogleSignInGate } from "@/components/auth/GoogleSignInGate";
import { AppShell } from "@/components/layout/AppShell";
import { ViewModeProvider } from "@/components/layout/ViewModeContext";

const HomePage = lazy(() =>
  import("@/pages/HomePage").then((m) => ({ default: m.HomePage })),
);
const DemoPage = lazy(() =>
  import("@/pages/DemoPage").then((m) => ({ default: m.DemoPage })),
);
const AskPage = lazy(() =>
  import("@/pages/AskPage").then((m) => ({ default: m.AskPage })),
);
const ClaimWorkspacePage = lazy(() =>
  import("@/pages/ClaimWorkspacePage").then((m) => ({
    default: m.ClaimWorkspacePage,
  })),
);
const DashboardPage = lazy(() =>
  import("@/pages/DashboardPage").then((m) => ({ default: m.DashboardPage })),
);
const MemoryExplorerPage = lazy(() =>
  import("@/pages/MemoryExplorerPage").then((m) => ({
    default: m.MemoryExplorerPage,
  })),
);
const ImpactSimulatorPage = lazy(() =>
  import("@/pages/ImpactSimulatorPage").then((m) => ({
    default: m.ImpactSimulatorPage,
  })),
);
const BitemporalTimelinePage = lazy(() =>
  import("@/pages/BitemporalTimelinePage").then((m) => ({
    default: m.BitemporalTimelinePage,
  })),
);
const TrustLedgerPage = lazy(() =>
  import("@/pages/TrustLedgerPage").then((m) => ({
    default: m.TrustLedgerPage,
  })),
);
const QuarantinePage = lazy(() =>
  import("@/pages/QuarantinePage").then((m) => ({
    default: m.QuarantinePage,
  })),
);
const EventHistoryPage = lazy(() =>
  import("@/pages/EventHistoryPage").then((m) => ({
    default: m.EventHistoryPage,
  })),
);

function RouteLoadingFallback() {
  return (
    <div className="mx-auto max-w-[1100px] space-y-4 py-8">
      <div className="h-8 w-56 animate-pulse rounded bg-surface-elevated" />
      <div className="h-44 animate-pulse rounded-xl border border-border bg-surface" />
    </div>
  );
}

export function App() {
  return (
    <AuthProvider>
      <ViewModeProvider>
        <GoogleSignInGate>
          <BrowserRouter>
            <Suspense fallback={<RouteLoadingFallback />}>
              <Routes>
                <Route element={<AppShell />}>
                  <Route index element={<HomePage />} />
                  <Route path="demo" element={<DemoPage />} />
                  <Route path="ask" element={<AskPage />} />
                  <Route path="add" element={<ClaimWorkspacePage />} />

                  {/* Advanced pages under /advanced/* */}
                  <Route path="advanced/overview" element={<DashboardPage />} />
                  <Route path="advanced/memories" element={<MemoryExplorerPage />} />
                  <Route path="advanced/impact" element={<ImpactSimulatorPage />} />
                  <Route
                    path="advanced/timeline"
                    element={<BitemporalTimelinePage />}
                  />
                  <Route path="advanced/trust" element={<TrustLedgerPage />} />
                  <Route path="advanced/review" element={<QuarantinePage />} />
                  <Route path="advanced/events" element={<EventHistoryPage />} />

                  {/* Preserve legacy URLs via clean redirects */}
                  <Route
                    path="dashboard"
                    element={<Navigate to="/advanced/overview" replace />}
                  />
                  <Route
                    path="memories"
                    element={<Navigate to="/advanced/memories" replace />}
                  />
                  <Route path="claims" element={<Navigate to="/add" replace />} />
                  <Route
                    path="impact"
                    element={<Navigate to="/advanced/impact" replace />}
                  />
                  <Route
                    path="timeline"
                    element={<Navigate to="/advanced/timeline" replace />}
                  />
                  <Route
                    path="trust"
                    element={<Navigate to="/advanced/trust" replace />}
                  />
                  <Route
                    path="quarantine"
                    element={<Navigate to="/advanced/review" replace />}
                  />
                  <Route
                    path="events"
                    element={<Navigate to="/advanced/events" replace />}
                  />

                  <Route path="*" element={<Navigate to="/" replace />} />
                </Route>
              </Routes>
            </Suspense>
          </BrowserRouter>
        </GoogleSignInGate>
      </ViewModeProvider>
    </AuthProvider>
  );
}

export default App;
