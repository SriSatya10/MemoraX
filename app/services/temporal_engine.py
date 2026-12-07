"""Deterministic bitemporal engine for MemoraX.

Tracks two orthogonal timelines using half-open [start, end) UTC intervals,
where None represents an unbounded (+infinity) upper bound:
- World Time: [valid_from, valid_to) — when a fact holds in reality.
- Knowledge Time: [tx_from, tx_to) — when MemoraX believed that exact slice.

All mutations run atomically inside MemoryRepository.transaction() and never
delete or overwrite historical knowledge snapshots.
"""

from datetime import datetime
from typing import Optional
from uuid import UUID, uuid4

from app.models.schemas import (
    BitemporalQueryRequest,
    BitemporalQueryResponse,
    ContextRelation,
    ExtractedClaim,
    IntegrityState,
    KnowledgeLagDiff,
    MemoryRecord,
    MemoryStatus,
    ScopeMode,
    ensure_utc,
)
from app.repositories.base import MemoryRepository
from app.services.canonicalizer import canonicalize_predicate, canonicalize_subject
from app.services.context_engine import classify_context, normalize_envelope


class TemporalError(Exception):
    """Base error for temporal validation or slicing failures."""


class TemporalValidationError(TemporalError):
    """Raised on invalid timestamps, inverted intervals, or missing targets."""


class TemporalConflictError(TemporalError):
    """Raised when mutually exclusive slices overlap in compatible/ambiguous context."""


def is_in_half_open(
    point: datetime,
    start: datetime,
    end: Optional[datetime],
) -> bool:
    """Return True iff start <= point < end (with end=None meaning unbounded)."""
    p = ensure_utc(point)
    s = ensure_utc(start)
    if p < s:
        return False
    if end is None:
        return True
    e = ensure_utc(end)
    return p < e


def intervals_overlap(
    start1: datetime,
    end1: Optional[datetime],
    start2: datetime,
    end2: Optional[datetime],
) -> bool:
    """Return True iff half-open intervals [start1, end1) and [start2, end2) intersect."""
    s1 = ensure_utc(start1)
    s2 = ensure_utc(start2)
    e1 = ensure_utc(end1) if end1 is not None else None
    e2 = ensure_utc(end2) if end2 is not None else None

    cond1 = True if e1 is None else (s2 < e1)
    cond2 = True if e2 is None else (s1 < e2)
    return cond1 and cond2


def _upper_gt(a: Optional[datetime], b: Optional[datetime]) -> bool:
    """Return True iff upper bound a > b, treating None as +infinity."""
    if b is None:
        return False
    if a is None:
        return True
    return ensure_utc(a) > ensure_utc(b)


def _validate_interval(start: datetime, end: Optional[datetime], label: str) -> tuple[datetime, Optional[datetime]]:
    s_utc = ensure_utc(start)
    e_utc = ensure_utc(end) if end is not None else None
    if e_utc is not None and s_utc >= e_utc:
        raise TemporalValidationError(
            f"Invalid {label} interval [{s_utc.isoformat()}, {e_utc.isoformat()}): start must be < end."
        )
    return s_utc, e_utc


