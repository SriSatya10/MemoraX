"""Live PostgreSQL integration tests (executed ONLY when MEMORAX_TEST_DATABASE_URL is set)."""

from datetime import datetime, timedelta, timezone
import os
from uuid import uuid4

import pytest

from app.db.migrate import run_migrations
from app.db.session import close_pool, get_connection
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
    RelationType,
    ScopeMode,
    SourceConfig,
)
from app.repositories import PostgresMemoryRepository, RepositoryError
from app.scenarios.novapay_demo import _default_novapay_sources
from app.services.event_ledger import EventLedger
from app.services.temporal_engine import TemporalEngine
from app.services.triage_kernel import TriageKernel


TEST_DB_URL = os.environ.get("MEMORAX_TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        not TEST_DB_URL,
        reason="MEMORAX_TEST_DATABASE_URL not set; live PostgreSQL integration tests skipped.",
    ),
]


def utc(year: int, month: int, day: int) -> datetime:
    return datetime(year, month, day, 0, 0, tzinfo=timezone.utc)


@pytest.fixture()
def pg_repo():
    assert TEST_DB_URL is not None
    run_migrations(database_url=TEST_DB_URL)
    # Repeated migration run must be idempotent
    assert run_migrations(database_url=TEST_DB_URL) == []

    with get_connection(database_url=TEST_DB_URL) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("TRUNCATE query_snapshots, memory_edges, evidence_records, memories RESTART IDENTITY CASCADE;")
                cur.execute("ALTER TABLE memory_events DISABLE TRIGGER trg_memory_events_append_only;")
                cur.execute("TRUNCATE memory_events RESTART IDENTITY CASCADE;")
                cur.execute("ALTER TABLE memory_events ENABLE TRIGGER trg_memory_events_append_only;")

    repo = PostgresMemoryRepository(database_url=TEST_DB_URL)
    for src in _default_novapay_sources():
        repo.upsert_source(src)
    yield repo
    close_pool()


def test_postgres_live_crud_bitemporal_rollback_and_append_only_trigger(pg_repo: PostgresMemoryRepository) -> None:
    t1 = utc(2026, 11, 15)
    t2 = utc(2026, 11, 28)

    lin = uuid4()
    mem = MemoryRecord(
        memory_id=uuid4(),
        lineage_id=lin,
        branch_group_id=uuid4(),
        subject="AuthService",
        predicate="auth_mode",
        object_value="RS256",
        raw_statement="Prod RS256.",
        context_json={"env": ["prod"]},
        scope_mode=ScopeMode.EXPLICIT,
        criticality="HIGH",
        status=MemoryStatus.ACTIVE,
        integrity_state=IntegrityState.VALID,
        confidence=0.92,
        valid_from=t1,
        valid_to=None,
        tx_from=t1,
        tx_to=None,
    )
    created = pg_repo.create_memory(mem)
    assert created.valid_to is None and created.tx_to is None

    # Atomic rollback test
    with pytest.raises(RuntimeError):
        with pg_repo.transaction():
            pg_repo.close_tx_window(created.memory_id, t2, MemoryStatus.SUPERSEDED)
            raise RuntimeError("abort")
    assert pg_repo.get_memory(created.memory_id).tx_to is None  # type: ignore[union-attr]

    # DB-level trigger blocks UPDATE and DELETE on memory_events
    evt = pg_repo.append_event(
        MemoryEventRecord(
            event_id=uuid4(),
            decision=IngestionDecision.CREATE,
            event_type=EventType.MEMORY_CREATED,
            primary_lineage_id=lin,
            actor="live_test",
            reason="Initial",
            explanation={"live": True},
            created_at=t1,
        )
    )
    with get_connection(database_url=TEST_DB_URL) as conn:
        with conn.cursor() as cur:
            with pytest.raises(Exception):
                cur.execute("DELETE FROM memory_events WHERE event_id = %s;", (evt.event_id,))
                conn.commit()
            conn.rollback()
            with pytest.raises(Exception):
                cur.execute("UPDATE memory_events SET reason = 'tampered' WHERE event_id = %s;", (evt.event_id,))
                conn.commit()
            conn.rollback()

    # Evidence + Edge + TemporalEngine + EventLedger + TriageKernel compatibility
    ev = pg_repo.add_evidence(
        EvidenceRecord(
            evidence_id=uuid4(),
            lineage_id=lin,
            memory_id=created.memory_id,
            source_name="official_rfc",
            origin_ref="rfc-live-1",
            correlation_group_id="rfc-live-1",
            evidence_type=EvidenceType.SIGNED_SPEC,
            raw_text="RS256",
            claim_fingerprint="fp-live-1",
            item_confidence=0.92,
            is_independent=True,
            ingested_at=t1,
        )
    )
    assert pg_repo.get_evidence(ev.evidence_id) is not None
    dep_lin = uuid4()
    pg_repo.add_edge(EdgeRecord(from_lineage_id=dep_lin, to_lineage_id=lin, relation_type=RelationType.DEPENDS_ON))
    assert len(pg_repo.get_incoming_edges(lin)) == 1
    assert TemporalEngine(pg_repo).query_at(t1 + timedelta(days=1), t1 + timedelta(days=1), lineage_id=lin)[0].object_value == "RS256"
    assert len(EventLedger(pg_repo).list_events()) == 1
    assert isinstance(TriageKernel(pg_repo), TriageKernel)

