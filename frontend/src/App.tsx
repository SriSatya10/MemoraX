import { Suspense, lazy } from "react";
import { Loader2 } from "lucide-react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { AuthProvider } from "@/components/auth/AuthContext";
import { GoogleSignInGate } from "@/components/auth/GoogleSignInGate";
import { AppShell } from "@/components/layout/AppShell";

const DashboardPage = lazy(() =>
  import("@/pages/DashboardPage").then((m) => ({ default: m.DashboardPage })),
);
const MemoryExplorerPage = lazy(() =>
  import("@/pages/MemoryExplorerPage").then((m) => ({
    default: m.MemoryExplorerPage,
  })),
);
const ClaimWorkspacePage = lazy(() =>
  import("@/pages/ClaimWorkspacePage").then((m) => ({
    default: m.ClaimWorkspacePage,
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
    <div className="flex items-center gap-2 py-12 text-sm text-muted-foreground">
      <Loader2 className="h-4 w-4 animate-spin text-primary" />
      Loading workspace module…
    </div>
  );
}

export function App() {
  return (
    <AuthProvider>
      <GoogleSignInGate>
        <BrowserRouter>
          <Suspense fallback={<RouteLoadingFallback />}>
            <Routes>
              <Route element={<AppShell />}>
                <Route index element={<DashboardPage />} />
                <Route path="memories" element={<MemoryExplorerPage />} />
                <Route path="claims" element={<ClaimWorkspacePage />} />
                <Route path="impact" element={<ImpactSimulatorPage />} />
                <Route path="timeline" element={<BitemporalTimelinePage />} />
                <Route path="trust" element={<TrustLedgerPage />} />
                <Route path="quarantine" element={<QuarantinePage />} />
                <Route path="events" element={<EventHistoryPage />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Route>
            </Routes>
          </Suspense>
        </BrowserRouter>
      </GoogleSignInGate>
    </AuthProvider>
  );
}

export default App;
