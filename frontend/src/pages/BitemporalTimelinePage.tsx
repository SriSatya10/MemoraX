import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Clock,
  HelpCircle,
  Loader2,
  Plus,
  RefreshCw,
  Search,
  Trash2,
} from "lucide-react";

import { normalizeApiError, type ApiError } from "@/api/client";
import {
  getMemoryTimeline,
  listMemories,
  queryTemporalMemories,
} from "@/api/endpoints";
import type {
  BitemporalQueryResponse,
  MemoryRecord,
  MemoryTimelineResponse,
} from "@/api/types";
import { CollapsibleJson } from "@/components/shared/CollapsibleJson";
import { GlossaryTerm } from "@/components/shared/GlossaryTerm";
import { MoreOptionsToggle } from "@/components/shared/PageHelpers";
import { useViewMode } from "@/components/layout/ViewModeContext";
import { StateBanner } from "@/components/shared/StateBanner";
import { IntegrityBadge, MemoryStatusBadge } from "@/components/shared/StatusBadges";
import { BitemporalMatrixView } from "@/components/timeline/BitemporalMatrixView";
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
  isValidUtcIsoTimestamp,
  makeRowId,
  rowsToContextMap,
  type ContextRow,
} from "@/lib/claimForm";
import { formatContextEntries, formatUtcTimestamp } from "@/lib/format";

interface NovaPayReferencePreset {
  id: string;
  label: string;
  worldTime: string;
  knowledgeTime: string;
  expectedNote: string;
}

const NOVAPAY_REFERENCE_PRESETS: NovaPayReferencePreset[] = [
  {
    id: "nov30-nov30",
    label: "Nov 30 World / Nov 30 Knowledge",
    worldTime: "2026-11-30T12:00:00Z",
    knowledgeTime: "2026-11-30T12:00:00Z",
    expectedNote: "Reference outcome if NovaPay scenario is seeded: RS256",
  },
  {
    id: "nov30-dec02",
    label: "Nov 30 World / Dec 02 Knowledge",
    worldTime: "2026-11-30T12:00:00Z",
    knowledgeTime: "2026-12-02T12:00:00Z",
    expectedNote:
      "Reference outcome if NovaPay scenario is seeded: opaque (retroactive Dec 2 audit)",
  },
  {
    id: "dec03-dec03",
    label: "Dec 03 World / Dec 03 Knowledge",
    worldTime: "2026-12-03T12:00:00Z",
    knowledgeTime: "2026-12-03T12:00:00Z",
    expectedNote:
      "Reference outcome if NovaPay scenario is seeded: HS256 (erroneous alert)",
  },
  {
    id: "dec03-dec04",
    label: "Dec 03 World / Dec 04 Knowledge",
    worldTime: "2026-12-03T12:00:00Z",
    knowledgeTime: "2026-12-04T12:00:00Z",
    expectedNote:
      "Reference outcome if NovaPay scenario is seeded: opaque (after compensating rollback)",
  },
];

