import { useState } from "react";
import {
  CheckCircle2,
  ChevronDown,
  FlaskConical,
  Loader2,
  RotateCcw,
  Send,
} from "lucide-react";
import { useOutletContext } from "react-router-dom";

import { normalizeApiError, type ApiError } from "@/api/client";
import {
  extractClaims,
  ingestClaim,
  simulateClaimImpact,
} from "@/api/endpoints";
import type { EvidenceType, IngestResponse } from "@/api/types";
import type { AppShellOutletContext } from "@/components/layout/AppShell";
import { StructuredClaimEditor } from "@/components/claims/StructuredClaimEditor";
import { TriageResultPanel } from "@/components/claims/TriageResultPanel";
import { StateBanner } from "@/components/shared/StateBanner";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import {
  INITIAL_EDITOR_STATE,
  contextMapToRows,
  makeRowId,
  validateAndBuildIngestRequest,
  type EditorFormState,
} from "@/lib/claimForm";

const FRIENDLY_SOURCES: {
  value: string;
  label: string;
  evidenceType: EvidenceType;
}[] = [
  {
    value: "senior_engineer",
    label: "Senior engineer (trust 84%)",
    evidenceType: "DIRECT_ASSERTION",
  },
  {
    value: "telemetry_log",
    label: "System telemetry log (trust 90%)",
    evidenceType: "DIRECT_LOG",
  },
  {
    value: "security_audit",
    label: "Security audit report (trust 95%)",
    evidenceType: "SIGNED_SPEC",
  },
  {
    value: "official_rfc",
    label: "Official engineering spec (trust 92%)",
    evidenceType: "SIGNED_SPEC",
  },
  {
    value: "oncall_alert",
    label: "On-call monitoring alert (trust 78%)",
    evidenceType: "DIRECT_LOG",
  },
  {
    value: "chat_slack",
    label: "Slack / informal chat rumor (trust 35%)",
    evidenceType: "HEARSAY_RUMOR",
  },
];

function localFallbackParse(
  rawText: string,
  envSelection: string,
  sourceName: string,
  evidenceType: EvidenceType,
): EditorFormState {
  const cleaned = rawText.trim();
  const isPython = /python|runtime|version/i.test(cleaned);
  const versionMatch = cleaned.match(/\b(\d+\.\d+(?:\.\d+)?)\b/);
  const subjectMatch = cleaned.match(/\b(server[_\s-]?a|srv-a|billing[_\s-]?service|authservice|api[_\s-]?gateway)\b/i);

  const detectedEnv =
    envSelection !== "UNSPECIFIED"
      ? envSelection
      : /\bstaging\b|\bstg\b/i.test(cleaned)
        ? "staging"
        : /\bprod\b|\bproduction\b/i.test(cleaned)
          ? "prod"
          : /\bdev\b|\bdevelopment\b/i.test(cleaned)
            ? "dev"
            : "";

  const subject = subjectMatch
    ? subjectMatch[1]
    : cleaned.split(/\s+/).slice(0, 2).join("_").replace(/[^a-zA-Z0-9_-]/g, "") ||
      "note_subject";
  const predicate = isPython ? "runtime" : "fact_value";
  const objectValue = versionMatch
    ? versionMatch[1]
    : cleaned.split(/\s+/).slice(-1)[0].replace(/[.,;!?]+$/, "") || cleaned;

  return {
    ...INITIAL_EDITOR_STATE,
    subject,
    predicate,
    object_value: objectValue,
    raw_statement: cleaned,
    scope_mode: detectedEnv ? "EXPLICIT" : "UNSPECIFIED",
    contextRows: detectedEnv
      ? [{ id: makeRowId(), key: "env", valuesText: detectedEnv }]
      : [],
    source_name: sourceName,
    evidence_type: evidenceType,
    origin_ref: `web-${Date.now().toString(36)}`,
    evidence_raw_text: cleaned,
  };
}

