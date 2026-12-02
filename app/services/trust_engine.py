"""Deterministic trust, provenance, and correlated-evidence engine for MemoraX.

Design principles:
- Source reliability priors are configurable illustrative priors, not ground-truth facts.
- Duplicate and correlated/forwarded evidence is detected and excluded from independent corroboration.
- Noisy-OR fusion is optional, explicitly tracks its independence assumption, and deduplicates
  correlated groups before combining scores.
- High-impact claims require verified evidence types and stricter margins before superseding active memories.
"""

from dataclasses import dataclass
import hashlib
import json
from typing import Iterable, Optional

from app.models.schemas import (
    EvidenceInput,
    EvidenceType,
    SourceConfig,
    TrustAssessment,
)


EVIDENCE_TYPE_WEIGHTS: dict[EvidenceType, float] = {
    EvidenceType.SIGNED_SPEC: 1.00,
    EvidenceType.DIRECT_LOG: 0.95,
    EvidenceType.DIRECT_ASSERTION: 0.85,
    EvidenceType.HEARSAY_RUMOR: 0.65,
}

DEFAULT_MIN_ACCEPT_CONFIDENCE = 0.50
STANDARD_CONFLICT_MARGIN = 0.05
HIGH_IMPACT_MARGIN = 0.15
HIGH_IMPACT_VERIFIED_TYPES = {EvidenceType.SIGNED_SPEC, EvidenceType.DIRECT_LOG}


@dataclass(frozen=True)
class ExistingEvidenceView:
    """Lightweight view of prior evidence records used for correlation checking."""

    claim_fingerprint: str
    origin_ref: str
    correlation_group_id: str
    author_id: Optional[str]
    item_confidence: float
    is_independent: bool = True


