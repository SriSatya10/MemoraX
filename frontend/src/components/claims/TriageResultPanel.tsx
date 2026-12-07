import { useState } from "react";
import { AlertTriangle, ChevronDown, ShieldAlert } from "lucide-react";

import type { IngestResponse } from "@/api/types";
import { CollapsibleJson } from "@/components/shared/CollapsibleJson";
import { GlossaryTerm } from "@/components/shared/GlossaryTerm";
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
import { DECISION_COLOR_CLASSES, explainDecision } from "@/lib/explain";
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
  const [showTechnical, setShowTechnical] = useState(false);

  const awaitingConfirm =
    !result.committed &&
    result.explanation.bitemporal_action ===
      "AWAITING_HIGH_IMPACT_CONFIRMATION";

  const explained = explainDecision({
    decision: result.decision,
    explanation: result.explanation,
    impact_report: result.impact_report,
    rejection_reason: result.explanation.rejection_reason,
  });

  const impactedCount =
    result.impact_report.direct_count + result.impact_report.transitive_count;

  return (
    <Card className="rounded-xl border border-border bg-surface">
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-3">
            <span
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1 text-sm font-semibold ${DECISION_COLOR_CLASSES[explained.color]}`}
            >
              <span>{explained.emoji}</span>
              <span>{explained.label}</span>
            </span>
            <CardTitle className="text-lg">
              {result.committed
                ? explained.headline
                : `Preview: ${explained.headline}`}
            </CardTitle>
          </div>
          <Badge variant={result.committed ? "active" : "outline"}>
            {result.committed ? "Saved" : "Preview (not saved yet)"}
          </Badge>
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        {awaitingConfirm && (
          <StateBanner
            tone="warning"
            title="Confirmation required before saving"
            description="Connected systems depend on this fact. Confirm high-impact change to proceed."
          />
        )}

        {awaitingConfirm && onEnableHighImpactConfirm && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs">
            <span className="flex items-center gap-2 text-amber-200">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              Allow this change to flag dependent facts for review.
            </span>
            <Button
              type="button"
              size="sm"
              variant="secondary"
              onClick={onEnableHighImpactConfirm}
            >
              Allow High-Impact Save
            </Button>
          </div>
        )}

        <p className="text-sm leading-relaxed text-foreground/90">
          {explained.reason}
        </p>

        <div className="grid gap-3 sm:grid-cols-3 text-sm">
          <div className="rounded-lg border border-border bg-background/60 p-3">
            <p className="text-xs text-muted-foreground">Trust score</p>
            <p className="mt-1 font-semibold text-foreground">
              {Math.round(result.explanation.new_confidence * 100)}%
              {result.explanation.existing_confidence !== null &&
              result.explanation.existing_confidence !== undefined
                ? ` (was ${Math.round(result.explanation.existing_confidence * 100)}%)`
                : ""}
            </p>
          </div>

          <div className="rounded-lg border border-border bg-background/60 p-3">
            <p className="text-xs text-muted-foreground">What happens next</p>
            <p className="mt-1 font-semibold text-foreground">
              {result.decision === "REJECT" ? (
                <GlossaryTerm term="quarantine" label="Held in Needs Review" />
              ) : result.committed ? (
                "Active in memory"
              ) : mode === "simulation" ? (
                "Click Save it to commit"
              ) : (
                "Ready to save"
              )}
            </p>
          </div>

          <div className="rounded-lg border border-border bg-background/60 p-3">
            <p className="text-xs text-muted-foreground">Connected impact</p>
            <p className="mt-1 font-semibold text-foreground">
              {impactedCount === 0
                ? "No linked facts affected"
                : `${impactedCount} linked ${impactedCount === 1 ? "fact" : "facts"} affected`}
            </p>
          </div>
        </div>

        {/* Technical Details Disclosure (raw codes hidden here) */}
        <div className="border-t border-border pt-3">
          <button
            type="button"
            onClick={() => setShowTechnical((prev) => !prev)}
            aria-expanded={showTechnical}
            className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground hover:text-foreground"
          >
            <ChevronDown
              className={`h-3.5 w-3.5 transition-transform ${showTechnical ? "rotate-180" : ""}`}
            />
            Show technical details
          </button>

          {showTechnical && (
            <div className="mt-3 space-y-4 rounded-lg border border-border bg-background/60 p-4 text-xs">
              <div className="flex flex-wrap gap-2">
                <DecisionBadge decision={result.decision} />
                <MemoryStatusBadge status={result.resulting_status} />
                <RiskBadge risk={result.impact_report.risk_level} />
                {result.explanation.context_relation && (
                  <Badge variant="outline" className="font-mono">
                    CONTEXT: {result.explanation.context_relation}
                  </Badge>
                )}
                <Badge variant="secondary" className="font-mono">
                  {result.explanation.bitemporal_action}
                </Badge>
                {result.explanation.modify_subtype && (
                  <Badge variant="modified" className="font-mono">
                    {result.explanation.modify_subtype}
                  </Badge>
                )}
                {result.explanation.correlated_duplicate_detected && (
                  <Badge variant="quarantined" className="font-mono">
                    CORRELATED DUPLICATE
                  </Badge>
                )}
              </div>

              <div className="space-y-1 text-muted-foreground">
                <p>
                  <strong className="text-foreground">Detail:</strong>{" "}
                  {result.explanation.context_detail}
                </p>
                {result.explanation.rejection_reason && (
                  <p className="text-amber-300">
                    <strong>Rejection code:</strong>{" "}
                    <code className="font-mono">
                      {result.explanation.rejection_reason}
                    </code>
                  </p>
                )}
                {result.explanation.canonical_subject && (
                  <p>
                    <strong>Canonicalization:</strong>{" "}
                    <code className="font-mono">
                      {result.explanation.raw_subject} →{" "}
                      {result.explanation.canonical_subject}
                    </code>{" "}
                    /{" "}
                    <code className="font-mono">
                      {result.explanation.raw_predicate} →{" "}
                      {result.explanation.canonical_predicate}
                    </code>
                  </p>
                )}
                <p>
                  <strong>Exact confidence:</strong>{" "}
                  <span className="font-mono">
                    {formatConfidence(result.explanation.new_confidence)}
                  </span>
                </p>
                {(result.lineage_id || result.memory_id || result.event_id) && (
                  <p className="font-mono text-[11px]">
                    lineage={formatShortId(result.lineage_id)} • memory=
                    {formatShortId(result.memory_id)} • event=
                    {formatShortId(result.event_id)}
                  </p>
                )}
              </div>

              {result.impact_report.impacted_memories.length > 0 && (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Affected Fact</TableHead>
                      <TableHead>Current Value</TableHead>
                      <TableHead>Hop</TableHead>
                      <TableHead>Predicted</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {result.impact_report.impacted_memories.map((node) => (
                      <TableRow key={`${node.lineage_id}-${node.hop_distance}`}>
                        <TableCell className="font-mono text-xs">
                          {node.subject}.{node.predicate}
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
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}

              {result.impact_report.requires_confirmation && (
                <p className="flex items-center gap-1.5 text-[11px] text-amber-300">
                  <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
                  confirm_high_impact required for commit.
                </p>
              )}

              <CollapsibleJson
                label="Raw Triage Response JSON"
                data={result}
              />
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
