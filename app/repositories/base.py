"""Repository Protocol defining the persistence contract for MemoraX.

Both the in-memory repository (Milestone 2) and a future PostgreSQL repository
implement this exact interface so core engines remain storage-agnostic.
"""

from contextlib import AbstractContextManager
from datetime import datetime
from typing import Literal, Optional, Protocol, runtime_checkable
from uuid import UUID

from app.models.schemas import (
    EdgeRecord,
    EvidenceRecord,
    IntegrityState,
    MemoryEventRecord,
    MemoryRecord,
    MemoryStatus,
    QuerySnapshotRecord,
    SourceConfig,
)


class RepositoryError(Exception):
    """Raised when a persistence invariant is violated (e.g., duplicate ID, missing record)."""


@runtime_checkable
class MemoryRepository(Protocol):
    """Storage-agnostic contract for memories, evidence, edges, events, and snapshots."""

    def transaction(self) -> AbstractContextManager[None]:
        """Run operations atomically; roll back all changes if an exception escapes."""
        ...

    # --- Sources ---
    def upsert_source(self, source: SourceConfig) -> SourceConfig:
        """Create or update a configurable source prior."""
        ...

    def get_source(self, name: str) -> Optional[SourceConfig]:
        """Return a configured source by unique name, or None."""
        ...

    def list_sources(self) -> list[SourceConfig]:
        """Return all configured sources."""
        ...

    # --- Memories (Bitemporal Revisions) ---
    def create_memory(self, memory: MemoryRecord) -> MemoryRecord:
        """Persist a new immutable memory revision."""
        ...

    def get_memory(self, memory_id: UUID) -> Optional[MemoryRecord]:
        """Retrieve a specific memory revision by memory_id."""
        ...

    def list_memories_by_lineage(self, lineage_id: UUID) -> list[MemoryRecord]:
        """Retrieve all revisions (open and closed) for a logical memory lineage."""
        ...

    def list_open_tx_memories(self, lineage_id: UUID) -> list[MemoryRecord]:
        """Retrieve revisions whose knowledge-time interval is currently unbounded (tx_to is None)."""
        ...

    def find_memories(
        self,
        subject: Optional[str] = None,
        predicate: Optional[str] = None,
        status: Optional[MemoryStatus] = None,
        open_tx_only: bool = False,
    ) -> list[MemoryRecord]:
        """Filter stored memory revisions by structural attributes."""
        ...

    def list_all_memories(self) -> list[MemoryRecord]:
        """Return all stored memory revisions."""
        ...

    def close_tx_window(
        self,
        memory_id: UUID,
        tx_to: datetime,
        new_status: Optional[MemoryStatus] = None,
    ) -> MemoryRecord:
        """Close the transaction-time upper bound (tx_to) of an open revision.

        Never mutates valid_from or valid_to. Optionally transitions lifecycle status
        (for example, marking a mistaken revision REVERTED during compensating rollback).
        """
        ...

    def update_integrity_state(
        self,
        memory_id: UUID,
        integrity_state: IntegrityState,
    ) -> MemoryRecord:
        """Update only the downstream integrity_state of an existing revision."""
        ...

    def set_needs_review(
        self,
        memory_id: UUID,
        needs_review: bool,
    ) -> MemoryRecord:
        """Update only the needs_review cascade flag of an existing revision."""
        ...

    # --- Evidence Ledger ---
    def add_evidence(self, record: EvidenceRecord) -> EvidenceRecord:
        """Persist a provenance record linked to a logical lineage."""
        ...

    def get_evidence(self, evidence_id: UUID) -> Optional[EvidenceRecord]:
        """Retrieve a single evidence record by evidence_id, or None."""
        ...

    def list_quarantined_with_evidence(self) -> list[tuple[MemoryRecord, list[EvidenceRecord]]]:
        """Return all QUARANTINED memory records paired with their associated evidence."""
        ...

    def list_evidence_for_lineage(self, lineage_id: UUID) -> list[EvidenceRecord]:
        """Retrieve all evidence records attached to a logical memory lineage."""
        ...

    def list_evidence_by_fingerprint(self, claim_fingerprint: str) -> list[EvidenceRecord]:
        """Retrieve all evidence records sharing a canonical claim fingerprint."""
        ...

    # --- Dependency Edges (dependent -> dependency) ---
    def add_edge(self, edge: EdgeRecord) -> EdgeRecord:
        """Persist a directed dependency edge (from_lineage_id -> to_lineage_id)."""
        ...

    def deactivate_edge(
        self,
        from_lineage_id: UUID,
        to_lineage_id: UUID,
        relation_type: str,
        authorized: bool = False,
    ) -> EdgeRecord:
        """Mark an existing dependency edge inactive only when explicitly authorized."""
        ...

    def list_edges(self, active_only: bool = True) -> list[EdgeRecord]:
        """Return stored dependency edges."""
        ...

    def get_incoming_edges(self, to_lineage_id: UUID, active_only: bool = True) -> list[EdgeRecord]:
        """Return edges where other lineages depend on to_lineage_id."""
        ...

    def get_outgoing_edges(self, from_lineage_id: UUID, active_only: bool = True) -> list[EdgeRecord]:
        """Return edges pointing from from_lineage_id to its upstream dependencies."""
        ...

    # --- Immutable Memory Events ---
    def append_event(self, event: MemoryEventRecord) -> MemoryEventRecord:
        """Append an immutable event to the audit ledger."""
        ...

    def get_event(self, event_id: UUID) -> Optional[MemoryEventRecord]:
        """Retrieve an event by event_id."""
        ...

    def list_events(self) -> list[MemoryEventRecord]:
        """Return all events in append order (seq_no)."""
        ...

    def mark_event_reverted(self, event_id: UUID) -> MemoryEventRecord:
        """Flag an existing event as reverted without erasing or modifying its payload."""
        ...

    # --- Query Snapshots ---
    def save_query_snapshot(self, snapshot: QuerySnapshotRecord) -> QuerySnapshotRecord:
        """Store a query snapshot linked to cited logical lineages."""
        ...

    def list_query_snapshots(self) -> list[QuerySnapshotRecord]:
        """Return all saved query snapshots."""
        ...

    def update_query_snapshot_integrity(
        self,
        snapshot_id: UUID,
        integrity_state: Literal["VALID", "STALE_ANSWER"],
    ) -> QuerySnapshotRecord:
        """Update the staleness state of a saved query snapshot."""
        ...

