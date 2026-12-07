"""Append-only event ledger and verified compensating rollback for MemoraX.

Invariants:
- Events are strictly append-only; existing event records are never deleted or mutated.
- Sequence numbers (seq_no) increase monotonically and remain gap-free across rolled-back transactions.
- Reverted status is derived from committed compensating EVENT_REVERTED events targeting
  the original event_id, never by mutating the original event record.
- Compensating rollback closes erroneous open revisions as REVERTED and inserts new ACTIVE
  revisions for the restored state inside an atomic repository transaction.
"""

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional
from uuid import UUID, uuid4

from app.models.schemas import (
    EventType,
    ImpactReport,
    IntegrityState,
    MemoryEventRecord,
    MemoryRecord,
    MemoryStatus,
    RollbackRequest,
    RollbackResponse,
    ScopeMode,
    ensure_utc,
)
from app.repositories.base import MemoryRepository

if TYPE_CHECKING:
    from app.services.impact_simulator import DependencyImpactSimulator


ELIGIBLE_ROLLBACK_EVENT_TYPES = {
    EventType.MEMORY_CREATED,
    EventType.BRANCH_COEXISTED,
    EventType.MEMORY_UPDATED,
    EventType.MEMORY_MODIFIED,
}


class EventLedgerError(Exception):
    """Raised when an append-only ledger invariant is violated."""


