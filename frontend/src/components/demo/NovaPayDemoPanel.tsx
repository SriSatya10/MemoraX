import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  CheckCircle2,
  FlaskConical,
  History,
  Loader2,
  Play,
  RotateCcw,
} from "lucide-react";

import { normalizeApiError, type ApiError } from "@/api/client";
import { resetDemoWorkspace, seedNovapayDemo } from "@/api/endpoints";
import type {
  DemoResetResponse,
  DemoSeedResponse,
  NovaPayMaxStep,
} from "@/api/types";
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
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Select } from "@/components/ui/select";
import { formatShortId } from "@/lib/format";

interface NovaPayDemoPanelProps {
  persistenceMode: string | null;
  onWorkspaceUpdated: () => Promise<void>;
}

function mapDemoErrorBanner(err: ApiError): {
  tone: "offline" | "warning" | "error";
  title: string;
  description: string;
} {
  if (err.status === null) {
    return {
      tone: "offline",
      title: "Backend Offline",
      description:
        "Cannot reach the MemoraX backend to run demo actions.",
    };
  }
  if (err.status === 403) {
    return {
      tone: "warning",
      title: "Demo Mode Is Off (403)",
      description:
        "Start the backend with DEMO_MODE_ENABLED=true and REPOSITORY_BACKEND=in_memory to use the demo buttons.",
    };
  }
  if (err.status === 409) {
    return {
      tone: "warning",
      title: "Demo Disabled for Database Mode (409)",
      description:
        "Demo load and reset only work in temporary in-memory mode, not with PostgreSQL.",
    };
  }
  if (err.status === 422) {
    return {
      tone: "warning",
      title: "Invalid Step Choice (422)",
      description:
        "Only Step 5 (before undo) and Step 6 (complete story) are supported.",
    };
  }
  return {
    tone: "error",
    title: "Demo Action Failed",
    description:
      "The request failed. Existing data was kept safe; check server logs for details.",
  };
}

