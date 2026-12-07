"""In-memory implementation of MemoryRepository with atomic snapshot transactions.

Designed to mirror relational persistence semantics accurately:
- Returns deep copies on reads and writes so external mutation cannot corrupt stored state.
- Supports atomic copy-on-write transactions via context manager.
- Enforces storage invariants (unique IDs, monotonic tx_to > tx_from, no deletion).
- Contains zero domain/triage business logic.
"""

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from typing import Iterator, Literal, Optional
from uuid import UUID, uuid4

from app.models.schemas import (
    EdgeRecord,
    EvidenceRecord,
    IntegrityState,
    MemoryEventRecord,
    MemoryRecord,
    MemoryStatus,
    QuerySnapshotRecord,
    SourceConfig,
    ensure_utc,
)
from app.repositories.base import RepositoryError


@dataclass
class _RepoSnapshot:
    """Internal state snapshot used for atomic rollback on failed transactions."""

    sources: dict[str, SourceConfig]
    memories: dict[UUID, MemoryRecord]
    memory_order: list[UUID]
    evidence: list[EvidenceRecord]
    edges: dict[tuple[UUID, UUID, str], EdgeRecord]
    events: dict[UUID, MemoryEventRecord]
    event_order: list[UUID]
    next_seq_no: int
    query_snapshots: dict[UUID, QuerySnapshotRecord]


