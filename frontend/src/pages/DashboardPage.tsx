import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import {
  Activity,
  ArrowRight,
  Clock,
  Database,
  FilePlus2,
  GitFork,
  History,
  Info,
  Loader2,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";

import { normalizeApiError, type ApiError } from "@/api/client";
import {
  checkHealth,
  listEvents,
  listMemories,
  listQuarantine,
} from "@/api/endpoints";
import type {
  HealthResponse,
  MemoryEventRecord,
  MemoryRecord,
  MemoryStatus,
  QuarantineItem,
} from "@/api/types";
import { NovaPayDemoPanel } from "@/components/demo/NovaPayDemoPanel";
import type { AppShellOutletContext } from "@/components/layout/AppShell";
import { StateBanner } from "@/components/shared/StateBanner";
import {
  DecisionBadge,
  EventTypeBadge,
  MemoryStatusBadge,
} from "@/components/shared/StatusBadges";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatUtcTimestamp } from "@/lib/format";

interface SectionState<T> {
  data: T | null;
  error: ApiError | null;
}

const ALL_STATUSES: MemoryStatus[] = [
  "ACTIVE",
  "SUPERSEDED",
  "QUARANTINED",
  "REVERTED",
];

const QUICK_ROUTES = [
  {
    title: "Memory Explorer",
    description: "Browse saved facts, environments, proof, and links.",
    to: "/memories",
    icon: Database,
  },
  {
    title: "Claim Workspace",
    description: "Add a new fact, test it safely, then save it.",
    to: "/claims",
    icon: FilePlus2,
  },
  {
    title: "Impact Simulator",
    description: "See what else might break before changing a fact.",
    to: "/impact",
    icon: GitFork,
  },
  {
    title: "Bitemporal Timeline",
    description: "Compare real-world change dates vs. when we learned them.",
    to: "/timeline",
    icon: Clock,
  },
  {
    title: "Trust Ledger",
    description: "Check who reported a fact and spot copied rumors.",
    to: "/trust",
    icon: ShieldCheck,
  },
  {
    title: "Quarantine",
    description: "Approve or block suspicious facts waiting for review.",
    to: "/quarantine",
    icon: ShieldAlert,
  },
  {
    title: "Event History",
    description: "Full change log and safe undo (rollback) controls.",
    to: "/events",
    icon: History,
  },
];

