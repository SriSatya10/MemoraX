import { useCallback, useEffect, useMemo, useState } from "react";
import { FlaskConical, Loader2, RotateCcw, ShieldCheck } from "lucide-react";

import { normalizeApiError, type ApiError } from "@/api/client";
import {
  getMemoryDependencies,
  listMemories,
  simulateClaimImpact,
} from "@/api/endpoints";
import type {
  IngestResponse,
  MemoryDependenciesResponse,
  MemoryRecord,
} from "@/api/types";
import { StructuredClaimEditor } from "@/components/claims/StructuredClaimEditor";
import { TriageResultPanel } from "@/components/claims/TriageResultPanel";
import { ImpactDependencyGraph } from "@/components/impact/ImpactDependencyGraph";
import { StateBanner } from "@/components/shared/StateBanner";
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
  contextMapToRows,
  INITIAL_EDITOR_STATE,
  validateAndBuildIngestRequest,
  type EditorFormState,
} from "@/lib/claimForm";

export function ImpactSimulatorPage() {
  const [form, setForm] = useState<EditorFormState>(INITIAL_EDITOR_STATE);
  const [validationErrors, setValidationErrors] = useState<string[]>([]);

  const [existingMemories, setExistingMemories] = useState<MemoryRecord[]>([]);
  const [loadingMemories, setLoadingMemories] = useState(true);
  const [memoriesError, setMemoriesError] = useState<ApiError | null>(null);
  const [selectedPrefillId, setSelectedPrefillId] = useState("");

  const [simulating, setSimulating] = useState(false);
  const [simError, setSimError] = useState<ApiError | null>(null);
  const [simResult, setSimResult] = useState<IngestResponse | null>(null);
  const [dependencyDetails, setDependencyDetails] = useState<
    Record<string, MemoryDependenciesResponse>
  >({});

  const loadExistingMemories = useCallback(async () => {
    setLoadingMemories(true);
    setMemoriesError(null);
    try {
      const records = await listMemories({
        status: "ACTIVE",
        open_tx_only: true,
      });
      setExistingMemories(records);
    } catch (err) {
      setMemoriesError(normalizeApiError(err));
      setExistingMemories([]);
    } finally {
      setLoadingMemories(false);
    }
  }, []);

  useEffect(() => {
    void loadExistingMemories();
  }, [loadExistingMemories]);

  const uniqueLineageOptions = useMemo(() => {
    const seen = new Map<string, MemoryRecord>();
    for (const m of existingMemories) {
      if (!seen.has(m.lineage_id)) {
        seen.set(m.lineage_id, m);
      }
    }
    return Array.from(seen.values());
  }, [existingMemories]);

  const handlePrefillFromMemory = (lineageId: string) => {
    setSelectedPrefillId(lineageId);
    const match = uniqueLineageOptions.find((m) => m.lineage_id === lineageId);
    if (!match) {
      return;
    }
    setForm((prev) => ({
      ...prev,
      subject: match.subject,
      predicate: match.predicate,
      object_value: match.object_value,
      raw_statement: match.raw_statement,
      scope_mode: match.scope_mode,
      contextRows: contextMapToRows(match.context_json),
      criticality: match.criticality,
      valid_from: "",
      valid_to: "",
      observed_at: "",
    }));
    setValidationErrors([]);
    setSimError(null);
  };

  const fetchDependencyTopology = async (
    result: IngestResponse,
  ): Promise<Record<string, MemoryDependenciesResponse>> => {
    const lineageIdsToFetch = new Set<string>();
    if (result.lineage_id) {
      lineageIdsToFetch.add(result.lineage_id);
    }
    for (const node of result.impact_report.impacted_memories) {
      lineageIdsToFetch.add(node.lineage_id);
    }

    const entries = await Promise.allSettled(
      Array.from(lineageIdsToFetch).map(async (id) => {
        const res = await getMemoryDependencies(id);
        return [id, res] as const;
      }),
    );

    const map: Record<string, MemoryDependenciesResponse> = {};
    for (const entry of entries) {
      if (entry.status === "fulfilled") {
        const [id, data] = entry.value;
        map[id] = data;
      }
    }
    return map;
  };

  const handleSimulate = async () => {
    setSimError(null);
    const { payload, errors } = validateAndBuildIngestRequest(form, true);
    setValidationErrors(errors);
    if (!payload) {
      return;
    }

    setSimulating(true);
    try {
      const response = await simulateClaimImpact(payload);
      const topology = await fetchDependencyTopology(response);
      setDependencyDetails(topology);
      setSimResult(response);
    } catch (err) {
      setSimError(normalizeApiError(err));
      setSimResult(null);
      setDependencyDetails({});
    } finally {
      setSimulating(false);
    }
  };

  const handleReset = () => {
    setForm(INITIAL_EDITOR_STATE);
    setSelectedPrefillId("");
    setValidationErrors([]);
    setSimError(null);
    setSimResult(null);
    setDependencyDetails({});
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 border-b border-border pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold tracking-tight text-foreground">
            Impact Simulator
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Run read-only pre-commit triage and visualize downstream blast
            radius before mutating memory slices. This workspace never commits
            changes.
          </p>
        </div>
        <Badge variant="outline" className="w-fit font-mono">
          POST /claims/simulate (Read-Only)
        </Badge>
      </div>

      {/* Optional Prefill from stored ACTIVE memories */}
      <Card>
        <CardHeader className="pb-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>Target Selection &amp; Proposed Change</CardTitle>
              <CardDescription>
                Optionally populate structural fields from an active memory in{" "}
                <code className="font-mono text-xs">GET /memories</code>, or
                author a proposed claim from scratch.
              </CardDescription>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={handleReset}
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset Simulator
            </Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-5">
          <div className="rounded-md border border-border bg-background/50 p-3.5 space-y-2">
            <label
              htmlFor="impact-prefill-select"
              className="text-xs font-medium text-foreground"
            >
              Prefill Identity &amp; Context from Active Memory (Optional)
            </label>
            {memoriesError ? (
              <StateBanner
                tone={memoriesError.status === null ? "offline" : "error"}
                title="Could not fetch existing memories for prefill"
                description={`${memoriesError.message}. You can still compose a simulation request manually below.`}
              />
            ) : (
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                <Select
                  id="impact-prefill-select"
                  disabled={loadingMemories || uniqueLineageOptions.length === 0}
                  value={selectedPrefillId}
                  onChange={(e) => handlePrefillFromMemory(e.target.value)}
                >
                  <option value="">
                    {loadingMemories
                      ? "Loading active memories…"
                      : uniqueLineageOptions.length === 0
                        ? "No active open-tx memories available"
                        : "Select an existing active memory lineage to modify…"}
                  </option>
                  {uniqueLineageOptions.map((mem) => (
                    <option key={mem.lineage_id} value={mem.lineage_id}>
                      {mem.subject}.{mem.predicate} = {mem.object_value} (
                      {mem.scope_mode})
                    </option>
                  ))}
                </Select>
                <p className="text-[11px] text-muted-foreground shrink-0">
                  Timestamps remain blank until explicitly entered.
                </p>
              </div>
            )}
          </div>

          <StructuredClaimEditor
            form={form}
            setForm={setForm}
            validationErrors={validationErrors}
            idPrefix="impact"
            footer={
              <div className="flex flex-col gap-3 border-t border-border pt-4 sm:flex-row sm:items-center sm:justify-between">
                <span className="flex items-center gap-2 text-xs text-muted-foreground">
                  <ShieldCheck className="h-4 w-4 text-primary shrink-0" />
                  Guaranteed read-only preview — commits are disabled on this
                  screen.
                </span>
                <Button
                  type="button"
                  variant="default"
                  disabled={simulating}
                  onClick={() => void handleSimulate()}
                >
                  {simulating ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <FlaskConical className="h-4 w-4" />
                  )}
                  Run Impact Simulation
                </Button>
              </div>
            }
          />
        </CardContent>
      </Card>

      {simError && (
        <StateBanner
          tone={simError.status === null ? "offline" : "error"}
          title={
            simError.status === null
              ? "Backend API Unreachable"
              : `Simulation Failed (${simError.code})`
          }
          description={simError.message}
        />
      )}

      {simResult && (
        <div className="space-y-6">
          <ImpactDependencyGraph
            result={simResult}
            dependencyDetails={dependencyDetails}
          />
          <TriageResultPanel result={simResult} mode="simulation" />
        </div>
      )}
    </div>
  );
}
