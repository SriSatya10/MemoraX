"""Auditable quarantine inspection, promotion, and dismissal service for MemoraX.

Review outcomes are strictly PROMOTE and DISMISS (never replacing the four
ingestion decisions CREATE, UPDATE, COEXIST, REJECT).

Invariants:
- Original quarantined MemoryRecord, EvidenceRecord, and CLAIM_QUARANTINED event
  are always preserved untouched.
- Duplicate reviews are blocked via append-only EventLedger history.
- PROMOTE requires explicit operator_approved=True and must still pass
  deterministic trust, context, temporal, and impact-confirmation gates
  by re-entering TriageKernel.ingest(...) inside an atomic transaction.
"""

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID, uuid4

from app.models.schemas import (
    EventType,
    EvidenceInput,
    ExtractedClaim,
    IngestClaimRequest,
    IngestionDecision,
    MemoryEventRecord,
    MemoryRecord,
    MemoryStatus,
    QuarantineReviewOutcome,
    QuarantineReviewRequest,
    QuarantineReviewResponse,
    ScopeMode,
    ensure_utc,
)
from app.repositories.base import MemoryRepository
from app.services.event_ledger import EventLedger
from app.services.triage_kernel import TriageKernel


class QuarantineError(Exception):
    """Base error for quarantine inspection and review."""


class QuarantineNotFoundError(QuarantineError):
    """Raised when the requested evidence record does not exist."""


class QuarantineValidationError(QuarantineError):
    """Raised when evidence is not linked to a quarantined claim or input is invalid."""


class QuarantineAlreadyReviewedError(QuarantineError):
    """Raised when a quarantined claim has already been promoted or dismissed."""


class QuarantinePromotionRejectedError(QuarantineError):
    """Raised when promotion fails approval, verification, or high-impact gates."""