class EventLedger:
    """Storage-agnostic append-only ledger and rollback engine built over MemoryRepository."""

    def __init__(self, repo: MemoryRepository) -> None:
        self._repo = repo

    def append_event(self, event: MemoryEventRecord) -> MemoryEventRecord:
        """Append an immutable event inside a repository transaction.

        If an explicit seq_no is provided, verifies strict monotonicity against the
        latest committed event. Otherwise the repository assigns the next seq_no.
        """
        with self._repo.transaction():
            existing = self._repo.list_events()
            if event.seq_no is not None and existing:
                max_seq = max((e.seq_no or 0) for e in existing)
                if event.seq_no <= max_seq:
                    raise EventLedgerError(
                        f"Non-monotonic seq_no {event.seq_no} (current max is {max_seq})."
                    )
            return self._repo.append_event(event)

    def get_event(self, event_id: UUID) -> Optional[MemoryEventRecord]:
        """Retrieve a defensive copy of an event by its event_id."""
        evt = self._repo.get_event(event_id)
        return evt.model_copy(deep=True) if evt is not None else None

    def list_events(
        self,
        lineage_id: Optional[UUID] = None,
        event_type: Optional[EventType] = None,
    ) -> list[MemoryEventRecord]:
        """List events in monotonic sequence order with optional lineage/type filters."""
        events = self._repo.list_events()
        filtered = [
            e.model_copy(deep=True)
            for e in events
            if (lineage_id is None or e.primary_lineage_id == lineage_id)
            and (event_type is None or e.event_type == event_type)
        ]
        return sorted(filtered, key=lambda e: ((e.seq_no or 0), e.created_at))

    def get_events_for_lineage(self, lineage_id: UUID) -> list[MemoryEventRecord]:
        """Return all events associated with a logical memory lineage in sequence order."""
        return self.list_events(lineage_id=lineage_id)

    def get_events_targeting(self, target_event_id: UUID) -> list[MemoryEventRecord]:
        """Return all events whose target_event_id references target_event_id."""
        events = self._repo.list_events()
        matching = [
            e.model_copy(deep=True)
            for e in events
            if e.target_event_id == target_event_id
        ]
        return sorted(matching, key=lambda e: ((e.seq_no or 0), e.created_at))

    def is_event_reverted(self, event_id: UUID) -> bool:
        """Derive reverted status from committed EVENT_REVERTED compensating events.

        Does not require mutating the original event's is_reverted field.
        """
        targeting = self.get_events_targeting(event_id)
        return any(e.event_type == EventType.EVENT_REVERTED for e in targeting)

    def get_chronological_history(
        self,
        lineage_id: Optional[UUID] = None,
    ) -> list[dict]:
        """Produce a chronological audit view with derived reverted status."""
        all_events = self.list_events()
        reverted_targets = {
            e.target_event_id
            for e in all_events
            if e.event_type == EventType.EVENT_REVERTED and e.target_event_id is not None
        }

        rows = [
            e for e in all_events
            if lineage_id is None or e.primary_lineage_id == lineage_id
        ]
        return [
            {
                "seq_no": e.seq_no,
                "event_id": e.event_id,
                "event_type": e.event_type.value,
                "decision": e.decision.value if e.decision else None,
                "primary_lineage_id": e.primary_lineage_id,
                "target_event_id": e.target_event_id,
                "actor": e.actor,
                "reason": e.reason,
                "created_at": e.created_at,
                "reverted": e.event_id in reverted_targets,
                "has_before_state": e.before_state is not None,
                "has_after_state": e.after_state is not None,
                "impact_count": len(e.impact_snapshot),
            }
            for e in rows
        ]

    @staticmethod
    def _is_mutating_event(evt: MemoryEventRecord) -> bool:
        if evt.event_type not in ELIGIBLE_ROLLBACK_EVENT_TYPES:
            return False
        if evt.explanation.get("bitemporal_action") == "EVIDENCE_ATTACHED_NO_VALUE_CHANGE":
            return False
        return True

    def rollback_event(
        self,
        req: RollbackRequest,
        simulator: Optional["DependencyImpactSimulator"] = None,
        taxonomy: Optional[dict] = None,
    ) -> RollbackResponse:
        """Execute a safe, verified compensating rollback for a committed mutating event.

        Never deletes events or memory revisions, never reactivates historical rows,
        and only returns success=True after the atomic transaction commits.
        """
        from app.services.impact_simulator import DependencyImpactSimulator

        tx_now = ensure_utc(req.tx_time) if req.tx_time is not None else datetime.now(timezone.utc)

        # 1. Identify original event
        orig = self.get_event(req.event_id)
        if orig is None:
            return RollbackResponse(
                success=False,
                reverted_event_id=req.event_id,
                rejected_reason=f"Event not found: {req.event_id}",
            )

        # 2. Prevent double-rollback
        if self.is_event_reverted(orig.event_id) or orig.is_reverted:
            return RollbackResponse(
                success=False,
                reverted_event_id=orig.event_id,
                rejected_reason=f"Event {orig.event_id} has already been reverted.",
            )

        # 3. Verify rollback eligibility
        if not self._is_mutating_event(orig):
            return RollbackResponse(
                success=False,
                reverted_event_id=orig.event_id,
                rejected_reason=(
                    f"Event type {orig.event_type.value} "
                    f"({orig.explanation.get('bitemporal_action', 'non-mutating')}) is not eligible for rollback."
                ),
            )

        # 4. Detect intervening conflicting updates on the same lineage
        lineage_events = self.get_events_for_lineage(orig.primary_lineage_id)
        for later in lineage_events:
            if (later.seq_no or 0) <= (orig.seq_no or 0):
                continue
            if self.is_event_reverted(later.event_id):
                continue
            if self._is_mutating_event(later):
                return RollbackResponse(
                    success=False,
                    reverted_event_id=orig.event_id,
                    rejected_reason=(
                        f"Intervening conflicting update event {later.event_id} (seq_no={later.seq_no}) "
                        f"occurred on lineage {orig.primary_lineage_id}; rollback rejected to protect newer state."
                    ),
                )

        # 5. Reconstruct prior accepted state from snapshots
        before_slices: list[MemoryRecord] = []
        if orig.before_state and "slices" in orig.before_state:
            before_slices = [MemoryRecord.model_validate(s) for s in orig.before_state["slices"]]

        open_slices = [
            m
            for m in self._repo.list_open_tx_memories(orig.primary_lineage_id)
            if m.status in (MemoryStatus.ACTIVE, MemoryStatus.SUPERSEDED)
        ]
        if not open_slices:
            return RollbackResponse(
                success=False,
                reverted_event_id=orig.event_id,
                rejected_reason=f"No open-transaction revisions remain on lineage {orig.primary_lineage_id} to revert.",
            )

        # Verify rollback tx_now > existing open slice tx_from for slices that will be closed
        before_ids = {s.memory_id for s in before_slices}
        slices_to_close = [s for s in open_slices if s.memory_id not in before_ids]
        for s in slices_to_close:
            if tx_now <= s.tx_from:
                return RollbackResponse(
                    success=False,
                    reverted_event_id=orig.event_id,
                    rejected_reason=(
                        f"Rollback tx_time ({tx_now.isoformat()}) must be strictly after open slice "
                        f"tx_from ({s.tx_from.isoformat()})."
                    ),
                )

        # Pick reference slice for impact simulation of the restored state
        active_before = [s for s in before_slices if s.status == MemoryStatus.ACTIVE]
        if active_before:
            target_before = max(active_before, key=lambda s: s.valid_from)
            sim_value = target_before.object_value
            sim_v_from = target_before.valid_from
            sim_v_to = target_before.valid_to
            sim_ctx = target_before.context_json
            sim_scope = target_before.scope_mode
        else:
            # Reverting initial CREATE/COEXIST removal
            latest_open = max(open_slices, key=lambda s: s.valid_from)
            sim_value = "__REVERTED_REMOVAL__"
            sim_v_from = latest_open.valid_from
            sim_v_to = latest_open.valid_to
            sim_ctx = latest_open.context_json
            sim_scope = latest_open.scope_mode

        # 6. Run read-only pre-rollback impact simulation
        sim = simulator or DependencyImpactSimulator(self._repo, taxonomy=taxonomy)
        impact_report: ImpactReport = sim.simulate_change(
            target_lineage_id=orig.primary_lineage_id,
            proposed_object_value=sim_value,
            proposed_valid_from=sim_v_from,
            proposed_valid_to=sim_v_to,
            proposed_context=sim_ctx,
            proposed_scope_mode=sim_scope,
        )

        recheck_lineages = [n.lineage_id for n in impact_report.impacted_memories]

        if req.dry_run:
            return RollbackResponse(
                success=False,
                reverted_event_id=orig.event_id,
                affected_recheck_lineages=recheck_lineages,
                rejected_reason="DRY_RUN_ROLLBACK_PREVIEW",
                impact_report=impact_report,
            )

        if impact_report.requires_confirmation and not req.confirm_high_impact:
            return RollbackResponse(
                success=False,
                reverted_event_id=orig.event_id,
                affected_recheck_lineages=recheck_lineages,
                rejected_reason="AWAITING_HIGH_IMPACT_ROLLBACK_CONFIRMATION",
                impact_report=impact_report,
            )

        # 7. Atomic compensating commit
        comp_event_id = uuid4()
        open_ids = {s.memory_id for s in open_slices}
        slices_to_restore = [s for s in before_slices if s.memory_id not in open_ids]

        restored_records: list[MemoryRecord] = []
        primary_restored_id: Optional[UUID] = None
        healed_lineages: list[UUID] = []
        comp_impact_snapshot: list[dict] = []

        with self._repo.transaction():
            # Close slices created/modified by the reverted event; mark erroneous ACTIVE slice REVERTED
            for row in slices_to_close:
                new_status = MemoryStatus.REVERTED if row.status == MemoryStatus.ACTIVE else row.status
                self._repo.close_tx_window(row.memory_id, tx_to=tx_now, new_status=new_status)

            # Create brand new revision(s) restoring the prior accepted state (never reactivating old rows)
            for prev in slices_to_restore:
                new_rev = MemoryRecord(
                    memory_id=uuid4(),
                    lineage_id=prev.lineage_id,
                    branch_group_id=prev.branch_group_id,
                    subject=prev.subject,
                    predicate=prev.predicate,
                    object_value=prev.object_value,
                    raw_statement=prev.raw_statement,
                    context_json=prev.context_json,
                    scope_mode=prev.scope_mode,
                    criticality=prev.criticality,
                    status=prev.status,
                    integrity_state=prev.integrity_state,
                    confidence=prev.confidence,
                    rejection_reason=None,
                    valid_from=prev.valid_from,
                    valid_to=prev.valid_to,
                    tx_from=tx_now,
                    tx_to=None,
                    created_event_id=comp_event_id,
                )
                created = self._repo.create_memory(new_rev)
                restored_records.append(created)
                if created.status == MemoryStatus.ACTIVE:
                    primary_restored_id = created.memory_id

            # Update downstream dependents only as justified by the simulator's ImpactReport
            for node in impact_report.impacted_memories:
                dep_mem = self._repo.get_memory(node.memory_id)
                prev_int = dep_mem.integrity_state.value if dep_mem else IntegrityState.VALID.value
                self._repo.update_integrity_state(node.memory_id, node.predicted_integrity)
                comp_impact_snapshot.append(
                    {
                        "lineage_id": str(node.lineage_id),
                        "memory_id": str(node.memory_id),
                        "prev_integrity_state": prev_int,
                        "new_integrity_state": node.predicted_integrity.value,
                    }
                )

            # Clear needs_review flags caused by orig and heal unaffected dependents
            unaffected_set = set(impact_report.unaffected_lineages)
            for item in orig.impact_snapshot:
                dep_lin_str = item.get("lineage_id")
                dep_mem_str = item.get("memory_id")
                if not dep_lin_str or not dep_mem_str:
                    continue
                dep_lin = UUID(dep_lin_str)
                dep_mem_id = UUID(dep_mem_str)
                if "prev_needs_review" in item:
                    self._repo.set_needs_review(dep_mem_id, bool(item.get("prev_needs_review", False)))
                if dep_lin in unaffected_set:
                    self._repo.update_integrity_state(dep_mem_id, IntegrityState.VALID)
                    healed_lineages.append(dep_lin)

            for snap_id in impact_report.stale_query_ids:
                self._repo.update_query_snapshot_integrity(snap_id, "STALE_ANSWER")

            self._repo.append_event(
                MemoryEventRecord(
                    event_id=comp_event_id,
                    decision=None,
                    event_type=EventType.EVENT_REVERTED,
                    primary_lineage_id=orig.primary_lineage_id,
                    target_event_id=orig.event_id,
                    actor=req.actor,
                    reason=req.operator_note,
                    explanation={
                        "operator_note": req.operator_note,
                        "reverted_event_id": str(orig.event_id),
                        "impact_summary": impact_report.summary,
                    },
                    impact_snapshot=comp_impact_snapshot,
                    before_state={"slices": [s.model_dump(mode="json") for s in open_slices]},
                    after_state={"slices": [s.model_dump(mode="json") for s in restored_records]},
                    created_at=tx_now,
                )
            )

        return RollbackResponse(
            success=True,
            reverted_event_id=orig.event_id,
            compensating_event_id=comp_event_id,
            restored_memory_id=primary_restored_id,
            healed_lineages=healed_lineages,
            affected_recheck_lineages=recheck_lineages,
            rejected_reason=None,
            impact_report=impact_report,
        )