export function NovaPayDemoPanel({
  persistenceMode,
  onWorkspaceUpdated,
}: NovaPayDemoPanelProps) {
  const [maxStep, setMaxStep] = useState<NovaPayMaxStep>(6);
  const [busyAction, setBusyAction] = useState<"seed" | "reset" | null>(null);
  const [resetConfirmOpen, setResetConfirmOpen] = useState(false);

  const [seedResult, setSeedResult] = useState<DemoSeedResponse | null>(null);
  const [resetResult, setResetResult] = useState<DemoResetResponse | null>(null);
  const [demoError, setDemoError] = useState<ApiError | null>(null);

  const inFlightRef = useRef(false);

  const nonInMemoryBackend =
    persistenceMode !== null && persistenceMode !== "in_memory";

  const handleSeed = async () => {
    if (inFlightRef.current || busyAction !== null) {
      return;
    }
    inFlightRef.current = true;
    setBusyAction("seed");
    setDemoError(null);
    setResetResult(null);

    try {
      const response = await seedNovapayDemo({ max_step: maxStep });
      setSeedResult(response);
      await onWorkspaceUpdated();
    } catch (err) {
      setDemoError(normalizeApiError(err));
    } finally {
      inFlightRef.current = false;
      setBusyAction(null);
    }
  };

  const handleConfirmReset = async () => {
    if (inFlightRef.current || busyAction !== null) {
      return;
    }
    inFlightRef.current = true;
    setBusyAction("reset");
    setDemoError(null);
    setSeedResult(null);

    try {
      const response = await resetDemoWorkspace();
      setResetResult(response);
      setResetConfirmOpen(false);
      await onWorkspaceUpdated();
    } catch (err) {
      setDemoError(normalizeApiError(err));
      setResetConfirmOpen(false);
    } finally {
      inFlightRef.current = false;
      setBusyAction(null);
    }
  };

  const errorInfo = demoError ? mapDemoErrorBanner(demoError) : null;

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle className="flex items-center gap-2">
              <FlaskConical className="h-4 w-4 text-primary" />
              Try the NovaPay Sample Demo
            </CardTitle>
            <CardDescription>
              Load a sample company scenario with one click, or reset everything
              back to empty.
            </CardDescription>
          </div>
          <Badge variant="outline" className="w-fit font-mono">
            mode: {persistenceMode ?? "unknown"}
          </Badge>
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        {nonInMemoryBackend && (
          <StateBanner
            tone="warning"
            title="Non-In-Memory Persistence Reported"
            description={`Active persistence mode is "${persistenceMode}". Demo seed and reset endpoints only operate against an in-memory repository when DEMO_MODE_ENABLED=true.`}
          />
        )}

        <div className="flex flex-col gap-3 rounded-md border border-border bg-background/50 p-3.5 lg:flex-row lg:items-end lg:justify-between">
          <div className="flex-1 space-y-1.5">
            <label
              htmlFor="novapay-stage-select"
              className="text-xs font-medium text-foreground"
            >
              Choose Starting Point
            </label>
            <Select
              id="novapay-stage-select"
              disabled={busyAction !== null}
              value={String(maxStep)}
              onChange={(e) =>
                setMaxStep(Number(e.target.value) === 5 ? 5 : 6)
              }
            >
              <option value="6">
                Step 6 — Complete Story (Includes Undo)
              </option>
              <option value="5">
                Step 5 — Stop at Mistake (Ready to Undo Live)
              </option>
            </Select>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <Button
              type="button"
              variant="default"
              disabled={busyAction !== null}
              onClick={() => void handleSeed()}
            >
              {busyAction === "seed" ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Play className="h-4 w-4" />
              )}
              Load Demo (Step {maxStep})
            </Button>

            <Button
              type="button"
              variant="secondary"
              disabled={busyAction !== null}
              onClick={() => setResetConfirmOpen(true)}
            >
              {busyAction === "reset" ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <RotateCcw className="h-4 w-4" />
              )}
              Reset
            </Button>
          </div>
        </div>

        {errorInfo && (
          <StateBanner
            tone={errorInfo.tone}
            title={errorInfo.title}
            description={errorInfo.description}
          />
        )}

        {seedResult && (
          <div className="space-y-3 rounded-md border border-emerald-500/30 bg-emerald-500/10 p-4 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="flex items-center gap-2 font-semibold text-emerald-200">
                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                Demo Loaded (Step {seedResult.completed_through_step})
              </span>
              <Badge
                variant={seedResult.rollback_executed ? "active" : "quarantined"}
                className="font-mono"
              >
                {seedResult.rollback_executed
                  ? "UNDONE (RESTORED)"
                  : "HS256 ACTIVE — READY TO UNDO"}
              </Badge>
            </div>

            <div className="grid gap-2 sm:grid-cols-5 font-mono text-[11px] text-slate-200">
              <div>
                steps:{" "}
                <strong className="tabular-nums">
                  {seedResult.steps_executed}
                </strong>
              </div>
              <div>
                memories:{" "}
                <strong className="tabular-nums">
                  {seedResult.memories_count}
                </strong>
              </div>
              <div>
                events:{" "}
                <strong className="tabular-nums">
                  {seedResult.events_count}
                </strong>
              </div>
              <div>
                sources:{" "}
                <strong className="tabular-nums">
                  {seedResult.sources_count}
                </strong>
              </div>
              <div>
                quarantined:{" "}
                <strong className="tabular-nums">
                  {seedResult.quarantined_count}
                </strong>
              </div>
            </div>

            {seedResult.completed_through_step === 5 &&
            !seedResult.rollback_executed ? (
              <div className="flex flex-col gap-2 rounded border border-amber-500/40 bg-amber-500/10 p-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="space-y-0.5 text-amber-100">
                  <p className="font-medium">
                    The bad HS256 update is currently active so you can test undoing it.
                  </p>
                  <p className="font-mono text-[11px] text-amber-200/90">
                    event:{" "}
                    {formatShortId(seedResult.erroneous_event_id)}
                  </p>
                </div>
                <Button variant="secondary" size="sm" asChild>
                  <Link to="/advanced/events">
                    <History className="h-3.5 w-3.5" />
                    Undo This in Change Log
                    <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                </Button>
              </div>
            ) : (
              <div className="flex flex-wrap gap-2 pt-1">
                <Button variant="outline" size="sm" asChild>
                  <Link to="/advanced/memories">Explore Facts</Link>
                </Button>
                <Button variant="outline" size="sm" asChild>
                  <Link to="/advanced/timeline">View Timeline</Link>
                </Button>
                <Button variant="outline" size="sm" asChild>
                  <Link to="/advanced/review">Review Quarantine</Link>
                </Button>
                <Button variant="outline" size="sm" asChild>
                  <Link to="/advanced/events">View Change Log</Link>
                </Button>
              </div>
            )}
          </div>
        )}

        {resetResult && (
          <StateBanner
            tone="success"
            title="Demo Cleared"
            description={`Workspace reset to empty (memories: ${resetResult.memories_count}, events: ${resetResult.events_count}, sources: ${resetResult.sources_count}).`}
          />
        )}
      </CardContent>

      {/* Reset Confirmation Dialog */}
      <Dialog open={resetConfirmOpen} onOpenChange={setResetConfirmOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Reset Demo Workspace?</DialogTitle>
            <DialogDescription>
              This clears all demo facts, evidence, and history from memory and restores a fresh empty workspace.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              disabled={busyAction !== null}
              onClick={() => setResetConfirmOpen(false)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              disabled={busyAction !== null}
              onClick={() => void handleConfirmReset()}
            >
              {busyAction === "reset" ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <RotateCcw className="h-4 w-4" />
              )}
              Confirm Reset
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}