export function BitemporalTimelinePage() {
  const { isSimple } = useViewMode();
  const [showMore, setShowMore] = useState(false);
  const simpleView = isSimple && !showMore;

  // Lineage selection state
  const [memories, setMemories] = useState<MemoryRecord[]>([]);
  const [loadingMemories, setLoadingMemories] = useState(true);
  const [memoriesError, setMemoriesError] = useState<ApiError | null>(null);
  const [selectedLineageId, setSelectedLineageId] = useState<string>("");

  const [timelineLoading, setTimelineLoading] = useState(false);
  const [timelineError, setTimelineError] = useState<ApiError | null>(null);
  const [timelineData, setTimelineData] =
    useState<MemoryTimelineResponse | null>(null);

  // Historical query state (exact BitemporalQueryRequest schema)
  const [querySubject, setQuerySubject] = useState("");
  const [queryPredicate, setQueryPredicate] = useState("");
  const [queryWorldTime, setQueryWorldTime] = useState("");
  const [queryKnowledgeTime, setQueryKnowledgeTime] = useState("");
  const [contextFilterRows, setContextFilterRows] = useState<ContextRow[]>([]);
  const [queryValidationErrors, setQueryValidationErrors] = useState<string[]>(
    [],
  );
  const [queryLoading, setQueryLoading] = useState(false);
  const [queryError, setQueryError] = useState<ApiError | null>(null);
  const [queryResult, setQueryResult] =
    useState<BitemporalQueryResponse | null>(null);
  const [presetHint, setPresetHint] = useState<string | null>(null);

  const loadMemoriesList = useCallback(async () => {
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
    void loadMemoriesList();
  }, [loadMemoriesList]);

  const lineageOptions = useMemo(() => {
    const grouped = new Map<
      string,
      { lineageId: string; representative: MemoryRecord; count: number }
    >();
    for (const mem of memories) {
      const existing = grouped.get(mem.lineage_id);
      if (!existing) {
        grouped.set(mem.lineage_id, {
          lineageId: mem.lineage_id,
          representative: mem,
          count: 1,
        });
      } else {
        existing.count += 1;
        if (mem.status === "ACTIVE" && !mem.tx_to) {
          existing.representative = mem;
        }
      }
    }
    return Array.from(grouped.values());
  }, [memories]);

  const handleSelectLineage = async (lineageId: string) => {
    setSelectedLineageId(lineageId);
    setTimelineError(null);
    if (!lineageId) {
      setTimelineData(null);
      return;
    }

    const opt = lineageOptions.find((item) => item.lineageId === lineageId);
    if (opt) {
      setQuerySubject(opt.representative.subject);
      setQueryPredicate(opt.representative.predicate);
    }

    setTimelineLoading(true);
    try {
      const data = await getMemoryTimeline(lineageId);
      setTimelineData(data);
    } catch (err) {
      setTimelineData(null);
      setTimelineError(normalizeApiError(err));
    } finally {
      setTimelineLoading(false);
    }
  };

  const handleApplyNovaPayPreset = (preset: NovaPayReferencePreset) => {
    setQuerySubject("AuthService");
    setQueryPredicate("auth_mode");
    setQueryWorldTime(preset.worldTime);
    setQueryKnowledgeTime(preset.knowledgeTime);
    setQueryValidationErrors([]);
    setPresetHint(preset.expectedNote);
  };

  const handleRunTemporalQuery = async (e: React.FormEvent) => {
    e.preventDefault();
    setQueryError(null);
    const errors: string[] = [];

    if (!queryWorldTime.trim()) {
      errors.push("World Time is required.");
    } else if (!isValidUtcIsoTimestamp(queryWorldTime)) {
      errors.push(
        "World Time must include an explicit UTC offset or 'Z' (e.g. 2026-11-30T12:00:00Z).",
      );
    }

    if (!queryKnowledgeTime.trim()) {
      errors.push("Knowledge Time is required.");
    } else if (!isValidUtcIsoTimestamp(queryKnowledgeTime)) {
      errors.push(
        "Knowledge Time must include an explicit UTC offset or 'Z' (e.g. 2026-12-02T12:00:00Z).",
      );
    }

    for (const row of contextFilterRows) {
      const hasKey = row.key.trim().length > 0;
      const hasVals = row.valuesText.trim().length > 0;
      if ((hasKey && !hasVals) || (!hasKey && hasVals)) {
        errors.push(
          "Every context filter row must have both a key and comma-separated values.",
        );
        break;
      }
    }

    setQueryValidationErrors(errors);
    if (errors.length > 0) {
      return;
    }

    const ctxMap = rowsToContextMap(contextFilterRows);
    setQueryLoading(true);
    try {
      const response = await queryTemporalMemories({
        subject: querySubject.trim() || null,
        predicate: queryPredicate.trim() || null,
        world_time: queryWorldTime.trim(),
        knowledge_time: queryKnowledgeTime.trim(),
        context_filter: Object.keys(ctxMap).length > 0 ? ctxMap : null,
      });
      setQueryResult(response);
    } catch (err) {
      setQueryError(normalizeApiError(err));
      setQueryResult(null);
    } finally {
      setQueryLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-3 border-b border-border pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-foreground">
            Time Travel
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            See what was true at any past date, and what the system believed at
            the time (<GlossaryTerm term="bitemporal" />).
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
            onClick={() => void loadMemoriesList()}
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

      {/* Explanatory Panel */}
      {!simpleView && (
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2 text-base">
            <HelpCircle className="h-4 w-4 text-primary" />
            Two Clocks: Real World vs. AI Memory
          </CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2 text-xs leading-relaxed text-muted-foreground">
          <div className="rounded-md border border-sky-500/30 bg-sky-500/10 p-3.5 space-y-1">
            <p className="font-semibold text-sky-200">
              World Time (When it was true)
            </p>
            <p>
              <strong className="text-foreground">
                &ldquo;What was true in reality at that moment?&rdquo;
              </strong>{" "}
              Tracks when a setting or rule actually started and ended in the real world.
            </p>
          </div>
          <div className="rounded-md border border-amber-500/30 bg-amber-500/10 p-3.5 space-y-1">
            <p className="font-semibold text-amber-200">
              Knowledge Time (When the AI knew it)
            </p>
            <p>
              <strong className="text-foreground">
                &ldquo;What did MemoraX believe at that moment?&rdquo;
              </strong>{" "}
              Tracks when a note arrived or was undone—without ever erasing older beliefs.
            </p>
          </div>
        </CardContent>
      </Card>
      )}

      {/* Lineage Selector & 2D Timeline Visualization */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2">
            <Clock className="h-4 w-4 text-primary" />
            Fact Timeline Chart
          </CardTitle>
          <CardDescription>
            Pick a fact below to see how its value changed across both clocks.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {memoriesError ? (
            <StateBanner
              tone={memoriesError.status === null ? "offline" : "error"}
              title={
                memoriesError.status === null
                  ? "Backend API Unreachable"
                  : "Failed to load memory lineages"
              }
              description={memoriesError.message}
            />
          ) : (
            <div className="space-y-1.5">
              <label
                htmlFor="timeline-lineage-select"
                className="text-xs font-medium text-foreground"
              >
                Choose a Fact
              </label>
              <Select
                id="timeline-lineage-select"
                disabled={loadingMemories || lineageOptions.length === 0}
                value={selectedLineageId}
                onChange={(e) => void handleSelectLineage(e.target.value)}
              >
                <option value="">
                  {loadingMemories
                    ? "Loading facts…"
                    : lineageOptions.length === 0
                      ? "No facts stored yet"
                      : "Pick a fact to inspect…"}
                </option>
                {lineageOptions.map((item) => (
                  <option key={item.lineageId} value={item.lineageId}>
                    {item.representative.subject}.{item.representative.predicate}{" "}
                    = {item.representative.object_value} ({item.count} version
                    {item.count === 1 ? "" : "s"})
                  </option>
                ))}
              </Select>
            </div>
          )}

          {timelineLoading && (
            <div className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin text-primary" />
              Loading timeline…
            </div>
          )}

          {timelineError && (
            <StateBanner
              tone={timelineError.status === null ? "offline" : "error"}
              title="Could not load timeline"
              description={timelineError.message}
            />
          )}

          {!selectedLineageId && !timelineLoading && !memoriesError && (
            <StateBanner
              tone="info"
              title="No fact selected"
              description="Pick a fact above to view its timeline chart."
            />
          )}
        </CardContent>
      </Card>

      {timelineData && !timelineLoading && (
        <BitemporalMatrixView
          lineageId={timelineData.lineage_id}
          revisions={timelineData.revisions}
          events={timelineData.events}
          queryMarker={
            queryResult
              ? {
                  worldTime: queryResult.world_time,
                  knowledgeTime: queryResult.knowledge_time,
                }
              : null
          }
        />
      )}

      {/* Historical Bitemporal Query Controls */}
      <Card>
        <CardHeader className="pb-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="flex items-center gap-2">
                <Search className="h-4 w-4 text-primary" />
                Time-Travel Question
              </CardTitle>
              <CardDescription>
                Ask what was true in the real world and what the AI believed at
                any pair of dates.
              </CardDescription>
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-5">
          {/* NovaPay Reference Presets (Illustrative Examples Only) */}
          <div className="rounded-md border border-border bg-background/50 p-3.5 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs font-medium text-foreground">
                Quick Example Dates (NovaPay Demo)
              </p>
              <span className="text-[11px] text-muted-foreground">
                Fills the date boxes below — reads your actual saved data.
              </span>
            </div>
            <div className="flex flex-wrap gap-2">
              {NOVAPAY_REFERENCE_PRESETS.map((preset) => (
                <Button
                  key={preset.id}
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => handleApplyNovaPayPreset(preset)}
                >
                  {preset.label}
                </Button>
              ))}
            </div>
            {presetHint && (
              <p className="text-xs text-primary">{presetHint}</p>
            )}
          </div>

          <form onSubmit={handleRunTemporalQuery} className="space-y-4">
            <div className="grid gap-3 md:grid-cols-2">
              <div className="space-y-1.5">
                <label
                  htmlFor="query-world-time"
                  className="text-xs font-medium text-sky-300"
                >
                  World Time * (When in reality)
                </label>
                <Input
                  id="query-world-time"
                  value={queryWorldTime}
                  onChange={(e) => setQueryWorldTime(e.target.value)}
                  placeholder="e.g. 2026-11-30T12:00:00Z"
                  className="font-mono"
                />
              </div>
              <div className="space-y-1.5">
                <label
                  htmlFor="query-knowledge-time"
                  className="text-xs font-medium text-amber-300"
                >
                  Knowledge Time * (When the AI knew)
                </label>
                <Input
                  id="query-knowledge-time"
                  value={queryKnowledgeTime}
                  onChange={(e) => setQueryKnowledgeTime(e.target.value)}
                  placeholder="e.g. 2026-12-02T12:00:00Z"
                  className="font-mono"
                />
              </div>
            </div>

            <div className="grid gap-3 md:grid-cols-2">
              <div className="space-y-1.5">
                <label
                  htmlFor="query-subject"
                  className="text-xs font-medium text-muted-foreground"
                >
                  Topic / System (optional — blank = all)
                </label>
                <Input
                  id="query-subject"
                  value={querySubject}
                  onChange={(e) => setQuerySubject(e.target.value)}
                  placeholder="e.g. AuthService"
                />
              </div>
              <div className="space-y-1.5">
                <label
                  htmlFor="query-predicate"
                  className="text-xs font-medium text-muted-foreground"
                >
                  Property / Rule (optional)
                </label>
                <Input
                  id="query-predicate"
                  value={queryPredicate}
                  onChange={(e) => setQueryPredicate(e.target.value)}
                  placeholder="e.g. auth_mode"
                />
              </div>
            </div>

            {/* Optional context_filter */}
            <div className="space-y-2 border-t border-border pt-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-medium text-muted-foreground">
                  Scope Filter (optional)
                </span>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() =>
                    setContextFilterRows((p) => [
                      ...p,
                      { id: makeRowId(), key: "", valuesText: "" },
                    ])
                  }
                >
                  <Plus className="h-3.5 w-3.5" />
                  Add Scope Filter
                </Button>
              </div>
              {contextFilterRows.map((row) => (
                <div key={row.id} className="grid gap-2 sm:grid-cols-12">
                  <Input
                    className="sm:col-span-4 font-mono"
                    placeholder="Key (e.g. env)"
                    value={row.key}
                    onChange={(e) =>
                      setContextFilterRows((p) =>
                        p.map((item) =>
                          item.id === row.id
                            ? { ...item, key: e.target.value }
                            : item,
                        ),
                      )
                    }
                  />
                  <Input
                    className="sm:col-span-7 font-mono"
                    placeholder="Comma-separated values (e.g. prod)"
                    value={row.valuesText}
                    onChange={(e) =>
                      setContextFilterRows((p) =>
                        p.map((item) =>
                          item.id === row.id
                            ? { ...item, valuesText: e.target.value }
                            : item,
                        ),
                      )
                    }
                  />
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label="Remove context filter"
                    onClick={() =>
                      setContextFilterRows((p) =>
                        p.filter((item) => item.id !== row.id),
                      )
                    }
                  >
                    <Trash2 className="h-4 w-4 text-muted-foreground" />
                  </Button>
                </div>
              ))}
            </div>

            {queryValidationErrors.length > 0 && (
              <StateBanner
                tone="warning"
                title="Fix temporal query coordinates"
                description={queryValidationErrors.join(" • ")}
              />
            )}

            <div className="flex justify-end">
              <Button type="submit" disabled={queryLoading}>
                {queryLoading ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Search className="h-4 w-4" />
                )}
                Run Time-Travel Search
              </Button>
            </div>
          </form>

          {queryError && (
            <StateBanner
              tone={queryError.status === null ? "offline" : "error"}
              title={
                queryError.status === null
                  ? "Backend Offline"
                  : `Search Failed (${queryError.code})`
              }
              description={queryError.message}
            />
          )}

          {queryResult && (
            <div className="space-y-4 rounded-lg border border-border bg-background/60 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
                <div className="flex flex-wrap gap-2">
                  <Badge variant="default" className="font-mono">
                    World Time: {formatUtcTimestamp(queryResult.world_time)}
                  </Badge>
                  <Badge variant="quarantined" className="font-mono">
                    Knowledge Time:{" "}
                    {formatUtcTimestamp(queryResult.knowledge_time)}
                  </Badge>
                </div>
                <Badge variant="outline" className="font-mono">
                  {queryResult.memories.length} match(es)
                </Badge>
              </div>

              {queryResult.memories.length === 0 ? (
                <StateBanner
                  tone="info"
                  title="Nothing matched those dates"
                  description="No stored fact was active at both the World Time and Knowledge Time you picked."
                />
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Topic / Property</TableHead>
                      <TableHead>Believed Value</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead>Scope</TableHead>
                      <TableHead>Time Ranges</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {queryResult.memories.map((mem) => (
                      <TableRow key={mem.memory_id}>
                        <TableCell className="text-xs">
                          <div className="font-medium text-foreground">
                            {mem.subject}
                          </div>
                          <div className="font-mono text-primary">
                            {mem.predicate}
                          </div>
                        </TableCell>
                        <TableCell className="font-mono text-sm font-semibold text-foreground">
                          {mem.object_value}
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-col gap-1 items-start">
                            <MemoryStatusBadge status={mem.status} />
                            <IntegrityBadge state={mem.integrity_state} />
                          </div>
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-wrap gap-1">
                            <Badge variant="outline" className="font-mono text-[10px]">
                              {mem.scope_mode}
                            </Badge>
                            {formatContextEntries(mem.context_json).map((c) => (
                              <Badge
                                key={c}
                                variant="secondary"
                                className="font-mono text-[10px]"
                              >
                                {c}
                              </Badge>
                            ))}
                          </div>
                        </TableCell>
                        <TableCell className="font-mono text-[11px] text-muted-foreground space-y-1">
                          <div>
                            W: [{formatUtcTimestamp(mem.valid_from)},{" "}
                            {formatUtcTimestamp(mem.valid_to)})
                          </div>
                          <div>
                            K: [{formatUtcTimestamp(mem.tx_from)},{" "}
                            {formatUtcTimestamp(mem.tx_to)})
                          </div>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}

              {queryResult.knowledge_lag_diffs.length > 0 && (
                <div className="space-y-2 border-t border-border pt-3">
                  <p className="text-xs font-semibold text-foreground">
                    Knowledge Lag Diffs (Believed Then vs. Known Now)
                  </p>
                  <div className="space-y-2">
                    {queryResult.knowledge_lag_diffs.map((diff) => (
                      <div
                        key={diff.lineage_id}
                        className="rounded-md border border-amber-500/30 bg-amber-500/10 p-3 text-xs space-y-1"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 font-mono">
                          <span className="font-semibold text-foreground">
                            {diff.subject}.{diff.predicate}
                          </span>
                          <span>
                            then:{" "}
                            <strong className="text-amber-300">
                              {diff.believed_then_value ?? "None"}
                            </strong>{" "}
                            → now:{" "}
                            <strong className="text-emerald-300">
                              {diff.known_now_value ?? "None"}
                            </strong>
                          </span>
                        </div>
                        <p className="text-muted-foreground">
                          {diff.explanation}
                        </p>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <CollapsibleJson
                label="Raw Bitemporal Query Response JSON"
                data={queryResult}
              />
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
