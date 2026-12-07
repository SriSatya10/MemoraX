import { useCallback, useEffect, useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import {
  Activity,
  Clock,
  Database,
  FilePlus2,
  GitFork,
  History,
  LayoutDashboard,
  LogOut,
  Menu,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  X,
} from "lucide-react";

import { checkHealth } from "@/api/endpoints";
import type { HealthResponse } from "@/api/types";
import { useAuth } from "@/components/auth/AuthContext";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

interface NavItem {
  label: string;
  to: string;
  icon: React.ComponentType<{ className?: string }>;
}

const NAV_ITEMS: NavItem[] = [
  { label: "Dashboard", to: "/", icon: LayoutDashboard },
  { label: "Memory Explorer", to: "/memories", icon: Database },
  { label: "Claim Workspace", to: "/claims", icon: FilePlus2 },
  { label: "Impact Simulator", to: "/impact", icon: GitFork },
  { label: "Bitemporal Timeline", to: "/timeline", icon: Clock },
  { label: "Trust Ledger", to: "/trust", icon: ShieldCheck },
  { label: "Quarantine", to: "/quarantine", icon: ShieldAlert },
  { label: "Event History", to: "/events", icon: History },
];

export interface AppShellOutletContext {
  refreshHealth: () => Promise<void>;
}

type ConnectionState = "checking" | "connected" | "offline";

export function AppShell() {
  const { authEnabled, user, signOut } = useAuth();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [connectionState, setConnectionState] =
    useState<ConnectionState>("checking");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  const refreshHealth = useCallback(async () => {
    setConnectionState("checking");
    try {
      const result = await checkHealth();
      setHealth(result);
      setHealthError(null);
      setConnectionState("connected");
    } catch (error) {
      setHealth(null);
      setHealthError(
        error instanceof Error ? error.message : "API unreachable",
      );
      setConnectionState("offline");
    }
  }, []);

  useEffect(() => {
    void refreshHealth();
    const timer = window.setInterval(() => {
      void refreshHealth();
    }, 30000);
    return () => window.clearInterval(timer);
  }, [refreshHealth]);

  const statusBadge = (() => {
    if (connectionState === "checking" && !health) {
      return (
        <Badge variant="outline" className="gap-1.5 font-mono">
          <Activity className="h-3 w-3 animate-pulse text-primary" />
          API: Checking
        </Badge>
      );
    }

    if (connectionState === "connected" && health) {
      return (
        <Badge variant="active" className="gap-1.5 font-mono">
          <span className="h-2 w-2 rounded-full bg-emerald-400" />
          API: {health.status.toUpperCase()} ({health.persistence_mode})
        </Badge>
      );
    }

    return (
      <Badge
        variant="reverted"
        className="gap-1.5 font-mono"
        title={healthError ?? "Backend health endpoint unreachable"}
      >
        <span className="h-2 w-2 rounded-full bg-rose-400" />
        API: Offline
      </Badge>
    );
  })();

  const navContent = (
    <nav
      className="flex flex-1 flex-col justify-between gap-1.5 overflow-y-auto px-3 py-3"
      aria-label="Primary"
    >
      {NAV_ITEMS.map((item) => {
        const Icon = item.icon;
        return (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.to === "/"}
            onClick={() => setSidebarOpen(false)}
            className={({ isActive }) =>
              cn(
                "flex w-full flex-1 min-h-10 items-center justify-start gap-3 rounded-md px-3 text-sm font-medium transition-colors",
                isActive
                  ? "bg-primary/15 text-primary border border-primary/30"
                  : "text-muted-foreground hover:bg-surface-elevated hover:text-foreground border border-transparent",
              )
            }
          >
            <Icon className="h-4 w-4 shrink-0" />
            <span className="truncate">{item.label}</span>
          </NavLink>
        );
      })}
    </nav>
  );

  return (
    <div className="flex min-h-screen bg-background text-foreground">
      {/* Desktop Sidebar */}
      <aside className="hidden w-64 shrink-0 flex-col border-r border-border bg-surface lg:sticky lg:top-0 lg:flex lg:h-screen">
        <div className="flex h-14 shrink-0 items-center gap-3 border-b border-border px-6">
          <div className="flex h-7 w-7 items-center justify-center rounded-md border border-primary/40 bg-primary/15 text-primary font-mono text-xs font-bold">
            MX
          </div>
          <div className="flex flex-col">
            <span className="text-sm font-semibold tracking-tight text-foreground">
              MemoraX
            </span>
            <span className="text-[11px] leading-none text-muted-foreground">
              Governance Engine
            </span>
          </div>
        </div>
        {navContent}
        <div className="shrink-0 border-t border-border px-6 py-3 text-xs text-muted-foreground">
          <div className="font-mono">MemoraX</div>
        </div>
      </aside>

      {/* Mobile Sidebar Overlay */}
      {sidebarOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-950/75"
            onClick={() => setSidebarOpen(false)}
          />
          <aside className="relative z-50 flex h-full w-64 flex-col border-r border-border bg-surface">
            <div className="flex h-14 shrink-0 items-center justify-between border-b border-border px-6">
              <div className="flex items-center gap-2.5">
                <div className="flex h-7 w-7 items-center justify-center rounded-md border border-primary/40 bg-primary/15 text-primary font-mono text-xs font-bold">
                  MX
                </div>
                <span className="text-sm font-semibold">MemoraX</span>
              </div>
              <Button
                variant="ghost"
                size="icon"
                onClick={() => setSidebarOpen(false)}
                aria-label="Close navigation"
              >
                <X className="h-4 w-4" />
              </Button>
            </div>
            {navContent}
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border bg-surface/90 px-3 sm:px-6">
          <div className="flex min-w-0 items-center gap-2 sm:gap-3">
            <Button
              variant="ghost"
              size="icon"
              className="shrink-0 lg:hidden"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open navigation"
            >
              <Menu className="h-5 w-5" />
            </Button>
            <div className="flex min-w-0 items-baseline gap-2.5">
              <h1 className="truncate text-sm font-semibold tracking-tight text-foreground sm:text-base">
                <span className="sm:hidden">MemoraX</span>
                <span className="hidden sm:inline">MemoraX</span>
              </h1>
              <span className="hidden text-xs text-muted-foreground md:inline">
                Safe, Auditable AI Memory
              </span>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            {statusBadge}
            <Button
              variant="ghost"
              size="icon"
              onClick={() => void refreshHealth()}
              aria-label="Refresh API status"
              title="Refresh API connection status"
            >
              <RefreshCw
                className={cn(
                  "h-4 w-4",
                  connectionState === "checking" && "animate-spin",
                )}
              />
            </Button>
            {authEnabled && user && (
              <div className="flex items-center gap-2 border-l border-border pl-2">
                {user.picture && (
                  <img
                    src={user.picture}
                    alt={user.name ?? user.email}
                    className="h-6 w-6 rounded-full border border-border object-cover"
                    referrerPolicy="no-referrer"
                  />
                )}
                <span className="hidden max-w-[160px] truncate text-xs text-muted-foreground sm:inline">
                  {user.name || user.email}
                </span>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => void signOut()}
                  aria-label="Sign out"
                  title={`Signed in as ${user.email}`}
                >
                  <LogOut className="h-3.5 w-3.5" />
                  <span className="hidden md:inline">Sign out</span>
                </Button>
              </div>
            )}
          </div>
        </header>

        <main className="flex-1 overflow-y-auto p-4 sm:p-6">
          <div className="mx-auto max-w-7xl">
            <Outlet context={{ refreshHealth } satisfies AppShellOutletContext} />
          </div>
        </main>
      </div>
    </div>
  );
}

