import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Clock,
  Database,
  FileText,
  GitFork,
  History,
  Loader2,
  RefreshCw,
  Search,
} from "lucide-react";

import { normalizeApiError, type ApiError } from "@/api/client";
import {
  getMemoryDependencies,
  getMemoryLineage,
  getMemoryTimeline,
  listMemories,
} from "@/api/endpoints";
import type {
  MemoryDependenciesResponse,
  MemoryLineageResponse,
  MemoryRecord,
  MemoryStatus,
  MemoryTimelineResponse,
} from "@/api/types";
import { CollapsibleJson } from "@/components/shared/CollapsibleJson";
import { GlossaryTerm } from "@/components/shared/GlossaryTerm";
import {
  FriendlyEmptyState,
  MoreOptionsToggle,
  SkeletonRows,
} from "@/components/shared/PageHelpers";
import { useViewMode } from "@/components/layout/ViewModeContext";
import { StateBanner } from "@/components/shared/StateBanner";
import {
  DecisionBadge,
  EventTypeBadge,
  IntegrityBadge,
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
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  formatConfidence,
  formatContextEntries,
  formatShortId,
  formatUtcTimestamp,
} from "@/lib/format";
import { cn } from "@/lib/utils";

interface LineageDetailState {
  loading: boolean;
  lineage: MemoryLineageResponse | null;
  lineageError: ApiError | null;
  timeline: MemoryTimelineResponse | null;
  timelineError: ApiError | null;
  dependencies: MemoryDependenciesResponse | null;
  dependenciesError: ApiError | null;
}

const INITIAL_DETAIL: LineageDetailState = {
  loading: false,
  lineage: null,
  lineageError: null,
  timeline: null,
  timelineError: null,
  dependencies: null,
  dependenciesError: null,
};

