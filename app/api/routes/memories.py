"""Memory inspection, timeline, dependency graph, and bitemporal query routes."""

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.dependencies import (
    get_event_ledger,
    get_impact_simulator,
    get_repository,
    get_temporal_engine,
)
from app.models.schemas import (
    BitemporalQueryRequest,
    BitemporalQueryResponse,
    EdgeRecord,
    EvidenceRecord,
    MemoryEventRecord,
    MemoryRecord,
    MemoryStatus,
)
from app.repositories.base import MemoryRepository
from app.services.canonicalizer import canonicalize_predicate, canonicalize_subject
from app.services.event_ledger import EventLedger
from app.services.impact_simulator import DependencyImpactSimulator
from app.services.temporal_engine import TemporalEngine


router = APIRouter(prefix="/memories", tags=["memories"])


@router.get("", response_model=list[MemoryRecord])
def list_memories(
    subject: Optional[str] = Query(default=None),
    predicate: Optional[str] = Query(default=None),
    status: Optional[MemoryStatus] = Query(default=None),
    open_tx_only: bool = Query(default=False),
    repo: MemoryRepository = Depends(get_repository),
) -> list[MemoryRecord]:
    """List stored memory revisions with optional structural filters (alias-aware)."""
    rows = repo.find_memories(
        status=status,
        open_tx_only=open_tx_only,
    )
    canon_subj = canonicalize_subject(subject) if subject is not None else None
    canon_pred = canonicalize_predicate(predicate) if predicate is not None else None
    if canon_subj is None and canon_pred is None:
        return rows
    return [
        m
        for m in rows
        if (canon_subj is None or canonicalize_subject(m.subject) == canon_subj)
        and (canon_pred is None or canonicalize_predicate(m.predicate) == canon_pred)
    ]


@router.post("/query-temporal", response_model=BitemporalQueryResponse)
def query_bitemporal(
    request: BitemporalQueryRequest,
    temporal: TemporalEngine = Depends(get_temporal_engine),
) -> BitemporalQueryResponse:
    """Execute a dual-axis World Time x Knowledge Time bitemporal query."""
    return temporal.query_bitemporal(request)


@router.get("/{lineage_id}")
def get_memory_lineage(
    lineage_id: UUID,
    repo: MemoryRepository = Depends(get_repository),
) -> dict:
    """Return current open-tx slices, all revisions, and provenance evidence for a lineage."""
    revisions = repo.list_memories_by_lineage(lineage_id)
    if not revisions:
        raise HTTPException(status_code=404, detail=f"Memory lineage not found: {lineage_id}")

    open_slices = repo.list_open_tx_memories(lineage_id)
    evidence: list[EvidenceRecord] = repo.list_evidence_for_lineage(lineage_id)
    return {
        "lineage_id": lineage_id,
        "open_slices": open_slices,
        "revisions": revisions,
        "evidence": evidence,
    }


@router.get("/{lineage_id}/timeline")
def get_memory_timeline(
    lineage_id: UUID,
    repo: MemoryRepository = Depends(get_repository),
    ledger: EventLedger = Depends(get_event_ledger),
) -> dict:
    """Return chronological bitemporal slices and events for a logical memory lineage."""
    revisions = repo.list_memories_by_lineage(lineage_id)
    if not revisions:
        raise HTTPException(status_code=404, detail=f"Memory lineage not found: {lineage_id}")

    ordered_revisions = sorted(revisions, key=lambda m: (m.tx_from, m.valid_from))
    events: list[MemoryEventRecord] = ledger.get_events_for_lineage(lineage_id)
    return {
        "lineage_id": lineage_id,
        "revisions": ordered_revisions,
        "events": events,
    }


@router.get("/{lineage_id}/dependencies")
def get_memory_dependencies(
    lineage_id: UUID,
    repo: MemoryRepository = Depends(get_repository),
    simulator: DependencyImpactSimulator = Depends(get_impact_simulator),
) -> dict:
    """Return upstream dependencies and direct/transitive downstream dependents."""
    revisions = repo.list_memories_by_lineage(lineage_id)
    if not revisions:
        raise HTTPException(status_code=404, detail=f"Memory lineage not found: {lineage_id}")

    discovered, cycle_detected = simulator.discover_dependents(lineage_id)
    outgoing_edges: list[EdgeRecord] = repo.get_outgoing_edges(lineage_id, active_only=True)
    incoming_edges: list[EdgeRecord] = repo.get_incoming_edges(lineage_id, active_only=True)

    return {
        "lineage_id": lineage_id,
        "upstream_dependencies": simulator.get_dependencies(lineage_id),
        "direct_dependents": simulator.get_dependents(lineage_id),
        "discovered_dependents": [
            {
                "lineage_id": dep_id,
                "hop_distance": hop,
                "relation_type": rel_type,
            }
            for dep_id, hop, rel_type in discovered
        ],
        "cycle_detected": cycle_detected,
        "outgoing_edges": outgoing_edges,
        "incoming_edges": incoming_edges,
    }

