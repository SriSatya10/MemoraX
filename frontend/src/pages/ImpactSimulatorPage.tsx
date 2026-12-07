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
import { useViewMode } from "@/components/layout/ViewModeContext";
import { MoreOptionsToggle, SkeletonRows } from "@/components/shared/PageHelpers";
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
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import {
  contextMapToRows,
  INITIAL_EDITOR_STATE,
  validateAndBuildIngestRequest,
  type EditorFormState,
} from "@/lib/claimForm";

export function ImpactSimulatorPage() {
  const { isSimple } = useViewMode();
  const [showMore, setShowMore] = useState(false);
  const simpleView = isSimple && !showMore;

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
    const effectiveForm: EditorFormState = simpleView
      ? {
          ...form,
          source_name: form.source_name.trim() || "official_rfc",
          evidence_type: form.source_name.trim()
            ? form.evidence_type
            : "SIGNED_SPEC",
          origin_ref: form.origin_ref.trim() || "impact-preview",
          evidence_raw_text:
            form.evidence_raw_text.trim() ||
            form.raw_statement.trim() ||
            `${form.subject} ${form.predicate} = ${form.object_value}`.trim(),
        }
      : form;
    const { payload, errors } = validateAndBuildIngestRequest(
      effectiveForm,
      true,
    );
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
          <h1 className="text-2xl font-bold tracking-tight text-foreground">
            What Will Break?
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Test a proposed change before saving to see which connected systems
            and facts depend on it.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {isSimple && (
            <MoreOptionsToggle
              open={showMore}
              onToggle={() => setShowMore((p) => !p)}
            />
          )}
          <Badge variant="outline" className="w-fit font-mono">
            Preview Only
          </Badge>
        </div>
      </div>

      {/* Optional Prefill from stored ACTIVE memories */}
      <Card>
        <CardHeader className="pb-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>Choose a Fact &amp; Test a Change</CardTitle>
              <CardDescription>
                Pick an existing fact to prefill the form, or type a new one below.
              </CardDescription>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={handleReset}
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Clear
            </Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-5">
          <div className="rounded-md border border-border bg-background/50 p-3.5 space-y-2">
            <label
              htmlFor="impact-prefill-select"
              className="text-xs font-medium text-foreground"
            >
              Start from an Existing Fact (Optional)
            </label>
            {loadingMemories ? (
              <SkeletonRows rows={2} />
            ) : memoriesError ? (
              <StateBanner
                tone={memoriesError.status === null ? "offline" : "error"}
                title="Could not load existing facts"
                description={`${memoriesError.message}. You can still type a test change below.`}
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
                      ? "Loading facts…"
                      : uniqueLineageOptions.length === 0
                        ? "No active facts available"
                        : "Pick an existing fact to test…"}
                  </option>
                  {uniqueLineageOptions.map((mem) => (
                    <option key={mem.lineage_id} value={mem.lineage_id}>
                      {mem.subject}.{mem.predicate} = {mem.object_value} (
                      {mem.scope_mode})
                    </option>
                  ))}
                </Select>
                <p className="text-[11px] text-muted-foreground shrink-0">
                  Timestamps stay blank unless you enter them.
                </p>
              </div>
            )}
          </div>

          {!simpleView && (
            <StructuredClaimEditor
            form={form}
            setForm={setForm}
            validationErrors={validationErrors}
            idPrefix="impact"
            footer={
              <div className="flex flex-col gap-3 border-t border-border pt-4 sm:flex-row sm:items-center sm:justify-between">
                <span className="flex items-center gap-2 text-xs text-muted-foreground">
                  <ShieldCheck className="h-4 w-4 text-primary shrink-0" />
                  Preview only — nothing is saved on this page.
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
                  Run Preview
                </Button>
              </div>
            }
          />
          )}

          {simpleView && (
            <div className="space-y-4">
              {selectedPrefillId && (
                <div className="space-y-1.5">
                  <label
                    htmlFor="simple-test-value"
                    className="text-xs font-medium text-foreground"
                  >
                    New Value to Test *
                  </label>
                  <Input
                    id="simple-test-value"
                    value={form.object_value}
                    onChange={(e) =>
                      setForm((p) => ({
                        ...p,
                        object_value: e.target.value,
                        raw_statement: `${p.subject} ${p.predicate} is ${e.target.value}`,
                      }))
                    }
                    placeholder="Enter a different value to test impact (e.g. 3.13)"
                  />
                </div>
              )}
              {validationErrors.length > 0 && (
                <StateBanner
                  tone="warning"
                  title="Pick a fact first"
                  description="Choose an existing fact above (or click More options to enter a custom one)."
                />
              )}
              <div className="flex justify-end">
                <Button
                  type="button"
                  disabled={simulating}
                  onClick={() => void handleSimulate()}
                >
                  {simulating ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <FlaskConical className="h-4 w-4" />
                  )}
                  Check Impact
                </Button>
              </div>
            </div>
          )}
        </CardContent>
      </Card>

      {simError && (
        <StateBanner
          tone={simError.status === null ? "offline" : "error"}
          title={
            simError.status === null
              ? "Backend Offline"
              : `Preview Failed (${simError.code})`
          }
          description={simError.message}
        />
      )}

      {simResult && (
        <div className="space-y-6">
          <ImpactDependencyGraph
            result={simResult}
            dependencyDetails={dependencyDetails}
            knownMemories={existingMemories}
          />
          <TriageResultPanel result={simResult} mode="simulation" />
        </div>
      )}
    </div>
  );
}