class InMemoryMemoryRepository:
    """Pure-Python repository implementing MemoryRepository with atomic transactions."""

    def __init__(self, initial_sources: Optional[list[SourceConfig]] = None) -> None:
        self._sources: dict[str, SourceConfig] = {}
        self._memories: dict[UUID, MemoryRecord] = {}
        self._memory_order: list[UUID] = []
        self._evidence: list[EvidenceRecord] = []
        self._edges: dict[tuple[UUID, UUID, str], EdgeRecord] = {}
        self._events: dict[UUID, MemoryEventRecord] = {}
        self._event_order: list[UUID] = []
        self._next_seq_no: int = 1
        self._query_snapshots: dict[UUID, QuerySnapshotRecord] = {}
        self._tx_stack: list[_RepoSnapshot] = []

        if initial_sources:
            for src in initial_sources:
                self.upsert_source(src)

    def _capture_snapshot(self) -> _RepoSnapshot:
        return _RepoSnapshot(
            sources=deepcopy(self._sources),
            memories=deepcopy(self._memories),
            memory_order=list(self._memory_order),
            evidence=deepcopy(self._evidence),
            edges=deepcopy(self._edges),
            events=deepcopy(self._events),
            event_order=list(self._event_order),
            next_seq_no=self._next_seq_no,
            query_snapshots=deepcopy(self._query_snapshots),
        )

    def _restore_snapshot(self, snap: _RepoSnapshot) -> None:
        self._sources = snap.sources
        self._memories = snap.memories
        self._memory_order = snap.memory_order
        self._evidence = snap.evidence
        self._edges = snap.edges
        self._events = snap.events
        self._event_order = snap.event_order
        self._next_seq_no = snap.next_seq_no
        self._query_snapshots = snap.query_snapshots

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Execute a block atomically; restore exact prior state if any exception occurs."""
        snapshot = self._capture_snapshot()
        self._tx_stack.append(snapshot)
        try:
            yield
        except Exception:
            self._restore_snapshot(snapshot)
            raise
        finally:
            if self._tx_stack and self._tx_stack[-1] is snapshot:
                self._tx_stack.pop()

    # --- Sources ---
    def upsert_source(self, source: SourceConfig) -> SourceConfig:
        stored = source.model_copy(deep=True)
        if stored.source_id is None:
            existing = self._sources.get(stored.name)
            stored.source_id = existing.source_id if existing else uuid4()
        self._sources[stored.name] = stored
        return stored.model_copy(deep=True)

    def get_source(self, name: str) -> Optional[SourceConfig]:
        found = self._sources.get(name)
        return found.model_copy(deep=True) if found else None

    def list_sources(self) -> list[SourceConfig]:
        return [s.model_copy(deep=True) for s in self._sources.values()]

    # --- Memories ---
    def create_memory(self, memory: MemoryRecord) -> MemoryRecord:
        if memory.memory_id in self._memories:
            raise RepositoryError(f"Duplicate memory_id: {memory.memory_id}")
        stored = memory.model_copy(deep=True)
        self._memories[stored.memory_id] = stored
        self._memory_order.append(stored.memory_id)
        return stored.model_copy(deep=True)

    def get_memory(self, memory_id: UUID) -> Optional[MemoryRecord]:
        found = self._memories.get(memory_id)
        return found.model_copy(deep=True) if found else None

    def list_memories_by_lineage(self, lineage_id: UUID) -> list[MemoryRecord]:
        return [
            self._memories[mid].model_copy(deep=True)
            for mid in self._memory_order
            if self._memories[mid].lineage_id == lineage_id
        ]

    def list_open_tx_memories(self, lineage_id: UUID) -> list[MemoryRecord]:
        return [
            self._memories[mid].model_copy(deep=True)
            for mid in self._memory_order
            if self._memories[mid].lineage_id == lineage_id and self._memories[mid].tx_to is None
        ]

    def find_memories(
        self,
        subject: Optional[str] = None,
        predicate: Optional[str] = None,
        status: Optional[MemoryStatus] = None,
        open_tx_only: bool = False,
    ) -> list[MemoryRecord]:
        subj_norm = subject.strip().lower() if subject is not None else None
        pred_norm = predicate.strip().lower() if predicate is not None else None

        results: list[MemoryRecord] = []
        for mid in self._memory_order:
            mem = self._memories[mid]
            if subj_norm is not None and mem.subject.strip().lower() != subj_norm:
                continue
            if pred_norm is not None and mem.predicate.strip().lower() != pred_norm:
                continue
            if status is not None and mem.status != status:
                continue
            if open_tx_only and mem.tx_to is not None:
                continue
            results.append(mem.model_copy(deep=True))
        return results

    def list_all_memories(self) -> list[MemoryRecord]:
        return [self._memories[mid].model_copy(deep=True) for mid in self._memory_order]

    def close_tx_window(
        self,
        memory_id: UUID,
        tx_to: datetime,
        new_status: Optional[MemoryStatus] = None,
    ) -> MemoryRecord:
        mem = self._memories.get(memory_id)
        if mem is None:
            raise RepositoryError(f"Memory revision not found: {memory_id}")
        if mem.tx_to is not None:
            raise RepositoryError(f"Memory revision {memory_id} already has closed tx_to={mem.tx_to.isoformat()}")

        tx_to_utc = ensure_utc(tx_to)
        if tx_to_utc <= mem.tx_from:
            raise RepositoryError(
                f"tx_to ({tx_to_utc.isoformat()}) must be strictly after tx_from ({mem.tx_from.isoformat()})"
            )

        updated = mem.model_copy(
            update={
                "tx_to": tx_to_utc,
                "status": new_status if new_status is not None else mem.status,
            },
            deep=True,
        )
        self._memories[memory_id] = updated
        return updated.model_copy(deep=True)

    def update_integrity_state(
        self,
        memory_id: UUID,
        integrity_state: IntegrityState,
    ) -> MemoryRecord:
        mem = self._memories.get(memory_id)
        if mem is None:
            raise RepositoryError(f"Memory revision not found: {memory_id}")
        updated = mem.model_copy(update={"integrity_state": integrity_state}, deep=True)
        self._memories[memory_id] = updated
        return updated.model_copy(deep=True)

    def set_needs_review(
        self,
        memory_id: UUID,
        needs_review: bool,
    ) -> MemoryRecord:
        mem = self._memories.get(memory_id)
        if mem is None:
            raise RepositoryError(f"Memory revision not found: {memory_id}")
        updated = mem.model_copy(update={"needs_review": needs_review}, deep=True)
        self._memories[memory_id] = updated
        return updated.model_copy(deep=True)

    # --- Evidence ---
    def add_evidence(self, record: EvidenceRecord) -> EvidenceRecord:
        if any(e.evidence_id == record.evidence_id for e in self._evidence):
            raise RepositoryError(f"Duplicate evidence_id: {record.evidence_id}")
        stored = record.model_copy(deep=True)
        self._evidence.append(stored)
        return stored.model_copy(deep=True)

    def get_evidence(self, evidence_id: UUID) -> Optional[EvidenceRecord]:
        for rec in self._evidence:
            if rec.evidence_id == evidence_id:
                return rec.model_copy(deep=True)
        return None

    def list_quarantined_with_evidence(self) -> list[tuple[MemoryRecord, list[EvidenceRecord]]]:
        quarantined = self.find_memories(status=MemoryStatus.QUARANTINED, open_tx_only=False)
        return [
            (mem, self.list_evidence_for_lineage(mem.lineage_id))
            for mem in quarantined
        ]

    def list_evidence_for_lineage(self, lineage_id: UUID) -> list[EvidenceRecord]:
        return [e.model_copy(deep=True) for e in self._evidence if e.lineage_id == lineage_id]

    def list_evidence_by_fingerprint(self, claim_fingerprint: str) -> list[EvidenceRecord]:
        return [
            e.model_copy(deep=True)
            for e in self._evidence
            if e.claim_fingerprint == claim_fingerprint
        ]

    # --- Dependency Edges ---
    def add_edge(self, edge: EdgeRecord) -> EdgeRecord:
        key = (edge.from_lineage_id, edge.to_lineage_id, edge.relation_type.value)
        existing = self._edges.get(key)
        if existing is not None and existing.active and edge.active:
            raise RepositoryError(
                f"Active edge already exists: {edge.from_lineage_id} -[{edge.relation_type.value}]-> {edge.to_lineage_id}"
            )
        stored = edge.model_copy(deep=True)
        if stored.edge_id is None:
            stored.edge_id = uuid4()
        self._edges[key] = stored
        return stored.model_copy(deep=True)

    def deactivate_edge(
        self,
        from_lineage_id: UUID,
        to_lineage_id: UUID,
        relation_type: str,
        authorized: bool = False,
    ) -> EdgeRecord:
        if not authorized:
            raise RepositoryError("Explicit authorization is required to deactivate a dependency edge.")
        key = (from_lineage_id, to_lineage_id, relation_type)
        existing = self._edges.get(key)
        if existing is None or not existing.active:
            raise RepositoryError(f"Active edge not found: {key}")
        updated = existing.model_copy(update={"active": False}, deep=True)
        self._edges[key] = updated
        return updated.model_copy(deep=True)

    def list_edges(self, active_only: bool = True) -> list[EdgeRecord]:
        return [
            e.model_copy(deep=True)
            for e in self._edges.values()
            if not active_only or e.active
        ]

    def get_incoming_edges(self, to_lineage_id: UUID, active_only: bool = True) -> list[EdgeRecord]:
        return [
            e.model_copy(deep=True)
            for e in self._edges.values()
            if e.to_lineage_id == to_lineage_id and (not active_only or e.active)
        ]

    def get_outgoing_edges(self, from_lineage_id: UUID, active_only: bool = True) -> list[EdgeRecord]:
        return [
            e.model_copy(deep=True)
            for e in self._edges.values()
            if e.from_lineage_id == from_lineage_id and (not active_only or e.active)
        ]

    # --- Events ---
    def append_event(self, event: MemoryEventRecord) -> MemoryEventRecord:
        if event.event_id in self._events:
            raise RepositoryError(f"Duplicate event_id: {event.event_id}")
        stored = event.model_copy(deep=True)
        if stored.seq_no is None:
            stored.seq_no = self._next_seq_no
            self._next_seq_no += 1
        else:
            self._next_seq_no = max(self._next_seq_no, stored.seq_no + 1)

        self._events[stored.event_id] = stored
        self._event_order.append(stored.event_id)
        return stored.model_copy(deep=True)

    def get_event(self, event_id: UUID) -> Optional[MemoryEventRecord]:
        found = self._events.get(event_id)
        return found.model_copy(deep=True) if found else None

    def list_events(self) -> list[MemoryEventRecord]:
        return [self._events[eid].model_copy(deep=True) for eid in self._event_order]

    def mark_event_reverted(self, event_id: UUID) -> MemoryEventRecord:
        evt = self._events.get(event_id)
        if evt is None:
            raise RepositoryError(f"Event not found: {event_id}")
        if evt.is_reverted:
            raise RepositoryError(f"Event already marked reverted: {event_id}")
        updated = evt.model_copy(update={"is_reverted": True}, deep=True)
        self._events[event_id] = updated
        return updated.model_copy(deep=True)

    # --- Query Snapshots ---
    def save_query_snapshot(self, snapshot: QuerySnapshotRecord) -> QuerySnapshotRecord:
        if snapshot.snapshot_id in self._query_snapshots:
            raise RepositoryError(f"Duplicate snapshot_id: {snapshot.snapshot_id}")
        stored = snapshot.model_copy(deep=True)
        self._query_snapshots[stored.snapshot_id] = stored
        return stored.model_copy(deep=True)

    def list_query_snapshots(self) -> list[QuerySnapshotRecord]:
        return [s.model_copy(deep=True) for s in self._query_snapshots.values()]

    def update_query_snapshot_integrity(
        self,
        snapshot_id: UUID,
        integrity_state: Literal["VALID", "STALE_ANSWER"],
    ) -> QuerySnapshotRecord:
        snap = self._query_snapshots.get(snapshot_id)
        if snap is None:
            raise RepositoryError(f"Query snapshot not found: {snapshot_id}")
        updated = snap.model_copy(update={"integrity_state": integrity_state}, deep=True)
        self._query_snapshots[snapshot_id] = updated
        return updated.model_copy(deep=True)

