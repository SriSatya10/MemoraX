import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FlaskConical,
  History,
  Loader2,
  RefreshCw,
  RotateCcw,
  Search,
} from "lucide-react";

import { normalizeApiError, type ApiError } from "@/api/client";
import { getEventDetail, listEvents, rollbackEvent } from "@/api/endpoints";
import type {
  EventDetailResponse,
  EventType,
  MemoryEventRecord,
  MemoryRecord,
  RollbackResponse,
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
import { explainDecision } from "@/lib/explain";
import {
  DecisionBadge,
  EventTypeBadge,
  MemoryStatusBadge,
  RiskBadge,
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
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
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
import { Textarea } from "@/components/ui/textarea";
import { isValidUtcIsoTimestamp } from "@/lib/claimForm";
import { formatShortId, formatUtcTimestamp } from "@/lib/format";
import { cn } from "@/lib/utils";

const ELIGIBLE_ROLLBACK_TYPES = new Set<EventType>([
  "MEMORY_CREATED",
  "BRANCH_COEXISTED",
  "MEMORY_UPDATED",
]);

function extractSlicesFromState(
  state: Record<string, unknown> | null | undefined,
): MemoryRecord[] {
  if (!state || !Array.isArray(state.slices)) {
    return [];
  }
  return state.slices as MemoryRecord[];
}

function formatRollbackErrorMessage(err: ApiError): string {
  if (
    err.detail &&
    typeof err.detail === "object" &&
    "rejected_reason" in err.detail &&
    typeof (err.detail as { rejected_reason?: unknown }).rejected_reason ===
      "string"
  ) {
    return (err.detail as { rejected_reason: string }).rejected_reason;
  }
  return err.message;
}

export function EventHistoryPage() {
  const { isSimple } = useViewMode();
  const [showMore, setShowMore] = useState(false);
  const simpleView = isSimple && !showMore;

  const [events, setEvents] = useState<MemoryEventRecord[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<ApiError | null>(null);

  const [eventTypeFilter, setEventTypeFilter] = useState<string>("ALL");
  const [searchQuery, setSearchQuery] = useState("");
  const [sortOrder, setSortOrder] = useState<"DESC" | "ASC">("DESC");

  const [selectedEventId, setSelectedEventId] = useState<string>("");
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<ApiError | null>(null);
  const [eventDetail, setEventDetail] = useState<EventDetailResponse | null>(
    null,
  );

  // Rollback form state
  const [operatorNote, setOperatorNote] = useState("");
  const [actor, setActor] = useState("operator");
  const [txTime, setTxTime] = useState("");
  const [confirmHighImpact, setConfirmHighImpact] = useState(false);
  const [rollbackValidationErrors, setRollbackValidationErrors] = useState<
    string[]
  >([]);

  const [confirmDialogOpen, setConfirmDialogOpen] = useState(false);
  const [rollbackBusy, setRollbackBusy] = useState<
    "dry_run" | "commit" | null
  >(null);
  const [rollbackError, setRollbackError] = useState<ApiError | null>(null);
  const [rollbackResult, setRollbackResult] =
    useState<RollbackResponse | null>(null);
  const detailReqSeq = useRef(0);

  const loadEvents = useCallback(async () => {
    setLoadingList(true);
    setListError(null);
    try {
      const rows = await listEvents({
        event_type:
          eventTypeFilter !== "ALL"
            ? (eventTypeFilter as EventType)
            : undefined,
      });
      setEvents(rows);
    } catch (err) {
      setEvents([]);
      setListError(normalizeApiError(err));
    } finally {
      setLoadingList(false);
    }
  }, [eventTypeFilter]);

  useEffect(() => {
    void loadEvents();
  }, [loadEvents]);

  const loadSelectedEventDetail = useCallback(async (eventId: string) => {
    const reqId = ++detailReqSeq.current;
    setSelectedEventId(eventId);
    setDetailError(null);
    setRollbackError(null);
    setRollbackResult(null);
    setRollbackValidationErrors([]);
    setDetailLoading(true);
    try {
      const detail = await getEventDetail(eventId);
      if (reqId !== detailReqSeq.current) {
        return;
      }
      setEventDetail(detail);
    } catch (err) {
      if (reqId !== detailReqSeq.current) {
        return;
      }
      setEventDetail(null);
      setDetailError(normalizeApiError(err));
    } finally {
      if (reqId === detailReqSeq.current) {
        setDetailLoading(false);
      }
    }
  }, []);

  const filteredEvents = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const matched = !q
      ? events
      : events.filter(
          (evt) =>
            evt.event_id.toLowerCase().includes(q) ||
            evt.primary_lineage_id.toLowerCase().includes(q) ||
            (evt.target_event_id ?? "").toLowerCase().includes(q) ||
            (evt.actor ?? "").toLowerCase().includes(q) ||
            evt.reason.toLowerCase().includes(q),
        );

    return [...matched].sort((a, b) => {
      const diff = (a.seq_no ?? 0) - (b.seq_no ?? 0);
      const cmp = diff !== 0 ? diff : a.created_at.localeCompare(b.created_at);
      return sortOrder === "DESC" ? -cmp : cmp;
    });
  }, [events, searchQuery, sortOrder]);

  const rollbackEligibility = useMemo(() => {
    if (!eventDetail) {
      return { eligible: false, reason: "" };
    }
    const evt = eventDetail.event;
    if (eventDetail.derived_is_reverted || evt.is_reverted) {
      return {
        eligible: false,
        reason:
          "This event already has a committed compensating EVENT_REVERTED record.",
      };
    }
    if (!ELIGIBLE_ROLLBACK_TYPES.has(evt.event_type)) {
      return {
        eligible: false,
        reason: `Event type ${evt.event_type} is non-mutating/compensating and not eligible for rollback.`,
      };
    }
    if (
      evt.explanation &&
      evt.explanation.bitemporal_action === "EVIDENCE_ATTACHED_NO_VALUE_CHANGE"
    ) {
      return {
        eligible: false,
        reason:
          "Events that only corroborate existing active truth without changing slice values cannot be reverted.",
      };
    }
    return { eligible: true, reason: "" };
  }, [eventDetail]);

  const validateRollbackInputs = (): boolean => {
    const errors: string[] = [];
    if (!eventDetail) {
      errors.push("Select an event first.");
    }
    if (!operatorNote.trim()) {
      errors.push("Operator note is required.");
    }
    if (!actor.trim()) {
      errors.push("Actor identifier is required.");
    }
    if (txTime.trim() && !isValidUtcIsoTimestamp(txTime)) {
      errors.push(
        "tx_time must include an explicit UTC offset or 'Z' (e.g. 2026-12-04T10:00:00Z).",
      );
    }
    setRollbackValidationErrors(errors);
    return errors.length === 0;
  };

  const handlePreviewRollback = async () => {
    if (!eventDetail || !validateRollbackInputs()) {
      return;
    }
    setRollbackError(null);
    setRollbackBusy("dry_run");
    try {
      const response = await rollbackEvent(eventDetail.event.event_id, {
        operator_note: operatorNote.trim(),
        actor: actor.trim(),
        tx_time: txTime.trim() || null,
        dry_run: true,
        confirm_high_impact: confirmHighImpact,
      });
      setRollbackResult(response);
    } catch (err) {
      setRollbackError(normalizeApiError(err));
    } finally {
      setRollbackBusy(null);
    }
  };

  const handleOpenRollbackDialog = () => {
    setRollbackError(null);
    if (!validateRollbackInputs()) {
      return;
    }
    setConfirmDialogOpen(true);
  };

  const handleExecuteRollback = async () => {
    if (!eventDetail) {
      return;
    }
    setRollbackError(null);
    setRollbackBusy("commit");
    try {
      const response = await rollbackEvent(eventDetail.event.event_id, {
        operator_note: operatorNote.trim(),
        actor: actor.trim(),
        tx_time: txTime.trim() || null,
        dry_run: false,
        confirm_high_impact: confirmHighImpact,
      });
      setRollbackResult(response);
      setConfirmDialogOpen(false);
      if (response.success) {
        const refreshedDetail = await getEventDetail(
          eventDetail.event.event_id,
        );
        setEventDetail(refreshedDetail);
        await loadEvents();
      }
    } catch (err) {
      setRollbackError(normalizeApiError(err));
      setConfirmDialogOpen(false);
    } finally {
      setRollbackBusy(null);
    }
  };

  const beforeSlices = extractSlicesFromState(eventDetail?.event.before_state);
  const afterSlices = extractSlicesFromState(eventDetail?.event.after_state);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-3 border-b border-border pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-foreground">
            Change Log
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Every change ever made — older facts are{" "}
            <GlossaryTerm term="supersede" label="archived as history" />, never
            deleted, and mistakes can be rolled back.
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
            onClick={() => void loadEvents()}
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
      {!simpleView && (
      <Card>
        <CardContent className="pt-5">
          <div className="grid gap-3 md:grid-cols-12 md:items-end">
            <div className="md:col-span-6 space-y-1.5">
              <label
                htmlFor="event-search"
                className="text-xs font-medium text-muted-foreground"
              >
                Search events (ID, person, or reason)
              </label>
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
                <Input
                  id="event-search"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search by ID, person, or reason…"
                  className="pl-9"
                />
              </div>
            </div>

            <div className="md:col-span-4 space-y-1.5">
              <label
                htmlFor="event-type-filter"
                className="text-xs font-medium text-muted-foreground"
              >
                Action Type
              </label>
              <Select
                id="event-type-filter"
                value={eventTypeFilter}
                onChange={(e) => setEventTypeFilter(e.target.value)}
              >
                <option value="ALL">All Event Types</option>
                <option value="MEMORY_CREATED">MEMORY_CREATED</option>
                <option value="MEMORY_UPDATED">MEMORY_UPDATED</option>
                <option value="BRANCH_COEXISTED">BRANCH_COEXISTED</option>
                <option value="CLAIM_QUARANTINED">CLAIM_QUARANTINED</option>
                <option value="EVENT_REVERTED">EVENT_REVERTED</option>
                <option value="QUARANTINE_PROMOTED">QUARANTINE_PROMOTED</option>
                <option value="QUARANTINE_DISMISSED">
                  QUARANTINE_DISMISSED
                </option>
              </Select>
            </div>

            <div className="md:col-span-2 space-y-1.5">
              <label
                htmlFor="event-sort-order"
                className="text-xs font-medium text-muted-foreground"
              >
                Order
              </label>
              <Select
                id="event-sort-order"
                value={sortOrder}
                onChange={(e) =>
                  setSortOrder(e.target.value as "DESC" | "ASC")
                }
              >
                <option value="DESC">Newest First</option>
                <option value="ASC">Oldest First</option>
              </Select>
            </div>
          </div>
        </CardContent>
      </Card>
      )}

      {listError && (
        <StateBanner
          tone={listError.status === null ? "offline" : "error"}
          title={
            listError.status === null
              ? "Backend Offline"
              : "Could not load history"
          }
          description={listError.message}
        />
      )}

      {/* Main Split Grid */}
      <div className="grid gap-6 xl:grid-cols-12">
        {/* Ledger Table */}
        <Card className="xl:col-span-6">
          <CardHeader className="pb-3">
            <div className="flex items-center justify-between gap-2">
              <CardTitle className="flex items-center gap-2">
                <History className="h-4 w-4 text-primary" />
                Change Log
              </CardTitle>
              <Badge variant="outline" className="font-mono tabular-nums">
                {filteredEvents.length} / {events.length}
              </Badge>
            </div>
            <CardDescription>
              Every change in order—oldest to newest. Click a row to inspect or undo.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {loadingList ? (
              <SkeletonRows rows={4} />
            ) : filteredEvents.length === 0 ? (
              <FriendlyEmptyState
                title="No changes recorded yet"
                description="Changes appear here whenever facts are added, updated, modified, or reviewed."
                actionLabel="Run the demo"
                actionTo="/demo"
              />
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    {!simpleView && <TableHead>Seq</TableHead>}
                    <TableHead>Outcome</TableHead>
                    <TableHead>Summary</TableHead>
                    <TableHead>When</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {filteredEvents.map((evt) => {
                    const isSelected = selectedEventId === evt.event_id;
                    const explained = evt.decision
                      ? explainDecision({
                          decision: evt.decision,
                          plain_reason: evt.reason,
                        })
                      : null;
                    return (
                      <TableRow
                        key={evt.event_id}
                        tabIndex={0}
                        onClick={() => void loadSelectedEventDetail(evt.event_id)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            void loadSelectedEventDetail(evt.event_id);
                          }
                        }}
                        className={cn(
                          "cursor-pointer focus:outline-none focus:bg-surface-elevated",
                          isSelected && "bg-primary/10 hover:bg-primary/15",
                        )}
                      >
                        {!simpleView && (
                          <TableCell className="align-top font-mono text-xs tabular-nums">
                            <div>#{evt.seq_no ?? "—"}</div>
                            <div className="text-[10px] text-muted-foreground">
                              {formatShortId(evt.event_id)}
                            </div>
                          </TableCell>
                        )}
                        <TableCell className="align-top">
                          {simpleView && explained ? (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-xs font-semibold text-foreground">
                                {explained.emoji} {explained.label}
                              </span>
                              {evt.is_reverted && (
                                <Badge variant="reverted">Undone</Badge>
                              )}
                            </div>
                          ) : (
                            <div className="flex flex-wrap items-center gap-1">
                              <EventTypeBadge eventType={evt.event_type} />
                              {evt.decision && (
                                <DecisionBadge decision={evt.decision} />
                              )}
                              {evt.is_reverted && (
                                <Badge variant="reverted" className="font-mono">
                                  REVERTED
                                </Badge>
                              )}
                            </div>
                          )}
                        </TableCell>
                        <TableCell className="align-top max-w-[240px] text-xs">
                          <div className="truncate font-medium text-foreground">
                            {evt.reason}
                          </div>
                          {!simpleView && (
                            <div className="font-mono text-[11px] text-muted-foreground">
                              lineage: {formatShortId(evt.primary_lineage_id)} •{" "}
                              {evt.actor || "system"}
                            </div>
                          )}
                        </TableCell>
                        <TableCell className="align-top whitespace-nowrap font-mono text-xs text-muted-foreground">
                          {formatUtcTimestamp(evt.created_at)}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>

        {/* Event Detail & Rollback Workflow */}
        <Card className="xl:col-span-6">
          <CardHeader className="pb-3">
            <CardTitle>Event Detail &amp; Rollback Inspector</CardTitle>
            <CardDescription>
              Retrieved via{" "}
              <code className="font-mono text-xs">
                GET /events/{"{event_id}"}
              </code>
              . Compensating rollbacks preserve the original event intact.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-5">
            {!selectedEventId ? (
              <StateBanner
                tone="info"
                title="No event selected"
                description="Choose an event from the ledger to inspect snapshots, compensating links, and rollback controls."
              />
            ) : detailLoading ? (
              <div className="flex items-center gap-2 py-8 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin text-primary" />
                Loading event details…
              </div>
            ) : detailError ? (
              <StateBanner
                tone={detailError.status === null ? "offline" : "error"}
                title="Failed to load event details"
                description={detailError.message}
              />
            ) : eventDetail ? (
              <>
                {/* Core metadata */}
                <div className="rounded-md border border-border bg-background/60 p-4 space-y-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <EventTypeBadge eventType={eventDetail.event.event_type} />
                      {eventDetail.event.decision && (
                        <DecisionBadge decision={eventDetail.event.decision} />
                      )}
                      {eventDetail.derived_is_reverted && (
                        <Badge variant="reverted" className="font-mono">
                          DERIVED_REVERTED = TRUE
                        </Badge>
                      )}
                    </div>
                    <span className="font-mono text-[11px] text-muted-foreground">
                      seq #{eventDetail.event.seq_no ?? "—"}
                    </span>
                  </div>

                  <p className="text-foreground">{eventDetail.event.reason}</p>

                  <div className="grid gap-1.5 sm:grid-cols-2 font-mono text-[11px] text-muted-foreground">
                    <div className="break-all">
                      event_id: {eventDetail.event.event_id}
                    </div>
                    <div className="break-all">
                      primary_lineage_id: {eventDetail.event.primary_lineage_id}
                    </div>
                    <div>actor: {eventDetail.event.actor || "system"}</div>
                    <div>
                      created_at:{" "}
                      {formatUtcTimestamp(eventDetail.event.created_at)}
                    </div>
                  </div>

                  {eventDetail.event.target_event_id && (
                    <div className="flex items-center gap-2 pt-1 border-t border-border/70">
                      <span className="text-muted-foreground">
                        Targets Event:
                      </span>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="h-7 px-2 font-mono text-[11px]"
                        onClick={() =>
                          void loadSelectedEventDetail(
                            eventDetail.event.target_event_id!,
                          )
                        }
                      >
                        {eventDetail.event.target_event_id}
                        <ArrowRight className="h-3 w-3" />
                      </Button>
                    </div>
                  )}
                </div>

                {/* Targeting / Compensating Events */}
                {eventDetail.targeting_events.length > 0 && (
                  <div className="rounded-md border border-border bg-background/40 p-3.5 space-y-2 text-xs">
                    <p className="font-semibold text-foreground">
                      Related / Compensating Events Targeting This Event (
                      {eventDetail.targeting_events.length})
                    </p>
                    <div className="space-y-1.5">
                      {eventDetail.targeting_events.map((tgt) => (
                        <div
                          key={tgt.event_id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded border border-border/70 px-2.5 py-1.5"
                        >
                          <div className="flex items-center gap-2">
                            <EventTypeBadge eventType={tgt.event_type} />
                            <span className="text-muted-foreground">
                              {tgt.reason}
                            </span>
                          </div>
                          <Button
                            type="button"
                            size="sm"
                            variant="ghost"
                            className="h-7 px-2 font-mono text-[11px] text-primary"
                            onClick={() =>
                              void loadSelectedEventDetail(tgt.event_id)
                            }
                          >
                            {formatShortId(tgt.event_id)}
                            <ArrowRight className="h-3 w-3" />
                          </Button>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Before / After State Snapshots */}
                {(beforeSlices.length > 0 || afterSlices.length > 0) && (
                  <div className="grid gap-3 sm:grid-cols-2 text-xs">
                    <div className="rounded-md border border-border bg-background/40 p-3 space-y-2">
                      <p className="font-semibold text-muted-foreground uppercase tracking-wider text-[11px]">
                        Before State Slices ({beforeSlices.length})
                      </p>
                      {beforeSlices.length === 0 ? (
                        <p className="text-muted-foreground">
                          No prior slices recorded.
                        </p>
                      ) : (
                        beforeSlices.map((s) => (
                          <div
                            key={s.memory_id}
                            className="rounded border border-border/60 p-2 space-y-1"
                          >
                            <div className="flex items-center justify-between gap-1">
                              <span className="font-mono font-semibold text-foreground">
                                {s.object_value}
                              </span>
                              <MemoryStatusBadge status={s.status} />
                            </div>
                            <div className="font-mono text-[10px] text-muted-foreground">
                              Tx: [{formatUtcTimestamp(s.tx_from)},{" "}
                              {formatUtcTimestamp(s.tx_to)})
                            </div>
                          </div>
                        ))
                      )}
                    </div>

                    <div className="rounded-md border border-border bg-background/40 p-3 space-y-2">
                      <p className="font-semibold text-muted-foreground uppercase tracking-wider text-[11px]">
                        After State Slices ({afterSlices.length})
                      </p>
                      {afterSlices.length === 0 ? (
                        <p className="text-muted-foreground">
                          No resulting slices recorded.
                        </p>
                      ) : (
                        afterSlices.map((s) => (
                          <div
                            key={s.memory_id}
                            className="rounded border border-border/60 p-2 space-y-1"
                          >
                            <div className="flex items-center justify-between gap-1">
                              <span className="font-mono font-semibold text-foreground">
                                {s.object_value}
                              </span>
                              <MemoryStatusBadge status={s.status} />
                            </div>
                            <div className="font-mono text-[10px] text-muted-foreground">
                              Tx: [{formatUtcTimestamp(s.tx_from)},{" "}
                              {formatUtcTimestamp(s.tx_to)})
                            </div>
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                )}

                {/* Explanation & Evidence References / Impact Snapshot */}
                {(Object.keys(eventDetail.event.explanation).length > 0 ||
                  eventDetail.event.impact_snapshot.length > 0) && (
                  <div className="rounded-md border border-border bg-background/40 p-3.5 space-y-2.5 text-xs">
                    <p className="font-semibold text-muted-foreground uppercase tracking-wider text-[11px]">
                      Evidence &amp; Explanation References
                    </p>
                    <div className="grid gap-1.5 sm:grid-cols-2 font-mono text-[11px] text-muted-foreground">
                      {typeof eventDetail.event.explanation.bitemporal_action ===
                        "string" && (
                        <span>
                          action:{" "}
                          <strong className="text-foreground">
                            {eventDetail.event.explanation.bitemporal_action}
                          </strong>
                        </span>
                      )}
                      {typeof eventDetail.event.explanation.evidence_id ===
                        "string" && (
                        <span className="break-all">
                          evidence_id:{" "}
                          <strong className="text-foreground">
                            {formatShortId(
                              eventDetail.event.explanation.evidence_id,
                            )}
                          </strong>
                        </span>
                      )}
                      {typeof eventDetail.event.explanation
                        .verification_origin_ref === "string" && (
                        <span>
                          verification_ref:{" "}
                          <strong className="text-foreground">
                            {
                              eventDetail.event.explanation
                                .verification_origin_ref
                            }
                          </strong>
                        </span>
                      )}
                      {typeof eventDetail.event.explanation.ingest_event_id ===
                        "string" && (
                        <span>
                          ingest_event:{" "}
                          <strong className="text-foreground">
                            {formatShortId(
                              eventDetail.event.explanation.ingest_event_id,
                            )}
                          </strong>
                        </span>
                      )}
                      {typeof eventDetail.event.explanation.context_relation ===
                        "string" && (
                        <span>
                          context:{" "}
                          <strong className="text-foreground">
                            {eventDetail.event.explanation.context_relation}
                          </strong>
                        </span>
                      )}
                      <span>
                        impact_snapshot entries:{" "}
                        <strong className="text-foreground">
                          {eventDetail.event.impact_snapshot.length}
                        </strong>
                      </span>
                    </div>
                    {typeof eventDetail.event.explanation.context_detail ===
                      "string" && (
                      <p className="text-muted-foreground">
                        {eventDetail.event.explanation.context_detail}
                      </p>
                    )}
                  </div>
                )}

                {/* Rollback Workflow */}
                <div className="space-y-3 border-t border-border pt-4">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                      Undo This Change (Safe Rollback)
                    </h3>
                  </div>

                  {!rollbackEligibility.eligible ? (
                    <StateBanner
                      tone="info"
                      title="Cannot Undo This Entry"
                      description={rollbackEligibility.reason}
                    />
                  ) : (
                    <div className="space-y-3 rounded-md border border-border bg-background/50 p-3.5 text-xs">
                      <p className="text-muted-foreground">
                        Restores the previous value as <code className="font-mono">ACTIVE</code>,
                        marks this bad update <code className="font-mono">REVERTED</code>, and
                        adds an <code className="font-mono">EVENT_REVERTED</code> record—keeping full history.
                      </p>

                      <div className="grid gap-3 sm:grid-cols-2">
                        <div className="space-y-1.5">
                          <label
                            htmlFor="rollback-actor"
                            className="font-medium text-foreground"
                          >
                            Your Name / Role *
                          </label>
                          <Input
                            id="rollback-actor"
                            value={actor}
                            onChange={(e) => setActor(e.target.value)}
                            placeholder="operator"
                          />
                        </div>
                        <div className="space-y-1.5">
                          <label
                            htmlFor="rollback-tx-time"
                            className="font-medium text-muted-foreground"
                          >
                            Undo Time (optional ISO)
                          </label>
                          <Input
                            id="rollback-tx-time"
                            value={txTime}
                            onChange={(e) => setTxTime(e.target.value)}
                            placeholder="Blank = current time"
                            className="font-mono"
                          />
                        </div>
                      </div>

                      <div className="space-y-1.5">
                        <label
                          htmlFor="rollback-note"
                          className="font-medium text-foreground"
                        >
                          Why Are You Undoing This? *
                        </label>
                        <Textarea
                          id="rollback-note"
                          value={operatorNote}
                          onChange={(e) => setOperatorNote(e.target.value)}
                          placeholder="Reason for undoing this update…"
                          rows={2}
                        />
                      </div>

                      <label className="flex items-center gap-2 cursor-pointer select-none">
                        <input
                          type="checkbox"
                          checked={confirmHighImpact}
                          onChange={(e) =>
                            setConfirmHighImpact(e.target.checked)
                          }
                          className="h-4 w-4 rounded border-border accent-sky-400"
                        />
                        <span>
                          Confirm high-impact undo (
                          <code className="font-mono">
                            confirm_high_impact
                          </code>
                          )
                        </span>
                      </label>

                      {rollbackValidationErrors.length > 0 && (
                        <StateBanner
                          tone="warning"
                          title="Please fill in the required fields"
                          description={rollbackValidationErrors.join(" • ")}
                        />
                      )}

                      <div className="flex flex-wrap items-center justify-end gap-2.5 pt-1">
                        <Button
                          type="button"
                          variant="secondary"
                          disabled={rollbackBusy !== null}
                          onClick={() => void handlePreviewRollback()}
                        >
                          {rollbackBusy === "dry_run" ? (
                            <Loader2 className="h-4 w-4 animate-spin" />
                          ) : (
                            <FlaskConical className="h-4 w-4" />
                          )}
                          Preview Undo (Dry Run)
                        </Button>

                        <Button
                          type="button"
                          variant="destructive"
                          disabled={rollbackBusy !== null}
                          onClick={handleOpenRollbackDialog}
                        >
                          {rollbackBusy === "commit" ? (
                            <Loader2 className="h-4 w-4 animate-spin" />
                          ) : (
                            <RotateCcw className="h-4 w-4" />
                          )}
                          Undo Change Now
                        </Button>
                      </div>
                    </div>
                  )}

                  {rollbackError && (
                    <StateBanner
                      tone={rollbackError.status === null ? "offline" : "error"}
                      title={
                        rollbackError.status === 409
                          ? "Undo Blocked by Conflict (409)"
                          : rollbackError.status === null
                            ? "Backend Offline"
                            : `Undo Rejected (${rollbackError.code})`
                      }
                      description={formatRollbackErrorMessage(rollbackError)}
                    />
                  )}

                  {rollbackResult && (
                    <div className="rounded-md border border-border bg-background/60 p-3.5 space-y-3 text-xs">
                      {rollbackResult.success ? (
                        <StateBanner
                          tone="success"
                          title="Change Undone & Value Restored"
                          description={`Original event ${formatShortId(rollbackResult.reverted_event_id)} is kept in history; undo event ${formatShortId(rollbackResult.compensating_event_id)} restored the prior value.`}
                        />
                      ) : rollbackResult.rejected_reason ===
                        "DRY_RUN_ROLLBACK_PREVIEW" ? (
                        <StateBanner
                          tone="info"
                          title="Undo Preview Only (Not Saved)"
                          description="Checked what would happen without changing anything."
                        />
                      ) : rollbackResult.rejected_reason ===
                        "AWAITING_HIGH_IMPACT_ROLLBACK_CONFIRMATION" ? (
                        <div className="space-y-2">
                          <StateBanner
                            tone="warning"
                            title="High-Impact Confirmation Needed"
                            description="This undo affects important or linked facts. Check confirm_high_impact above first."
                          />
                          <Button
                            type="button"
                            size="sm"
                            variant="secondary"
                            onClick={() => setConfirmHighImpact(true)}
                          >
                            <AlertTriangle className="h-3.5 w-3.5" />
                            Check confirm_high_impact
                          </Button>
                        </div>
                      ) : (
                        <StateBanner
                          tone="warning"
                          title="Undo Did Not Run"
                          description={rollbackResult.rejected_reason ?? "Rejected"}
                        />
                      )}

                      {rollbackResult.impact_report && (
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <RiskBadge
                            risk={rollbackResult.impact_report.risk_level}
                          />
                          <span className="text-muted-foreground">
                            {rollbackResult.impact_report.summary}
                          </span>
                        </div>
                      )}

                      <div className="grid gap-1 sm:grid-cols-2 font-mono text-[11px] text-muted-foreground">
                        <span>
                          healed_lineages:{" "}
                          {rollbackResult.healed_lineages.length}
                        </span>
                        <span>
                          recheck_lineages:{" "}
                          {rollbackResult.affected_recheck_lineages.length}
                        </span>
                        {rollbackResult.restored_memory_id && (
                          <span className="break-all">
                            restored_memory:{" "}
                            {formatShortId(rollbackResult.restored_memory_id)}
                          </span>
                        )}
                      </div>

                      {rollbackResult.compensating_event_id && (
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() =>
                            void loadSelectedEventDetail(
                              rollbackResult.compensating_event_id!,
                            )
                          }
                        >
                          Inspect Compensating Event (EVENT_REVERTED)
                          <ArrowRight className="h-3.5 w-3.5" />
                        </Button>
                      )}
                    </div>
                  )}
                </div>

                <CollapsibleJson
                  label="Event Detail JSON Snapshot"
                  data={eventDetail}
                />
              </>
            ) : null}
          </CardContent>
        </Card>
      </div>

      {/* Rollback Confirmation Dialog */}
      <Dialog open={confirmDialogOpen} onOpenChange={setConfirmDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Undo This Change?</DialogTitle>
            <DialogDescription>
              This restores the earlier value as <code className="font-mono">ACTIVE</code>,
              marks this change <code className="font-mono">REVERTED</code>, and
              logs an <code className="font-mono">EVENT_REVERTED</code> entry. Nothing is ever deleted.
            </DialogDescription>
          </DialogHeader>

          {eventDetail && (
            <div className="rounded-md border border-border bg-background/60 p-3 text-xs space-y-1">
              <div className="font-mono text-primary">
                event #{eventDetail.event.seq_no ?? "—"} (
                {eventDetail.event.event_type})
              </div>
              <div className="text-muted-foreground">
                lineage:{" "}
                <code className="font-mono">
                  {formatShortId(eventDetail.event.primary_lineage_id)}
                </code>
              </div>
              <div className="text-muted-foreground">
                actor: <span className="text-foreground">{actor}</span> •
                confirm_high_impact:{" "}
                <code className="font-mono">{String(confirmHighImpact)}</code>
              </div>
              <div className="text-muted-foreground">note: {operatorNote}</div>
            </div>
          )}

          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              disabled={rollbackBusy === "commit"}
              onClick={() => setConfirmDialogOpen(false)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              disabled={rollbackBusy === "commit"}
              onClick={() => void handleExecuteRollback()}
            >
              {rollbackBusy === "commit" ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <CheckCircle2 className="h-4 w-4" />
              )}
              Confirm Undo
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
