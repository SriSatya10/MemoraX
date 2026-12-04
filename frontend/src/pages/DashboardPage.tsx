import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  ArrowRight,
  Clock,
  Database,
  FilePlus2,
  GitFork,
  History,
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
import { formatConfidence, formatUtcTimestamp } from "@/lib/format";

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
    description: "Inspect lineages, bitemporal slices, evidence, and explicit edges.",
    to: "/memories",
    icon: Database,
  },
  {
    title: "Claim Workspace",
    description: "Extract candidate claims, simulate impact, and run 4-way triage.",
    to: "/claims",
    icon: FilePlus2,
  },
  {
    title: "Impact Simulator",
    description: "Preview downstream dependency risk before committing mutations.",
    to: "/impact",
    icon: GitFork,
  },
  {
    title: "Bitemporal Timeline",
    description: "Query World Time vs. Knowledge Time intervals.",
    to: "/timeline",
    icon: Clock,
  },
  {
    title: "Trust Ledger",
    description: "Inspect source provenance and independent correlation groups.",
    to: "/trust",
    icon: ShieldCheck,
  },
  {
    title: "Quarantine",
    description: "Review quarantined claims for operator promotion or dismissal.",
    to: "/quarantine",
    icon: ShieldAlert,
  },
  {
    title: "Event History",
    description: "Audit monotonic governance events and compensating rollbacks.",
    to: "/events",
    icon: History,
  },
];