export function ClaimWorkspacePage() {
  const { refreshHealth } = useOutletContext<AppShellOutletContext>();
  const [noteText, setNoteText] = useState("");
  const [sourceName, setSourceName] = useState("senior_engineer");
  const [envChoice, setEnvChoice] = useState("prod");
  const [showManualFields, setShowManualFields] = useState(false);

  const [form, setForm] = useState<EditorFormState>({
    ...INITIAL_EDITOR_STATE,
    source_name: "senior_engineer",
    evidence_type: "DIRECT_ASSERTION",
    origin_ref: "manual-check",
  });
  const [validationErrors, setValidationErrors] = useState<string[]>([]);
  const [submittingMode, setSubmittingMode] = useState<
    "checking" | "saving" | null
  >(null);
  const [submitError, setSubmitError] = useState<ApiError | null>(null);
  const [previewInfo, setPreviewInfo] = useState<string | null>(null);
  const [triageResult, setTriageResult] = useState<{
    mode: "simulation" | "ingest";
    data: IngestResponse;
  } | null>(null);

  const selectedSourceMeta =
    FRIENDLY_SOURCES.find((s) => s.value === sourceName) ?? FRIENDLY_SOURCES[0];

  const handleSourceChange = (nextSource: string) => {
    setSourceName(nextSource);
    const meta = FRIENDLY_SOURCES.find((s) => s.value === nextSource);
    setForm((prev) => ({
      ...prev,
      source_name: nextSource,
      evidence_type: meta?.evidenceType ?? prev.evidence_type,
    }));
  };

  const handleCheckIt = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setSubmitError(null);
    setPreviewInfo(null);
    setValidationErrors([]);

    let workingForm = { ...form };
    const hasManualStructured =
      showManualFields &&
      workingForm.subject.trim() &&
      workingForm.predicate.trim() &&
      workingForm.object_value.trim();

    if (!hasManualStructured) {
      if (!noteText.trim()) {
        setValidationErrors([
          "Paste a note, message, or log line above — or expand Edit fields manually.",
        ]);
        return;
      }

      setSubmittingMode("checking");
      try {
        // Optional AI read-only extraction; falls back cleanly to deterministic parser if offline/unconfigured
        const extracted = await extractClaims({
          raw_text: noteText.trim(),
          source_hint: sourceName,
          context_hint:
            envChoice !== "UNSPECIFIED" ? { env: [envChoice] } : null,
        });
        const cand = extracted.candidates[0];
        if (cand) {
          const c = cand.claim;
          workingForm = {
            ...INITIAL_EDITOR_STATE,
            subject: c.subject,
            predicate: c.predicate,
            object_value: c.object_value,
            raw_statement: c.raw_statement,
            scope_mode:
              envChoice !== "UNSPECIFIED" ? "EXPLICIT" : c.scope_mode,
            contextRows:
              envChoice !== "UNSPECIFIED"
                ? [{ id: makeRowId(), key: "env", valuesText: envChoice }]
                : contextMapToRows(c.context),
            valid_from: c.valid_from ?? "",
            valid_to: c.valid_to ?? "",
            criticality: c.criticality,
            source_name: sourceName,
            evidence_type: selectedSourceMeta.evidenceType,
            origin_ref: `web-${Date.now().toString(36)}`,
            evidence_raw_text: cand.evidence_span || c.raw_statement,
          };
        } else {
          workingForm = localFallbackParse(
            noteText,
            envChoice,
            sourceName,
            selectedSourceMeta.evidenceType,
          );
        }
      } catch {
        workingForm = localFallbackParse(
          noteText,
          envChoice,
          sourceName,
          selectedSourceMeta.evidenceType,
        );
        setPreviewInfo(
          "Parsed locally without AI key. Expand Edit fields manually if you want to adjust fields before saving.",
        );
      }
      setForm(workingForm);
    }

    const { payload, errors } = validateAndBuildIngestRequest(workingForm, true);
    setValidationErrors(errors);
    if (!payload) {
      setSubmittingMode(null);
      return;
    }

    setSubmittingMode("checking");
    try {
      const response = await simulateClaimImpact(payload);
      setTriageResult({ mode: "simulation", data: response });
    } catch (err) {
      setSubmitError(normalizeApiError(err));
    } finally {
      setSubmittingMode(null);
    }
  };

  const handleSaveIt = async () => {
    setSubmitError(null);
    const { payload, errors } = validateAndBuildIngestRequest(form, false);
    setValidationErrors(errors);
    if (!payload) return;

    setSubmittingMode("saving");
    try {
      const response = await ingestClaim(payload);
      setTriageResult({ mode: "ingest", data: response });
      await refreshHealth();
    } catch (err) {
      setSubmitError(normalizeApiError(err));
    } finally {
      setSubmittingMode(null);
    }
  };

  const handleReset = () => {
    setNoteText("");
    setValidationErrors([]);
    setSubmitError(null);
    setPreviewInfo(null);
    setTriageResult(null);
    setForm({
      ...INITIAL_EDITOR_STATE,
      source_name: sourceName,
      evidence_type: selectedSourceMeta.evidenceType,
      origin_ref: `web-${Date.now().toString(36)}`,
    });
  };

  return (
    <div className="mx-auto max-w-[1100px] space-y-6 py-2">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-3xl font-bold tracking-tight text-foreground">
            Add Information
          </h1>
          <p className="mt-1 text-base text-muted-foreground">
            Paste a message or log line, check what MemoraX will decide safely
            first, then choose whether to save it.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={handleReset}>
          <RotateCcw className="h-4 w-4" />
          Clear
        </Button>
      </div>

      {/* Simple Primary Input Card */}
      <Card className="rounded-xl border border-border bg-surface">
        <CardHeader>
          <CardTitle className="text-lg">Check a new note or claim</CardTitle>
          <CardDescription>
            Always previews first — nothing is saved until you click Save it.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <form onSubmit={(e) => void handleCheckIt(e)} className="space-y-4">
            <div className="space-y-1.5">
              <label
                htmlFor="add-note-textarea"
                className="text-sm font-medium text-foreground"
              >
                Paste a note, message or log line
              </label>
              <Textarea
                id="add-note-textarea"
                value={noteText}
                onChange={(e) => setNoteText(e.target.value)}
                rows={4}
                placeholder='Example: "Server A migrated to Python 3.12 in production" or "Staging Server A runs 3.11"'
                className="text-base"
              />
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label
                  htmlFor="add-source-select"
                  className="text-sm font-medium text-foreground"
                >
                  Who reported this?
                </label>
                <Select
                  id="add-source-select"
                  value={sourceName}
                  onChange={(e) => handleSourceChange(e.target.value)}
                >
                  {FRIENDLY_SOURCES.map((src) => (
                    <option key={src.value} value={src.value}>
                      {src.label}
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1.5">
                <label
                  htmlFor="add-env-select"
                  className="text-sm font-medium text-foreground"
                >
                  Environment
                </label>
                <Select
                  id="add-env-select"
                  value={envChoice}
                  onChange={(e) => setEnvChoice(e.target.value)}
                >
                  <option value="prod">Production (prod)</option>
                  <option value="staging">Staging (staging)</option>
                  <option value="dev">Development (dev)</option>
                  <option value="UNSPECIFIED">
                    Not specified (triggers ambiguity check)
                  </option>
                </Select>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
              <div className="flex flex-wrap gap-2 text-xs text-muted-foreground">
                <span>Try:</span>
                <button
                  type="button"
                  onClick={() => {
                    setNoteText("Server A migrated to Python 3.12 in prod.");
                    handleSourceChange("telemetry_log");
                    setEnvChoice("prod");
                  }}
                  className="rounded-md border border-border bg-background/60 px-2.5 py-1 hover:text-foreground"
                >
                  Verified telemetry update
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setNoteText("Server A is still on Python 3.10.");
                    handleSourceChange("chat_slack");
                    setEnvChoice("prod");
                  }}
                  className="rounded-md border border-border bg-background/60 px-2.5 py-1 hover:text-foreground"
                >
                  Low-trust Slack rumor
                </button>
              </div>

              <Button
                type="submit"
                size="lg"
                disabled={submittingMode !== null}
              >
                {submittingMode === "checking" ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <FlaskConical className="h-4 w-4" />
                )}
                Check it
              </Button>
            </div>
          </form>

          {/* Collapsible Structured Fields Editor */}
          <div className="border-t border-border pt-3">
            <button
              type="button"
              onClick={() => setShowManualFields((prev) => !prev)}
              aria-expanded={showManualFields}
              className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground hover:text-foreground"
            >
              <ChevronDown
                className={`h-3.5 w-3.5 transition-transform ${showManualFields ? "rotate-180" : ""}`}
              />
              Edit fields manually
            </button>

            {showManualFields && (
              <div className="mt-4">
                <StructuredClaimEditor
                  form={form}
                  setForm={setForm}
                  validationErrors={validationErrors}
                  idPrefix="claims"
                  footer={
                    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3">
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
                        <span>Confirm high-impact save</span>
                      </label>
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={submittingMode !== null}
                        onClick={() => void handleCheckIt()}
                      >
                        Check structured fields
                      </Button>
                    </div>
                  }
                />
              </div>
            )}
          </div>
        </CardContent>
      </Card>

      {validationErrors.length > 0 && (
        <StateBanner
          tone="warning"
          title="Check input fields"
          description={validationErrors.join(" ")}
        />
      )}

      {previewInfo && (
        <StateBanner tone="info" title="Parsed locally" description={previewInfo} />
      )}

      {submitError && (
        <StateBanner
          tone={submitError.status === null ? "offline" : "error"}
          title={
            submitError.status === null
              ? "Backend Offline"
              : `Check Failed (${submitError.code})`
          }
          description={submitError.message}
        />
      )}

      {/* Dry-Run Preview Result + Primary "Save it" Button */}
      {triageResult && (
        <div className="space-y-4">
          <TriageResultPanel
            result={triageResult.data}
            mode={triageResult.mode}
            onEnableHighImpactConfirm={() =>
              setForm((p) => ({ ...p, confirm_high_impact: true }))
            }
          />

          {!triageResult.data.committed && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-primary/35 bg-primary/10 px-5 py-4">
              <div className="flex items-center gap-2 text-sm text-foreground">
                <CheckCircle2 className="h-4 w-4 text-primary shrink-0" />
                <span>
                  Preview ready ({form.subject}.{form.predicate} ={" "}
                  <strong>{form.object_value}</strong>). Save it to commit this
                  outcome to MemoraX.
                </span>
              </div>
              <Button
                type="button"
                size="lg"
                disabled={submittingMode !== null}
                onClick={() => void handleSaveIt()}
              >
                {submittingMode === "saving" ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Send className="h-4 w-4" />
                )}
                Save it
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
