import type {
  ImpactReport,
  IngestionDecision,
  TriageExplanation,
} from "@/api/types";

export type DecisionColor = "green" | "blue" | "purple" | "amber" | "red";

export interface ExplainedDecision {
  label: string;
  color: DecisionColor;
  emoji: string;
  headline: string;
  reason: string;
}

const REJECTION_MESSAGES: Record<string, string> = {
  AMBIGUOUS_CONTEXT_SCOPE:
    "We couldn't tell which environment this applies to, so a human needs to check.",
  INSUFFICIENT_SOURCE_CONFIDENCE:
    "This source does not have enough trust yet, so the claim is waiting in Needs Review.",
  HIGH_IMPACT_REQUIRES_VERIFIED_EVIDENCE:
    "Other systems depend on this fact, so only a verified spec or log can change it.",
  HIGH_IMPACT_INSUFFICIENT_VERIFICATION:
    "This claim affects important systems and needs stronger verified proof before updating.",
  INSUFFICIENT_TRUST_VS_ACTIVE:
    "This source did not outscore what we already know, so it is held for human review.",
  TRUST_GATE_FAILED:
    "This claim could not clear the trust check and was sent to Needs Review.",
};

export function explainRejectionReason(
  code?: string | null,
  correlated?: boolean,
): string {
  const base =
    (code && REJECTION_MESSAGES[code]) ||
    "This claim could not be saved automatically and was placed in Needs Review.";
  if (correlated) {
    return `${base} It also matched an earlier forwarded copy, so it was not counted as independent proof.`;
  }
  return base;
}

export function explainDecision(input: {
  decision?: IngestionDecision | null;
  explanation?: Partial<TriageExplanation> | null;
  impact_report?: Partial<ImpactReport> | null;
  rejection_reason?: string | null;
  plain_reason?: string | null;
}): ExplainedDecision {
  if (!input.decision) {
    return {
      label: "Query",
      color: "blue",
      emoji: "🔍",
      headline: "Read-only retrieval across timeline snapshots.",
      reason:
        input.plain_reason ||
        "Retrieved current, historical, and conflicting records without modifying memory.",
    };
  }
  const expl = input.explanation;
  const impact = input.impact_report;
  const rejCode = input.rejection_reason ?? expl?.rejection_reason;

  const impactSuffix =
    impact && ((impact.direct_count ?? 0) > 0 || (impact.transitive_count ?? 0) > 0)
      ? ` ${(impact.direct_count ?? 0) + (impact.transitive_count ?? 0)} connected fact(s) were flagged for review.`
      : "";

  switch (input.decision) {
    case "CREATE":
      return {
        label: "Saved as new",
        color: "green",
        emoji: "✓",
        headline: "Saved as a new active fact.",
        reason:
          input.plain_reason ||
          "There was no conflicting memory for this topic yet, and the source passed our trust check.",
      };
    case "UPDATE": {
      if (expl?.bitemporal_action === "EVIDENCE_ATTACHED_NO_VALUE_CHANGE") {
        return {
          label: "Replaced",
          color: "green",
          emoji: "✓",
          headline: "Confirmed existing fact with supporting evidence.",
          reason:
            input.plain_reason ||
            "This matches what MemoraX already knows, so the proof was attached without creating a duplicate version.",
        };
      }
      if (expl?.bitemporal_action === "RETROACTIVE_BITEMPORAL_UPDATE") {
        return {
          label: "Replaced",
          color: "green",
          emoji: "↻",
          headline: "Corrected past timeline without erasing history.",
          reason:
            input.plain_reason ||
            `MemoraX updated the historical record cleanly while keeping what it previously believed.${impactSuffix}`,
        };
      }
      return {
        label: "Replaced",
        color: "green",
        emoji: "↻",
        headline: "Replaced the older value and kept it as history.",
        reason:
          input.plain_reason ||
          `A trusted source provided a newer value, so the old version was archived as history.${impactSuffix}`,
      };
    }
    case "MODIFY": {
      const isAdditive = expl?.modify_subtype === "ADDITIVE";
      return {
        label: "Modified",
        color: "purple",
        emoji: "✎",
        headline: isAdditive
          ? "Added to the existing list without overwriting."
          : "Refined the existing value on the same lineage.",
        reason:
          input.plain_reason ||
          (isAdditive
            ? `Added the new item alongside existing values on this multi-value field.${impactSuffix}`
            : `Updated the existing value to a more specific version without breaking continuity.${impactSuffix}`),
      };
    }
    case "COEXIST":
      return {
        label: "Kept both",
        color: "blue",
        emoji: "⇄",
        headline: "Kept both active in separate environments.",
        reason:
          input.plain_reason ||
          "The two facts apply to different environments or contexts that do not overlap, so both stay true.",
      };
    case "REJECT":
    default:
      return {
        label: "Rejected",
        color: "red",
        emoji: "✕",
        headline: "Held for human review without changing live memory.",
        reason:
          input.plain_reason ||
          explainRejectionReason(rejCode, expl?.correlated_duplicate_detected),
      };
  }
}

export const DECISION_COLOR_CLASSES: Record<DecisionColor, string> = {
  green: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
  blue: "border-sky-500/40 bg-sky-500/15 text-sky-300",
  purple: "border-purple-500/40 bg-purple-500/15 text-purple-300",
  amber: "border-amber-500/40 bg-amber-500/15 text-amber-300",
  red: "border-rose-500/40 bg-rose-500/15 text-rose-300",
};