def compute_claim_fingerprint(
    subject: str,
    predicate: str,
    object_value: str,
    normalized_context: dict[str, list[str]],
) -> str:
    """Compute a deterministic SHA-256 fingerprint for a normalized claim and scope."""
    payload = {
        "subject": subject.strip().lower(),
        "predicate": predicate.strip().lower(),
        "object_value": object_value.strip().lower(),
        "context": {k: sorted(v) for k, v in sorted(normalized_context.items())},
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def compute_item_confidence(source: SourceConfig, evidence_type: EvidenceType) -> float:
    """Calculate bounded deterministic confidence from configurable prior and evidence weight."""
    weight = EVIDENCE_TYPE_WEIGHTS[evidence_type]
    raw = source.reliability_prior * weight
    return round(min(0.99, max(0.05, raw)), 4)


def detect_correlated_evidence(
    incoming: EvidenceInput,
    claim_fingerprint: str,
    existing_records: Iterable[ExistingEvidenceView],
) -> tuple[bool, Optional[str]]:
    """Detect whether incoming evidence is a duplicate or correlated forward of prior evidence.

    Returns (is_correlated_duplicate, correlation_reason).
    """
    incoming_corr = incoming.correlation_group_id or incoming.origin_ref

    for rec in existing_records:
        if rec.claim_fingerprint != claim_fingerprint:
            continue
        if rec.origin_ref == incoming.origin_ref:
            return True, f"Exact origin_ref duplicate: '{incoming.origin_ref}'"
        if rec.correlation_group_id == incoming_corr:
            return True, f"Correlated group / forwarded copy: '{incoming_corr}'"
        if incoming.author_id and rec.author_id and rec.author_id == incoming.author_id:
            return True, f"Same author repeating claim: '{incoming.author_id}'"

    return False, None


def compute_optional_noisy_or(records: Iterable[ExistingEvidenceView]) -> float:
    """Optional noisy-OR fusion across independent evidence groups.

    Assumptions & limitations:
    - Assumes evidence groups are conditionally independent given truth of the claim.
    - Deduplicates by correlation_group_id so forwarded copies never inflate the score.
    - Monotonic: models positive support only; competing claims are compared via margins.
    - Heuristic gating score derived from illustrative priors, not a calibrated posterior.
    """
    best_per_group: dict[str, float] = {}
    for rec in records:
        if not rec.is_independent:
            continue
        grp = rec.correlation_group_id or rec.origin_ref
        prev = best_per_group.get(grp, 0.0)
        if rec.item_confidence > prev:
            best_per_group[grp] = rec.item_confidence

    if not best_per_group:
        return 0.0

    prob_all_false = 1.0
    for conf in best_per_group.values():
        prob_all_false *= 1.0 - conf
    return round(min(0.99, max(0.0, 1.0 - prob_all_false)), 4)


def assess_incoming_trust(
    source: SourceConfig,
    evidence: EvidenceInput,
    claim_fingerprint: str,
    existing_records: Iterable[ExistingEvidenceView] = (),
    conflicting_active_confidence: Optional[float] = None,
    is_high_impact: bool = False,
    min_accept_confidence: float = DEFAULT_MIN_ACCEPT_CONFIDENCE,
) -> TrustAssessment:
    """Evaluate single-claim trust, correlation status, and conflict gate outcome."""
    item_conf = compute_item_confidence(source, evidence.evidence_type)
    is_correlated, corr_reason = detect_correlated_evidence(
        evidence, claim_fingerprint, existing_records
    )

    # Correlated / forwarded evidence does not get promoted as independent corroboration
    is_independent = not is_correlated
    effective_conf = item_conf

    # 1. Baseline floor check
    if effective_conf < min_accept_confidence:
        return TrustAssessment(
            item_confidence=item_conf,
            effective_confidence=effective_conf,
            source_prior=source.reliability_prior,
            is_illustrative_prior=source.is_illustrative_prior,
            is_independent=is_independent,
            correlated_duplicate_detected=is_correlated,
            passes_gate=False,
            rejection_reason="INSUFFICIENT_SOURCE_CONFIDENCE",
            explanation=(
                f"Confidence {effective_conf:.3f} (prior {source.reliability_prior:.2f} × "
                f"{evidence.evidence_type.value}) is below minimum threshold {min_accept_confidence:.2f}."
            ),
        )

    # 2. Conflict against an existing active memory
    if conflicting_active_confidence is not None:
        if is_high_impact and evidence.evidence_type not in HIGH_IMPACT_VERIFIED_TYPES:
            return TrustAssessment(
                item_confidence=item_conf,
                effective_confidence=effective_conf,
                source_prior=source.reliability_prior,
                is_illustrative_prior=source.is_illustrative_prior,
                is_independent=is_independent,
                correlated_duplicate_detected=is_correlated,
                passes_gate=False,
                rejection_reason="HIGH_IMPACT_REQUIRES_VERIFIED_EVIDENCE",
                explanation=(
                    f"Target memory is high-impact; evidence_type={evidence.evidence_type.value} "
                    f"is insufficient without SIGNED_SPEC or DIRECT_LOG verification."
                ),
            )

        required_margin = HIGH_IMPACT_MARGIN if is_high_impact else STANDARD_CONFLICT_MARGIN
        # High-authority verified specs/logs >= 0.85 may supersede within tolerance if active isn't strictly stronger
        high_auth_verified = (
            evidence.evidence_type in HIGH_IMPACT_VERIFIED_TYPES and effective_conf >= 0.85
        )
        passes_margin = (
            effective_conf >= (conflicting_active_confidence - required_margin)
            if high_auth_verified
            else effective_conf >= (conflicting_active_confidence + required_margin)
        )

        if not passes_margin:
            reason = (
                "HIGH_IMPACT_INSUFFICIENT_VERIFICATION"
                if is_high_impact
                else "INSUFFICIENT_TRUST_VS_ACTIVE"
            )
            return TrustAssessment(
                item_confidence=item_conf,
                effective_confidence=effective_conf,
                source_prior=source.reliability_prior,
                is_illustrative_prior=source.is_illustrative_prior,
                is_independent=is_independent,
                correlated_duplicate_detected=is_correlated,
                passes_gate=False,
                rejection_reason=reason,
                explanation=(
                    f"Incoming confidence {effective_conf:.3f} failed conflict gate against active "
                    f"{conflicting_active_confidence:.3f} (margin={required_margin:.2f}, "
                    f"high_impact={is_high_impact})."
                ),
            )

    corr_note = f" Correlated note: {corr_reason}." if is_correlated else ""
    return TrustAssessment(
        item_confidence=item_conf,
        effective_confidence=effective_conf,
        source_prior=source.reliability_prior,
        is_illustrative_prior=source.is_illustrative_prior,
        is_independent=is_independent,
        correlated_duplicate_detected=is_correlated,
        passes_gate=True,
        rejection_reason=None,
        explanation=(
            f"Passed trust gate with confidence {effective_conf:.3f} "
            f"(illustrative prior={source.reliability_prior:.2f}).{corr_note}"
        ),
    )

