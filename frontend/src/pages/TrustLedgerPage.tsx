import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CopyCheck,
  FileText,
  HelpCircle,
  Loader2,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";

import { normalizeApiError, type ApiError } from "@/api/client";
import {
  getMemoryLineage,
  getMemoryTimeline,
  listMemories,
} from "@/api/endpoints";
import type {
  EvidenceRecord,
  MemoryLineageResponse,
  MemoryRecord,
  MemoryTimelineResponse,
} from "@/api/types";
import { CollapsibleJson } from "@/components/shared/CollapsibleJson";
import { StateBanner } from "@/components/shared/StateBanner";
import {
  DecisionBadge,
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
  formatShortId,
  formatUtcTimestamp,
} from "@/lib/format";

export function TrustLedgerPage() {
  const [memories, setMemories] = useState<MemoryRecord[]>([]);
  const [loadingMemories, setLoadingMemories] = useState(true);
  const [memoriesError, setMemoriesError] = useState<ApiError | null>(null);
  const [selectedLineageId, setSelectedLineageId] = useState("");

  const [detailLoading, setDetailLoading] = useState(false);
  const [lineageDetail, setLineageDetail] =
    useState<MemoryLineageResponse | null>(null);
  const [lineageError, setLineageError] = useState<ApiError | null>(null);
  const [timelineDetail, setTimelineDetail] =
    useState<MemoryTimelineResponse | null>(null);
  const trustReqSeq = useRef(0);

  const loadMemories = useCallback(async () => {
    setLoadingMemories(true);
    setMemoriesError(null);
    try {
      const rows = await listMemories({ open_tx_only: false });
      setMemories(rows);
    } catch (err) {
      setMemories([]);
      setMemoriesError(normalizeApiError(err));
    } finally {
      setLoadingMemories(false);
    }
  }, []);

  useEffect(() => {
    void loadMemories();
  }, [loadMemories]);

  const lineageOptions = useMemo(() => {
    const grouped = new Map<string, MemoryRecord>();
    for (const mem of memories) {
      const prev = grouped.get(mem.lineage_id);
      if (!prev || (mem.status === "ACTIVE" && !mem.tx_to)) {
        grouped.set(mem.lineage_id, mem);
      }
    }
    return Array.from(grouped.values());
  }, [memories]);

  const loadLineageTrust = useCallback(async (lineageId: string) => {
    const reqId = ++trustReqSeq.current;
    setSelectedLineageId(lineageId);
    setLineageDetail(null);
    setTimelineDetail(null);
    setLineageError(null);

    if (!lineageId) {
      return;
    }

    setDetailLoading(true);
    const [lineageRes, timelineRes] = await Promise.allSettled([
      getMemoryLineage(lineageId),
      getMemoryTimeline(lineageId),
    ]);

    if (reqId !== trustReqSeq.current) {
      return;
    }

    if (lineageRes.status === "fulfilled") {
      setLineageDetail(lineageRes.value);
    } else {
      setLineageError(normalizeApiError(lineageRes.reason));
    }

    if (timelineRes.status === "fulfilled") {
      setTimelineDetail(timelineRes.value);
    }

    setDetailLoading(false);
  }, []);

  const correlationGroups = useMemo(() => {
    const evidenceList = lineageDetail?.evidence ?? [];
    const groups = new Map<
      string,
      {
        groupId: string;
        records: EvidenceRecord[];
        independentCount: number;
        correlatedCount: number;
      }
    >();

    for (const ev of evidenceList) {
      const key = ev.correlation_group_id || ev.origin_ref;
      const entry = groups.get(key) ?? {
        groupId: key,
        records: [],
        independentCount: 0,
        correlatedCount: 0,
      };
      entry.records.push(ev);
      if (ev.is_independent) {
        entry.independentCount += 1;
      } else {
        entry.correlatedCount += 1;
      }
      groups.set(key, entry);
    }
    return Array.from(groups.values());
  }, [lineageDetail]);

  const trustExplanations = useMemo(() => {
    if (!timelineDetail) {
      return [];
    }
    return timelineDetail.events.filter(
      (evt) =>
        evt.explanation &&
        typeof evt.explanation === "object" &&
        Object.keys(evt.explanation).length > 0,
    );
  }, [timelineDetail]);

  const selectedSummarySlice = useMemo(() => {
    if (!lineageDetail) return null;
    return (
      lineageDetail.open_slices.find((s) => s.status === "ACTIVE") ??
      lineageDetail.revisions[lineageDetail.revisions.length - 1] ??
      null
    );
  }, [lineageDetail]);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-3 border-b border-border pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold tracking-tight text-foreground">
            Trust Ledger
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Inspect attached evidence provenance, correlation grouping, and
            independent corroboration records for a selected memory lineage.
          </p>
        </div>
        <Button
          variant="secondary"
          size="sm"
          onClick={() => void loadMemories()}
          disabled={loadingMemories}
        >
          {loadingMemories ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <RefreshCw className="h-4 w-4" />
          )}
          Refresh Lineages
        </Button>
      </div>

      {/* Distinct Trust Concepts Explainer & Source Prior API Limitation */}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <HelpCircle className="h-4 w-4 text-primary" />
              Trust &amp; Epistemic Distinctions
            </CardTitle>
            <CardDescription>
              MemoraX separates extraction uncertainty, configurable source
              priors, per-evidence strength, and factual governance state.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2 text-xs text-muted-foreground">
            <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
              <p className="font-semibold text-foreground">
                Extraction Confidence
              </p>
              <p>
                Measures only how cleanly text parsed into a structured claim;
                never indicates factual truth or source reliability.
              </p>
            </div>
            <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
              <p className="font-semibold text-foreground">
                Source Reliability Prior
              </p>
              <p>
                Configurable illustrative baseline weight per registered source
                (e.g. signed audit vs informal chat), not ground-truth accuracy.
              </p>
            </div>
            <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
              <p className="font-semibold text-foreground">
                Evidence Strength (<code className="font-mono">item_confidence</code>)
              </p>
              <p>
                Deterministic score computed from source prior × evidence type
                weight (e.g. <code className="font-mono">SIGNED_SPEC</code> vs{" "}
                <code className="font-mono">HEARSAY_RUMOR</code>).
              </p>
            </div>
            <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
              <p className="font-semibold text-foreground">
                Factual Truth &amp; Governance Status
              </p>
              <p>
                Whether a claim becomes <code className="font-mono">ACTIVE</code>,{" "}
                <code className="font-mono">SUPERSEDED</code>, or{" "}
                <code className="font-mono">QUARANTINED</code> depends on triage
                across trust gates, correlation, context, and conflicts.
              </p>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <AlertTriangle className="h-4 w-4 text-amber-400" />
              Source Config Availability
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-xs leading-relaxed text-muted-foreground">
            <p>
              The backend exposes registered source count in{" "}
              <code className="font-mono text-foreground">GET /health</code>{" "}
              and attaches per-item{" "}
              <code className="font-mono text-foreground">source_name</code> and{" "}
              <code className="font-mono text-foreground">item_confidence</code>{" "}
              on each <code className="font-mono text-foreground">EvidenceRecord</code>.
            </p>
            <p>
              No backend endpoint lists full{" "}
              <code className="font-mono text-foreground">SourceConfig</code>{" "}
              reliability priors, so unexposed priors or global trust scores are
              intentionally omitted rather than fabricated.
            </p>
          </CardContent>
        </Card>
      </div>

      {/* Lineage Selector */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-primary" />
            Inspect Evidence by Memory Lineage
          </CardTitle>
          <CardDescription>
            Retrieves provenance on demand via{" "}
            <code className="font-mono text-xs">
              GET /memories/{"{lineage_id}"}
            </code>{" "}
            for the selected lineage only (avoiding N+1 calls across all
            memories).
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {memoriesError ? (
            <StateBanner
              tone={memoriesError.status === null ? "offline" : "error"}
              title={
                memoriesError.status === null
                  ? "Backend API Unreachable"
                  : "Failed to load memories"
              }
              description={memoriesError.message}
            />
          ) : (
            <div className="space-y-1.5">
              <label
                htmlFor="trust-lineage-select"
                className="text-xs font-medium text-foreground"
              >
                Select Memory Lineage
              </label>
              <Select
                id="trust-lineage-select"
                disabled={loadingMemories || lineageOptions.length === 0}
                value={selectedLineageId}
                onChange={(e) => void loadLineageTrust(e.target.value)}
              >
                <option value="">
                  {loadingMemories
                    ? "Loading lineages…"
                    : lineageOptions.length === 0
                      ? "No memory lineages stored yet"
                      : "Select a memory lineage to audit provenance…"}
                </option>
                {lineageOptions.map((mem) => (
                  <option key={mem.lineage_id} value={mem.lineage_id}>
                    {mem.subject}.{mem.predicate} = {mem.object_value} [
                    {mem.status}] ({formatShortId(mem.lineage_id)})
                  </option>
                ))}
              </Select>
            </div>
          )}

          {!selectedLineageId && !memoriesError && (
            <StateBanner
              tone="info"
              title="No lineage selected"
              description="Select a memory lineage above to inspect its evidence provenance, correlation groups, and triage confidence history."
            />
          )}

          {detailLoading && (
            <div className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin text-primary" />
              Loading evidence provenance…
            </div>
          )}

          {lineageError && (
            <StateBanner
              tone={lineageError.status === null ? "offline" : "error"}
              title="Failed to load lineage evidence"
              description={lineageError.message}
            />
          )}
        </CardContent>
      </Card>

      {lineageDetail && !detailLoading && (
        <div className="space-y-6">
          {/* Lineage Summary */}
          {selectedSummarySlice && (
            <Card>
              <CardHeader className="pb-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <CardTitle className="font-mono text-base text-primary">
                      {selectedSummarySlice.subject}.
                      {selectedSummarySlice.predicate} ={" "}
                      <span className="text-foreground">
                        {selectedSummarySlice.object_value}
                      </span>
                    </CardTitle>
                    <CardDescription>
                      Lineage {selectedSummarySlice.lineage_id}
                    </CardDescription>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <MemoryStatusBadge status={selectedSummarySlice.status} />
                    <IntegrityBadge
                      state={selectedSummarySlice.integrity_state}
                    />
                    <Badge variant="outline" className="font-mono tabular-nums">
                      Slice Conf:{" "}
                      {formatConfidence(selectedSummarySlice.confidence)}
                    </Badge>
                  </div>
                </div>
              </CardHeader>
              {selectedSummarySlice.rejection_reason && (
                <CardContent>
                  <StateBanner
                    tone="warning"
                    title="Quarantine / Trust Gate Rejection Note"
                    description={selectedSummarySlice.rejection_reason}
                  />
                </CardContent>
              )}
            </Card>
          )}

          {/* Evidence Records */}
          <Card>
            <CardHeader className="pb-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <CardTitle className="flex items-center gap-2">
                    <FileText className="h-4 w-4 text-primary" />
                    Attached Evidence Records ({lineageDetail.evidence.length})
                  </CardTitle>
                  <CardDescription>
                    Forwarded or duplicate copies sharing{" "}
                    <code className="font-mono text-xs">origin_ref</code>,{" "}
                    <code className="font-mono text-xs">correlation_group_id</code>
                    , or <code className="font-mono text-xs">author_id</code>{" "}
                    are flagged as <code className="font-mono">CORRELATED</code>{" "}
                    and do not count as independent corroboration.
                  </CardDescription>
                </div>
              </div>
            </CardHeader>
            <CardContent className="space-y-4">
              {lineageDetail.evidence.length === 0 ? (
                <StateBanner
                  tone="info"
                  title="No evidence records attached"
                  description="No EvidenceRecord entries were returned for this lineage."
                />
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Source &amp; Origin</TableHead>
                      <TableHead>Evidence Type</TableHead>
                      <TableHead>Independence</TableHead>
                      <TableHead>Correlation Group</TableHead>
                      <TableHead>Strength (item_confidence)</TableHead>
                      <TableHead>Ingested (UTC)</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {lineageDetail.evidence.map((ev) => (
                      <TableRow key={ev.evidence_id}>
                        <TableCell className="text-xs space-y-1">
                          <div className="font-mono font-semibold text-foreground">
                            {ev.source_name}
                          </div>
                          <div className="font-mono text-[11px] text-muted-foreground">
                            origin: {ev.origin_ref}
                            {ev.author_id ? ` • author: ${ev.author_id}` : ""}
                          </div>
                          <div className="max-w-xs text-muted-foreground break-words">
                            {ev.raw_text}
                          </div>
                        </TableCell>
                        <TableCell>
                          <Badge variant="outline" className="font-mono">
                            {ev.evidence_type}
                          </Badge>
                        </TableCell>
                        <TableCell>
                          <Badge
                            variant={
                              ev.is_independent ? "active" : "quarantined"
                            }
                            className="font-mono"
                          >
                            {ev.is_independent
                              ? "INDEPENDENT"
                              : "CORRELATED COPY"}
                          </Badge>
                        </TableCell>
                        <TableCell className="font-mono text-xs text-muted-foreground">
                          <div>{ev.correlation_group_id}</div>
                          <div className="text-[10px]">
                            fp: {formatShortId(ev.claim_fingerprint)}
                          </div>
                        </TableCell>
                        <TableCell className="font-mono text-xs tabular-nums">
                          {formatConfidence(ev.item_confidence)}
                        </TableCell>
                        <TableCell className="whitespace-nowrap font-mono text-xs text-muted-foreground">
                          {formatUtcTimestamp(ev.ingested_at)}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}

              {/* Correlation Groups Summary */}
              {correlationGroups.length > 0 && (
                <div className="space-y-2 border-t border-border pt-4">
                  <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                    <CopyCheck className="h-3.5 w-3.5 text-primary" />
                    Correlation Group Breakdown ({correlationGroups.length})
                  </h3>
                  <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                    {correlationGroups.map((grp) => (
                      <div
                        key={grp.groupId}
                        className="rounded-md border border-border bg-background/50 p-3 text-xs space-y-1.5"
                      >
                        <div className="font-mono font-semibold text-foreground break-all">
                          {grp.groupId}
                        </div>
                        <div className="flex flex-wrap gap-1.5 font-mono text-[11px]">
                          <Badge variant="active">
                            {grp.independentCount} independent
                          </Badge>
                          <Badge
                            variant={
                              grp.correlatedCount > 0
                                ? "quarantined"
                                : "outline"
                            }
                          >
                            {grp.correlatedCount} correlated
                          </Badge>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <CollapsibleJson
                label="Raw Lineage Provenance JSON"
                data={lineageDetail}
              />
            </CardContent>
          </Card>

          {/* Triage & Trust Trace from Lineage Events */}
          {trustExplanations.length > 0 && (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-base">
                  Event Ledger Trust &amp; Triage Trace
                </CardTitle>
                <CardDescription>
                  Explanation snapshots captured when evaluating incoming
                  evidence for this lineage.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                {trustExplanations.map((evt) => {
                  const exp = evt.explanation;
                  return (
                    <div
                      key={evt.event_id}
                      className="rounded-md border border-border bg-background/50 p-3.5 text-xs space-y-2"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge variant="outline" className="font-mono">
                            {evt.event_type}
                          </Badge>
                          {evt.decision && (
                            <DecisionBadge decision={evt.decision} />
                          )}
                          {exp.correlated_duplicate_detected === true && (
                            <Badge variant="quarantined" className="font-mono">
                              CORRELATED DUPLICATE DETECTED
                            </Badge>
                          )}
                        </div>
                        <span className="font-mono text-[11px] text-muted-foreground">
                          {formatUtcTimestamp(evt.created_at)}
                        </span>
                      </div>

                      <div className="grid gap-2 sm:grid-cols-3 font-mono text-[11px] text-muted-foreground">
                        {typeof exp.new_confidence === "number" && (
                          <span>
                            new_confidence:{" "}
                            <strong className="text-foreground">
                              {exp.new_confidence.toFixed(3)}
                            </strong>
                          </span>
                        )}
                        {typeof exp.existing_confidence === "number" && (
                          <span>
                            existing_confidence:{" "}
                            <strong className="text-foreground">
                              {exp.existing_confidence.toFixed(3)}
                            </strong>
                          </span>
                        )}
                        {typeof exp.bitemporal_action === "string" && (
                          <span>action: {exp.bitemporal_action}</span>
                        )}
                      </div>

                      {typeof exp.context_detail === "string" && (
                        <p className="text-muted-foreground">
                          {exp.context_detail}
                        </p>
                      )}
                      {typeof exp.rejection_reason === "string" &&
                        exp.rejection_reason && (
                          <p className="text-amber-300">
                            rejection_reason: {exp.rejection_reason}
                          </p>
                        )}
                    </div>
                  );
                })}
              </CardContent>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