export function DashboardPage() {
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

    return (
      errors.length === 4 &&
      errors.every((err) => err.status === null)
    );
  }, [healthState.error, memoriesState.error, eventsState.error, quarantineState.error]);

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
            Governance Dashboard
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Operational overview of MemoraX bitemporal memories, deterministic
            triage events, and quarantined claims.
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
          Refresh Overview
        </Button>
      </div>

      {/* Offline state */}
      {isOffline && (
        <StateBanner
          tone="offline"
          title="Backend API is unreachable"
          description={
            healthState.error?.message ||
            "Ensure the FastAPI server is running and CORS permits this origin."
          }
        />
      )}

      {/* Overview cards */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between">
              <span>API Status</span>
              <Activity className="h-4 w-4 text-primary" />
            </CardDescription>
            <CardTitle className="text-2xl font-mono">
              {loading && !healthState.data ? (
                "Checking…"
              ) : healthState.data ? (
                healthState.data.status.toUpperCase()
              ) : (
                "Unavailable"
              )}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {healthState.data ? (
              <div className="space-y-1">
                <div>
                  Persistence mode:{" "}
                  <span className="font-mono text-foreground">
                    {healthState.data.persistence_mode}
                  </span>
                </div>
                <div>
                  Registered sources:{" "}
                  <span className="font-mono text-foreground tabular-nums">
                    {healthState.data.sources_count}
                  </span>
                </div>
              </div>
            ) : (
              <span>{healthState.error?.message ?? "Health metrics unavailable"}</span>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between">
              <span>Stored Memory Slices</span>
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
              <div className="space-y-1">
                <div>
                  Distinct lineages:{" "}
                  <span className="font-mono text-foreground tabular-nums">
                    {memoryStats.distinctLineages}
                  </span>
                </div>
                <div>
                  Open transaction slices:{" "}
                  <span className="font-mono text-foreground tabular-nums">
                    {memoryStats.openTxCount}
                  </span>
                </div>
              </div>
            ) : (
              <span>
                {memoriesState.error?.message ?? "Lineage breakdown unavailable"}
              </span>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between">
              <span>Governance Events</span>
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
              <span>
                Append-only sequence log entries loaded:{" "}
                <span className="font-mono text-foreground tabular-nums">
                  {eventsState.data.length}
                </span>
              </span>
            ) : (
              <span>{eventsState.error?.message ?? "Event metrics unavailable"}</span>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between">
              <span>Quarantined Claims</span>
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
              <div className="space-y-1">
                <div>
                  Pending review:{" "}
                  <span className="font-mono text-amber-300 tabular-nums">
                    {quarantineStats.pendingCount}
                  </span>
                </div>
                <div>
                  Reviewed:{" "}
                  <span className="font-mono text-foreground tabular-nums">
                    {quarantineStats.reviewedCount}
                  </span>
                </div>
              </div>
            ) : (
              <span>
                {quarantineState.error?.message ?? "Quarantine metrics unavailable"}
              </span>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Lifecycle breakdown + system overview */}
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Memory Lifecycle Status Breakdown</CardTitle>
            <CardDescription>
              Distribution of stored bitemporal memory slices returned by{" "}
              <code className="font-mono text-xs">GET /memories</code>.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {memoriesState.error && !isOffline ? (
              <StateBanner
                tone="error"
                title="Failed to load memory lifecycle breakdown"
                description={memoriesState.error.message}
              />
            ) : !memoryStats ? (
              <p className="text-sm text-muted-foreground">
                {loading
                  ? "Loading memory slices…"
                  : "Memory lifecycle breakdown is currently unavailable."}
              </p>
            ) : memoryStats.totalSlices === 0 ? (
              <StateBanner
                tone="info"
                title="No memories stored yet"
                description="Use Claim Workspace to evaluate and ingest structured claims into the repository."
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
                      <div className="flex items-center justify-between gap-2">
                        <MemoryStatusBadge status={status} />
                      </div>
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

        <Card>
          <CardHeader>
            <CardTitle>Architecture Summary</CardTitle>
            <CardDescription>
              Deterministic memory governance lifecycle
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs leading-relaxed text-muted-foreground">
            <p>
              MemoraX tracks truth across{" "}
              <span className="font-medium text-foreground">Valid Time</span>{" "}
              (when facts hold in the world) and{" "}
              <span className="font-medium text-foreground">
                Transaction Time
              </span>{" "}
              (when MemoraX learned or corrected them).
            </p>
            <p>
              Incoming claims pass through deterministic four-way triage (
              <span className="font-mono text-foreground">
                CREATE / UPDATE / COEXIST / REJECT
              </span>
              ) driven by context compatibility, independent source trust, and
              dependency blast-radius simulation.
            </p>
            <p>
              Low-trust or ambiguous claims enter{" "}
              <span className="font-medium text-amber-300">QUARANTINED</span>{" "}
              review instead of silently overwriting active state, and every
              mutation is recorded in an append-only event ledger.
            </p>
          </CardContent>
        </Card>
      </div>

      {/* Recent events + Quarantined items */}
      <div className="grid gap-6 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader className="flex flex-row items-center justify-between space-y-0">
            <div>
              <CardTitle>Recent Governance Events</CardTitle>
              <CardDescription>
                Latest immutable events from{" "}
                <code className="font-mono text-xs">GET /events</code>.
              </CardDescription>
            </div>
            <Button variant="ghost" size="sm" asChild>
              <Link to="/events">
                View Ledger
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </Button>
          </CardHeader>
          <CardContent>
            {eventsState.error && !isOffline ? (
              <StateBanner
                tone="error"
                title="Failed to load events"
                description={eventsState.error.message}
              />
            ) : !eventsState.data ? (
              <p className="text-sm text-muted-foreground">
                {loading ? "Loading recent events…" : "Events unavailable."}
              </p>
            ) : recentEvents.length === 0 ? (
              <StateBanner
                tone="info"
                title="No governance events recorded yet"
                description="Events will appear here once claims are ingested or reviewed."
              />
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Seq</TableHead>
                    <TableHead>Event Type</TableHead>
                    <TableHead>Decision</TableHead>
                    <TableHead>Actor &amp; Reason</TableHead>
                    <TableHead>Created (UTC)</TableHead>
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
                          actor: {evt.actor || "system"}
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
              <CardDescription>
                Claims held from{" "}
                <code className="font-mono text-xs">GET /quarantine</code>.
              </CardDescription>
            </div>
            <Button variant="ghost" size="sm" asChild>
              <Link to="/quarantine">
                Queue
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </Button>
          </CardHeader>
          <CardContent>
            {quarantineState.error && !isOffline ? (
              <StateBanner
                tone="error"
                title="Failed to load quarantine queue"
                description={quarantineState.error.message}
              />
            ) : !quarantineStats ? (
              <p className="text-sm text-muted-foreground">
                {loading
                  ? "Loading quarantine items…"
                  : "Quarantine queue unavailable."}
              </p>
            ) : quarantineStats.recentItems.length === 0 ? (
              <StateBanner
                tone="info"
                title="Quarantine queue is empty"
                description="Rejected or uncorroborated claims will appear here."
              />
            ) : (
              <div className="space-y-3">
                {quarantineStats.recentItems.map((item) => (
                  <div
                    key={item.memory.memory_id}
                    className="rounded-md border border-border bg-background/50 p-3 space-y-1.5"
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
                    <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                      <span>Evidence items: {item.evidence.length}</span>
                      <span className="font-mono tabular-nums">
                        Conf: {formatConfidence(item.memory.confidence)}
                      </span>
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
        <CardHeader>
          <CardTitle>Workspaces</CardTitle>
          <CardDescription>
            Navigate directly to MemoraX governance views.
          </CardDescription>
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
                  <div className="space-y-1.5">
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
