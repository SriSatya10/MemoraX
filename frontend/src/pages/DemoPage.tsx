import { useCallback, useEffect, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Clock,
  Pause,
  Play,
  RotateCcw,
  Search,
  Sparkles,
} from "lucide-react";
import { Link, useOutletContext } from "react-router-dom";

import { normalizeApiError, type ApiError } from "@/api/client";
import {
  resetDemoWorkspace,
  seedNovapayDemo,
  seedPythonDemo,
} from "@/api/endpoints";
import type {
  PythonDemoSeedResponse,
  PythonDemoStepResult,
} from "@/api/types";
import type { AppShellOutletContext } from "@/components/layout/AppShell";
import { CollapsibleJson } from "@/components/shared/CollapsibleJson";
import { GlossaryTerm } from "@/components/shared/GlossaryTerm";
import { StateBanner } from "@/components/shared/StateBanner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { DECISION_COLOR_CLASSES, explainDecision } from "@/lib/explain";
import { formatUtcTimestamp } from "@/lib/format";

const FRIENDLY_SOURCE_NAMES: Record<string, string> = {
  senior_engineer: "Senior engineer",
  official_rfc: "Official spec",
  telemetry_log: "Telemetry log",
  security_audit: "Security audit",
  oncall_alert: "On-call alert",
  chat_slack: "Slack chat",
};

function friendlySource(source: string): string {
  return FRIENDLY_SOURCE_NAMES[source] ?? source.replace(/_/g, " ");
}

