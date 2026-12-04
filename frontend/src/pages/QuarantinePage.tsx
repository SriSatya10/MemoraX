import { useCallback, useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Loader2,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  XCircle,
} from "lucide-react";

import { normalizeApiError, type ApiError } from "@/api/client";
import { listQuarantine, reviewQuarantineEvidence } from "@/api/endpoints";
import type {
  EvidenceType,
  QuarantineItem,
  QuarantineReviewOutcome,
  QuarantineReviewRequest,
  QuarantineReviewResponse,
  ScopeMode,
} from "@/api/types";
import { TriageResultPanel } from "@/components/claims/TriageResultPanel";
import { CollapsibleJson } from "@/components/shared/CollapsibleJson";
import { StateBanner } from "@/components/shared/StateBanner";
import {
  EventTypeBadge,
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
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import {
  isValidUtcIsoTimestamp,
  makeRowId,
  REGISTERED_SOURCE_EXAMPLES,
  rowsToContextMap,
  type ContextRow,
} from "@/lib/claimForm";
import {
  formatConfidence,
  formatContextEntries,
  formatShortId,
  formatUtcTimestamp,
} from "@/lib/format";
import { cn } from "@/lib/utils";

interface ReviewDialogState {
  open: boolean;
  outcome: QuarantineReviewOutcome;
}

export function QuarantinePage() {
  const [items, setItems] = useState<QuarantineItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [queueFilter, setQueueFilter] = useState<"PENDING" | "REVIEWED" | "ALL">(
    "PENDING",
  );
  const [selectedMemoryId, setSelectedMemoryId] = useState<string>("");
  const [selectedEvidenceId, setSelectedEvidenceId] = useState<string>("");

  // Review form inputs
  const [reviewer, setReviewer] = useState("");
  const [reason, setReason] = useState("");
  const [reviewedAt, setReviewedAt] = useState("");
  const [operatorApproved, setOperatorApproved] = useState(false);
  const [confirmHighImpact, setConfirmHighImpact] = useState(false);

  // Optional PROMOTE overrides / verification evidence
  const [includeVerificationEvidence, setIncludeVerificationEvidence] =
    useState(false);
  const [verSourceName, setVerSourceName] = useState("");
  const [verEvidenceType, setVerEvidenceType] =
    useState<EvidenceType>("SIGNED_SPEC");
  const [verOriginRef, setVerOriginRef] = useState("");
  const [verAuthorId, setVerAuthorId] = useState("");
  const [verCorrGroup, setVerCorrGroup] = useState("");
  const [verRawText, setVerRawText] = useState("");

  const [useContextOverride, setUseContextOverride] = useState(false);
  const [scopeOverride, setScopeOverride] = useState<ScopeMode>("EXPLICIT");
  const [contextOverrideRows, setContextOverrideRows] = useState<ContextRow[]>(
    [],
  );

  const [formErrors, setFormErrors] = useState<string[]>([]);
  const [confirmDialog, setConfirmDialog] = useState<ReviewDialogState>({
    open: false,
    outcome: "PROMOTE",
  });
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<ApiError | null>(null);
  const [lastReviewResult, setLastReviewResult] =
    useState<QuarantineReviewResponse | null>(null);

  const fetchQueue = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const rows = await listQuarantine();
      setItems(rows);
      return rows;
    } catch (err) {
      setItems([]);
      setLoadError(normalizeApiError(err));
      return [];
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchQueue();
  }, [fetchQueue]);

  const pendingItems = useMemo(
    () => items.filter((item) => !item.reviewed),
    [items],
  );
  const reviewedItems = useMemo(
    () => items.filter((item) => item.reviewed),
    [items],
  );

  const visibleItems = useMemo(() => {
    if (queueFilter === "PENDING") return pendingItems;
    if (queueFilter === "REVIEWED") return reviewedItems;
    return items;
  }, [queueFilter, pendingItems, reviewedItems, items]);

  const selectedItem = useMemo(
    () =>
      items.find((item) => item.memory.memory_id === selectedMemoryId) ?? null,
    [items, selectedMemoryId],
  );

  const handleSelectItem = (item: QuarantineItem) => {
    setSelectedMemoryId(item.memory.memory_id);
    setSelectedEvidenceId(item.evidence[0]?.evidence_id ?? "");
    setFormErrors([]);
    setSubmitError(null);
    setOperatorApproved(false);
    setConfirmHighImpact(false);
    setIncludeVerificationEvidence(false);
    setUseContextOverride(false);
  };

  const validateForOutcome = (outcome: QuarantineReviewOutcome): boolean => {
    const errors: string[] = [];
    if (!selectedItem) {
      errors.push("Select a quarantined claim first.");
    } else if (selectedItem.reviewed) {
      errors.push("This quarantined claim has already been reviewed.");
    }
    if (!selectedEvidenceId) {
      errors.push("An attached evidence_id is required for review.");
    }
    if (!reviewer.trim()) {
      errors.push("Reviewer identifier is required.");
    }
    if (!reason.trim()) {
      errors.push("Review reason is required.");
    }
    if (reviewedAt.trim() && !isValidUtcIsoTimestamp(reviewedAt)) {
      errors.push(
        "reviewed_at must include an explicit timezone offset or 'Z' (e.g. 2026-12-02T10:00:00Z).",
      );
    }

    if (outcome === "PROMOTE") {
      if (!operatorApproved) {
        errors.push(
          "PROMOTE requires checking explicit operator approval (operator_approved).",
        );
      }
      if (includeVerificationEvidence) {
        if (!verSourceName.trim()) {
          errors.push("Verification evidence source_name is required.");
        }
        if (!verOriginRef.trim()) {
          errors.push("Verification evidence origin_ref is required.");
        }
        if (!verRawText.trim()) {
          errors.push("Verification evidence raw_text is required.");
        }
      }
      if (useContextOverride) {
        const ctxMap = rowsToContextMap(contextOverrideRows);
        if (scopeOverride === "EXPLICIT" && Object.keys(ctxMap).length === 0) {
          errors.push(
            "EXPLICIT scope override requires at least one context dimension.",
          );
        }
      }
    }

    setFormErrors(errors);
    return errors.length === 0;
  };

  const openConfirmation = (outcome: QuarantineReviewOutcome) => {
    setSubmitError(null);
    if (!validateForOutcome(outcome)) {
      return;
    }
    setConfirmDialog({ open: true, outcome });
  };

  const handleConfirmReview = async () => {
    if (!selectedItem || !selectedEvidenceId) {
      return;
    }
    const outcome = confirmDialog.outcome;
    const payload: QuarantineReviewRequest = {
      outcome,
      reviewer: reviewer.trim(),
      reason: reason.trim(),
      reviewed_at: reviewedAt.trim() || null,
    };

    if (outcome === "PROMOTE") {
      payload.operator_approved = operatorApproved;
      payload.confirm_high_impact = confirmHighImpact;
      if (includeVerificationEvidence) {
        payload.verification_evidence = {
          source_name: verSourceName.trim(),
          origin_ref: verOriginRef.trim(),
          evidence_type: verEvidenceType,
          raw_text: verRawText.trim(),
          author_id: verAuthorId.trim() || null,
          correlation_group_id: verCorrGroup.trim() || null,
        };
      }
      if (useContextOverride) {
        payload.scope_mode_override = scopeOverride;
        payload.context_override = rowsToContextMap(contextOverrideRows);
      }
    }

    setSubmitting(true);
    setSubmitError(null);
    try {
      const response = await reviewQuarantineEvidence(
        selectedEvidenceId,
        payload,
      );
      setLastReviewResult(response);
      setConfirmDialog((p) => ({ ...p, open: false }));
      await fetchQueue();
    } catch (err) {
      setSubmitError(normalizeApiError(err));
      setConfirmDialog((p) => ({ ...p, open: false }));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-3 border-b border-border pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold tracking-tight text-foreground">
            Quarantine Review
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Inspect held claims and execute explicit{" "}
            <code className="font-mono text-xs">PROMOTE</code> or{" "}
            <code className="font-mono text-xs">DISMISS</code> governance
            reviews without erasing original evidence or quarantine history.
          </p>
        </div>
        <Button
          variant="secondary"
          size="sm"
          onClick={() => void fetchQueue()}
          disabled={loading}
        >
          {loading ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <RefreshCw className="h-4 w-4" />
          )}
          Refresh Queue
        </Button>
      </div>

      {/* Queue filter tabs */}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          size="sm"
          variant={queueFilter === "PENDING" ? "default" : "secondary"}
          onClick={() => setQueueFilter("PENDING")}
        >
          Pending Review ({pendingItems.length})
        </Button>
        <Button
          type="button"
          size="sm"
          variant={queueFilter === "REVIEWED" ? "default" : "secondary"}
          onClick={() => setQueueFilter("REVIEWED")}
        >
          Reviewed History ({reviewedItems.length})
        </Button>
        <Button
          type="button"
          size="sm"
          variant={queueFilter === "ALL" ? "default" : "secondary"}
          onClick={() => setQueueFilter("ALL")}
        >
          All ({items.length})
        </Button>
      </div>

      {loadError && (
        <StateBanner
          tone={loadError.status === null ? "offline" : "error"}
          title={
            loadError.status === null
              ? "Backend API Unreachable"
              : "Failed to load quarantine queue"
          }
          description={loadError.message}
        />
      )}

      {/* Main layout */}
      <div className="grid gap-6 xl:grid-cols-12">
        {/* Queue list */}
        <Card className="xl:col-span-5">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 text-amber-400" />
              Quarantined Claims
            </CardTitle>
            <CardDescription>
              Loaded from <code className="font-mono text-xs">GET /quarantine</code>.
              Select an item to inspect evidence and review options.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2.5 max-h-[680px] overflow-y-auto pr-1">
            {loading ? (
              <div className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin text-primary" />
                Loading quarantine queue…
              </div>
            ) : visibleItems.length === 0 ? (
              <StateBanner
                tone="info"
                title={
                  queueFilter === "PENDING"
                    ? "No pending quarantined claims"
                    : "No quarantined items in this view"
                }
                description="Rejected claims from Claim Workspace will appear here for operator review."
              />
            ) : (
              visibleItems.map((item) => {
                const isSelected =
                  selectedItem?.memory.memory_id === item.memory.memory_id;
                const primaryEv = item.evidence[0];
                return (
                  <button
                    key={item.memory.memory_id}
                    type="button"
                    onClick={() => handleSelectItem(item)}
                    className={cn(
                      "w-full text-left rounded-md border border-border bg-background/50 p-3.5 text-xs space-y-2 transition-colors hover:bg-surface-elevated",
                      isSelected && "border-primary/60 bg-primary/10",
                    )}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="font-mono font-semibold text-primary truncate">
                          {item.memory.subject}.{item.memory.predicate}
                        </p>
                        <p className="text-sm font-semibold text-foreground break-words">
                          = {item.memory.object_value}
                        </p>
                      </div>
                      <Badge
                        variant={item.reviewed ? "superseded" : "quarantined"}
                        className="shrink-0 font-mono"
                      >
                        {item.reviewed ? "REVIEWED" : "PENDING"}
                      </Badge>
                    </div>

                    {item.memory.rejection_reason && (
                      <p className="text-amber-300 line-clamp-2">
                        {item.memory.rejection_reason}
                      </p>
                    )}

                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono text-muted-foreground">
                      <span>
                        source: {primaryEv?.source_name ?? "unavailable"} (
                        {item.evidence.length} ev)
                      </span>
                      <span>
                        {formatUtcTimestamp(item.memory.tx_from)}
                      </span>
                    </div>
                  </button>
                );
              })
            )}
          </CardContent>
        </Card>

        {/* Inspection & Review panel */}
        <Card className="xl:col-span-7">
          <CardHeader className="pb-3">
            <CardTitle>Evidence Inspection &amp; Operator Decision</CardTitle>
            <CardDescription>
              Review full provenance before choosing{" "}
              <code className="font-mono text-xs">PROMOTE</code> or{" "}
              <code className="font-mono text-xs">DISMISS</code>.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-5">
            {!selectedItem ? (
              <StateBanner
                tone="info"
                title="No quarantined item selected"
                description="Select a quarantined claim from the list to inspect its preserved evidence, rejection rationale, and review actions."
              />
            ) : (
              <>
                {/* Claim & Context metadata */}
                <div className="rounded-md border border-border bg-background/60 p-4 space-y-3 text-xs">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="font-mono text-primary">
                        {selectedItem.memory.subject}.
                        {selectedItem.memory.predicate}
                      </p>
                      <p className="text-base font-semibold text-foreground">
                        {selectedItem.memory.object_value}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      <MemoryStatusBadge status={selectedItem.memory.status} />
                      <Badge variant="outline" className="font-mono">
                        {selectedItem.memory.scope_mode}
                      </Badge>
                    </div>
                  </div>

                  <p className="text-muted-foreground">
                    {selectedItem.memory.raw_statement}
                  </p>

                  {selectedItem.memory.rejection_reason && (
                    <StateBanner
                      tone="warning"
                      title="Original Quarantine / Rejection Context"
                      description={selectedItem.memory.rejection_reason}
                    />
                  )}

                  <div className="grid gap-1.5 sm:grid-cols-2 font-mono text-[11px] text-muted-foreground">
                    <div>
                      lineage: {formatShortId(selectedItem.memory.lineage_id)}
                    </div>
                    <div>
                      quarantine event:{" "}
                      {formatShortId(selectedItem.original_quarantine_event_id)}
                    </div>
                    <div>
                      valid_from: {formatUtcTimestamp(selectedItem.memory.valid_from)}
                    </div>
                    <div>
                      quarantined_at: {formatUtcTimestamp(selectedItem.memory.tx_from)}
                    </div>
                  </div>

                  {formatContextEntries(selectedItem.memory.context_json)
                    .length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {formatContextEntries(
                        selectedItem.memory.context_json,
                      ).map((tag) => (
                        <Badge
                          key={tag}
                          variant="secondary"
                          className="font-mono text-[11px]"
                        >
                          {tag}
                        </Badge>
                      ))}
                    </div>
                  )}
                </div>

                {/* Preserved Evidence */}
                <div className="space-y-2.5">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                    Preserved Evidence ({selectedItem.evidence.length})
                  </h3>
                  {selectedItem.evidence.length === 0 ? (
                    <StateBanner
                      tone="warning"
                      title="No attached evidence records"
                      description="Cannot submit a review without an attached evidence_id."
                    />
                  ) : (
                    <div className="space-y-2">
                      {selectedItem.evidence.map((ev) => (
                        <label
                          key={ev.evidence_id}
                          className={cn(
                            "block rounded-md border border-border bg-background/40 p-3 text-xs space-y-1.5 cursor-pointer",
                            selectedEvidenceId === ev.evidence_id &&
                              "border-primary/60 bg-primary/10",
                          )}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <input
                                type="radio"
                                name="selected-quarantine-evidence"
                                checked={selectedEvidenceId === ev.evidence_id}
                                onChange={() =>
                                  setSelectedEvidenceId(ev.evidence_id)
                                }
                                className="accent-sky-400"
                              />
                              <span className="font-mono font-semibold text-foreground">
                                {ev.source_name}
                              </span>
                              <Badge variant="outline" className="font-mono">
                                {ev.evidence_type}
                              </Badge>
                            </div>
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
                          </div>
                          <p className="text-foreground break-words">
                            &ldquo;{ev.raw_text}&rdquo;
                          </p>
                          <div className="grid gap-1 sm:grid-cols-2 font-mono text-[11px] text-muted-foreground">
                            <span>id: {formatShortId(ev.evidence_id)}</span>
                            <span>origin: {ev.origin_ref}</span>
                            <span>group: {ev.correlation_group_id}</span>
                            <span>
                              conf: {formatConfidence(ev.item_confidence)}
                            </span>
                          </div>
                        </label>
                      ))}
                    </div>
                  )}
                </div>

                {/* Already Reviewed Summary OR Review Form */}
                {selectedItem.reviewed ? (
                  <div className="rounded-md border border-border bg-background/60 p-4 space-y-2 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-foreground">
                        Audit Review Completed
                      </span>
                      {selectedItem.review_event && (
                        <EventTypeBadge
                          eventType={selectedItem.review_event.event_type}
                        />
                      )}
                    </div>
                    {selectedItem.review_event && (
                      <>
                        <p className="text-muted-foreground">
                          {selectedItem.review_event.reason}
                        </p>
                        <div className="flex flex-wrap justify-between gap-2 font-mono text-[11px] text-muted-foreground">
                          <span>
                            reviewer: {selectedItem.review_event.actor ?? "—"}
                          </span>
                          <span>
                            {formatUtcTimestamp(
                              selectedItem.review_event.created_at,
                            )}
                          </span>
                        </div>
                      </>
                    )}
                    <p className="text-[11px] text-muted-foreground">
                      Duplicate reviews are blocked by the immutable EventLedger.
                    </p>
                  </div>
                ) : (
                  <div className="space-y-4 border-t border-border pt-4">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                      Operator Review Submission
                    </h3>

                    <div className="grid gap-3 sm:grid-cols-2">
                      <div className="space-y-1.5">
                        <label
                          htmlFor="review-reviewer"
                          className="text-xs font-medium text-foreground"
                        >
                          Reviewer *
                        </label>
                        <Input
                          id="review-reviewer"
                          value={reviewer}
                          onChange={(e) => setReviewer(e.target.value)}
                          placeholder="e.g. sec_lead"
                        />
                      </div>
                      <div className="space-y-1.5">
                        <label
                          htmlFor="review-timestamp"
                          className="text-xs font-medium text-muted-foreground"
                        >
                          Reviewed At (optional UTC ISO)
                        </label>
                        <Input
                          id="review-timestamp"
                          value={reviewedAt}
                          onChange={(e) => setReviewedAt(e.target.value)}
                          placeholder="Leave blank for server UTC now"
                          className="font-mono"
                        />
                      </div>
                    </div>

                    <div className="space-y-1.5">
                      <label
                        htmlFor="review-reason"
                        className="text-xs font-medium text-foreground"
                      >
                        Audit Reason *
                      </label>
                      <Textarea
                        id="review-reason"
                        value={reason}
                        onChange={(e) => setReason(e.target.value)}
                        placeholder="Document why this quarantined claim is promoted or dismissed…"
                        rows={2}
                      />
                    </div>

                    {/* Promotion-specific gating inputs */}
                    <div className="rounded-md border border-border bg-background/40 p-3.5 space-y-3 text-xs">
                      <p className="font-semibold text-foreground">
                        Promotion Gates &amp; Optional Verification Overrides (Used
                        for PROMOTE only)
                      </p>

                      <div className="flex flex-col gap-2">
                        <label className="flex items-center gap-2 cursor-pointer select-none">
                          <input
                            type="checkbox"
                            checked={operatorApproved}
                            onChange={(e) =>
                              setOperatorApproved(e.target.checked)
                            }
                            className="h-4 w-4 rounded border-border accent-sky-400"
                          />
                          <span>
                            Explicit Operator Approval (
                            <code className="font-mono">
                              operator_approved = true
                            </code>
                            ) — required for PROMOTE
                          </span>
                        </label>

                        <label className="flex items-center gap-2 cursor-pointer select-none">
                          <input
                            type="checkbox"
                            checked={confirmHighImpact}
                            onChange={(e) =>
                              setConfirmHighImpact(e.target.checked)
                            }
                            className="h-4 w-4 rounded border-border accent-sky-400"
                          />
                          <span>
                            Confirm High-Impact Commit (
                            <code className="font-mono">
                              confirm_high_impact = true
                            </code>
                            )
                          </span>
                        </label>

                        <label className="flex items-center gap-2 cursor-pointer select-none">
                          <input
                            type="checkbox"
                            checked={includeVerificationEvidence}
                            onChange={(e) =>
                              setIncludeVerificationEvidence(e.target.checked)
                            }
                            className="h-4 w-4 rounded border-border accent-sky-400"
                          />
                          <span>
                            Attach Stronger Verification Evidence (
                            <code className="font-mono">
                              verification_evidence
                            </code>
                            )
                          </span>
                        </label>

                        <label className="flex items-center gap-2 cursor-pointer select-none">
                          <input
                            type="checkbox"
                            checked={useContextOverride}
                            onChange={(e) =>
                              setUseContextOverride(e.target.checked)
                            }
                            className="h-4 w-4 rounded border-border accent-sky-400"
                          />
                          <span>
                            Clarify Context / Scope Override (
                            <code className="font-mono">
                              context_override / scope_mode_override
                            </code>
                            )
                          </span>
                        </label>
                      </div>

                      {includeVerificationEvidence && (
                        <div className="space-y-3 border-t border-border pt-3">
                          <div className="grid gap-2.5 sm:grid-cols-3">
                            <Input
                              list="quarantine-source-suggestions"
                              value={verSourceName}
                              onChange={(e) => setVerSourceName(e.target.value)}
                              placeholder="source_name * (e.g. security_audit)"
                            />
                            <datalist id="quarantine-source-suggestions">
                              {REGISTERED_SOURCE_EXAMPLES.map((src) => (
                                <option key={src} value={src} />
                              ))}
                            </datalist>
                            <Select
                              value={verEvidenceType}
                              onChange={(e) =>
                                setVerEvidenceType(
                                  e.target.value as EvidenceType,
                                )
                              }
                            >
                              <option value="SIGNED_SPEC">SIGNED_SPEC</option>
                              <option value="DIRECT_LOG">DIRECT_LOG</option>
                              <option value="DIRECT_ASSERTION">
                                DIRECT_ASSERTION
                              </option>
                              <option value="HEARSAY_RUMOR">HEARSAY_RUMOR</option>
                            </Select>
                            <Input
                              value={verOriginRef}
                              onChange={(e) => setVerOriginRef(e.target.value)}
                              placeholder="origin_ref * (e.g. audit-119)"
                            />
                          </div>
                          <div className="grid gap-2.5 sm:grid-cols-2">
                            <Input
                              value={verAuthorId}
                              onChange={(e) => setVerAuthorId(e.target.value)}
                              placeholder="author_id (optional)"
                            />
                            <Input
                              value={verCorrGroup}
                              onChange={(e) => setVerCorrGroup(e.target.value)}
                              placeholder="correlation_group_id (optional)"
                            />
                          </div>
                          <Textarea
                            value={verRawText}
                            onChange={(e) => setVerRawText(e.target.value)}
                            placeholder="Verification evidence raw_text *…"
                            rows={2}
                          />
                        </div>
                      )}

                      {useContextOverride && (
                        <div className="space-y-2.5 border-t border-border pt-3">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <Select
                              className="sm:w-64"
                              value={scopeOverride}
                              onChange={(e) =>
                                setScopeOverride(e.target.value as ScopeMode)
                              }
                            >
                              <option value="EXPLICIT">EXPLICIT</option>
                              <option value="GLOBAL_WILDCARD">
                                GLOBAL_WILDCARD
                              </option>
                              <option value="UNSPECIFIED">UNSPECIFIED</option>
                            </Select>
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={() =>
                                setContextOverrideRows((p) => [
                                  ...p,
                                  { id: makeRowId(), key: "", valuesText: "" },
                                ])
                              }
                            >
                              <Plus className="h-3.5 w-3.5" />
                              Add Context Override
                            </Button>
                          </div>
                          {contextOverrideRows.map((row) => (
                            <div
                              key={row.id}
                              className="grid gap-2 sm:grid-cols-12"
                            >
                              <Input
                                className="sm:col-span-4 font-mono"
                                placeholder="Key (e.g. env)"
                                value={row.key}
                                onChange={(e) =>
                                  setContextOverrideRows((p) =>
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
                                placeholder="Values (e.g. prod)"
                                value={row.valuesText}
                                onChange={(e) =>
                                  setContextOverrideRows((p) =>
                                    p.map((item) =>
                                      item.id === row.id
                                        ? {
                                            ...item,
                                            valuesText: e.target.value,
                                          }
                                        : item,
                                    ),
                                  )
                                }
                              />
                              <Button
                                type="button"
                                variant="ghost"
                                size="icon"
                                aria-label="Remove context override"
                                onClick={() =>
                                  setContextOverrideRows((p) =>
                                    p.filter((item) => item.id !== row.id),
                                  )
                                }
                              >
                                <Trash2 className="h-4 w-4 text-muted-foreground" />
                              </Button>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>

                    {formErrors.length > 0 && (
                      <StateBanner
                        tone="warning"
                        title="Validation errors"
                        description={formErrors.join(" • ")}
                      />
                    )}

                    <div className="flex flex-wrap items-center justify-end gap-3">
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={submitting}
                        onClick={() => openConfirmation("DISMISS")}
                      >
                        <XCircle className="h-4 w-4 text-rose-400" />
                        Dismiss Claim (Preserve History)
                      </Button>

                      <Button
                        type="button"
                        variant="default"
                        disabled={submitting}
                        onClick={() => openConfirmation("PROMOTE")}
                      >
                        <ShieldCheck className="h-4 w-4" />
                        Promote via Triage Gates
                      </Button>
                    </div>
                  </div>
                )}

                <CollapsibleJson
                  label="Selected Quarantine Item JSON"
                  data={selectedItem}
                />
              </>
            )}
          </CardContent>
        </Card>
      </div>

      {submitError && (
        <StateBanner
          tone={submitError.status === null ? "offline" : "error"}
          title={
            submitError.status === null
              ? "Backend API Unreachable"
              : `Review Rejected (${submitError.code})`
          }
          description={submitError.message}
        />
      )}

      {lastReviewResult && (
        <div className="space-y-4">
          <StateBanner
            tone={lastReviewResult.success ? "success" : "warning"}
            title={`Quarantine Review Recorded: ${lastReviewResult.outcome}`}
            description={
              lastReviewResult.outcome === "DISMISS"
                ? `Dismissal event ${lastReviewResult.review_event_id ?? "—"} appended. Original quarantined claim and evidence remain preserved out of active memory.`
                : `Promotion event ${lastReviewResult.review_event_id ?? "—"} appended after deterministic triage evaluation.`
            }
          />
          {lastReviewResult.promoted_ingest_result && (
            <TriageResultPanel
              result={lastReviewResult.promoted_ingest_result}
              mode="ingest"
            />
          )}
        </div>
      )}

      {/* Confirmation Dialog */}
      <Dialog
        open={confirmDialog.open}
        onOpenChange={(open) => setConfirmDialog((p) => ({ ...p, open }))}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {confirmDialog.outcome === "PROMOTE"
                ? "Confirm Quarantine Promotion"
                : "Confirm Quarantine Dismissal"}
            </DialogTitle>
            <DialogDescription>
              {confirmDialog.outcome === "PROMOTE"
                ? "Promoting re-enters the deterministic TriageKernel pipeline. Activation is NOT guaranteed if trust margins, context compatibility, or high-impact gates fail."
                : "Dismissing keeps this claim out of active memory by appending a QUARANTINE_DISMISSED event. Neither evidence nor the original quarantine event will be deleted."}
            </DialogDescription>
          </DialogHeader>

          {selectedItem && (
            <div className="rounded-md border border-border bg-background/60 p-3 text-xs space-y-1">
              <div className="font-mono text-primary">
                {selectedItem.memory.subject}.{selectedItem.memory.predicate} ={" "}
                {selectedItem.memory.object_value}
              </div>
              <div className="text-muted-foreground">
                reviewer: <span className="text-foreground">{reviewer}</span> •
                evidence: <code className="font-mono">{formatShortId(selectedEvidenceId)}</code>
              </div>
              <div className="text-muted-foreground">reason: {reason}</div>
            </div>
          )}

          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              disabled={submitting}
              onClick={() =>
                setConfirmDialog((p) => ({ ...p, open: false }))
              }
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant={
                confirmDialog.outcome === "PROMOTE" ? "default" : "secondary"
              }
              disabled={submitting}
              onClick={() => void handleConfirmReview()}
            >
              {submitting ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <CheckCircle2 className="h-4 w-4" />
              )}
              Confirm {confirmDialog.outcome}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
