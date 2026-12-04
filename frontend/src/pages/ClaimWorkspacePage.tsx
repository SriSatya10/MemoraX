import { useState } from "react";
import {
  AlertTriangle,
  ArrowDownToLine,
  CheckCircle2,
  FlaskConical,
  Loader2,
  RotateCcw,
  Send,
  Sparkles,
} from "lucide-react";

import { normalizeApiError, type ApiError } from "@/api/client";
import {
  extractClaims,
  ingestClaim,
  simulateClaimImpact,
} from "@/api/endpoints";
import type {
  ClaimExtractionResponse,
  ExtractedClaimCandidate,
  IngestResponse,
} from "@/api/types";
import { StructuredClaimEditor } from "@/components/claims/StructuredClaimEditor";
import { TriageResultPanel } from "@/components/claims/TriageResultPanel";
import { CollapsibleJson } from "@/components/shared/CollapsibleJson";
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
import { Textarea } from "@/components/ui/textarea";
import {
  contextMapToRows,
  INITIAL_EDITOR_STATE,
  isValidUtcIsoTimestamp,
  makeRowId,
  validateAndBuildIngestRequest,
  type EditorFormState,
} from "@/lib/claimForm";

export function ClaimWorkspacePage() {
  // Stage A: Extraction state
  const [extractText, setExtractText] = useState("");
  const [sourceHint, setSourceHint] = useState("");
  const [referenceTime, setReferenceTime] = useState("");
  const [extracting, setExtracting] = useState(false);
  const [extractionError, setExtractionError] = useState<ApiError | null>(null);
  const [extractionValidationError, setExtractionValidationError] = useState<
    string | null
  >(null);
  const [extractionResult, setExtractionResult] =
    useState<ClaimExtractionResponse | null>(null);

  // Stage B: Editor state
  const [form, setForm] = useState<EditorFormState>(INITIAL_EDITOR_STATE);
  const [loadedCandidateNotice, setLoadedCandidateNotice] = useState<
    string | null
  >(null);
  const [validationErrors, setValidationErrors] = useState<string[]>([]);

  // Stage C: Simulation & Ingest state
  const [submittingMode, setSubmittingMode] = useState<
    "simulation" | "ingest" | null
  >(null);
  const [submitError, setSubmitError] = useState<ApiError | null>(null);
  const [triageResult, setTriageResult] = useState<{
    mode: "simulation" | "ingest";
    data: IngestResponse;
  } | null>(null);

  const handleExtract = async (e: React.FormEvent) => {
    e.preventDefault();
    setExtractionError(null);
    setExtractionValidationError(null);

    if (!extractText.trim()) {
      setExtractionValidationError("Enter natural-language text to extract.");
      return;
    }

    if (referenceTime.trim() && !isValidUtcIsoTimestamp(referenceTime)) {
      setExtractionValidationError(
        "Reference time must be an ISO-8601 timestamp with explicit UTC timezone (e.g. 2026-12-01T12:00:00Z).",
      );
      return;
    }

    setExtracting(true);
    try {
      const response = await extractClaims({
        raw_text: extractText.trim(),
        source_hint: sourceHint.trim() || null,
        reference_time: referenceTime.trim() || null,
      });
      setExtractionResult(response);
    } catch (err) {
      setExtractionError(normalizeApiError(err));
      setExtractionResult(null);
    } finally {
      setExtracting(false);
    }
  };

  const handleLoadCandidate = (
    candidate: ExtractedClaimCandidate,
    index: number,
  ) => {
    const c = candidate.claim;
    setForm((prev) => ({
      ...prev,
      subject: c.subject,
      predicate: c.predicate,
      object_value: c.object_value,
      raw_statement: c.raw_statement,
      scope_mode: c.scope_mode,
      contextRows: contextMapToRows(c.context),
      valid_from: c.valid_from ?? "",
      valid_to: c.valid_to ?? "",
      criticality: c.criticality,
      dependsOnRows: c.depends_on.map((dep) => ({
        id: makeRowId(),
        subject: dep.subject,
        predicate: dep.predicate,
        relation_type: dep.relation_type,
      })),
      source_name:
        prev.source_name ||
        candidate.source_attribution ||
        sourceHint.trim() ||
        "",
      evidence_raw_text: candidate.evidence_span || c.raw_statement,
    }));
    setValidationErrors([]);
    setSubmitError(null);
    setTriageResult(null);
    setLoadedCandidateNotice(
      `Candidate #${index + 1} (${c.subject}.${c.predicate}) loaded into the Claim Editor for review. Nothing has been simulated or committed.`,
    );
  };

  const handleSimulate = async () => {
    setSubmitError(null);
    const { payload, errors } = validateAndBuildIngestRequest(form, true);
    setValidationErrors(errors);
    if (!payload) {
      return;
    }
    setSubmittingMode("simulation");
    try {
      const response = await simulateClaimImpact(payload);
      setTriageResult({ mode: "simulation", data: response });
    } catch (err) {
      setSubmitError(normalizeApiError(err));
    } finally {
      setSubmittingMode(null);
    }
  };

  const handleIngest = async () => {
    setSubmitError(null);
    const { payload, errors } = validateAndBuildIngestRequest(form, false);
    setValidationErrors(errors);
    if (!payload) {
      return;
    }
    setSubmittingMode("ingest");
    try {
      const response = await ingestClaim(payload);
      setTriageResult({ mode: "ingest", data: response });
    } catch (err) {
      setSubmitError(normalizeApiError(err));
    } finally {
      setSubmittingMode(null);
    }
  };

  const handleResetEditor = () => {
    setForm(INITIAL_EDITOR_STATE);
    setValidationErrors([]);
    setSubmitError(null);
    setTriageResult(null);
    setLoadedCandidateNotice(null);
  };

  return (
    <div className="space-y-6">
      <div className="border-b border-border pb-4">
        <h2 className="text-xl font-semibold tracking-tight text-foreground">
          Claim Workspace
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Three explicit stages: (A) optional AI claim extraction, (B) manual
          structured claim editing, and (C) read-only simulation before
          deterministic triage commit.
        </p>
      </div>

      {/* STAGE A: Claim Extraction */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-primary" />
                Stage A — Structured Claim Extraction (Read-Only)
              </CardTitle>
              <CardDescription>
                Extract candidate structured claims from source text. Extraction
                never commits, simulates, or evaluates ingestion trust.
              </CardDescription>
            </div>
            <Badge variant="outline" className="font-mono">
              POST /claims/extract
            </Badge>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          <form onSubmit={handleExtract} className="space-y-4">
            <div className="space-y-1.5">
              <label
                htmlFor="extract-raw-text"
                className="text-xs font-medium text-foreground"
              >
                Unstructured Source Text *
              </label>
              <Textarea
                id="extract-raw-text"
                value={extractText}
                onChange={(e) => setExtractText(e.target.value)}
                placeholder="Paste architecture notes, incident updates, or RFC statements to extract candidate claims…"
                rows={4}
              />
            </div>

            <div className="grid gap-3 md:grid-cols-2">
              <div className="space-y-1.5">
                <label
                  htmlFor="extract-source-hint"
                  className="text-xs font-medium text-muted-foreground"
                >
                  Source Hint (optional)
                </label>
                <Input
                  id="extract-source-hint"
                  value={sourceHint}
                  onChange={(e) => setSourceHint(e.target.value)}
                  placeholder="e.g. official_rfc or incident-postmortem"
                />
              </div>
              <div className="space-y-1.5">
                <label
                  htmlFor="extract-reference-time"
                  className="text-xs font-medium text-muted-foreground"
                >
                  Explicit Reference Time UTC (optional, resolves relative dates)
                </label>
                <Input
                  id="extract-reference-time"
                  value={referenceTime}
                  onChange={(e) => setReferenceTime(e.target.value)}
                  placeholder="e.g. 2026-12-01T12:00:00Z"
                  className="font-mono"
                />
              </div>
            </div>

            {extractionValidationError && (
              <StateBanner
                tone="warning"
                title="Extraction input invalid"
                description={extractionValidationError}
              />
            )}

            <div className="flex items-center justify-between gap-3">
              <p className="text-xs text-muted-foreground">
                Extraction requires backend Gemini configuration; manual editing
                below works independently.
              </p>
              <Button type="submit" variant="secondary" disabled={extracting}>
                {extracting ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Sparkles className="h-4 w-4" />
                )}
                Extract Candidates
              </Button>
            </div>
          </form>

          {extractionError && (
            <StateBanner
              tone={
                extractionError.status === null
                  ? "offline"
                  : extractionError.status === 503
                    ? "warning"
                    : "error"
              }
              title={
                extractionError.status === 503
                  ? "Gemini Extractor Unavailable (HTTP 503)"
                  : extractionError.status === null
                    ? "Backend API Unreachable"
                    : `Extraction Failed (${extractionError.code})`
              }
              description={
                extractionError.status === 503
                  ? `${extractionError.message}. Use the Manual Structured Claim Editor in Stage B below to compose and triage claims directly.`
                  : extractionError.message
              }
            />
          )}

          {extractionResult && (
            <div className="space-y-3 rounded-md border border-border bg-background/50 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <Badge variant="active" className="font-mono">
                    {extractionResult.candidates.length} candidate(s)
                  </Badge>
                  <Badge variant="outline" className="font-mono">
                    model: {extractionResult.model_used}
                  </Badge>
                  <Badge variant="secondary" className="font-mono">
                    committed: false
                  </Badge>
                </div>
                <span className="text-[11px] text-amber-300">
                  Extraction confidence reflects parsing certainty only — NOT
                  factual truth or source trust.
                </span>
              </div>

              {extractionResult.warnings.length > 0 && (
                <StateBanner
                  tone="warning"
                  title="Extraction Warnings"
                  description={extractionResult.warnings.join(" | ")}
                />
              )}

              {extractionResult.candidates.length === 0 ? (
                <StateBanner
                  tone="info"
                  title="No candidates extracted"
                  description="No structured claims were emitted from the provided text. Enter claim fields manually below."
                />
              ) : (
                <div className="space-y-3">
                  {extractionResult.candidates.map((cand, idx) => (
                    <div
                      key={`${cand.claim.subject}-${cand.claim.predicate}-${idx}`}
                      className="rounded-md border border-border bg-surface p-3.5 space-y-2 text-xs"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <p className="font-mono text-primary font-semibold">
                            {cand.claim.subject}.{cand.claim.predicate}
                          </p>
                          <p className="text-sm font-medium text-foreground">
                            {cand.claim.object_value}
                          </p>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge variant="outline" className="font-mono">
                            Extraction Certainty:{" "}
                            {(cand.extraction_confidence * 100).toFixed(0)}%
                          </Badge>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => handleLoadCandidate(cand, idx)}
                          >
                            <ArrowDownToLine className="h-3.5 w-3.5" />
                            Load into Editor
                          </Button>
                        </div>
                      </div>

                      <p className="text-muted-foreground">
                        <strong className="text-foreground">Evidence span:</strong>{" "}
                        &ldquo;{cand.evidence_span}&rdquo;
                      </p>

                      {cand.ambiguity_warnings.length > 0 && (
                        <div className="text-amber-300">
                          <strong>Ambiguity:</strong>{" "}
                          {cand.ambiguity_warnings.join("; ")}
                        </div>
                      )}
                      {cand.uncertainty_notes.length > 0 && (
                        <div className="text-muted-foreground">
                          <strong>Uncertainty notes:</strong>{" "}
                          {cand.uncertainty_notes.join("; ")}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}

              <CollapsibleJson
                label="Raw Extraction Response JSON"
                data={extractionResult}
              />
            </div>
          )}
        </CardContent>
      </Card>

      {/* STAGE B: Manual Structured Claim Editor */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>Stage B — Structured Claim &amp; Evidence Editor</CardTitle>
              <CardDescription>
                Author or refine the exact{" "}
                <code className="font-mono text-xs">IngestClaimRequest</code>{" "}
                payload. Missing timestamps and context attributes are left
                empty rather than invented.
              </CardDescription>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={handleResetEditor}
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset Form
            </Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {loadedCandidateNotice && (
            <StateBanner
              tone="info"
              title="Candidate Loaded for Human Review"
              description={loadedCandidateNotice}
            />
          )}

          <StructuredClaimEditor
            form={form}
            setForm={setForm}
            validationErrors={validationErrors}
            idPrefix="claims"
            footer={
              <div className="flex flex-col gap-4 border-t border-border pt-4 sm:flex-row sm:items-center sm:justify-between">
                <label className="flex items-center gap-2 text-xs text-foreground cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={form.confirm_high_impact}
                    onChange={(e) =>
                      setForm((p) => ({
                        ...p,
                        confirm_high_impact: e.target.checked,
                      }))
                    }
                    className="h-4 w-4 rounded border-border accent-sky-400"
                  />
                  <span>
                    Confirm high-impact commit (
                    <code className="font-mono">confirm_high_impact</code>)
                  </span>
                </label>

                <div className="flex flex-wrap items-center gap-3">
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={submittingMode !== null}
                    onClick={() => void handleSimulate()}
                  >
                    {submittingMode === "simulation" ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <FlaskConical className="h-4 w-4" />
                    )}
                    Simulate Impact (Dry Run)
                  </Button>

                  <Button
                    type="button"
                    variant="default"
                    disabled={submittingMode !== null}
                    onClick={() => void handleIngest()}
                  >
                    {submittingMode === "ingest" ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Send className="h-4 w-4" />
                    )}
                    Commit / Ingest Claim
                  </Button>
                </div>
              </div>
            }
          />
        </CardContent>
      </Card>

      {submitError && (
        <StateBanner
          tone={submitError.status === null ? "offline" : "error"}
          title={
            submitError.status === null
              ? "Cannot reach backend API"
              : `Request Failed (${submitError.code})`
          }
          description={submitError.message}
        />
      )}

      {triageResult && (
        <TriageResultPanel
          result={triageResult.data}
          mode={triageResult.mode}
          onEnableHighImpactConfirm={() =>
            setForm((p) => ({ ...p, confirm_high_impact: true }))
          }
        />
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground px-1">
        <span className="flex items-center gap-1.5">
          <CheckCircle2 className="h-3.5 w-3.5 text-primary" />
          Extraction and dry-run simulation never commit memory slices.
        </span>
        <span className="flex items-center gap-1.5">
          <AlertTriangle className="h-3.5 w-3.5 text-amber-400" />
          Commits occur only on explicit{" "}
          <code className="font-mono">POST /claims/ingest</code> execution.
        </span>
      </div>
    </div>
  );
}
