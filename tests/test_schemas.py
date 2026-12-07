"""Unit tests for MemoraX Pydantic domain schemas."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models.schemas import (
    BitemporalQueryRequest,
    ContextRelation,
    EdgeRecord,
    EventType,
    EvidenceInput,
    EvidenceRecord,
    EvidenceType,
    ExtractedClaim,
    INFINITY_TS,
    ImpactClassification,
    ImpactedNode,
    IngestClaimRequest,
    IngestionDecision,
    IntegrityState,
    MemoryEventRecord,
    MemoryRecord,
    MemoryStatus,
    QuerySnapshotRecord,
    RelationType,
    RollbackRequest,
    RollbackResponse,
    ScopeMode,
)


def test_exact_architectural_enums() -> None:
    assert [d.value for d in IngestionDecision] == ["CREATE", "UPDATE", "MODIFY", "COEXIST", "REJECT"]
    assert [s.value for s in MemoryStatus] == ["ACTIVE", "SUPERSEDED", "QUARANTINED", "REVERTED"]
    assert [i.value for i in IntegrityState] == ["VALID", "NEEDS_RECHECK", "INVALIDATED"]
    assert [c.value for c in ContextRelation] == ["DISJOINT", "OVERLAPPING", "UNKNOWN"]
    assert [r.value for r in RelationType] == ["DEPENDS_ON", "DERIVED_FROM", "VALIDATES"]
    assert [ic.value for ic in ImpactClassification] == [
        "DIRECT",
        "TRANSITIVE",
        "CONTEXT_CONFLICT",
        "TEMPORAL_CONFLICT",
        "NEEDS_REVIEW",
    ]
    assert "EVENT_REVERTED" in [e.value for e in EventType]


def test_extracted_claim_half_open_interval_validation() -> None:
    t1 = datetime(2026, 11, 15, tzinfo=timezone.utc)
    t2 = datetime(2026, 11, 20, tzinfo=timezone.utc)

    valid_claim = ExtractedClaim(
        subject="Auth",
        predicate="signing_alg",
        object_value="RS256",
        raw_statement="Auth uses RS256.",
        context={"env": ["prod"]},
        scope_mode=ScopeMode.EXPLICIT,
        valid_from=t1,
        valid_to=t2,
    )
    assert valid_claim.valid_from == t1

    with pytest.raises(ValidationError):
        ExtractedClaim(
            subject="Auth",
            predicate="signing_alg",
            object_value="RS256",
            raw_statement="Invalid equal endpoints.",
            valid_from=t1,
            valid_to=t1,
        )

    with pytest.raises(ValidationError):
        ExtractedClaim(
            subject="Auth",
            predicate="signing_alg",
            object_value="RS256",
            raw_statement="Invalid reversed endpoints.",
            valid_from=t2,
            valid_to=t1,
        )


def test_governance_bitemporal_and_edge_contracts() -> None:
    now = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
    lin_dep = uuid4()
    lin_up = uuid4()

    edge = EdgeRecord(
        from_lineage_id=lin_dep,
        to_lineage_id=lin_up,
        relation_type=RelationType.DEPENDS_ON,
    )
    assert edge.from_lineage_id == lin_dep

    mem = MemoryRecord(
        memory_id=uuid4(),
        lineage_id=lin_up,
        branch_group_id=uuid4(),
        subject="Auth",
        predicate="signing_alg",
        object_value="RS256",
        raw_statement="Auth uses RS256 in prod.",
        context_json={"env": ["prod"]},
        scope_mode=ScopeMode.EXPLICIT,
        criticality="HIGH",
        status=MemoryStatus.ACTIVE,
        integrity_state=IntegrityState.VALID,
        confidence=0.9,
        valid_from=now,
        valid_to=INFINITY_TS,
        tx_from=now,
        tx_to=INFINITY_TS,
    )
    assert mem.status == MemoryStatus.ACTIVE
    assert mem.integrity_state == IntegrityState.VALID

    evt = MemoryEventRecord(
        event_id=uuid4(),
        decision=IngestionDecision.CREATE,
        event_type=EventType.MEMORY_CREATED,
        primary_lineage_id=lin_up,
        explanation={"detail": "initial creation"},
        created_at=now,
    )
    assert evt.is_reverted is False

    query_req = BitemporalQueryRequest(world_time=now, knowledge_time=now)
    assert query_req.world_time == now

    rollback_req = RollbackRequest(event_id=evt.event_id, operator_note="False alert")
    assert rollback_req.event_id == evt.event_id

    # Safety refinement: RollbackResponse.success defaults to False
    rollback_resp = RollbackResponse(reverted_event_id=evt.event_id)
    assert rollback_resp.success is False

    # Unbounded None intervals & EvidenceRecord validation
    mem_unbounded = MemoryRecord(
        memory_id=uuid4(),
        lineage_id=lin_up,
        branch_group_id=uuid4(),
        subject="Auth",
        predicate="signing_alg",
        object_value="RS256",
        raw_statement="Auth uses RS256.",
        context_json={"env": ["prod"]},
        scope_mode=ScopeMode.EXPLICIT,
        criticality="HIGH",
        status=MemoryStatus.ACTIVE,
        integrity_state=IntegrityState.VALID,
        confidence=0.9,
        valid_from=now,
        valid_to=None,
        tx_from=now,
        tx_to=None,
    )
    assert mem_unbounded.valid_to is None
    assert mem_unbounded.tx_to is None

    ev_rec = EvidenceRecord(
        evidence_id=uuid4(),
        lineage_id=lin_up,
        memory_id=mem_unbounded.memory_id,
        source_name="official_rfc",
        origin_ref="rfc-104",
        correlation_group_id="rfc-104",
        evidence_type=EvidenceType.SIGNED_SPEC,
        raw_text="Auth uses RS256.",
        claim_fingerprint="abc123",
        item_confidence=0.9,
        is_independent=True,
        ingested_at=now,
    )
    assert ev_rec.is_independent is True

    impacted = ImpactedNode(
        lineage_id=lin_dep,
        memory_id=uuid4(),
        subject="PartnerWebhook",
        predicate="verify_mode",
        object_value="JWKS",
        hop_distance=1,
        relation_type="DEPENDS_ON",
        predicted_integrity=IntegrityState.NEEDS_RECHECK,
        impact_type=ImpactClassification.DIRECT,
        impact_flags=[ImpactClassification.DIRECT, ImpactClassification.NEEDS_REVIEW],
        reason="Upstream auth_mode changed",
    )
    assert impacted.impact_type == ImpactClassification.DIRECT

    # Reject naive datetimes
    naive_dt = datetime(2026, 12, 2, 10, 0)
    with pytest.raises(ValidationError):
        MemoryRecord(
            memory_id=uuid4(),
            lineage_id=lin_up,
            branch_group_id=uuid4(),
            subject="Auth",
            predicate="signing_alg",
            object_value="RS256",
            raw_statement="Naive datetime rejected.",
            context_json={"env": ["prod"]},
            scope_mode=ScopeMode.EXPLICIT,
            criticality="NORMAL",
            status=MemoryStatus.ACTIVE,
            integrity_state=IntegrityState.VALID,
            confidence=0.9,
            valid_from=naive_dt,
            tx_from=now,
        )

    # Normalize non-UTC timezone-aware datetimes to UTC
    ist_dt = datetime(2026, 12, 2, 15, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    mem_ist = MemoryRecord(
        memory_id=uuid4(),
        lineage_id=lin_up,
        branch_group_id=uuid4(),
        subject="Auth",
        predicate="signing_alg",
        object_value="RS256",
        raw_statement="IST converted to UTC.",
        context_json={"env": ["prod"]},
        scope_mode=ScopeMode.EXPLICIT,
        criticality="NORMAL",
        status=MemoryStatus.ACTIVE,
        integrity_state=IntegrityState.VALID,
        confidence=0.9,
        valid_from=ist_dt,
        tx_from=ist_dt,
    )
    assert mem_ist.valid_from.tzinfo == timezone.utc
    assert mem_ist.valid_from.hour == 10

    snap = QuerySnapshotRecord(
        snapshot_id=uuid4(),
        question="What signing alg?",
        answer_summary="RS256",
        cited_lineages=[lin_up],
        created_at=now,
    )
    assert snap.integrity_state == "VALID"

    ingest_req = IngestClaimRequest(
        claim=ExtractedClaim(
            subject="Auth",
            predicate="signing_alg",
            object_value="RS256",
            raw_statement="Auth uses RS256.",
        ),
        evidence=EvidenceInput(
            source_name="official_rfc",
            origin_ref="rfc-104",
            evidence_type=EvidenceType.SIGNED_SPEC,
            raw_text="RFC-104 spec",
        ),
    )
    assert ingest_req.dry_run is True
