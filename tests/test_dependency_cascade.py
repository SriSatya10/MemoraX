"""Tests for Task 4: post-commit NEEDS_REVIEW cascade, ledger events, /retrieve stale_dependency warning, and rollback clear."""

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.api.dependencies import default_sources
from app.main import create_app
from app.models.schemas import (
    DependencyRef,
    EventType,
    EvidenceInput,
    EvidenceType,
    ExtractedClaim,
    IngestClaimRequest,
    IngestionDecision,
    IntegrityState,
    RollbackRequest,
    ScopeMode,
)
from app.repositories import InMemoryMemoryRepository
from app.services.event_ledger import EventLedger
from app.services.retrieval_service import RetrievalService
from app.services.triage_kernel import TriageKernel


def _utc(day: int) -> datetime:
    return datetime(2026, 12, day, 0, 0, tzinfo=timezone.utc)


def test_update_and_modify_cascade_needs_review_and_rollback_clears() -> None:
    repo = InMemoryMemoryRepository(initial_sources=default_sources())
    ledger = EventLedger(repo)
    kernel = TriageKernel(repo, ledger=ledger)

    # 1. Upstream memory: server_a runtime = 3.10
    upstream = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.10",
                raw_statement="Server A runs Python 3.10.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(1),
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-1",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="3.10",
            ),
            observed_at=_utc(1),
            dry_run=False,
        )
    )

    # 2. Direct dependent: billing_service -> server_a.runtime
    direct = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="billing_service",
                predicate="runtime_contract",
                object_value="python310",
                raw_statement="Billing service depends on server_a runtime.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(1),
                depends_on=[DependencyRef(subject="server_a", predicate="runtime")],
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-2",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="billing depends on server_a",
            ),
            observed_at=_utc(1),
            dry_run=False,
        )
    )

    # 3. Transitive dependent: reporting_job -> billing_service.runtime_contract
    transitive = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="reporting_job",
                predicate="job_schedule",
                object_value="nightly",
                raw_statement="Reporting job depends on billing service.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(1),
                depends_on=[DependencyRef(subject="billing_service", predicate="runtime_contract")],
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-3",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="reporting depends on billing",
            ),
            observed_at=_utc(1),
            dry_run=False,
        )
    )

    assert repo.get_memory(direct.memory_id).needs_review is False
    assert repo.get_memory(transitive.memory_id).needs_review is False

    # 4. Committed UPDATE (3.10 -> 3.12) cascades NEEDS_REVIEW to BOTH direct & transitive dependents
    upd = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.12",
                raw_statement="Server A upgraded to Python 3.12.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(2),
            ),
            evidence=EvidenceInput(
                source_name="security_audit",
                origin_ref="audit-2",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="upgraded 3.12",
            ),
            observed_at=_utc(2),
            dry_run=False,
            confirm_high_impact=True,
        )
    )
    assert upd.decision == IngestionDecision.UPDATE

    direct_mem = repo.get_memory(direct.memory_id)
    trans_mem = repo.get_memory(transitive.memory_id)
    assert direct_mem is not None and direct_mem.needs_review is True
    assert trans_mem is not None and trans_mem.needs_review is True
    assert direct_mem.integrity_state == IntegrityState.NEEDS_RECHECK
    assert trans_mem.integrity_state == IntegrityState.NEEDS_RECHECK

    # One DEPENDENCY_FLAGGED event written per flagged dependent
    flag_events = [
        e
        for e in ledger.list_events(event_type=EventType.DEPENDENCY_FLAGGED)
        if e.target_event_id == upd.event_id
    ]
    assert {e.primary_lineage_id for e in flag_events} == {direct.lineage_id, transitive.lineage_id}

    # /retrieve exposes stale_dependency warning
    client = TestClient(create_app(repo=repo))
    ret = client.post(
        "/retrieve",
        json={
            "subject": "billing_service",
            "predicate": "runtime_contract",
            "context": {"env": ["prod"]},
            "as_of": _utc(3).isoformat(),
            "knowledge_time": _utc(3).isoformat(),
        },
    )
    assert ret.status_code == 200
    ans = ret.json()["answers"][0]
    assert ans["needs_review"] is True
    assert ans["stale_dependency"] is not None
    assert "stale_dependency" in ans["stale_dependency"]

    # Rollback clears needs_review flags it caused
    rb = ledger.rollback_event(
        RollbackRequest(
            event_id=upd.event_id,
            operator_note="Rollback accidental upgrade.",
            actor="sre",
            tx_time=_utc(4),
            dry_run=False,
            confirm_high_impact=True,
        )
    )
    assert rb.success is True
    assert repo.get_memory(direct.memory_id).needs_review is False
    assert repo.get_memory(transitive.memory_id).needs_review is False

    # 5. Also verify MODIFY (REFINEMENT) triggers the exact same cascade + ledger event
    # First upgrade cleanly again, then refine 3.12 -> 3.12.4
    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.12",
                raw_statement="Server A upgraded to Python 3.12.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(5),
            ),
            evidence=EvidenceInput(
                source_name="security_audit",
                origin_ref="audit-5",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="upgraded 3.12",
            ),
            observed_at=_utc(5),
            dry_run=False,
            confirm_high_impact=True,
        )
    )
    # Clear review flags manually to verify MODIFY re-flags them
    repo.set_needs_review(direct.memory_id, False)
    repo.set_needs_review(transitive.memory_id, False)

    mod = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.12.4",
                raw_statement="Server A refined to Python 3.12.4.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(6),
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                origin_ref="tel-6",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="3.12.4",
            ),
            observed_at=_utc(6),
            dry_run=False,
            confirm_high_impact=True,
        )
    )
    assert mod.decision == IngestionDecision.MODIFY
    assert repo.get_memory(direct.memory_id).needs_review is True
    assert repo.get_memory(transitive.memory_id).needs_review is True
    mod_flags = [
        e
        for e in ledger.list_events(event_type=EventType.DEPENDENCY_FLAGGED)
        if e.target_event_id == mod.event_id
    ]
    assert {e.primary_lineage_id for e in mod_flags} == {direct.lineage_id, transitive.lineage_id}

    ret2 = RetrievalService(repo).retrieve(
        __import__("app.models.schemas", fromlist=["RetrieveRequest"]).RetrieveRequest(
            subject="reporting_job",
            predicate="job_schedule",
            context={"env": ["prod"]},
            as_of=_utc(7),
            knowledge_time=_utc(7),
        )
    )
    assert ret2.answers[0].needs_review is True
    assert ret2.answers[0].stale_dependency is not None