class TemporalEngine:
    """Storage-agnostic bitemporal engine operating over MemoryRepository."""

    def __init__(self, repo: MemoryRepository, taxonomy: Optional[dict] = None) -> None:
        self._repo = repo
        self._taxonomy = taxonomy

    def validate_no_overlapping_slices(
        self,
        subject: str,
        predicate: str,
        context_json: dict[str, list[str]],
        scope_mode: ScopeMode,
        valid_from: datetime,
        valid_to: Optional[datetime],
        exclude_lineage_id: Optional[UUID] = None,
    ) -> None:
        """Ensure a slice does not overlap active/superseded open-tx slices in compatible or ambiguous context."""
        incoming_env = normalize_envelope(context_json, scope_mode, taxonomy=self._taxonomy)
        canon_subj = canonicalize_subject(subject)
        canon_pred = canonicalize_predicate(predicate)
        candidates = [
            m
            for m in self._repo.find_memories(open_tx_only=True)
            if canonicalize_subject(m.subject) == canon_subj
            and canonicalize_predicate(m.predicate) == canon_pred
        ]

        for existing in candidates:
            if existing.status not in (MemoryStatus.ACTIVE, MemoryStatus.SUPERSEDED):
                continue
            if exclude_lineage_id is not None and existing.lineage_id == exclude_lineage_id:
                continue
            if not intervals_overlap(valid_from, valid_to, existing.valid_from, existing.valid_to):
                continue

            existing_env = normalize_envelope(
                existing.context_json, existing.scope_mode, taxonomy=self._taxonomy
            )
            ctx_cmp = classify_context(incoming_env, existing_env, taxonomy=self._taxonomy)

            if ctx_cmp.relation == ContextRelation.DISJOINT:
                continue
            if (
                ctx_cmp.sub_relation == "GLOBAL_VS_SPECIFIC"
                and existing_env.scope_mode == ScopeMode.GLOBAL_WILDCARD
                and incoming_env.scope_mode == ScopeMode.EXPLICIT
            ):
                continue
            if ctx_cmp.relation == ContextRelation.UNKNOWN:
                raise TemporalConflictError(
                    f"Ambiguous context cannot be treated as disjoint during temporal overlap: {ctx_cmp.detail}"
                )
            raise TemporalConflictError(
                f"Overlapping valid-time interval in compatible context with lineage {existing.lineage_id}."
            )

    def create_initial_slice(
        self,
        claim: ExtractedClaim,
        confidence: float,
        valid_from: datetime,
        tx_from: datetime,
        valid_to: Optional[datetime] = None,
        lineage_id: Optional[UUID] = None,
        branch_group_id: Optional[UUID] = None,
        status: MemoryStatus = MemoryStatus.ACTIVE,
        created_event_id: Optional[UUID] = None,
    ) -> MemoryRecord:
        """Create the first bitemporal slice for a logical lineage atomically."""
        v_from, v_to = _validate_interval(valid_from, valid_to, "valid_time")
        t_from, _ = _validate_interval(tx_from, None, "tx_time")
        env = normalize_envelope(claim.context, claim.scope_mode, taxonomy=self._taxonomy)

        with self._repo.transaction():
            self.validate_no_overlapping_slices(
                subject=claim.subject,
                predicate=claim.predicate,
                context_json=env.attrs,
                scope_mode=env.scope_mode,
                valid_from=v_from,
                valid_to=v_to,
                exclude_lineage_id=lineage_id,
            )

            record = MemoryRecord(
                memory_id=uuid4(),
                lineage_id=lineage_id or uuid4(),
                branch_group_id=branch_group_id or uuid4(),
                subject=claim.subject,
                predicate=claim.predicate,
                object_value=claim.object_value,
                raw_statement=claim.raw_statement,
                context_json=env.attrs,
                scope_mode=env.scope_mode,
                criticality=claim.criticality,
                status=status,
                integrity_state=IntegrityState.VALID,
                confidence=confidence,
                valid_from=v_from,
                valid_to=v_to,
                tx_from=t_from,
                tx_to=None,
                created_event_id=created_event_id,
            )
            return self._repo.create_memory(record)

    def apply_forward_update(
        self,
        lineage_id: UUID,
        new_object_value: str,
        new_raw_statement: str,
        new_confidence: float,
        effective_at: datetime,
        recorded_at: datetime,
        criticality: Optional[str] = None,
        created_event_id: Optional[UUID] = None,
    ) -> list[MemoryRecord]:
        """Apply a forward-in-time update (effective_at >= current active valid_from)."""
        eff_utc = ensure_utc(effective_at)
        rec_utc = ensure_utc(recorded_at)

        open_slices = self._repo.list_open_tx_memories(lineage_id)
        active_slices = [s for s in open_slices if s.status == MemoryStatus.ACTIVE]
        if not active_slices:
            raise TemporalValidationError(f"No open ACTIVE slice found for lineage {lineage_id}.")

        latest_active = max(active_slices, key=lambda s: s.valid_from)
        if eff_utc < latest_active.valid_from:
            raise TemporalValidationError(
                f"Forward update effective_at ({eff_utc.isoformat()}) cannot precede current active valid_from "
                f"({latest_active.valid_from.isoformat()}); use apply_bitemporal_correction for retroactive updates."
            )

        return self.apply_bitemporal_correction(
            lineage_id=lineage_id,
            new_object_value=new_object_value,
            new_raw_statement=new_raw_statement,
            new_confidence=new_confidence,
            valid_from=eff_utc,
            valid_to=None,
            tx_from=rec_utc,
            criticality=criticality,
            created_event_id=created_event_id,
        )

    def apply_bitemporal_correction(
        self,
        lineage_id: UUID,
        new_object_value: str,
        new_raw_statement: str,
        new_confidence: float,
        valid_from: datetime,
        tx_from: datetime,
        valid_to: Optional[datetime] = None,
        criticality: Optional[str] = None,
        created_event_id: Optional[UUID] = None,
    ) -> list[MemoryRecord]:
        """Apply a forward, retroactive, or late-arriving bounded correction atomically.

        Preserves all prior knowledge snapshots by closing tx_to = tx_from on overlapping
        open slices (never mutating valid_from/valid_to on historical rows) and emitting
        non-overlapping before/during/after slices in the new knowledge snapshot.
        """
        v_from, v_to = _validate_interval(valid_from, valid_to, "valid_time")
        t_from, _ = _validate_interval(tx_from, None, "tx_time")

        with self._repo.transaction():
            open_slices = self._repo.list_open_tx_memories(lineage_id)
            valid_open = [
                s for s in open_slices if s.status in (MemoryStatus.ACTIVE, MemoryStatus.SUPERSEDED)
            ]
            if not valid_open:
                raise TemporalValidationError(f"No open slices found for lineage {lineage_id}.")

            template = valid_open[0]

            # Validate against other mutually exclusive lineages in compatible contexts
            self.validate_no_overlapping_slices(
                subject=template.subject,
                predicate=template.predicate,
                context_json=template.context_json,
                scope_mode=template.scope_mode,
                valid_from=v_from,
                valid_to=v_to,
                exclude_lineage_id=lineage_id,
            )

            overlapping = sorted(
                [
                    s
                    for s in valid_open
                    if intervals_overlap(s.valid_from, s.valid_to, v_from, v_to)
                ],
                key=lambda s: s.valid_from,
            )

            created_rows: list[MemoryRecord] = []
            max_existing_end = None
            has_open_existing_after = False

            for row in overlapping:
                if t_from <= row.tx_from:
                    raise TemporalValidationError(
                        f"Correction tx_from ({t_from.isoformat()}) must be strictly after existing slice "
                        f"tx_from ({row.tx_from.isoformat()})."
                    )

                # Close previous knowledge-time snapshot (valid_from/valid_to remain untouched)
                self._repo.close_tx_window(row.memory_id, tx_to=t_from)

                # Before segment: [row.valid_from, v_from)
                if row.valid_from < v_from:
                    before_slice = MemoryRecord(
                        memory_id=uuid4(),
                        lineage_id=row.lineage_id,
                        branch_group_id=row.branch_group_id,
                        subject=row.subject,
                        predicate=row.predicate,
                        object_value=row.object_value,
                        raw_statement=row.raw_statement,
                        context_json=row.context_json,
                        scope_mode=row.scope_mode,
                        criticality=row.criticality,
                        status=MemoryStatus.SUPERSEDED,
                        integrity_state=row.integrity_state,
                        confidence=row.confidence,
                        valid_from=row.valid_from,
                        valid_to=v_from,
                        tx_from=t_from,
                        tx_to=None,
                        created_event_id=row.created_event_id,
                    )
                    created_rows.append(self._repo.create_memory(before_slice))

                # After segment: [v_to, row.valid_to) if bounded new fact stops before existing upper bound
                if v_to is not None and _upper_gt(row.valid_to, v_to):
                    after_status = MemoryStatus.ACTIVE if row.valid_to is None else row.status
                    after_slice = MemoryRecord(
                        memory_id=uuid4(),
                        lineage_id=row.lineage_id,
                        branch_group_id=row.branch_group_id,
                        subject=row.subject,
                        predicate=row.predicate,
                        object_value=row.object_value,
                        raw_statement=row.raw_statement,
                        context_json=row.context_json,
                        scope_mode=row.scope_mode,
                        criticality=row.criticality,
                        status=after_status,
                        integrity_state=row.integrity_state,
                        confidence=row.confidence,
                        valid_from=v_to,
                        valid_to=row.valid_to,
                        tx_from=t_from,
                        tx_to=None,
                        created_event_id=row.created_event_id,
                    )
                    created_rows.append(self._repo.create_memory(after_slice))
                    has_open_existing_after = True

                if row.valid_to is None:
                    max_existing_end = None
                elif max_existing_end is not None and row.valid_to > max_existing_end:
                    max_existing_end = row.valid_to

            # Determine lifecycle status of the inserted [v_from, v_to) slice
            has_later_open_slice = any(
                s not in overlapping and v_to is not None and s.valid_from >= v_to
                for s in valid_open
            )
            if v_to is None:
                during_status = MemoryStatus.ACTIVE
            elif has_open_existing_after or has_later_open_slice or v_to <= t_from:
                during_status = MemoryStatus.SUPERSEDED
            else:
                during_status = MemoryStatus.ACTIVE

            during_slice = MemoryRecord(
                memory_id=uuid4(),
                lineage_id=template.lineage_id,
                branch_group_id=template.branch_group_id,
                subject=template.subject,
                predicate=template.predicate,
                object_value=new_object_value,
                raw_statement=new_raw_statement,
                context_json=template.context_json,
                scope_mode=template.scope_mode,
                criticality=criticality if criticality is not None else template.criticality,
                status=during_status,
                integrity_state=IntegrityState.VALID,
                confidence=new_confidence,
                valid_from=v_from,
                valid_to=v_to,
                tx_from=t_from,
                tx_to=None,
                created_event_id=created_event_id,
            )
            created_rows.append(self._repo.create_memory(during_slice))

            # Defensive check: confirm open-tx slices for this lineage remain pairwise disjoint
            self._assert_lineage_slices_disjoint(lineage_id)

            return sorted(created_rows, key=lambda r: r.valid_from)

    def _assert_lineage_slices_disjoint(self, lineage_id: UUID) -> None:
        open_slices = sorted(
            [
                s
                for s in self._repo.list_open_tx_memories(lineage_id)
                if s.status in (MemoryStatus.ACTIVE, MemoryStatus.SUPERSEDED)
            ],
            key=lambda s: s.valid_from,
        )
        for idx in range(len(open_slices) - 1):
            curr = open_slices[idx]
            nxt = open_slices[idx + 1]
            if intervals_overlap(curr.valid_from, curr.valid_to, nxt.valid_from, nxt.valid_to):
                raise TemporalConflictError(
                    f"Internal invariant violated: overlapping open slices detected for lineage {lineage_id}."
                )

    def query_at(
        self,
        world_time: datetime,
        knowledge_time: Optional[datetime] = None,
        lineage_id: Optional[UUID] = None,
        subject: Optional[str] = None,
        predicate: Optional[str] = None,
        context_filter: Optional[dict[str, list[str]]] = None,
    ) -> list[MemoryRecord]:
        """Query records satisfying valid_from <= world_time < valid_to AND tx_from <= knowledge_time < tx_to.

        When knowledge_time is None, queries the current knowledge snapshot (tx_to is None).
        Reconstructs truth strictly from bitemporal intervals (including SUPERSEDED historical slices),
        excluding QUARANTINED and REVERTED records.
        """
        w_utc = ensure_utc(world_time)
        k_utc = ensure_utc(knowledge_time) if knowledge_time is not None else None

        if lineage_id is not None:
            pool = self._repo.list_memories_by_lineage(lineage_id)
        elif subject is not None or predicate is not None:
            canon_subj = canonicalize_subject(subject) if subject is not None else None
            canon_pred = canonicalize_predicate(predicate) if predicate is not None else None
            pool = [
                m
                for m in self._repo.list_all_memories()
                if (canon_subj is None or canonicalize_subject(m.subject) == canon_subj)
                and (canon_pred is None or canonicalize_predicate(m.predicate) == canon_pred)
            ]
        else:
            pool = self._repo.list_all_memories()

        filter_env = (
            normalize_envelope(context_filter, ScopeMode.EXPLICIT, taxonomy=self._taxonomy)
            if context_filter is not None
            else None
        )

        matches: list[MemoryRecord] = []
        for mem in pool:
            if mem.status == MemoryStatus.QUARANTINED:
                continue
            if mem.status == MemoryStatus.REVERTED and (k_utc is None or mem.tx_to is None):
                continue
            if not is_in_half_open(w_utc, mem.valid_from, mem.valid_to):
                continue
            if k_utc is None:
                if mem.tx_to is not None:
                    continue
            else:
                if not is_in_half_open(k_utc, mem.tx_from, mem.tx_to):
                    continue

            if filter_env is not None:
                mem_env = normalize_envelope(
                    mem.context_json, mem.scope_mode, taxonomy=self._taxonomy
                )
                cmp_res = classify_context(filter_env, mem_env, taxonomy=self._taxonomy)
                if cmp_res.relation != ContextRelation.OVERLAPPING:
                    continue

            matches.append(mem)

        return sorted(matches, key=lambda m: (m.subject, m.predicate, m.valid_from, m.tx_from))

    def compare_knowledge_lag(
        self,
        world_time: datetime,
        earlier_knowledge_time: datetime,
        current_knowledge_time: Optional[datetime] = None,
        lineage_id: Optional[UUID] = None,
        subject: Optional[str] = None,
        predicate: Optional[str] = None,
    ) -> list[KnowledgeLagDiff]:
        """Compare what MemoraX believed at earlier_knowledge_time vs. current_knowledge_time (or now) for world_time."""
        w_utc = ensure_utc(world_time)
        t_early = ensure_utc(earlier_knowledge_time)
        t_curr = ensure_utc(current_knowledge_time) if current_knowledge_time is not None else None

        earlier_rows = self.query_at(
            world_time=w_utc,
            knowledge_time=t_early,
            lineage_id=lineage_id,
            subject=subject,
            predicate=predicate,
        )
        current_rows = self.query_at(
            world_time=w_utc,
            knowledge_time=t_curr,
            lineage_id=lineage_id,
            subject=subject,
            predicate=predicate,
        )

        earlier_by_lineage = {r.lineage_id: r for r in earlier_rows}
        current_by_lineage = {r.lineage_id: r for r in current_rows}
        all_lineages = sorted(
            set(earlier_by_lineage.keys()) | set(current_by_lineage.keys()),
            key=lambda u: str(u),
        )

        diffs: list[KnowledgeLagDiff] = []
        for lin in all_lineages:
            prev_row = earlier_by_lineage.get(lin)
            curr_row = current_by_lineage.get(lin)

            prev_val = prev_row.object_value if prev_row else None
            curr_val = curr_row.object_value if curr_row else None
            if prev_val == curr_val:
                continue

            ref_row = curr_row or prev_row
            assert ref_row is not None
            became_true_at = curr_row.valid_from if curr_row else None
            corrected_at_tx = curr_row.tx_from if curr_row else (prev_row.tx_to if prev_row else None)

            if curr_row and prev_row:
                lag_days = (curr_row.tx_from - curr_row.valid_from).total_seconds() / 86400.0
                explanation = (
                    f"At knowledge time {t_early.isoformat()}, MemoraX believed '{prev_val}' for world time "
                    f"{w_utc.isoformat()}. MemoraX learned at {curr_row.tx_from.isoformat()} that '{curr_val}' "
                    f"became true at {curr_row.valid_from.isoformat()} (knowledge lag: {lag_days:.1f} days)."
                )
            elif curr_row and not prev_row:
                explanation = (
                    f"At knowledge time {t_early.isoformat()}, MemoraX had no belief for world time "
                    f"{w_utc.isoformat()}. MemoraX learned at {curr_row.tx_from.isoformat()} that '{curr_val}' "
                    f"was effective from {curr_row.valid_from.isoformat()}."
                )
            else:
                explanation = (
                    f"At knowledge time {t_early.isoformat()}, MemoraX believed '{prev_val}' for world time "
                    f"{w_utc.isoformat()}, which was no longer held by {corrected_at_tx.isoformat() if corrected_at_tx else 'current snapshot'}."
                )

            diffs.append(
                KnowledgeLagDiff(
                    lineage_id=lin,
                    subject=ref_row.subject,
                    predicate=ref_row.predicate,
                    believed_then_value=prev_val,
                    known_now_value=curr_val,
                    became_true_at=became_true_at,
                    corrected_at_tx=corrected_at_tx,
                    explanation=explanation,
                )
            )

        return diffs

    def query_bitemporal(
        self,
        request: BitemporalQueryRequest,
        current_knowledge_time: Optional[datetime] = None,
    ) -> BitemporalQueryResponse:
        """Execute a BitemporalQueryRequest and include Knowledge Lag diffs vs. current knowledge."""
        memories = self.query_at(
            world_time=request.world_time,
            knowledge_time=request.knowledge_time,
            subject=request.subject,
            predicate=request.predicate,
            context_filter=request.context_filter,
        )
        diffs = self.compare_knowledge_lag(
            world_time=request.world_time,
            earlier_knowledge_time=request.knowledge_time,
            current_knowledge_time=current_knowledge_time,
            subject=request.subject,
            predicate=request.predicate,
        )
        return BitemporalQueryResponse(
            world_time=request.world_time,
            knowledge_time=request.knowledge_time,
            memories=memories,
            knowledge_lag_diffs=diffs,
        )