export function DashboardPage() {
  const shellContext = useOutletContext<AppShellOutletContext | undefined>();
  const [loading, setLoading] = useState(true);
  const [healthState, setHealthState] = useState<SectionState<HealthResponse>>({
    data: null,
    error: null,
  });
  const [memoriesState, setMemoriesState] = useState<SectionState<MemoryRecord[]>>({
    data: null,
    error: null,
  });
  const [eventsState, setEventsState] = useState<SectionState<MemoryEventRecord[]>>({
    data: null,
    error: null,
  });
  const [quarantineState, setQuarantineState] = useState<SectionState<QuarantineItem[]>>({
    data: null,
    error: null,
  });

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    const [healthRes, memoriesRes, eventsRes, quarantineRes] =
      await Promise.allSettled([
        checkHealth(),
        listMemories(),
        listEvents(),
        listQuarantine(),
      ]);

    setHealthState(
      healthRes.status === "fulfilled"
        ? { data: healthRes.value, error: null }
        : { data: null, error: normalizeApiError(healthRes.reason) },
    );
    setMemoriesState(
      memoriesRes.status === "fulfilled"
        ? { data: memoriesRes.value, error: null }
        : { data: null, error: normalizeApiError(memoriesRes.reason) },
    );
    setEventsState(
      eventsRes.status === "fulfilled"
        ? { data: eventsRes.value, error: null }
        : { data: null, error: normalizeApiError(eventsRes.reason) },
    );
    setQuarantineState(
      quarantineRes.status === "fulfilled"
        ? { data: quarantineRes.value, error: null }
        : { data: null, error: normalizeApiError(quarantineRes.reason) },
    );
    setLoading(false);
  }, []);

  const handleWorkspaceUpdated = useCallback(async () => {
    await Promise.allSettled([
      loadDashboard(),
      shellContext?.refreshHealth() ?? Promise.resolve(),
    ]);
  }, [loadDashboard, shellContext]);

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard]);

  const isOffline = useMemo(() => {
    const errors = [
      healthState.error,
      memoriesState.error,
      eventsState.error,
      quarantineState.error,
    ].filter((err): err is ApiError => err !== null);

    return errors.length === 4 && errors.every((err) => err.status === null);
  }, [
    healthState.error,
    memoriesState.error,
    eventsState.error,
    quarantineState.error,
  ]);

  const memoryStats = useMemo(() => {
    const records = memoriesState.data;
    if (!records) {
      return null;
    }

    const byStatus: Record<MemoryStatus, number> = {
      ACTIVE: 0,
      SUPERSEDED: 0,
      QUARANTINED: 0,
      REVERTED: 0,
    };
    const lineageSet = new Set<string>();
    let openTxCount = 0;

    for (const record of records) {
      byStatus[record.status] += 1;
      lineageSet.add(record.lineage_id);
      if (!record.tx_to) {
        openTxCount += 1;
      }
    }

    return {
      totalSlices: records.length,
      distinctLineages: lineageSet.size,
      openTxCount,
      byStatus,
    };
  }, [memoriesState.data]);

  const recentEvents = useMemo(() => {
    if (!eventsState.data) {
      return [];
    }
    return [...eventsState.data]
      .sort((a, b) => {
        const seqDiff = (b.seq_no ?? 0) - (a.seq_no ?? 0);
        if (seqDiff !== 0) {
          return seqDiff;
        }
        return b.created_at.localeCompare(a.created_at);
      })
      .slice(0, 6);
  }, [eventsState.data]);

  const quarantineStats = useMemo(() => {
    const items = quarantineState.data;
    if (!items) {
      return null;
    }
    const pending = items.filter((item) => !item.reviewed);
    const reviewed = items.filter((item) => item.reviewed);
    return {
      total: items.length,
      pendingCount: pending.length,
      reviewedCount: reviewed.length,
      recentItems: items.slice(0, 5),
    };
  }, [quarantineState.data]);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-3 border-b border-border pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold tracking-tight text-foreground">
            Dashboard
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Overview of saved facts, recent changes, and items waiting for
            review.
          </p>
        </div>
        <Button
          variant="secondary"
          size="sm"
          onClick={() => void loadDashboard()}
          disabled={loading}
        >
          {loading ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <RefreshCw className="h-4 w-4" />
          )}
          Refresh
        </Button>
      </div>

      {/* Offline state */}
      {isOffline && (
        <StateBanner
          tone="offline"
          title="Backend API is unreachable"
          description={
            healthState.error?.message ||
            "Make sure the FastAPI server is running."
          }
        />
      )}

      {/* Brief Plain-Language Project Explanation */}
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="flex items-center gap-2 text-base">
            <Info className="h-4 w-4 text-primary" />
            What MemoraX Does
          </CardTitle>
          <CardDescription>
            A safe, time-aware notebook for AI memory—so facts are verified,
            separated by environment, and easy to undo without losing history.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 text-xs text-muted-foreground">
            <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
              <p className="font-semibold text-foreground">1. Blocks Rumors</p>
              <p>
                Weak or unverified claims go to Quarantine instead of
                overwriting trusted facts.
              </p>
            </div>
            <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
              <p className="font-semibold text-foreground">
                2. Separates Contexts
              </p>
              <p>
                Rules for different places (like Production vs. Staging) stay
                active side by side.
              </p>
            </div>
            <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
              <p className="font-semibold text-foreground">
                3. Tracks Two Clocks
              </p>
              <p>
                Remembers when a fact changed in real life vs. when the system
                found out.
              </p>
            </div>
            <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
              <p className="font-semibold text-foreground">
                4. Safe Undo &amp; Preview
              </p>
              <p>
                Shows what depends on a fact before editing, and undoes mistakes
                without erasing history.
              </p>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Overview cards */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between">
              <span>Server Status</span>
              <Activity className="h-4 w-4 text-primary" />
            </CardDescription>
            <CardTitle className="text-2xl font-mono">
              {loading && !healthState.data
                ? "Checking…"
                : healthState.data
                  ? healthState.data.status.toUpperCase()
                  : "Unavailable"}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {healthState.data ? (
              <div>
                Mode:{" "}
                <span className="font-mono text-foreground">
                  {healthState.data.persistence_mode}
                </span>{" "}
                • Sources:{" "}
                <span className="font-mono text-foreground tabular-nums">
                  {healthState.data.sources_count}
                </span>
              </div>
            ) : (
              <span>{healthState.error?.message ?? "Unavailable"}</span>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between">
              <span>Saved Facts (Versions)</span>
              <Database className="h-4 w-4 text-primary" />
            </CardDescription>
            <CardTitle className="text-2xl font-mono tabular-nums">
              {loading && !healthState.data && !memoryStats
                ? "…"
                : healthState.data
                  ? healthState.data.memories_count
                  : memoryStats
                    ? memoryStats.totalSlices
                    : "Unavailable"}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {memoryStats ? (
              <span>
                Topics:{" "}
                <span className="font-mono text-foreground tabular-nums">
                  {memoryStats.distinctLineages}
                </span>{" "}
                • Current:{" "}
                <span className="font-mono text-foreground tabular-nums">
                  {memoryStats.openTxCount}
                </span>
              </span>
            ) : (
              <span>{memoriesState.error?.message ?? "Unavailable"}</span>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between">
              <span>Change History</span>
              <History className="h-4 w-4 text-primary" />
            </CardDescription>
            <CardTitle className="text-2xl font-mono tabular-nums">
              {loading && !healthState.data && !eventsState.data
                ? "…"
                : healthState.data
                  ? healthState.data.events_count
                  : eventsState.data
                    ? eventsState.data.length
                    : "Unavailable"}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {eventsState.data ? (
              <span>Recorded audit events</span>
            ) : (
              <span>{eventsState.error?.message ?? "Unavailable"}</span>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between">
              <span>Waiting Review</span>
              <ShieldAlert className="h-4 w-4 text-amber-400" />
            </CardDescription>
            <CardTitle className="text-2xl font-mono tabular-nums">
              {loading && !quarantineStats
                ? "…"
                : quarantineStats
                  ? quarantineStats.total
                  : "Unavailable"}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {quarantineStats ? (
              <span>
                Pending:{" "}
                <span className="font-mono text-amber-300 tabular-nums">
                  {quarantineStats.pendingCount}
                </span>{" "}
                • Done:{" "}
                <span className="font-mono text-foreground tabular-nums">
                  {quarantineStats.reviewedCount}
                </span>
              </span>
            ) : (
              <span>{quarantineState.error?.message ?? "Unavailable"}</span>
            )}
          </CardContent>
        </Card>
      </div>

      {/* NovaPay Demo Seed/Reset Panel */}
      <NovaPayDemoPanel
        persistenceMode={healthState.data?.persistence_mode ?? null}
        onWorkspaceUpdated={handleWorkspaceUpdated}
      />

      {/* Fact Status Breakdown */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle>Saved Facts by Status</CardTitle>
        </CardHeader>
        <CardContent>
          {memoriesState.error && !isOffline ? (
            <StateBanner
              tone="error"
              title="Failed to load fact counts"
              description={memoriesState.error.message}
            />
          ) : !memoryStats ? (
            <p className="text-sm text-muted-foreground">
              {loading ? "Loading…" : "Unavailable."}
            </p>
          ) : memoryStats.totalSlices === 0 ? (
            <StateBanner
              tone="info"
              title="No facts saved yet"
              description="Click Seed NovaPay above to load the sample story, or add a fact in Claim Workspace."
            />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 md:grid-cols-4">
              {ALL_STATUSES.map((status) => {
                const count = memoryStats.byStatus[status];
                const pct =
                  memoryStats.totalSlices > 0
                    ? ((count / memoryStats.totalSlices) * 100).toFixed(0)
                    : "0";
                return (
                  <div
                    key={status}
                    className="rounded-md border border-border bg-background/50 p-3.5"
                  >
                    <MemoryStatusBadge status={status} />
                    <div className="mt-3 flex items-baseline justify-between">
                      <span className="text-2xl font-semibold font-mono tabular-nums">
                        {count}
                      </span>
                      <span className="text-xs text-muted-foreground font-mono tabular-nums">
                        {pct}%
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Recent activity + Quarantine queue */}
      <div className="grid gap-6 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader className="flex flex-row items-center justify-between space-y-0">
            <div>
              <CardTitle>Recent Activity</CardTitle>
              <CardDescription>Latest recorded changes</CardDescription>
            </div>
            <Button variant="ghost" size="sm" asChild>
              <Link to="/events">
                View All
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </Button>
          </CardHeader>
          <CardContent>
            {eventsState.error && !isOffline ? (
              <StateBanner
                tone="error"
                title="Failed to load activity"
                description={eventsState.error.message}
              />
            ) : !eventsState.data ? (
              <p className="text-sm text-muted-foreground">
                {loading ? "Loading…" : "Unavailable."}
              </p>
            ) : recentEvents.length === 0 ? (
              <StateBanner
                tone="info"
                title="No activity yet"
                description="Changes appear here once facts are added or reviewed."
              />
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>#</TableHead>
                    <TableHead>What Happened</TableHead>
                    <TableHead>Decision</TableHead>
                    <TableHead>Reason</TableHead>
                    <TableHead>Time (UTC)</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {recentEvents.map((evt) => (
                    <TableRow key={evt.event_id}>
                      <TableCell className="font-mono text-xs tabular-nums">
                        {evt.seq_no ?? "—"}
                      </TableCell>
                      <TableCell>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <EventTypeBadge eventType={evt.event_type} />
                          {evt.is_reverted && (
                            <Badge variant="reverted" className="font-mono">
                              REVERTED
                            </Badge>
                          )}
                        </div>
                      </TableCell>
                      <TableCell>
                        {evt.decision ? (
                          <DecisionBadge decision={evt.decision} />
                        ) : (
                          <span className="text-xs text-muted-foreground">—</span>
                        )}
                      </TableCell>
                      <TableCell className="max-w-xs">
                        <div className="truncate text-xs font-medium text-foreground">
                          {evt.reason}
                        </div>
                        <div className="text-[11px] text-muted-foreground font-mono">
                          by: {evt.actor || "system"}
                        </div>
                      </TableCell>
                      <TableCell className="whitespace-nowrap font-mono text-xs text-muted-foreground tabular-nums">
                        {formatUtcTimestamp(evt.created_at)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0">
            <div>
              <CardTitle>Quarantine Queue</CardTitle>
              <CardDescription>Claims held for review</CardDescription>
            </div>
            <Button variant="ghost" size="sm" asChild>
              <Link to="/quarantine">
                Review
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </Button>
          </CardHeader>
          <CardContent>
            {quarantineState.error && !isOffline ? (
              <StateBanner
                tone="error"
                title="Failed to load queue"
                description={quarantineState.error.message}
              />
            ) : !quarantineStats ? (
              <p className="text-sm text-muted-foreground">
                {loading ? "Loading…" : "Unavailable."}
              </p>
            ) : quarantineStats.recentItems.length === 0 ? (
              <StateBanner
                tone="info"
                title="Nothing in quarantine"
                description="Blocked rumors and weak claims appear here."
              />
            ) : (
              <div className="space-y-2.5">
                {quarantineStats.recentItems.map((item) => (
                  <div
                    key={item.memory.memory_id}
                    className="rounded-md border border-border bg-background/50 p-3 space-y-1"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-xs font-semibold text-foreground">
                          {item.memory.subject}.{item.memory.predicate}
                        </p>
                        <p className="truncate font-mono text-xs text-amber-300">
                          = {item.memory.object_value}
                        </p>
                      </div>
                      <Badge
                        variant={item.reviewed ? "superseded" : "quarantined"}
                        className="shrink-0 font-mono"
                      >
                        {item.reviewed ? "REVIEWED" : "PENDING"}
                      </Badge>
                    </div>
                    {item.memory.rejection_reason && (
                      <p className="text-[11px] text-muted-foreground line-clamp-2">
                        {item.memory.rejection_reason}
                      </p>
                    )}
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Quick navigation */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle>Pages</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {QUICK_ROUTES.map((route) => {
              const Icon = route.icon;
              return (
                <Link
                  key={route.to}
                  to={route.to}
                  className="group flex flex-col justify-between rounded-md border border-border bg-background/50 p-3.5 transition-colors hover:border-primary/40 hover:bg-surface-elevated"
                >
                  <div className="space-y-1">
                    <div className="flex items-center justify-between">
                      <Icon className="h-4 w-4 text-primary" />
                      <ArrowRight className="h-3.5 w-3.5 text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:text-primary" />
                    </div>
                    <p className="text-sm font-medium text-foreground">
                      {route.title}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      {route.description}
                    </p>
                  </div>
                </Link>
              );
            })}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