class QuarantineService:
    """Governance workflow for inspecting, dismissing, or promoting quarantined claims."""

    def __init__(
        self,
        repo: MemoryRepository,
        kernel: TriageKernel,
        ledger: EventLedger,
    ) -> None:
        self._repo = repo
        self._kernel = kernel
        self._ledger = ledger

    def _get_review_events(self, lineage_id: UUID) -> list[MemoryEventRecord]:
        return [
            e
            for e in self._ledger.get_events_for_lineage(lineage_id)
            if e.event_type in (EventType.QUARANTINE_PROMOTED, EventType.QUARANTINE_DISMISSED)
        ]

    def list_quarantined(self) -> list[dict]:
        """List all quarantined memory claims with their preserved evidence and review state."""
        items = self._repo.list_quarantined_with_evidence()
        results: list[dict] = []
        for mem, ev_list in items:
            events = self._ledger.get_events_for_lineage(mem.lineage_id)
            orig_evt = next(
                (e for e in events if e.event_type == EventType.CLAIM_QUARANTINED),
                None,
            )
            review_evt = next(
                (
                    e
                    for e in events
                    if e.event_type in (EventType.QUARANTINE_PROMOTED, EventType.QUARANTINE_DISMISSED)
                ),
                None,
            )
            results.append(
                {
                    "memory": mem,
                    "evidence": ev_list,
                    "original_quarantine_event_id": orig_evt.event_id if orig_evt else None,
                    "reviewed": review_evt is not None,
                    "review_event": review_evt,
                }
            )
        return results

    def review_evidence(
        self,
        evidence_id: UUID,
        req: QuarantineReviewRequest,
    ) -> QuarantineReviewResponse:
        """Review a quarantined claim via its evidence_id (PROMOTE or DISMISS)."""
        ev = self._repo.get_evidence(evidence_id)
        if ev is None:
            raise QuarantineNotFoundError(f"Evidence record not found: {evidence_id}")

        lineage_mems = self._repo.list_memories_by_lineage(ev.lineage_id)
        mem: Optional[MemoryRecord] = None
        if ev.memory_id is not None:
            mem = next((m for m in lineage_mems if m.memory_id == ev.memory_id), None)
        if mem is None:
            mem = next((m for m in lineage_mems if m.status == MemoryStatus.QUARANTINED), None)

        if mem is None or mem.status != MemoryStatus.QUARANTINED:
            raise QuarantineValidationError(
                f"Evidence {evidence_id} is not associated with a QUARANTINED memory claim."
            )

        lineage_events = self._ledger.get_events_for_lineage(mem.lineage_id)
        orig_q_evt = next(
            (e for e in lineage_events if e.event_type == EventType.CLAIM_QUARANTINED),
            None,
        )

        # Duplicate review prevention via append-only EventLedger
        prior_reviews = self._get_review_events(mem.lineage_id)
        if orig_q_evt is not None:
            targeting_reviews = [
                e
                for e in self._ledger.get_events_targeting(orig_q_evt.event_id)
                if e.event_type in (EventType.QUARANTINE_PROMOTED, EventType.QUARANTINE_DISMISSED)
            ]
            prior_reviews = prior_reviews or targeting_reviews

        if prior_reviews:
            raise QuarantineAlreadyReviewedError(
                f"Quarantined claim {mem.lineage_id} has already been reviewed "
                f"(event {prior_reviews[0].event_id}, {prior_reviews[0].event_type.value})."
            )

        review_ts = (
            ensure_utc(req.reviewed_at)
            if req.reviewed_at is not None
            else datetime.now(timezone.utc)
        )
        orig_q_id = orig_q_evt.event_id if orig_q_evt else None

        # ------------------------------------------------------------------
        # DISMISS: keep out of active memory, preserve records, log immutable event
        # ------------------------------------------------------------------
        if req.outcome == QuarantineReviewOutcome.DISMISS:
            review_event_id = uuid4()
            with self._repo.transaction():
                self._ledger.append_event(
                    MemoryEventRecord(
                        event_id=review_event_id,
                        decision=None,
                        event_type=EventType.QUARANTINE_DISMISSED,
                        primary_lineage_id=mem.lineage_id,
                        target_event_id=orig_q_id,
                        actor=req.reviewer,
                        reason=req.reason,
                        explanation={
                            "review_outcome": QuarantineReviewOutcome.DISMISS.value,
                            "evidence_id": str(ev.evidence_id),
                            "original_quarantine_event_id": str(orig_q_id) if orig_q_id else None,
                            "reason": req.reason,
                        },
                        before_state={"quarantined_memory": mem.model_dump(mode="json")},
                        after_state={
                            "quarantined_memory": mem.model_dump(mode="json"),
                            "disposition": "DISMISSED_KEPT_OUT_OF_ACTIVE_MEMORY",
                        },
                        created_at=review_ts,
                    )
                )

            return QuarantineReviewResponse(
                success=True,
                evidence_id=ev.evidence_id,
                quarantined_lineage_id=mem.lineage_id,
                quarantined_memory_id=mem.memory_id,
                original_quarantine_event_id=orig_q_id,
                outcome=QuarantineReviewOutcome.DISMISS,
                review_event_id=review_event_id,
            )

        # ------------------------------------------------------------------
        # PROMOTE: require explicit approval + verified trust/context/impact gating
        # ------------------------------------------------------------------
        if not req.operator_approved:
            raise QuarantinePromotionRejectedError(
                "Explicit operator approval (operator_approved=True) is required to promote a quarantined claim."
            )

        effective_context = (
            req.context_override if req.context_override is not None else mem.context_json
        )
        effective_scope = (
            req.scope_mode_override
            if req.scope_mode_override is not None
            else (ScopeMode.EXPLICIT if req.context_override is not None else mem.scope_mode)
        )

        effective_ev = req.verification_evidence or EvidenceInput(
            source_name=ev.source_name,
            author_id=ev.author_id,
            origin_ref=ev.origin_ref,
            correlation_group_id=ev.correlation_group_id,
            evidence_type=ev.evidence_type,
            raw_text=ev.raw_text,
        )

        promoted_claim = ExtractedClaim(
            subject=mem.subject,
            predicate=mem.predicate,
            object_value=mem.object_value,
            raw_statement=mem.raw_statement,
            context=effective_context,
            scope_mode=effective_scope,
            valid_from=mem.valid_from,
            valid_to=mem.valid_to,
            criticality=mem.criticality,
        )

        review_event_id = uuid4()
        with self._repo.transaction():
            ingest_resp = self._kernel.ingest(
                IngestClaimRequest(
                    claim=promoted_claim,
                    evidence=effective_ev,
                    observed_at=review_ts,
                    dry_run=False,
                    confirm_high_impact=req.confirm_high_impact,
                )
            )

            if ingest_resp.decision == IngestionDecision.REJECT:
                raise QuarantinePromotionRejectedError(
                    f"Promotion rejected by deterministic governance gates: "
                    f"{ingest_resp.explanation.rejection_reason or 'INSUFFICIENT_VERIFICATION'}."
                )

            if not ingest_resp.committed:
                raise QuarantinePromotionRejectedError(
                    f"Promotion could not commit ({ingest_resp.explanation.bitemporal_action}); "
                    f"confirm_high_impact=True may be required."
                )

            self._ledger.append_event(
                MemoryEventRecord(
                    event_id=review_event_id,
                    decision=None,
                    event_type=EventType.QUARANTINE_PROMOTED,
                    primary_lineage_id=mem.lineage_id,
                    target_event_id=orig_q_id,
                    actor=req.reviewer,
                    reason=req.reason,
                    explanation={
                        "review_outcome": QuarantineReviewOutcome.PROMOTE.value,
                        "evidence_id": str(ev.evidence_id),
                        "verification_origin_ref": effective_ev.origin_ref,
                        "ingest_decision": ingest_resp.decision.value,
                        "ingest_event_id": str(ingest_resp.event_id),
                        "original_quarantine_event_id": str(orig_q_id) if orig_q_id else None,
                    },
                    before_state={"quarantined_memory": mem.model_dump(mode="json")},
                    after_state={
                        "promoted_lineage_id": str(ingest_resp.lineage_id),
                        "promoted_memory_id": str(ingest_resp.memory_id),
                        "ingest_decision": ingest_resp.decision.value,
                        "ingest_event_id": str(ingest_resp.event_id),
                    },
                    created_at=review_ts,
                )
            )

        return QuarantineReviewResponse(
            success=True,
            evidence_id=ev.evidence_id,
            quarantined_lineage_id=mem.lineage_id,
            quarantined_memory_id=mem.memory_id,
            original_quarantine_event_id=orig_q_id,
            outcome=QuarantineReviewOutcome.PROMOTE,
            review_event_id=review_event_id,
            promoted_ingest_result=ingest_resp,
        )

