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
import { GlossaryTerm } from "@/components/shared/GlossaryTerm";
import { MoreOptionsToggle } from "@/components/shared/PageHelpers";
import { useViewMode } from "@/components/layout/ViewModeContext";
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
  const { isSimple } = useViewMode();
  const [showMore, setShowMore] = useState(false);
  const simpleView = isSimple && !showMore;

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
          <h1 className="text-2xl font-bold tracking-tight text-foreground">
            Source Trust
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Inspect <GlossaryTerm term="provenance" label="source proof" /> and
            spot{" "}
            <GlossaryTerm term="correlated evidence" label="forwarded rumors" />{" "}
            vs. independent confirmation.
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
            disabled={loadingMemories}
          >
            {loadingMemories ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
            Refresh
          </Button>
        </div>
      </div>

      {/* Distinct Trust Concepts Explainer & Source Prior API Limitation */}
      {!simpleView && (
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <HelpCircle className="h-4 w-4 text-primary" />
              How Trust Works
            </CardTitle>
            <CardDescription>
              MemoraX keeps AI reading confidence separate from source trust and proof.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2 text-xs text-muted-foreground">
            <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
              <p className="font-semibold text-foreground">
                1. Reading Certainty
              </p>
              <p>
                Only shows how clearly text parsed—not whether the source is honest or true.
              </p>
            </div>
            <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
              <p className="font-semibold text-foreground">
                2. Source Reputation
              </p>
              <p>
                Official audits carry more baseline weight than casual chat messages.
              </p>
            </div>
            <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
              <p className="font-semibold text-foreground">
                3. Proof Strength
              </p>
              <p>
                Combines who sent it with what kind of proof it is (signed spec vs. rumor).
              </p>
            </div>
            <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
              <p className="font-semibold text-foreground">
                4. Final Status
              </p>
              <p>
                Facts become <code className="font-mono">ACTIVE</code>,{" "}
                <code className="font-mono">SUPERSEDED</code>, or{" "}
                <code className="font-mono">QUARANTINED</code> based on trust and conflicts.
              </p>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <AlertTriangle className="h-4 w-4 text-amber-400" />
              Source Weights Note
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-xs leading-relaxed text-muted-foreground">
            <p>
              Each proof record shows its <code className="font-mono text-foreground">source_name</code> and calculated strength score.
            </p>
            <p>
              The backend does not expose full source weight settings over the API, so only stored proof scores are shown here.
            </p>
          </CardContent>
        </Card>
      </div>
      )}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-primary" />
            Check Proof for a Fact
          </CardTitle>
          <CardDescription>
            Pick a fact to load its proof records and trust checks.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {memoriesError ? (
            <StateBanner
              tone={memoriesError.status === null ? "offline" : "error"}
              title={
                memoriesError.status === null
                  ? "Backend Offline"
                  : "Could not load facts"
              }
              description={memoriesError.message}
            />
          ) : (
            <div className="space-y-1.5">
              <label
                htmlFor="trust-lineage-select"
                className="text-xs font-medium text-foreground"
              >
                Choose a Fact
              </label>
              <Select
                id="trust-lineage-select"
                disabled={loadingMemories || lineageOptions.length === 0}
                value={selectedLineageId}
                onChange={(e) => void loadLineageTrust(e.target.value)}
              >
                <option value="">
                  {loadingMemories
                    ? "Loading facts…"
                    : lineageOptions.length === 0
                      ? "No facts stored yet"
                      : "Pick a fact to check its proof…"}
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
              title="No fact selected"
              description="Pick a fact above to view its proof, copy groups, and trust checks."
            />
          )}

          {detailLoading && (
            <div className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin text-primary" />
              Loading proof records…
            </div>
          )}

          {lineageError && (
            <StateBanner
              tone={lineageError.status === null ? "offline" : "error"}
              title="Could not load proof records"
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
                      Trust:{" "}
                      {formatConfidence(selectedSummarySlice.confidence)}
                    </Badge>
                  </div>
                </div>
              </CardHeader>
              {selectedSummarySlice.rejection_reason && (
                <CardContent>
                  <StateBanner
                    tone="warning"
                    title="Quarantine Reason"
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
                    Proof Records ({lineageDetail.evidence.length})
                  </CardTitle>
                  <CardDescription>
                    Repeated or forwarded copies sharing the same origin or group
                    are marked <code className="font-mono">CORRELATED</code> and
                    do not boost trust.
                  </CardDescription>
                </div>
              </div>
            </CardHeader>
            <CardContent className="space-y-4">
              {lineageDetail.evidence.length === 0 ? (
                <StateBanner
                  tone="info"
                  title="No proof attached"
                  description="No proof records were found for this fact."
                />
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Source &amp; Reference</TableHead>
                      <TableHead>Proof Kind</TableHead>
                      <TableHead>Independent?</TableHead>
                      <TableHead>Copy Group</TableHead>
                      <TableHead>Proof Score</TableHead>
                      <TableHead>Saved At (UTC)</TableHead>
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
                  Trust Check History
                </CardTitle>
                <CardDescription>
                  Saved reasoning from each time new proof was checked for this fact.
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