export function MemoryExplorerPage() {
  const { isSimple } = useViewMode();
  const [showMore, setShowMore] = useState(false);
  const simpleView = isSimple && !showMore;

  const [memories, setMemories] = useState<MemoryRecord[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<ApiError | null>(null);

  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [openTxOnly, setOpenTxOnly] = useState<boolean>(true);
  const [searchQuery, setSearchQuery] = useState<string>("");

  const [selectedMemory, setSelectedMemory] = useState<MemoryRecord | null>(
    null,
  );
  const [detail, setDetail] = useState<LineageDetailState>(INITIAL_DETAIL);
  const [activeTab, setActiveTab] = useState<
    "overview" | "evidence" | "timeline" | "dependencies"
  >("overview");
  const detailRequestSeq = useRef(0);

  const loadMemories = useCallback(async () => {
    setLoadingList(true);
    setListError(null);
    try {
      const result = await listMemories({
        status:
          statusFilter !== "ALL"
            ? (statusFilter as MemoryStatus)
            : undefined,
        open_tx_only: openTxOnly,
      });
      setMemories(result);
    } catch (err) {
      setMemories([]);
      setListError(normalizeApiError(err));
    } finally {
      setLoadingList(false);
    }
  }, [statusFilter, openTxOnly]);

  useEffect(() => {
    void loadMemories();
  }, [loadMemories]);

  const loadLineageDetails = useCallback(
    async (lineageId: string, syncMemoryCard: boolean) => {
      const reqId = ++detailRequestSeq.current;
      setDetail({ ...INITIAL_DETAIL, loading: true });

      const [lineageRes, timelineRes, depsRes] = await Promise.allSettled([
        getMemoryLineage(lineageId),
        getMemoryTimeline(lineageId),
        getMemoryDependencies(lineageId),
      ]);

      if (reqId !== detailRequestSeq.current) {
        return;
      }

      const lineageData =
        lineageRes.status === "fulfilled" ? lineageRes.value : null;
      if (syncMemoryCard && lineageData) {
        const fallbackSlice =
          lineageData.open_slices.find((s) => s.status === "ACTIVE") ??
          lineageData.open_slices[0] ??
          lineageData.revisions[0] ??
          null;
        if (fallbackSlice) {
          setSelectedMemory(fallbackSlice);
        }
      }

      setDetail({
        loading: false,
        lineage: lineageData,
        lineageError:
          lineageRes.status === "rejected"
            ? normalizeApiError(lineageRes.reason)
            : null,
        timeline: timelineRes.status === "fulfilled" ? timelineRes.value : null,
        timelineError:
          timelineRes.status === "rejected"
            ? normalizeApiError(timelineRes.reason)
            : null,
        dependencies: depsRes.status === "fulfilled" ? depsRes.value : null,
        dependenciesError:
          depsRes.status === "rejected"
            ? normalizeApiError(depsRes.reason)
            : null,
      });
    },
    [],
  );

  const handleSelectMemory = (record: MemoryRecord) => {
    setSelectedMemory(record);
    void loadLineageDetails(record.lineage_id, false);
  };

  const handleSelectLineageById = (lineageId: string) => {
    const match = memories.find((m) => m.lineage_id === lineageId) ?? null;
    if (match) {
      setSelectedMemory(match);
      void loadLineageDetails(lineageId, false);
    } else {
      setSelectedMemory(null);
      void loadLineageDetails(lineageId, true);
    }
  };

  const filteredMemories = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    if (!query) {
      return memories;
    }
    return memories.filter((item) => {
      const ctx = formatContextEntries(item.context_json)
        .join(" ")
        .toLowerCase();
      return (
        item.subject.toLowerCase().includes(query) ||
        item.predicate.toLowerCase().includes(query) ||
        item.object_value.toLowerCase().includes(query) ||
        item.raw_statement.toLowerCase().includes(query) ||
        item.lineage_id.toLowerCase().includes(query) ||
        item.memory_id.toLowerCase().includes(query) ||
        ctx.includes(query)
      );
    });
  }, [memories, searchQuery]);

  const activeContextList = formatContextEntries(selectedMemory?.context_json);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-3 border-b border-border pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-foreground">
            All Memories
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Browse stored facts, version{" "}
            <GlossaryTerm term="lineage" label="history chains" />, and linked
            systems.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {isSimple && (
            <MoreOptionsToggle
              open={showMore}
              onToggle={() => setShowMore((p) => !p)}
            />
          )}
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void loadMemories()}
            disabled={loadingList}
          >
            {loadingList ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
            Refresh
          </Button>
        </div>
      </div>

      {/* Filters */}
      <Card>
        <CardContent className="pt-5">
          <div className="grid gap-3 md:grid-cols-12 md:items-end">
            <div className={simpleView ? "md:col-span-12 space-y-1.5" : "md:col-span-6 space-y-1.5"}>
              <label
                htmlFor="memory-search"
                className="text-xs font-medium text-muted-foreground"
              >
                Search facts
              </label>
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
                <Input
                  id="memory-search"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search topic, property, or value…"
                  className="pl-9"
                />
              </div>
            </div>

            {!simpleView && (
              <>
                <div className="md:col-span-3 space-y-1.5">
                  <label
                    htmlFor="memory-status-filter"
                    className="text-xs font-medium text-muted-foreground"
                  >
                    Status
                  </label>
                  <Select
                    id="memory-status-filter"
                    value={statusFilter}
                    onChange={(e) => setStatusFilter(e.target.value)}
                  >
                    <option value="ALL">All Statuses</option>
                    <option value="ACTIVE">ACTIVE</option>
                    <option value="SUPERSEDED">SUPERSEDED</option>
                    <option value="QUARANTINED">QUARANTINED</option>
                    <option value="REVERTED">REVERTED</option>
                  </Select>
                </div>

                <div className="md:col-span-3 flex items-center gap-2 rounded-md border border-input bg-background px-3 h-9">
                  <input
                    id="open-tx-toggle"
                    type="checkbox"
                    checked={openTxOnly}
                    onChange={(e) => setOpenTxOnly(e.target.checked)}
                    className="h-4 w-4 rounded border-border accent-sky-400"
                  />
                  <label
                    htmlFor="open-tx-toggle"
                    className="cursor-pointer text-xs font-medium text-foreground select-none"
                  >
                    Current Beliefs Only
                  </label>
                </div>
              </>
            )}
          </div>
        </CardContent>
      </Card>

      {/* Error / Offline banner */}
      {listError && (
        <StateBanner
          tone={listError.status === null ? "offline" : "error"}
          title={
            listError.status === null
              ? "Cannot reach backend API"
              : "Failed to load memories"
          }
          description={listError.message}
        />
      )}

      {/* Main split grid */}
      <div className="grid gap-6 xl:grid-cols-12">
        {/* Memory list */}
        <Card className={simpleView && !selectedMemory ? "xl:col-span-12" : "xl:col-span-7"}>
          <CardHeader className="pb-3">
            <div className="flex items-center justify-between gap-2">
              <CardTitle className="flex items-center gap-2">
                <Database className="h-4 w-4 text-primary" />
                Stored Facts
              </CardTitle>
              <Badge variant="outline" className="font-mono tabular-nums">
                {filteredMemories.length} shown
              </Badge>
            </div>
            <CardDescription>
              Click any row to see its versions, proof, history, and links.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {loadingList ? (
              <SkeletonRows rows={4} />
            ) : filteredMemories.length === 0 ? (
              <FriendlyEmptyState
                title={
                  memories.length === 0
                    ? "No memories yet"
                    : "No memories match your search"
                }
                description={
                  memories.length === 0
                    ? "No memories yet. Run the demo to see it in action."
                    : "Clear or change your search text."
                }
                actionLabel={memories.length === 0 ? "Run the demo" : "Add Information"}
                actionTo={memories.length === 0 ? "/demo" : "/add"}
              />
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Topic</TableHead>
                    <TableHead>Value</TableHead>
                    <TableHead>Status</TableHead>
                    {!simpleView && <TableHead>Scope</TableHead>}
                    <TableHead>Trust</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {filteredMemories.map((record) => {
                    const isSelected =
                      selectedMemory?.memory_id === record.memory_id ||
                      (!selectedMemory &&
                        detail.lineage?.lineage_id === record.lineage_id);
                    const contextTags = formatContextEntries(
                      record.context_json,
                    );
                    return (
                      <TableRow
                        key={record.memory_id}
                        tabIndex={0}
                        onClick={() => handleSelectMemory(record)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            handleSelectMemory(record);
                          }
                        }}
                        className={cn(
                          "cursor-pointer focus:outline-none focus:bg-surface-elevated",
                          isSelected && "bg-primary/10 hover:bg-primary/15",
                        )}
                      >
                        <TableCell className="align-top">
                          <div className="font-medium text-foreground">
                            {record.subject}
                          </div>
                          <div className="font-mono text-xs text-primary">
                            {record.predicate}
                          </div>
                          {!simpleView && (
                            <div className="mt-1 font-mono text-[11px] text-muted-foreground">
                              lineage: {formatShortId(record.lineage_id)}
                            </div>
                          )}
                        </TableCell>
                        <TableCell className="align-top max-w-[180px]">
                          <div className="break-words font-mono text-xs text-foreground">
                            {record.object_value}
                          </div>
                          {!simpleView && (
                            <div className="mt-1 text-[11px] text-muted-foreground">
                              criticality: {record.criticality}
                            </div>
                          )}
                        </TableCell>
                        <TableCell className="align-top">
                          <div className="flex flex-col items-start gap-1">
                            <MemoryStatusBadge status={record.status} />
                            {!simpleView && (
                              <IntegrityBadge state={record.integrity_state} />
                            )}
                            {record.needs_review && (
                              <Badge variant="quarantined" className="font-mono">
                                NEEDS_REVIEW
                              </Badge>
                            )}
                          </div>
                        </TableCell>
                        {!simpleView && (
                          <TableCell className="align-top">
                            <div className="space-y-1">
                              <Badge variant="outline" className="font-mono">
                                {record.scope_mode}
                              </Badge>
                              {contextTags.length > 0 && (
                                <div className="flex flex-wrap gap-1">
                                  {contextTags.map((tag) => (
                                    <Badge
                                      key={tag}
                                      variant="secondary"
                                      className="font-mono text-[11px]"
                                    >
                                      {tag}
                                    </Badge>
                                  ))}
                                </div>
                              )}
                            </div>
                          </TableCell>
                        )}
                        <TableCell className="align-top font-mono text-xs tabular-nums">
                          {Math.round(record.confidence * 100)}%
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>

        {/* Detail view */}
        {(!simpleView || selectedMemory !== null) && (
        <Card className="xl:col-span-5">
          <CardHeader className="pb-3">
            <CardTitle>Fact Details</CardTitle>
            <CardDescription>
              Version history, proof, timeline, and linked facts.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {!selectedMemory && !detail.lineage && !detail.loading ? (
              <StateBanner
                tone="info"
                title="No fact selected"
                description="Click a row on the left to inspect its details."
              />
            ) : detail.loading ? (
              <div className="flex items-center gap-2 py-8 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin text-primary" />
                Loading details…
              </div>
            ) : (
              <>
                {selectedMemory && (
                  <div className="rounded-md border border-border bg-background/60 p-4 space-y-3">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <p className="text-xs font-mono text-primary">
                          {selectedMemory.subject}.{selectedMemory.predicate}
                        </p>
                        <p className="mt-0.5 text-base font-semibold text-foreground break-words">
                          {selectedMemory.object_value}
                        </p>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        <MemoryStatusBadge status={selectedMemory.status} />
                        <IntegrityBadge state={selectedMemory.integrity_state} />
                        {selectedMemory.needs_review && (
                          <Badge variant="quarantined" className="font-mono">
                            NEEDS_REVIEW
                          </Badge>
                        )}
                      </div>
                    </div>

                    {selectedMemory.needs_review && (
                      <StateBanner
                        tone="warning"
                        title="Upstream Dependency Changed (Needs Review)"
                        description="An upstream dependency updated or modified after this fact was recorded. Verify this memory is still accurate."
                      />
                    )}

                    <p className="text-xs text-muted-foreground leading-relaxed">
                      {selectedMemory.raw_statement}
                    </p>

                    {selectedMemory.rejection_reason && (
                      <StateBanner
                        tone="warning"
                        title="Rejection / Quarantine Reason"
                        description={selectedMemory.rejection_reason}
                      />
                    )}

                    <div className="grid gap-2 text-xs sm:grid-cols-2 pt-1 border-t border-border/70">
                      <div>
                        <span className="text-muted-foreground">
                          Lineage ID:
                        </span>{" "}
                        <span className="font-mono text-foreground break-all">
                          {selectedMemory.lineage_id}
                        </span>
                      </div>
                      <div>
                        <span className="text-muted-foreground">
                          Memory Slice ID:
                        </span>{" "}
                        <span className="font-mono text-foreground break-all">
                          {selectedMemory.memory_id}
                        </span>
                      </div>
                      <div>
                        <span className="text-muted-foreground">
                          Valid in World:
                        </span>{" "}
                        <span className="font-mono text-foreground">
                          [{formatUtcTimestamp(selectedMemory.valid_from)},{" "}
                          {formatUtcTimestamp(selectedMemory.valid_to)})
                        </span>
                      </div>
                      <div>
                        <span className="text-muted-foreground">
                          Known by AI:
                        </span>{" "}
                        <span className="font-mono text-foreground">
                          [{formatUtcTimestamp(selectedMemory.tx_from)},{" "}
                          {formatUtcTimestamp(selectedMemory.tx_to)})
                        </span>
                      </div>
                      <div>
                        <span className="text-muted-foreground">
                          Trust Score:
                        </span>{" "}
                        <span className="font-mono text-foreground tabular-nums">
                          {formatConfidence(selectedMemory.confidence)}
                        </span>
                      </div>
                      <div>
                        <span className="text-muted-foreground">
                          Scope:
                        </span>{" "}
                        <span className="font-mono text-foreground">
                          {selectedMemory.scope_mode}
                        </span>
                      </div>
                    </div>

                    <div className="space-y-1">
                      <p className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
                        Where It Applies
                      </p>
                      {activeContextList.length > 0 ? (
                        <div className="flex flex-wrap gap-1.5">
                          {activeContextList.map((entry) => (
                            <Badge
                              key={entry}
                              variant="secondary"
                              className="font-mono"
                            >
                              {entry}
                            </Badge>
                          ))}
                        </div>
                      ) : (
                        <p className="text-xs text-muted-foreground">
                          {selectedMemory.scope_mode === "GLOBAL_WILDCARD"
                            ? "Applies everywhere (GLOBAL_WILDCARD)."
                            : "No specific scope attached (UNSPECIFIED)."}
                        </p>
                      )}
                    </div>
                  </div>
                )}

                {/* Detail tabs */}
                <div className="flex flex-wrap gap-1.5 border-b border-border pb-2">
                  {(
                    [
                      { id: "overview", label: "Versions", icon: Clock },
                      {
                        id: "evidence",
                        label: `Proof (${detail.lineage?.evidence.length ?? 0})`,
                        icon: FileText,
                      },
                      {
                        id: "timeline",
                        label: `History (${detail.timeline?.events.length ?? 0})`,
                        icon: History,
                      },
                      {
                        id: "dependencies",
                        label: "Links",
                        icon: GitFork,
                      },
                    ] as const
                  ).map((tab) => {
                    const Icon = tab.icon;
                    return (
                      <Button
                        key={tab.id}
                        type="button"
                        size="sm"
                        variant={activeTab === tab.id ? "default" : "ghost"}
                        onClick={() => setActiveTab(tab.id)}
                      >
                        <Icon className="h-3.5 w-3.5" />
                        {tab.label}
                      </Button>
                    );
                  })}
                </div>

                {/* Tab: Overview / Revisions */}
                {activeTab === "overview" && (
                  <div className="space-y-3">
                    {detail.lineageError ? (
                      <StateBanner
                        tone="error"
                        title="Failed to load lineage revisions"
                        description={detail.lineageError.message}
                      />
                    ) : !detail.lineage ? (
                      <p className="text-xs text-muted-foreground">
                        Lineage revision data unavailable.
                      </p>
                    ) : (
                      <>
                        <div className="flex items-center justify-between text-xs text-muted-foreground">
                          <span>
                            Open slices:{" "}
                            <strong className="text-foreground font-mono">
                              {detail.lineage.open_slices.length}
                            </strong>
                          </span>
                          <span>
                            Total revisions:{" "}
                            <strong className="text-foreground font-mono">
                              {detail.lineage.revisions.length}
                            </strong>
                          </span>
                        </div>
                        <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
                          {detail.lineage.revisions.map((rev) => (
                            <div
                              key={rev.memory_id}
                              className="rounded-md border border-border bg-background/40 p-3 text-xs space-y-1.5"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="font-mono font-medium text-foreground">
                                  {rev.object_value}
                                </span>
                                <div className="flex gap-1.5">
                                  <MemoryStatusBadge status={rev.status} />
                                  <IntegrityBadge state={rev.integrity_state} />
                                </div>
                              </div>
                              <div className="font-mono text-[11px] text-muted-foreground">
                                Valid: [{formatUtcTimestamp(rev.valid_from)},{" "}
                                {formatUtcTimestamp(rev.valid_to)})
                              </div>
                              <div className="font-mono text-[11px] text-muted-foreground">
                                Tx: [{formatUtcTimestamp(rev.tx_from)},{" "}
                                {formatUtcTimestamp(rev.tx_to)})
                              </div>
                            </div>
                          ))}
                        </div>
                        <CollapsibleJson
                          label="Lineage Response JSON"
                          data={detail.lineage}
                        />
                      </>
                    )}
                  </div>
                )}

                {/* Tab: Evidence */}
                {activeTab === "evidence" && (
                  <div className="space-y-3">
                    {detail.lineageError ? (
                      <StateBanner
                        tone="error"
                        title="Failed to load evidence"
                        description={detail.lineageError.message}
                      />
                    ) : !detail.lineage || detail.lineage.evidence.length === 0 ? (
                      <StateBanner
                        tone="info"
                        title="No proof attached"
                        description="No proof records are stored for this fact yet."
                      />
                    ) : (
                      <div className="space-y-2.5 max-h-96 overflow-y-auto pr-1">
                        {detail.lineage.evidence.map((ev) => (
                          <div
                            key={ev.evidence_id}
                            className="rounded-md border border-border bg-background/40 p-3 text-xs space-y-1.5"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-mono font-semibold text-foreground">
                                {ev.source_name}
                              </span>
                              <div className="flex flex-wrap gap-1.5">
                                <Badge variant="outline" className="font-mono">
                                  {ev.evidence_type}
                                </Badge>
                                <Badge
                                  variant={
                                    ev.is_independent ? "active" : "quarantined"
                                  }
                                  className="font-mono"
                                >
                                  {ev.is_independent
                                    ? "INDEPENDENT"
                                    : "CORRELATED"}
                                </Badge>
                              </div>
                            </div>
                            <p className="text-muted-foreground break-words">
                              {ev.raw_text}
                            </p>
                            <div className="grid gap-1 text-[11px] font-mono text-muted-foreground sm:grid-cols-2">
                              <span>origin: {ev.origin_ref}</span>
                              <span>
                                conf: {ev.item_confidence.toFixed(3)}
                              </span>
                              <span>group: {ev.correlation_group_id}</span>
                              <span>
                                ingested: {formatUtcTimestamp(ev.ingested_at)}
                              </span>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* Tab: Timeline */}
                {activeTab === "timeline" && (
                  <div className="space-y-3">
                    {detail.timelineError ? (
                      <StateBanner
                        tone="error"
                        title="Failed to load timeline"
                        description={detail.timelineError.message}
                      />
                    ) : !detail.timeline || detail.timeline.events.length === 0 ? (
                      <StateBanner
                        tone="info"
                        title="No history yet"
                        description="No change events are recorded for this fact."
                      />
                    ) : (
                      <>
                        <div className="space-y-2.5 max-h-96 overflow-y-auto pr-1">
                          {detail.timeline.events.map((evt) => (
                            <div
                              key={evt.event_id}
                              className="rounded-md border border-border bg-background/40 p-3 text-xs space-y-1.5"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <EventTypeBadge eventType={evt.event_type} />
                                  {evt.decision && (
                                    <DecisionBadge decision={evt.decision} />
                                  )}
                                  {evt.is_reverted && (
                                    <Badge
                                      variant="reverted"
                                      className="font-mono"
                                    >
                                      REVERTED
                                    </Badge>
                                  )}
                                </div>
                                <span className="font-mono text-[11px] text-muted-foreground">
                                  seq #{evt.seq_no ?? "—"}
                                </span>
                              </div>
                              <p className="text-foreground">{evt.reason}</p>
                              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono text-muted-foreground">
                                <span>actor: {evt.actor || "system"}</span>
                                <span>
                                  {formatUtcTimestamp(evt.created_at)}
                                </span>
                              </div>
                            </div>
                          ))}
                        </div>
                        <CollapsibleJson
                          label="Timeline Response JSON"
                          data={detail.timeline}
                        />
                      </>
                    )}
                  </div>
                )}

                {/* Tab: Dependencies */}
                {activeTab === "dependencies" && (
                  <div className="space-y-3">
                    {detail.dependenciesError ? (
                      <StateBanner
                        tone="error"
                        title="Failed to load dependencies"
                        description={detail.dependenciesError.message}
                      />
                    ) : !detail.dependencies ? (
                      <p className="text-xs text-muted-foreground">
                        Dependency data unavailable.
                      </p>
                    ) : (
                      <>
                        <p className="text-xs text-muted-foreground">
                          Only links explicitly added between facts are shown here.
                        </p>

                        {detail.dependencies.cycle_detected && (
                          <StateBanner
                            tone="warning"
                            title="Circular link detected"
                            description="Stopped following links because they loop back."
                          />
                        )}

                        <div className="space-y-3 text-xs">
                          <div className="rounded-md border border-border bg-background/40 p-3 space-y-1.5">
                            <p className="font-medium text-foreground">
                              Depends On (
                              {detail.dependencies.upstream_dependencies.length})
                            </p>
                            {detail.dependencies.upstream_dependencies.length ===
                            0 ? (
                              <p className="text-muted-foreground">
                                None.
                              </p>
                            ) : (
                              <div className="flex flex-wrap gap-1.5">
                                {detail.dependencies.upstream_dependencies.map(
                                  (depId) => (
                                    <Button
                                      key={depId}
                                      type="button"
                                      size="sm"
                                      variant="outline"
                                      className="h-7 px-2 font-mono text-[11px]"
                                      onClick={() =>
                                        handleSelectLineageById(depId)
                                      }
                                    >
                                      {formatShortId(depId)}
                                    </Button>
                                  ),
                                )}
                              </div>
                            )}
                          </div>

                          <div className="rounded-md border border-border bg-background/40 p-3 space-y-1.5">
                            <p className="font-medium text-foreground">
                              Affected If This Changes (
                              {detail.dependencies.discovered_dependents.length})
                            </p>
                            {detail.dependencies.discovered_dependents.length ===
                            0 ? (
                              <p className="text-muted-foreground">
                                None.
                              </p>
                            ) : (
                              <div className="space-y-1.5">
                                {detail.dependencies.discovered_dependents.map(
                                  (dep) => (
                                    <div
                                      key={`${dep.lineage_id}-${dep.hop_distance}`}
                                      className="flex items-center justify-between gap-2 rounded border border-border/70 px-2.5 py-1.5"
                                    >
                                      <button
                                        type="button"
                                        onClick={() =>
                                          handleSelectLineageById(dep.lineage_id)
                                        }
                                        className="font-mono text-primary hover:underline text-left"
                                      >
                                        {dep.lineage_id}
                                      </button>
                                      <div className="flex items-center gap-1.5 shrink-0">
                                        <Badge
                                          variant="secondary"
                                          className="font-mono text-[11px]"
                                        >
                                          {dep.relation_type}
                                        </Badge>
                                        <Badge
                                          variant="outline"
                                          className="font-mono text-[11px]"
                                        >
                                          hop {dep.hop_distance}
                                        </Badge>
                                      </div>
                                    </div>
                                  ),
                                )}
                              </div>
                            )}
                          </div>
                        </div>

                        <CollapsibleJson
                          label="Dependencies Response JSON"
                          data={detail.dependencies}
                        />
                      </>
                    )}
                  </div>
                )}
              </>
            )}
          </CardContent>
        </Card>
        )}
      </div>
    </div>
  );
}
