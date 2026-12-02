"""Unit tests for MemoryRepository Protocol and InMemoryMemoryRepository."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.models.schemas import (
    EdgeRecord,
    EventType,
    EvidenceRecord,
    EvidenceType,
    IngestionDecision,
    IntegrityState,
    MemoryEventRecord,
    MemoryRecord,
    MemoryStatus,
    QuerySnapshotRecord,
    RelationType,
    ScopeMode,
    SourceConfig,
)
from app.repositories import InMemoryMemoryRepository, MemoryRepository, RepositoryError


def _make_memory(
    subject: str = "AuthService",
    predicate: str = "auth_mode",
    object_value: str = "RS256",
    t_offset_days: int = 0,
) -> MemoryRecord:
    base = datetime(2026, 11, 15, 10, 0, tzinfo=timezone.utc) + timedelta(days=t_offset_days)
    return MemoryRecord(
        memory_id=uuid4(),
        lineage_id=uuid4(),
        branch_group_id=uuid4(),
        subject=subject,
        predicate=predicate,
        object_value=object_value,
        raw_statement=f"{subject}.{predicate} = {object_value}",
        context_json={"env": ["prod"]},
        scope_mode=ScopeMode.EXPLICIT,
        criticality="HIGH",
        status=MemoryStatus.ACTIVE,
        integrity_state=IntegrityState.VALID,
        confidence=0.90,
        valid_from=base,
        valid_to=None,
        tx_from=base,
        tx_to=None,
    )


def test_protocol_conformance_and_source_management() -> None:
    repo = InMemoryMemoryRepository(
        initial_sources=[
            SourceConfig(
                name="official_rfc",
                source_type="architecture_spec",
                reliability_prior=0.90,
                is_illustrative_prior=True,
            )
        ]
    )
    assert isinstance(repo, MemoryRepository)

    rfc = repo.get_source("official_rfc")
    assert rfc is not None
    assert rfc.source_id is not None
    assert rfc.reliability_prior == 0.90

    repo.upsert_source(
        SourceConfig(
            name="chat_slack",
            source_type="informal_chat",
            reliability_prior=0.35,
            is_illustrative_prior=True,
        )
    )
    assert len(repo.list_sources()) == 2


def test_memory_crud_lineage_and_defensive_copy_isolation() -> None:
    repo = InMemoryMemoryRepository()
    mem = _make_memory()
    created = repo.create_memory(mem)

    # Mutating caller's or returned object must NOT corrupt stored state
    mem.object_value = "CORRUPTED"
    created.status = MemoryStatus.REVERTED

    fetched = repo.get_memory(created.memory_id)
    assert fetched is not None
    assert fetched.object_value == "RS256"
    assert fetched.status == MemoryStatus.ACTIVE

    by_lineage = repo.list_memories_by_lineage(fetched.lineage_id)
    assert len(by_lineage) == 1

    open_tx = repo.list_open_tx_memories(fetched.lineage_id)
    assert len(open_tx) == 1

    found = repo.find_memories(subject="authservice", predicate="AUTH_MODE", open_tx_only=True)
    assert len(found) == 1

    with pytest.raises(RepositoryError):
        repo.create_memory(fetched)


def test_close_tx_window_and_integrity_state_updates() -> None:
    repo = InMemoryMemoryRepository()
    mem = repo.create_memory(_make_memory())

    # Reject invalid tx_to <= tx_from
    with pytest.raises(RepositoryError):
        repo.close_tx_window(mem.memory_id, mem.tx_from)

    t_close = mem.tx_from + timedelta(days=5)
    closed = repo.close_tx_window(mem.memory_id, t_close, new_status=MemoryStatus.SUPERSEDED)
    assert closed.tx_to == t_close
    assert closed.status == MemoryStatus.SUPERSEDED
    assert closed.valid_from == mem.valid_from
    assert closed.valid_to is None  # valid_to never mutated

    # Reject closing an already-closed window
    with pytest.raises(RepositoryError):
        repo.close_tx_window(mem.memory_id, t_close + timedelta(days=1))

    assert repo.list_open_tx_memories(mem.lineage_id) == []

    recheck = repo.update_integrity_state(mem.memory_id, IntegrityState.NEEDS_RECHECK)
    assert recheck.integrity_state == IntegrityState.NEEDS_RECHECK


def test_evidence_edges_events_and_snapshots() -> None:
    repo = InMemoryMemoryRepository()
    upstream = repo.create_memory(_make_memory("AuthService", "auth_mode", "RS256"))
    dependent = repo.create_memory(_make_memory("PartnerWebhook", "verify_mode", "JWKS"))

    ev = repo.add_evidence(
        EvidenceRecord(
            evidence_id=uuid4(),
            lineage_id=upstream.lineage_id,
            memory_id=upstream.memory_id,
            source_name="official_rfc",
            origin_ref="rfc-104",
            correlation_group_id="rfc-104",
            evidence_type=EvidenceType.SIGNED_SPEC,
            raw_text="AuthService uses RS256.",
            claim_fingerprint="fp-1",
            item_confidence=0.90,
            is_independent=True,
            ingested_at=upstream.tx_from,
        )
    )
    assert len(repo.list_evidence_for_lineage(upstream.lineage_id)) == 1
    assert len(repo.list_evidence_by_fingerprint("fp-1")) == 1

    edge = repo.add_edge(
        EdgeRecord(
            from_lineage_id=dependent.lineage_id,
            to_lineage_id=upstream.lineage_id,
            relation_type=RelationType.DEPENDS_ON,
        )
    )
    assert edge.edge_id is not None
    assert len(repo.get_incoming_edges(upstream.lineage_id)) == 1
    assert len(repo.get_outgoing_edges(dependent.lineage_id)) == 1

    with pytest.raises(RepositoryError):
        repo.add_edge(
            EdgeRecord(
                from_lineage_id=dependent.lineage_id,
                to_lineage_id=upstream.lineage_id,
                relation_type=RelationType.DEPENDS_ON,
            )
        )

    evt1 = repo.append_event(
        MemoryEventRecord(
            event_id=uuid4(),
            decision=IngestionDecision.CREATE,
            event_type=EventType.MEMORY_CREATED,
            primary_lineage_id=upstream.lineage_id,
            explanation={"note": "created"},
            created_at=upstream.tx_from,
        )
    )
    evt2 = repo.append_event(
        MemoryEventRecord(
            event_id=uuid4(),
            decision=IngestionDecision.CREATE,
            event_type=EventType.MEMORY_CREATED,
            primary_lineage_id=dependent.lineage_id,
            explanation={"note": "created dependent"},
            created_at=dependent.tx_from,
        )
    )
    assert evt1.seq_no == 1
    assert evt2.seq_no == 2
    assert [e.event_id for e in repo.list_events()] == [evt1.event_id, evt2.event_id]

    reverted_evt = repo.mark_event_reverted(evt1.event_id)
    assert reverted_evt.is_reverted is True
    with pytest.raises(RepositoryError):
        repo.mark_event_reverted(evt1.event_id)

    snap = repo.save_query_snapshot(
        QuerySnapshotRecord(
            snapshot_id=uuid4(),
            question="How does PartnerWebhook verify?",
            answer_summary="JWKS",
            cited_lineages=[upstream.lineage_id, dependent.lineage_id],
            created_at=upstream.tx_from,
        )
    )
    stale = repo.update_query_snapshot_integrity(snap.snapshot_id, "STALE_ANSWER")
    assert stale.integrity_state == "STALE_ANSWER"


def test_atomic_transaction_commit_and_rollback_on_failure() -> None:
    repo = InMemoryMemoryRepository()
    baseline = repo.create_memory(_make_memory("AuthService", "auth_mode", "RS256"))

    # Failed transaction must restore exact pre-transaction state
    with pytest.raises(RuntimeError, match="simulated failure"):
        with repo.transaction():
            repo.close_tx_window(
                baseline.memory_id,
                baseline.tx_from + timedelta(days=1),
                new_status=MemoryStatus.SUPERSEDED,
            )
            repo.create_memory(_make_memory("AuthService", "auth_mode", "HS256", t_offset_days=1))
            repo.append_event(
                MemoryEventRecord(
                    event_id=uuid4(),
                    decision=IngestionDecision.UPDATE,
                    event_type=EventType.MEMORY_UPDATED,
                    primary_lineage_id=baseline.lineage_id,
                    explanation={"note": "should roll back"},
                    created_at=baseline.tx_from + timedelta(days=1),
                )
            )
            raise RuntimeError("simulated failure")

    # Baseline memory remains open and ACTIVE; no extra memories or events persisted
    after_fail = repo.get_memory(baseline.memory_id)
    assert after_fail is not None
    assert after_fail.tx_to is None
    assert after_fail.status == MemoryStatus.ACTIVE
    assert len(repo.list_all_memories()) == 1
    assert len(repo.list_events()) == 0

    # Successful transaction persists all mutations together
    with repo.transaction():
        repo.close_tx_window(
            baseline.memory_id,
            baseline.tx_from + timedelta(days=2),
            new_status=MemoryStatus.SUPERSEDED,
        )
        repo.create_memory(_make_memory("AuthService", "auth_mode", "Opaque", t_offset_days=2))

    assert len(repo.list_all_memories()) == 2
    assert repo.get_memory(baseline.memory_id).tx_to is not None

