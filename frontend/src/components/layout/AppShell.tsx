import { useCallback, useEffect, useState } from "react";
import { Link, NavLink, Outlet } from "react-router-dom";
import {
  Activity,
  ChevronDown,
  Clock,
  Database,
  FilePlus2,
  GitFork,
  HelpCircle,
  History,
  LayoutDashboard,
  LogOut,
  Menu,
  PlayCircle,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  X,
} from "lucide-react";

import { checkHealth } from "@/api/endpoints";
import type { HealthResponse } from "@/api/types";
import { useAuth } from "@/components/auth/AuthContext";
import { useViewMode } from "@/components/layout/ViewModeContext";
import { WelcomeModal } from "@/components/shared/WelcomeModal";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

interface NavItem {
  label: string;
  to: string;
  icon: React.ComponentType<{ className?: string }>;
}

const PRIMARY_NAV_ITEMS: NavItem[] = [
  { label: "Demo", to: "/demo", icon: PlayCircle },
  { label: "Ask Memory", to: "/ask", icon: Search },
  { label: "Add Information", to: "/add", icon: FilePlus2 },
];

const ADVANCED_NAV_ITEMS: NavItem[] = [
  { label: "Overview", to: "/advanced/overview", icon: LayoutDashboard },
  { label: "All Memories", to: "/advanced/memories", icon: Database },
  { label: "What Will Break?", to: "/advanced/impact", icon: GitFork },
  { label: "Time Travel", to: "/advanced/timeline", icon: Clock },
  { label: "Source Trust", to: "/advanced/trust", icon: ShieldCheck },
  { label: "Needs Review", to: "/advanced/review", icon: ShieldAlert },
  { label: "Change Log", to: "/advanced/events", icon: History },
];

const ADVANCED_OPEN_STORAGE_KEY = "memorax_nav_advanced_open";

function readInitialAdvancedNav(): boolean {
  try {
    return window.localStorage.getItem(ADVANCED_OPEN_STORAGE_KEY) === "true";
  } catch {
    return false;
  }
}

export interface AppShellOutletContext {
  refreshHealth: () => Promise<void>;
}

type ConnectionState = "checking" | "connected" | "offline";

export function AppShell() {
  const { authEnabled, user, signOut } = useAuth();
  const { mode, setMode, openWelcome } = useViewMode();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState<boolean>(
    readInitialAdvancedNav,
  );
  const [connectionState, setConnectionState] =
    useState<ConnectionState>("checking");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  const toggleAdvancedNav = () => {
    setAdvancedOpen((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(ADVANCED_OPEN_STORAGE_KEY, String(next));
      } catch {
        // Ignore storage failure
      }
      return next;
    });
  };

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
          Checking
        </Badge>
      );
    }

    if (connectionState === "connected" && health) {
      return (
        <Badge variant="active" className="gap-1.5 font-mono">
          <span className="h-2 w-2 rounded-full bg-emerald-400" />
          Connected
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
        Offline
      </Badge>
    );
  })();

  const renderNavLink = (item: NavItem) => {
    const Icon = item.icon;
    return (
      <NavLink
        key={item.to}
        to={item.to}
        onClick={() => setSidebarOpen(false)}
        className={({ isActive }) =>
          cn(
            "flex w-full min-h-10 items-center justify-start gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary",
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
  };

  const navContent = (
    <nav
      className="flex flex-1 flex-col gap-4 overflow-y-auto px-3 py-4"
      aria-label="Primary"
    >
      <div className="space-y-1">
        {PRIMARY_NAV_ITEMS.map((item) => renderNavLink(item))}
      </div>

      <div className="border-t border-border pt-3">
        <button
          type="button"
          onClick={toggleAdvancedNav}
          aria-expanded={advancedOpen}
          className="flex w-full items-center justify-between rounded-md px-3 py-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground hover:bg-surface-elevated hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        >
          <span>Advanced</span>
          <ChevronDown
            className={cn(
              "h-4 w-4 transition-transform",
              advancedOpen && "rotate-180",
            )}
          />
        </button>

        {advancedOpen && (
          <div className="mt-1 space-y-1">
            {ADVANCED_NAV_ITEMS.map((item) => renderNavLink(item))}
          </div>
        )}
      </div>
    </nav>
  );

  return (
    <div className="flex min-h-screen bg-background text-foreground">
      <WelcomeModal />

      {/* Desktop Sidebar */}
      <aside className="hidden w-64 shrink-0 flex-col border-r border-border bg-surface lg:sticky lg:top-0 lg:flex lg:h-screen">
        <Link
          to="/"
          className="flex h-14 shrink-0 items-center gap-3 border-b border-border px-6 hover:bg-surface-elevated/40"
        >
          <div className="flex h-7 w-7 items-center justify-center rounded-md border border-primary/40 bg-primary/15 text-primary font-mono text-xs font-bold">
            MX
          </div>
          <div className="flex flex-col">
            <span className="text-sm font-semibold tracking-tight text-foreground">
              MemoraX
            </span>
            <span className="text-[11px] leading-none text-muted-foreground">
              Conflict-Aware Memory
            </span>
          </div>
        </Link>
        {navContent}
        <div className="shrink-0 border-t border-border px-6 py-3 text-xs text-muted-foreground">
          <Link to="/" className="hover:text-foreground">
            Home
          </Link>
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
              <Link
                to="/"
                onClick={() => setSidebarOpen(false)}
                className="flex items-center gap-2.5"
              >
                <div className="flex h-7 w-7 items-center justify-center rounded-md border border-primary/40 bg-primary/15 text-primary font-mono text-xs font-bold">
                  MX
                </div>
                <span className="text-sm font-semibold">MemoraX</span>
              </Link>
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
            <Link
              to="/"
              className="truncate text-sm font-semibold tracking-tight text-foreground sm:text-base lg:hidden"
            >
              MemoraX
            </Link>

            {/* Simple / Advanced Global Mode Switch */}
            <div
              role="group"
              aria-label="View complexity mode"
              className="inline-flex items-center rounded-lg border border-border bg-background/70 p-0.5 text-xs"
            >
              <button
                type="button"
                onClick={() => setMode("simple")}
                className={cn(
                  "rounded-md px-2.5 py-1 font-medium transition-colors",
                  mode === "simple"
                    ? "bg-primary/20 text-primary"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                Simple
              </button>
              <button
                type="button"
                onClick={() => setMode("advanced")}
                className={cn(
                  "rounded-md px-2.5 py-1 font-medium transition-colors",
                  mode === "advanced"
                    ? "bg-primary/20 text-primary"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                Advanced
              </button>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <Button
              variant="ghost"
              size="sm"
              onClick={openWelcome}
              aria-label="Open help guide"
            >
              <HelpCircle className="h-4 w-4" />
              <span className="hidden sm:inline">Help</span>
            </Button>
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

        <main className="flex-1 overflow-y-auto p-4 sm:p-6 lg:p-8">
          {connectionState === "offline" && (
            <div className="mx-auto mb-4 flex max-w-[1100px] flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
              <span>
                Backend unreachable. Start demo mode with{" "}
                <code className="font-mono">
                  docker compose -f docker-compose.demo.yml up
                </code>{" "}
                or run the API server locally.
              </span>
              <Link
                to="/demo"
                className="font-semibold text-primary hover:underline"
              >
                Open Demo
              </Link>
            </div>
          )}
          <div className="mx-auto max-w-[1100px]">
            <Outlet context={{ refreshHealth } satisfies AppShellOutletContext} />
          </div>
        </main>
      </div>
    </div>
  );
}
