import { AlertTriangle, ShieldAlert } from "lucide-react";

import type { IngestResponse } from "@/api/types";
import { CollapsibleJson } from "@/components/shared/CollapsibleJson";
import { StateBanner } from "@/components/shared/StateBanner";
import {
  DecisionBadge,
  IntegrityBadge,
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
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatConfidence, formatShortId } from "@/lib/format";

interface TriageResultPanelProps {
  result: IngestResponse;
  mode: "simulation" | "ingest";
  onEnableHighImpactConfirm?: () => void;
}

export function TriageResultPanel({
  result,
  mode,
  onEnableHighImpactConfirm,
}: TriageResultPanelProps) {
  const awaitingConfirm =
    !result.committed &&
    result.explanation.bitemporal_action ===
      "AWAITING_HIGH_IMPACT_CONFIRMATION";

  const statusBanner = (() => {
    if (awaitingConfirm) {
      return (
        <StateBanner
          tone="warning"
          title="Commit Paused — Explicit High-Impact Confirmation Required"
          description="This mutation impacts downstream dependencies or high-criticality state. Review the blast radius below and enable confirm_high_impact before committing."
        />
      );
    }

    if (!result.committed || mode === "simulation") {
      return (
        <StateBanner
          tone="info"
          title="Simulation Preview Only (Not Committed)"
          description="Returned by dry-run triage simulation. Zero memory slices, edges, or events were written to the repository."
        />
      );
    }

    if (result.decision === "REJECT") {
      return (
        <StateBanner
          tone="warning"
          title="Claim Evaluated: REJECT — Held in Quarantine"
          description="The incoming claim did not pass trust or context requirements and was committed as QUARANTINED rather than altering active truth."
        />
      );
    }

    return (
      <StateBanner
        tone="success"
        title={`Claim Committed (${result.decision})`}
        description="The deterministic triage engine committed this change and recorded an immutable governance event."
      />
    );
  })();

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle>
              {mode === "simulation" && !result.committed
                ? "Simulation Preview Result"
                : "Ingestion & Triage Outcome"}
            </CardTitle>
            <CardDescription>
              Deterministic evaluation trace separating ingestion decision from
              resulting memory lifecycle status.
            </CardDescription>
          </div>
          <Badge
            variant={result.committed ? "active" : "outline"}
            className="font-mono"
          >
            {result.committed ? "COMMITTED" : "NOT COMMITTED"}
          </Badge>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {statusBanner}

        {awaitingConfirm && onEnableHighImpactConfirm && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-xs">
            <span className="flex items-center gap-2 text-amber-200">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              Confirming high impact unlocks commit on your next explicit
              Ingest submission.
            </span>
            <Button
              type="button"
              size="sm"
              variant="secondary"
              onClick={onEnableHighImpactConfirm}
            >
              Check confirm_high_impact
            </Button>
          </div>
        )}

        {/* Decision vs Lifecycle Status */}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
            <p className="text-[11px] uppercase tracking-wider text-muted-foreground">
              Ingestion Decision
            </p>
            <DecisionBadge decision={result.decision} />
          </div>
          <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
            <p className="text-[11px] uppercase tracking-wider text-muted-foreground">
              Resulting Lifecycle Status
            </p>
            <MemoryStatusBadge status={result.resulting_status} />
          </div>
          <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
            <p className="text-[11px] uppercase tracking-wider text-muted-foreground">
              Effective Trust / Existing
            </p>
            <p className="font-mono text-xs text-foreground tabular-nums">
              {formatConfidence(result.explanation.new_confidence)}
              {result.explanation.existing_confidence !== null &&
              result.explanation.existing_confidence !== undefined
                ? ` vs ${result.explanation.existing_confidence.toFixed(3)}`
                : ""}
            </p>
          </div>
          <div className="rounded-md border border-border bg-background/50 p-3 space-y-1">
            <p className="text-[11px] uppercase tracking-wider text-muted-foreground">
              Blast Radius Risk
            </p>
            <RiskBadge risk={result.impact_report.risk_level} />
          </div>
        </div>

        {/* Triage Explanation */}
        <div className="rounded-md border border-border bg-background/50 p-4 space-y-2.5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-foreground">
              Triage &amp; Context Reasoning
            </span>
            <div className="flex flex-wrap gap-1.5">
              {result.explanation.context_relation && (
                <Badge variant="outline" className="font-mono">
                  CONTEXT: {result.explanation.context_relation}
                </Badge>
              )}
              <Badge variant="secondary" className="font-mono">
                {result.explanation.bitemporal_action}
              </Badge>
              {result.explanation.correlated_duplicate_detected && (
                <Badge variant="quarantined" className="font-mono">
                  CORRELATED DUPLICATE
                </Badge>
              )}
            </div>
          </div>

          <p className="text-muted-foreground leading-relaxed">
            {result.explanation.context_detail}
          </p>

          {result.explanation.rejection_reason && (
            <div className="rounded border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-amber-200">
              <strong className="font-medium">Rejection Reason:</strong>{" "}
              {result.explanation.rejection_reason}
            </div>
          )}

          {(result.lineage_id || result.memory_id || result.event_id) && (
            <div className="grid gap-1 pt-1 border-t border-border/70 font-mono text-[11px] text-muted-foreground sm:grid-cols-3">
              <span>lineage: {formatShortId(result.lineage_id)}</span>
              <span>memory: {formatShortId(result.memory_id)}</span>
              <span>event: {formatShortId(result.event_id)}</span>
            </div>
          )}
        </div>

        {/* Impact Assessment */}
        <div className="rounded-md border border-border bg-background/50 p-4 space-y-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-foreground">
              Dependency Impact Assessment
            </span>
            <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
              <span>Direct: {result.impact_report.direct_count}</span>
              <span>Transitive: {result.impact_report.transitive_count}</span>
              {result.impact_report.heuristic_risk_score !== null &&
                result.impact_report.heuristic_risk_score !== undefined && (
                  <span>
                    Risk Score: {result.impact_report.heuristic_risk_score}
                  </span>
                )}
              {result.impact_report.cycle_detected && (
                <Badge variant="reverted" className="font-mono">
                  CYCLE DETECTED
                </Badge>
              )}
            </div>
          </div>

          {result.impact_report.summary && (
            <p className="text-muted-foreground">
              {result.impact_report.summary}
            </p>
          )}

          {result.impact_report.impacted_memories.length === 0 ? (
            <p className="text-muted-foreground">
              No downstream dependent memories are flagged as impacted.
            </p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Dependent</TableHead>
                  <TableHead>Current Value</TableHead>
                  <TableHead>Hop / Edge</TableHead>
                  <TableHead>Predicted Integrity</TableHead>
                  <TableHead>Classification</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {result.impact_report.impacted_memories.map((node) => (
                  <TableRow key={`${node.lineage_id}-${node.hop_distance}`}>
                    <TableCell className="text-xs">
                      <div className="font-medium text-foreground">
                        {node.subject}.{node.predicate}
                      </div>
                      <div className="text-[11px] text-muted-foreground">
                        {node.reason}
                      </div>
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {node.object_value}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      hop {node.hop_distance} ({node.relation_type})
                    </TableCell>
                    <TableCell>
                      <IntegrityBadge state={node.predicted_integrity} />
                    </TableCell>
                    <TableCell>
                      <div className="flex flex-wrap gap-1">
                        <Badge variant="outline" className="font-mono text-[11px]">
                          {node.impact_type}
                        </Badge>
                        {node.impact_flags.map((flag) => (
                          <Badge
                            key={flag}
                            variant="secondary"
                            className="font-mono text-[10px]"
                          >
                            {flag}
                          </Badge>
                        ))}
                      </div>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}

          {result.impact_report.requires_confirmation && (
            <p className="flex items-center gap-1.5 text-[11px] text-amber-300">
              <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
              High-impact confirmation flag is required to commit this change.
            </p>
          )}
        </div>

        <CollapsibleJson label="Raw Triage Response JSON" data={result} />
      </CardContent>
    </Card>
  );
}