function StepMiniTimeline({
  steps,
  currentStepNumber,
}: {
  steps: PythonDemoStepResult[];
  currentStepNumber: number;
}) {
  const versionSteps = steps.filter(
    (s) =>
      s.step_number <= currentStepNumber &&
      s.step_kind === "INGEST" &&
      s.predicate === "runtime" &&
      s.decision !== "REJECT",
  );
  if (versionSteps.length === 0) return null;

  return (
    <div className="rounded-xl border border-border bg-surface/60 px-4 py-3">
      <div className="mb-2 flex items-center gap-2 text-xs font-medium text-muted-foreground">
        <Clock className="h-3.5 w-3.5 text-primary" />
        <span>
          Runtime timeline versions (
          <GlossaryTerm term="bitemporal" label="two clocks" />)
        </span>
      </div>
      <div className="flex flex-wrap gap-2">
        {versionSteps.map((s, idx) => {
          const isCurrent = idx === versionSteps.length - 1;
          return (
            <div
              key={s.step_number}
              className={`flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs ${
                isCurrent
                  ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                  : "border-border bg-background/60 text-muted-foreground"
              }`}
            >
              <span className="font-semibold">{s.after_value ?? "—"}</span>
              <span>•</span>
              <span>
                {formatUtcTimestamp(s.valid_from)} →{" "}
                {s.valid_to ? formatUtcTimestamp(s.valid_to) : "now"}
              </span>
              <span className="rounded border border-current/30 px-1.5 py-0.5 text-[10px]">
                {s.context.env?.join(", ") || "prod"}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function DemoPage() {
  const { refreshHealth } = useOutletContext<AppShellOutletContext>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);
  const [fallbackNote, setFallbackNote] = useState<string | null>(null);
  const [data, setData] = useState<PythonDemoSeedResponse | null>(null);
  const [stepIndex, setStepIndex] = useState(0);
  const [autoPlay, setAutoPlay] = useState(false);
  const [showTechnical, setShowTechnical] = useState(false);

  const loadScenario = useCallback(async () => {
    setLoading(true);
    setError(null);
    setFallbackNote(null);
    try {
      const resp = await seedPythonDemo();
      setData(resp);
      setStepIndex(0);
      await refreshHealth();
    } catch (err) {
      const apiErr = normalizeApiError(err);
      try {
        await seedNovapayDemo({ max_step: 6 });
        setFallbackNote(
          "Loaded the fallback NovaPay scenario in memory because the Python walkthrough endpoint was unavailable.",
        );
        await refreshHealth();
      } catch {
        setError(apiErr);
      }
    } finally {
      setLoading(false);
    }
  }, [refreshHealth]);

  useEffect(() => {
    void loadScenario();
  }, [loadScenario]);

  const totalSteps = data?.steps.length ?? 0;

  useEffect(() => {
    if (!autoPlay || totalSteps === 0) return;
    if (stepIndex >= totalSteps - 1) {
      setAutoPlay(false);
      return;
    }
    const id = window.setTimeout(() => {
      setStepIndex((prev) => Math.min(totalSteps - 1, prev + 1));
    }, 3500);
    return () => window.clearTimeout(id);
  }, [autoPlay, stepIndex, totalSteps]);

  const handleReset = async () => {
    setAutoPlay(false);
    try {
      await resetDemoWorkspace();
    } catch {
      // Ignore if already clean
    }
    await loadScenario();
  };

  if (loading) {
    return (
      <div className="mx-auto max-w-[1100px] space-y-6 py-4">
        <div className="h-8 w-64 animate-pulse rounded bg-surface-elevated" />
        <div className="h-72 animate-pulse rounded-xl border border-border bg-surface" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="mx-auto max-w-[1100px] space-y-4 py-4">
        <h1 className="text-3xl font-bold tracking-tight text-foreground">
          Interactive 60-Second Demo
        </h1>
        <StateBanner
          tone="warning"
          title="Demo mode is not active on the backend"
          description={
            error.message ||
            "Start the backend with REPOSITORY_BACKEND=in_memory and DEMO_MODE_ENABLED=true, or run docker compose -f docker-compose.demo.yml up."
          }
        />
        <Button onClick={() => void loadScenario()}>Try Again</Button>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="mx-auto max-w-[1100px] space-y-4 py-4">
        <h1 className="text-3xl font-bold tracking-tight text-foreground">
          Interactive Demo
        </h1>
        {fallbackNote && (
          <StateBanner
            tone="info"
            title="Fallback Demo Seeded"
            description={fallbackNote}
          />
        )}
        <div className="flex gap-3">
          <Button asChild>
            <Link to="/ask">Ask Memory</Link>
          </Button>
          <Button asChild variant="outline">
            <Link to="/advanced/memories">View All Memories</Link>
          </Button>
        </div>
      </div>
    );
  }

  const currentStep = data.steps[stepIndex];
  const isQueryStep = currentStep.step_kind === "QUERY";
  const explained = explainDecision({
    decision: currentStep.decision,
    explanation: currentStep.explanation,
    impact_report: currentStep.impact_report,
    plain_reason: currentStep.plain_reason,
  });
  const progressPct = Math.round(((stepIndex + 1) / totalSteps) * 100);
  const isFinalStep = stepIndex === totalSteps - 1;

  return (
    <div className="mx-auto max-w-[1100px] space-y-6 py-2">
      {/* Header & Controls */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-3xl font-bold tracking-tight text-foreground">
            Server A Python Demo
          </h1>
          <p className="mt-1 text-base text-muted-foreground">
            Click Next through 10 realistic events to see replace, modify, keep
            both, reject, and time-travel retrieval.
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void handleReset()}
          aria-label="Reset demo"
        >
          <RotateCcw className="h-4 w-4" />
          Reset demo
        </Button>
      </div>

      {/* Stepper + Progress Bar */}
      <div className="rounded-xl border border-border bg-surface p-4 space-y-3">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3">
            <span className="text-sm font-semibold text-foreground">
              Step {currentStep.step_number} of {totalSteps}
            </span>
            <span className="text-sm text-muted-foreground">
              {currentStep.title}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setAutoPlay(false);
                setStepIndex((i) => Math.max(0, i - 1));
              }}
              disabled={stepIndex === 0}
              aria-label="Previous step"
            >
              <ChevronLeft className="h-4 w-4" />
              Back
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setAutoPlay((p) => !p)}
              aria-label={autoPlay ? "Pause autoplay" : "Autoplay demo"}
            >
              {autoPlay ? (
                <>
                  <Pause className="h-4 w-4" />
                  Pause
                </>
              ) : (
                <>
                  <Play className="h-4 w-4" />
                  Autoplay
                </>
              )}
            </Button>
            <Button
              size="sm"
              onClick={() => {
                setAutoPlay(false);
                setStepIndex((i) => Math.min(totalSteps - 1, i + 1));
              }}
              disabled={isFinalStep}
              aria-label="Next step"
            >
              Next
              <ChevronRight className="h-4 w-4" />
            </Button>
          </div>
        </div>

        <div
          className="h-2 w-full overflow-hidden rounded-full bg-background"
          role="progressbar"
          aria-valuenow={progressPct}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label="Demo progress"
        >
          <div
            className="h-full rounded-full bg-primary transition-all duration-300"
            style={{ width: `${progressPct}%` }}
          />
        </div>
      </div>

      {/* Main Step Card */}
      <Card className="rounded-xl border border-border bg-surface">
        {isQueryStep ? (
          <CardContent className="p-6 space-y-6">
            <div className="flex flex-col gap-3 border-b border-border pb-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <Badge variant="coexist" className="text-xs font-semibold">
                    <Sparkles className="h-3.5 w-3.5" />
                    Query
                  </Badge>
                  <span className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    Read-Only Retrieval
                  </span>
                </div>
                <p className="text-lg font-medium text-foreground">
                  {currentStep.raw_input}
                </p>
                <p className="text-sm text-muted-foreground">
                  {currentStep.plain_reason}
                </p>
              </div>
            </div>

            {/* Retrieval Snapshots (Current, History, Unresolved Conflicts) */}
            <div className="grid gap-4 md:grid-cols-3">
              {data.retrieval_snapshots.map((snap) => {
                const ans = snap.result.answers[0];
                return (
                  <div
                    key={snap.label}
                    className="rounded-xl border border-border bg-background/70 p-4 space-y-2.5"
                  >
                    <p className="text-xs font-semibold uppercase tracking-wider text-primary">
                      {snap.label}
                    </p>
                    <p className="text-2xl font-bold text-foreground">
                      {ans ? `Python ${ans.value}` : "No answer"}
                    </p>
                    {ans && (
                      <p className="text-xs text-muted-foreground">
                        Confirmed by {ans.provenance.independent_groups_count}{" "}
                        independent source(s) •{" "}
                        {Math.round(ans.confidence * 100)}% trust
                      </p>
                    )}
                    <div className="space-y-1 border-t border-border/70 pt-2 text-xs text-muted-foreground">
                      <div>
                        <span className="font-medium text-foreground">
                          History ({snap.result.historical.length}):
                        </span>{" "}
                        {snap.result.historical.length > 0
                          ? snap.result.historical
                              .map((h) => h.value)
                              .join(", ")
                          : "None yet"}
                      </div>
                      <div className="text-rose-300">
                        <span className="font-medium">
                          Unresolved conflicts ({snap.result.conflicts.length}):
                        </span>{" "}
                        {snap.result.conflicts.length > 0
                          ? snap.result.conflicts.map((c) => c.value).join(", ")
                          : "None"}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>

            {data.knowledge_lag.length > 0 && (
              <StateBanner
                tone="info"
                title="Retroactive audit diff detected"
                description={data.knowledge_lag[0].explanation}
              />
            )}

            <div className="flex flex-wrap gap-3 pt-1">
              <Button asChild>
                <Link to="/ask">
                  <Search className="h-4 w-4" />
                  Try Ask Memory yourself
                </Link>
              </Button>
              <Button asChild variant="outline">
                <Link to="/advanced/review">Check Needs Review Queue</Link>
              </Button>
            </div>
          </CardContent>
        ) : (
          <CardContent className="divide-y divide-border p-0">
            {/* Row 1: What came in */}
            <div className="p-6 space-y-2">
              <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                1. What came in
              </p>
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                <p className="text-lg font-medium text-foreground">
                  &ldquo;{currentStep.raw_input}&rdquo;
                </p>
                <Badge variant="secondary" className="w-fit shrink-0 text-xs">
                  {friendlySource(currentStep.source_name)}, trust{" "}
                  {Math.round(currentStep.source_trust * 100)}%
                </Badge>
              </div>
            </div>

            {/* Row 2: What MemoraX decided */}
            <div className="p-6 space-y-2.5">
              <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                2. What MemoraX decided
              </p>
              <div className="flex flex-wrap items-center gap-3">
                <span
                  className={`inline-flex items-center gap-2 rounded-lg border px-3.5 py-1.5 text-base font-semibold ${DECISION_COLOR_CLASSES[explained.color]}`}
                >
                  <span>{explained.emoji}</span>
                  <span>{explained.label}</span>
                </span>
                <span className="text-base font-medium text-foreground">
                  {explained.headline}
                </span>
              </div>
              <p className="text-sm leading-relaxed text-muted-foreground">
                {explained.reason}
              </p>
            </div>

            {/* Row 3: What the memory looks like now */}
            <div className="p-6 space-y-2.5">
              <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                3. What the memory looks like now
              </p>
              <div className="flex flex-wrap items-center gap-4">
                {currentStep.before_value && (
                  <div className="flex items-center gap-2 rounded-lg border border-border bg-background/60 px-3.5 py-2">
                    <span className="text-xs uppercase tracking-wider text-muted-foreground">
                      history
                    </span>
                    <span className="text-base line-through text-muted-foreground">
                      {currentStep.before_value}
                    </span>
                  </div>
                )}
                {currentStep.before_value && (
                  <span className="text-muted-foreground">→</span>
                )}
                <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2">
                  <span className="text-xs font-semibold uppercase tracking-wider text-emerald-300">
                    current
                  </span>
                  <span className="text-base font-semibold text-foreground">
                    {currentStep.after_value ?? "—"}
                  </span>
                </div>
                {currentStep.context.env && currentStep.context.env.length > 0 && (
                  <Badge variant="outline" className="text-xs">
                    Environment: {currentStep.context.env.join(", ")}
                  </Badge>
                )}
              </div>
            </div>

            {/* Row 4: What else is affected */}
            <div className="p-6 space-y-2">
              <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                4. What else is affected
              </p>
              <p className="text-sm text-foreground">
                {currentStep.impact_report.direct_count > 0
                  ? `billing_service depends on this and was flagged for review (${currentStep.impact_report.direct_count} direct dependent).`
                  : currentStep.impact_summary}
              </p>
            </div>
          </CardContent>
        )}
      </Card>

      {/* Mini timeline under card */}
      <StepMiniTimeline
        steps={data.steps}
        currentStepNumber={currentStep.step_number}
      />

      {/* Optional Technical Details Disclosure (off by default) */}
      <div className="space-y-3">
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setShowTechnical((prev) => !prev)}
        >
          {showTechnical ? "Hide technical details" : "Show technical details"}
        </Button>

        {showTechnical && (
          <div className="rounded-xl border border-border bg-surface p-4 space-y-3 text-xs">
            <div className="grid gap-2 sm:grid-cols-3 font-mono">
              <div>
                <span className="text-muted-foreground">Step Kind:</span>{" "}
                {currentStep.step_kind}
              </div>
              <div>
                <span className="text-muted-foreground">Raw Decision:</span>{" "}
                {currentStep.decision ?? "NONE (QUERY)"}
                {currentStep.explanation.modify_subtype
                  ? ` (${currentStep.explanation.modify_subtype})`
                  : ""}
              </div>
              <div>
                <span className="text-muted-foreground">Confidence:</span>{" "}
                {(currentStep.confidence * 100).toFixed(1)}%
              </div>
              <div>
                <span className="text-muted-foreground">Action:</span>{" "}
                {currentStep.explanation.bitemporal_action}
              </div>
              <div>
                <span className="text-muted-foreground">
                  Canonical Subject:
                </span>{" "}
                {currentStep.subject}
              </div>
              <div>
                <span className="text-muted-foreground">
                  Canonical Predicate:
                </span>{" "}
                {currentStep.predicate}
              </div>
              <div>
                <span className="text-muted-foreground">Event ID:</span>{" "}
                {currentStep.event_id ?? "—"}
              </div>
            </div>
            <CollapsibleJson
              label="Raw Step Payload (JSON)"
              data={currentStep}
            />
          </div>
        )}
      </div>
    </div>
  );
}
