"""Comprehensive tests for Quarantine Review & Rehabilitation Workflow (Phase F1.1)."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models.schemas import (
    EventType,
    EvidenceInput,
    EvidenceType,
    ExtractedClaim,
    IngestClaimRequest,
    IngestionDecision,
    MemoryStatus,
    QuarantineReviewOutcome,
    QuarantineReviewRequest,
    ScopeMode,
    SourceConfig,
)
from app.repositories import InMemoryMemoryRepository
from app.services.event_ledger import EventLedger
from app.services.quarantine_service import (
    QuarantineAlreadyReviewedError,
    QuarantineNotFoundError,
    QuarantinePromotionRejectedError,
    QuarantineService,
    QuarantineValidationError,
)
from app.services.temporal_engine import TemporalEngine
from app.services.triage_kernel import TriageKernel


def utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def _setup_services():
    repo = InMemoryMemoryRepository(
        initial_sources=[
            SourceConfig(name="official_rfc", source_type="spec", reliability_prior=0.92),
            SourceConfig(name="security_audit", source_type="audit", reliability_prior=0.95),
            SourceConfig(name="telemetry_log", source_type="telemetry", reliability_prior=0.90),
            SourceConfig(name="chat_slack", source_type="chat", reliability_prior=0.35),
        ]
    )
    temporal = TemporalEngine(repo)
    ledger = EventLedger(repo)
    kernel = TriageKernel(repo, temporal=temporal, ledger=ledger)
    quarantine = QuarantineService(repo, kernel=kernel, ledger=ledger)
    return repo, temporal, ledger, kernel, quarantine


def test_evidence_lookup_defensive_copy_and_quarantine_inspection() -> None:
    repo, _, _, kernel, quarantine = _setup_services()
    t1 = utc(2026, 11, 22)

    rej = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="opaque",
                raw_statement="Slack rumour: opaque tokens.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t1,
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                author_id="dev_alice",
                origin_ref="slack-2201",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="Heard opaque tokens.",
            ),
            observed_at=t1,
            dry_run=False,
        )
    )
    assert rej.decision == IngestionDecision.REJECT
    assert rej.resulting_status == MemoryStatus.QUARANTINED

    listed = quarantine.list_quarantined()
    assert len(listed) == 1
    assert listed[0]["memory"].memory_id == rej.memory_id
    assert listed[0]["reviewed"] is False
    assert listed[0]["original_quarantine_event_id"] == rej.event_id

    ev = listed[0]["evidence"][0]
    fetched = repo.get_evidence(ev.evidence_id)
    assert fetched is not None
    assert fetched.origin_ref == "slack-2201"

    # Defensive copy isolation
    fetched.raw_text = "MUTATED"
    assert repo.get_evidence(ev.evidence_id).raw_text == "Heard opaque tokens."  # type: ignore[union-attr]
    assert repo.get_evidence(uuid4()) is None


def test_promotion_rejected_when_approval_or_verification_insufficient() -> None:
    repo, _, ledger, kernel, quarantine = _setup_services()
    t1 = utc(2026, 11, 15)
    t2 = utc(2026, 11, 22)
    t3 = utc(2026, 11, 25)

    # Active prod RS256 (HIGH criticality)
    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="RS256",
                raw_statement="Prod RS256.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t1,
                criticality="HIGH",
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-104",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="RS256",
            ),
            observed_at=t1,
            dry_run=False,
        )
    )

    # Low-trust Slack rumor -> QUARANTINED
    rej = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="opaque",
                raw_statement="Prod switched to opaque.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t2,
                criticality="HIGH",
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                origin_ref="slack-1",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="opaque",
            ),
            observed_at=t2,
            dry_run=False,
        )
    )
    ev_id = repo.list_evidence_for_lineage(rej.lineage_id)[0].evidence_id  # type: ignore[arg-type]
    before_mems = [m.model_dump() for m in repo.list_all_memories()]
    before_evts = [e.model_dump() for e in ledger.list_events()]

    # 1. Missing explicit operator_approved=True
    with pytest.raises(QuarantinePromotionRejectedError, match="operator_approved=True"):
        quarantine.review_evidence(
            ev_id,
            QuarantineReviewRequest(
                outcome=QuarantineReviewOutcome.PROMOTE,
                reviewer="sec_lead",
                reason="Missing approval flag",
                operator_approved=False,
                reviewed_at=t3,
            ),
        )

    # 2. Approved, but NO additional verified evidence -> still fails trust gate!
    with pytest.raises(QuarantinePromotionRejectedError, match="deterministic governance gates"):
        quarantine.review_evidence(
            ev_id,
            QuarantineReviewRequest(
                outcome=QuarantineReviewOutcome.PROMOTE,
                reviewer="sec_lead",
                reason="Insufficient rumor evidence",
                operator_approved=True,
                confirm_high_impact=True,
                reviewed_at=t3,
            ),
        )

    # Zero partial writes, zero extra quarantine rows, zero review events
    assert [m.model_dump() for m in repo.list_all_memories()] == before_mems
    assert [e.model_dump() for e in ledger.list_events()] == before_evts


def test_successful_promotion_preserves_quarantine_and_temporal_history() -> None:
    repo, temporal, ledger, kernel, quarantine = _setup_services()
    t_nov15 = utc(2026, 11, 15)
    t_nov22 = utc(2026, 11, 22)
    t_dec02 = utc(2026, 12, 2)

    prod_rs = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="RS256",
                raw_statement="Prod RS256.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_nov15,
                criticality="HIGH",
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-104",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="RS256",
            ),
            observed_at=t_nov15,
            dry_run=False,
        )
    )

    rumor = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="opaque",
                raw_statement="Prod migrated to opaque.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=utc(2026, 11, 28),
                criticality="HIGH",
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                origin_ref="slack-22",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="Heard opaque migration Nov 28.",
            ),
            observed_at=t_nov22,
            dry_run=False,
        )
    )

    orig_q_evt = ledger.get_event(rumor.event_id)  # type: ignore[arg-type]
    assert orig_q_evt is not None
    orig_q_evt_dump = orig_q_evt.model_dump()
    ev_id = repo.list_evidence_for_lineage(rumor.lineage_id)[0].evidence_id  # type: ignore[arg-type]

    review = quarantine.review_evidence(
        ev_id,
        QuarantineReviewRequest(
            outcome=QuarantineReviewOutcome.PROMOTE,
            reviewer="sec_lead",
            reason="Verified by signed audit RFC-119",
            operator_approved=True,
            confirm_high_impact=True,
            verification_evidence=EvidenceInput(
                source_name="security_audit",
                author_id="sec_auditor",
                origin_ref="audit-119",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="Confirmed migration Nov 28.",
            ),
            reviewed_at=t_dec02,
        ),
    )

    assert review.success is True
    assert review.outcome == QuarantineReviewOutcome.PROMOTE
    assert review.promoted_ingest_result is not None
    assert review.promoted_ingest_result.decision == IngestionDecision.UPDATE
    assert review.promoted_ingest_result.lineage_id == prod_rs.lineage_id

    # Original quarantined record, evidence, and event remain untouched
    q_mem = repo.get_memory(rumor.memory_id)  # type: ignore[arg-type]
    assert q_mem is not None and q_mem.status == MemoryStatus.QUARANTINED
    assert repo.get_evidence(ev_id) is not None
    assert ledger.get_event(orig_q_evt.event_id).model_dump() == orig_q_evt_dump  # type: ignore[union-attr]

    # Audit event created properly
    prom_evt = ledger.get_event(review.review_event_id)  # type: ignore[arg-type]
    assert prom_evt is not None
    assert prom_evt.event_type == EventType.QUARANTINE_PROMOTED
    assert prom_evt.actor == "sec_lead"
    assert prom_evt.target_event_id == orig_q_evt.event_id

    # Temporal history preserved: Nov 30 at Nov 30 -> RS256; Nov 30 at Dec 2 -> opaque
    assert temporal.query_at(utc(2026, 11, 30), utc(2026, 11, 30), lineage_id=prod_rs.lineage_id)[0].object_value == "RS256"
    assert temporal.query_at(utc(2026, 11, 30), utc(2026, 12, 2, 12), lineage_id=prod_rs.lineage_id)[0].object_value == "opaque"

    # Duplicate review blocked
    with pytest.raises(QuarantineAlreadyReviewedError):
        quarantine.review_evidence(
            ev_id,
            QuarantineReviewRequest(
                outcome=QuarantineReviewOutcome.DISMISS,
                reviewer="sec_lead",
                reason="Duplicate",
                reviewed_at=utc(2026, 12, 3),
            ),
        )


def test_successful_dismissal_keeps_claim_out_of_active_memory() -> None:
    repo, temporal, ledger, kernel, quarantine = _setup_services()
    t1 = utc(2026, 11, 22)

    rej = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="Gateway",
                predicate="tls_mode",
                object_value="TLS1.0",
                raw_statement="Rumour: TLS1.0 enabled.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t1,
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                origin_ref="slack-tls",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="TLS1.0",
            ),
            observed_at=t1,
            dry_run=False,
        )
    )
    ev_id = repo.list_evidence_for_lineage(rej.lineage_id)[0].evidence_id  # type: ignore[arg-type]
    orig_evt_dump = ledger.get_event(rej.event_id).model_dump()  # type: ignore[union-attr]

    res = quarantine.review_evidence(
        ev_id,
        QuarantineReviewRequest(
            outcome=QuarantineReviewOutcome.DISMISS,
            reviewer="ops_lead",
            reason="Verified false rumour; TLS 1.3 only.",
            reviewed_at=utc(2026, 11, 23),
        ),
    )

    assert res.success is True
    assert res.outcome == QuarantineReviewOutcome.DISMISS
    assert res.promoted_ingest_result is None
    assert temporal.query_at(utc(2026, 11, 24), utc(2026, 11, 24), subject="Gateway", predicate="tls_mode") == []
    assert repo.get_memory(rej.memory_id).status == MemoryStatus.QUARANTINED  # type: ignore[union-attr]
    assert ledger.get_event(rej.event_id).model_dump() == orig_evt_dump  # type: ignore[union-attr]

    dismiss_evt = ledger.get_event(res.review_event_id)  # type: ignore[arg-type]
    assert dismiss_evt is not None
    assert dismiss_evt.event_type == EventType.QUARANTINE_DISMISSED
    assert dismiss_evt.actor == "ops_lead"
    assert dismiss_evt.target_event_id == rej.event_id

    # Second dismissal blocked
    with pytest.raises(QuarantineAlreadyReviewedError):
        quarantine.review_evidence(
            ev_id,
            QuarantineReviewRequest(
                outcome=QuarantineReviewOutcome.DISMISS,
                reviewer="ops_lead",
                reason="Again",
                reviewed_at=utc(2026, 11, 24),
            ),
        )


def test_promotion_atomicity_on_failure() -> None:
    repo, _, ledger, kernel, quarantine = _setup_services()
    t1 = utc(2026, 11, 22)

    rej = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="Cache",
                predicate="ttl",
                object_value="60s",
                raw_statement="Cache TTL 60s.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t1,
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                origin_ref="slack-cache",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="60s",
            ),
            observed_at=t1,
            dry_run=False,
        )
    )
    ev_id = repo.list_evidence_for_lineage(rej.lineage_id)[0].evidence_id  # type: ignore[arg-type]

    before_mems = [m.model_dump() for m in repo.list_all_memories()]
    before_evts = [e.model_dump() for e in ledger.list_events()]

    orig_append = repo.append_event
    calls = 0

    def fail_on_second_append(evt):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("Simulated crash on QUARANTINE_PROMOTED append")
        return orig_append(evt)

    repo.append_event = fail_on_second_append  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="Simulated crash"):
        quarantine.review_evidence(
            ev_id,
            QuarantineReviewRequest(
                outcome=QuarantineReviewOutcome.PROMOTE,
                reviewer="ops_lead",
                reason="Verified",
                operator_approved=True,
                verification_evidence=EvidenceInput(
                    source_name="official_rfc",
                    origin_ref="rfc-cache",
                    evidence_type=EvidenceType.SIGNED_SPEC,
                    raw_text="Confirmed 60s",
                ),
                reviewed_at=utc(2026, 11, 23),
            ),
        )

    repo.append_event = orig_append  # type: ignore[method-assign]
    assert [m.model_dump() for m in repo.list_all_memories()] == before_mems
    assert [e.model_dump() for e in ledger.list_events()] == before_evts


def test_quarantine_api_endpoint_validation_promotion_and_errors() -> None:
    client = TestClient(create_app())

    # Active prod memory
    r_active = client.post(
        "/claims/ingest",
        json={
            "claim": {
                "subject": "AuthService",
                "predicate": "auth_mode",
                "object_value": "RS256",
                "raw_statement": "Prod RS256.",
                "context": {"env": ["prod"]},
                "scope_mode": "EXPLICIT",
                "valid_from": "2026-11-15T00:00:00Z",
            },
            "evidence": {
                "source_name": "official_rfc",
                "origin_ref": "rfc-1",
                "evidence_type": "SIGNED_SPEC",
                "raw_text": "RS256",
            },
            "observed_at": "2026-11-15T00:00:00Z",
            "dry_run": False,
        },
    )
    assert r_active.status_code == 200
    active_lineage_id = r_active.json()["lineage_id"]
    active_ev_id = client.get(f"/memories/{active_lineage_id}").json()["evidence"][0]["evidence_id"]

    # Ambiguous UNKNOWN claim -> REJECT -> QUARANTINED
    r_ambig = client.post(
        "/claims/ingest",
        json={
            "claim": {
                "subject": "AuthService",
                "predicate": "auth_mode",
                "object_value": "JWKS_v2",
                "raw_statement": "Auth uses JWKS_v2 (missing env).",
                "context": {},
                "scope_mode": "UNSPECIFIED",
                "valid_from": "2026-11-20T00:00:00Z",
            },
            "evidence": {
                "source_name": "official_rfc",
                "origin_ref": "rfc-ambig",
                "evidence_type": "SIGNED_SPEC",
                "raw_text": "JWKS_v2",
            },
            "observed_at": "2026-11-20T00:00:00Z",
            "dry_run": False,
        },
    )
    assert r_ambig.status_code == 200
    assert r_ambig.json()["resulting_status"] == "QUARANTINED"

    q_list = client.get("/quarantine").json()
    assert len(q_list) == 1
    q_ev_id = q_list[0]["evidence"][0]["evidence_id"]

    # Missing evidence -> 404
    assert (
        client.post(
            f"/quarantine/{uuid4()}/review",
            json={"outcome": "DISMISS", "reviewer": "op", "reason": "Missing"},
        ).status_code
        == 404
    )

    # Invalid outcome enum -> 422
    assert (
        client.post(
            f"/quarantine/{q_ev_id}/review",
            json={"outcome": "INVALID", "reviewer": "op", "reason": "Bad"},
        ).status_code
        == 422
    )

    # Evidence linked to ACTIVE (non-quarantined) memory -> 400
    assert (
        client.post(
            f"/quarantine/{active_ev_id}/review",
            json={"outcome": "DISMISS", "reviewer": "op", "reason": "Not quarantined"},
        ).status_code
        == 400
    )

    # Promoting ambiguous claim without context_override fails -> 400
    assert (
        client.post(
            f"/quarantine/{q_ev_id}/review",
            json={
                "outcome": "PROMOTE",
                "reviewer": "op",
                "reason": "Still ambiguous",
                "operator_approved": True,
                "reviewed_at": "2026-11-21T00:00:00Z",
            },
        ).status_code
        == 400
    )

    # Promoting with clarified disjoint context_override={"env": ["staging"]} -> 200 COEXIST!
    r_prom = client.post(
        f"/quarantine/{q_ev_id}/review",
        json={
            "outcome": "PROMOTE",
            "reviewer": "arch_lead",
            "reason": "Clarified scope applies to staging.",
            "operator_approved": True,
            "context_override": {"env": ["staging"]},
            "scope_mode_override": "EXPLICIT",
            "reviewed_at": "2026-11-21T00:00:00Z",
        },
    )
    assert r_prom.status_code == 200
    body = r_prom.json()
    assert body["success"] is True
    assert body["promoted_ingest_result"]["decision"] == "COEXIST"

    # Duplicate review -> 409
    assert (
        client.post(
            f"/quarantine/{q_ev_id}/review",
            json={"outcome": "DISMISS", "reviewer": "arch_lead", "reason": "Already promoted"},
        ).status_code
        == 409
    )

