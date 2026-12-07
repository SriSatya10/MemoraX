"""Comprehensive unit and integration tests for TriageKernel (Phase E2)."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.models.schemas import (
    ContextRelation,
    DependencyRef,
    EventType,
    EvidenceInput,
    EvidenceType,
    ExtractedClaim,
    IngestClaimRequest,
    IngestionDecision,
    IntegrityState,
    MemoryStatus,
    QuerySnapshotRecord,
    ScopeMode,
    SourceConfig,
)
from app.repositories import InMemoryMemoryRepository
from app.services.temporal_engine import TemporalEngine
from app.services.triage_kernel import TriageKernel, UnknownSourceError


def utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def _repo_with_sources() -> InMemoryMemoryRepository:
    return InMemoryMemoryRepository(
        initial_sources=[
            SourceConfig(name="official_rfc", source_type="architecture_spec", reliability_prior=0.90),
            SourceConfig(name="security_audit", source_type="signed_audit", reliability_prior=0.95),
            SourceConfig(name="telemetry_log", source_type="system_telemetry", reliability_prior=0.88),
            SourceConfig(name="senior_engineer", source_type="human_expert", reliability_prior=0.82),
            SourceConfig(name="chat_slack", source_type="informal_chat", reliability_prior=0.35),
        ]
    )


def test_1_create_with_no_matching_memory() -> None:
    repo = _repo_with_sources()
    kernel = TriageKernel(repo)
    t_nov15 = utc(2026, 11, 15)

    resp = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="token_ttl",
                object_value="15m",
                raw_statement="Production token TTL is 15m.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_nov15,
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                author_id="arch_lead",
                origin_ref="rfc-104",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="RFC-104: Prod token TTL is 15m.",
            ),
            observed_at=t_nov15,
            dry_run=False,
        )
    )

    assert resp.decision == IngestionDecision.CREATE
    assert resp.resulting_status == MemoryStatus.ACTIVE
    assert resp.committed is True
    assert resp.event_id is not None
    assert resp.lineage_id is not None

    assert len(repo.list_all_memories()) == 1
    assert len(repo.list_evidence_for_lineage(resp.lineage_id)) == 1
    events = repo.list_events()
    assert len(events) == 1
    assert events[0].decision == IngestionDecision.CREATE
    assert events[0].event_type == EventType.MEMORY_CREATED
    assert events[0].actor == "arch_lead"


def test_2_update_with_valid_later_effective_time_claim() -> None:
    repo = _repo_with_sources()
    kernel = TriageKernel(repo)
    t_nov15 = utc(2026, 11, 15)
    t_dec1 = utc(2026, 12, 1)

    c1 = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="Gateway",
                predicate="rate_limit",
                object_value="100rpm",
                raw_statement="Prod rate limit is 100rpm.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_nov15,
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-10",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="100rpm",
            ),
            observed_at=t_nov15,
            dry_run=False,
        )
    )

    c2 = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="Gateway",
                predicate="rate_limit",
                object_value="500rpm",
                raw_statement="Prod rate limit raised to 500rpm.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_dec1,
            ),
            evidence=EvidenceInput(
                source_name="security_audit",
                origin_ref="rfc-20",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="Raised to 500rpm effective Dec 1.",
            ),
            observed_at=t_dec1,
            dry_run=False,
        )
    )

    assert c2.decision == IngestionDecision.UPDATE
    assert c2.resulting_status == MemoryStatus.ACTIVE
    assert c2.committed is True
    assert c2.lineage_id == c1.lineage_id
    assert c2.explanation.bitemporal_action == "FORWARD_BITEMPORAL_UPDATE"

    temporal = TemporalEngine(repo)
    assert temporal.query_at(utc(2026, 11, 20), t_dec1)[0].object_value == "100rpm"
    assert temporal.query_at(utc(2026, 12, 5), t_dec1)[0].object_value == "500rpm"


def test_3_coexist_with_proven_disjoint_contexts() -> None:
    repo = _repo_with_sources()
    kernel = TriageKernel(repo)
    t1 = utc(2026, 11, 15)
    t2 = utc(2026, 11, 18)

    r_prod = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="token_ttl",
                object_value="15m",
                raw_statement="Prod TTL is 15m.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t1,
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-104",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="Prod TTL 15m",
            ),
            observed_at=t1,
            dry_run=False,
        )
    )

    r_staging = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="token_ttl",
                object_value="24h",
                raw_statement="Staging TTL is 24h.",
                context={"env": ["staging"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t2,
            ),
            evidence=EvidenceInput(
                source_name="senior_engineer",
                origin_ref="devops-1",
                evidence_type=EvidenceType.DIRECT_ASSERTION,
                raw_text="Staging TTL 24h",
            ),
            observed_at=t2,
            dry_run=False,
        )
    )

    assert r_staging.decision == IngestionDecision.COEXIST
    assert r_staging.resulting_status == MemoryStatus.ACTIVE
    assert r_staging.committed is True
    assert r_staging.lineage_id != r_prod.lineage_id
    assert r_staging.explanation.context_relation == ContextRelation.DISJOINT

    m_prod = repo.get_memory(r_prod.memory_id)  # type: ignore[arg-type]
    m_staging = repo.get_memory(r_staging.memory_id)  # type: ignore[arg-type]
    assert m_prod is not None and m_staging is not None
    assert m_prod.branch_group_id == m_staging.branch_group_id


def test_4_5_reject_ambiguous_context_and_contradiction_preserves_quarantine() -> None:
    repo = _repo_with_sources()
    kernel = TriageKernel(repo)
    t1 = utc(2026, 11, 15)
    t2 = utc(2026, 11, 22)

    prod_resp = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="RS256",
                raw_statement="Prod Auth uses RS256.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t1,
                criticality="HIGH",
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-104",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="RFC-104 RS256",
            ),
            observed_at=t1,
            dry_run=False,
        )
    )

    # Ambiguous UNKNOWN context (missing env) must be REJECTED and QUARANTINED
    ambig_resp = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="HS256",
                raw_statement="Auth uses HS256 (missing env).",
                context={},
                scope_mode=ScopeMode.UNSPECIFIED,
                valid_from=t2,
            ),
            evidence=EvidenceInput(
                source_name="security_audit",
                origin_ref="note-ambig",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="Auth uses HS256",
            ),
            observed_at=t2,
            dry_run=False,
        )
    )
    assert ambig_resp.decision == IngestionDecision.REJECT
    assert ambig_resp.resulting_status == MemoryStatus.QUARANTINED
    assert ambig_resp.committed is True
    assert ambig_resp.explanation.context_relation == ContextRelation.UNKNOWN
    assert ambig_resp.explanation.rejection_reason == "AMBIGUOUS_CONTEXT_SCOPE"

    # Low-trust Slack rumor contradicting RS256 in prod -> REJECT + QUARANTINED
    rumor_resp = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="Opaque",
                raw_statement="Heard prod switched to Opaque.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t2,
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                author_id="dev_alice",
                origin_ref="slack-101",
                correlation_group_id="thread-42",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="Heard prod switched to Opaque.",
            ),
            observed_at=t2,
            dry_run=False,
        )
    )
    assert rumor_resp.decision == IngestionDecision.REJECT
    assert rumor_resp.resulting_status == MemoryStatus.QUARANTINED
    assert rumor_resp.committed is True

    # Active bitemporal queries must still return RS256 only (never quarantined rows)
    temporal = TemporalEngine(repo)
    active_on_t2 = temporal.query_at(t2, t2, subject="AuthService", predicate="auth_mode")
    assert [m.object_value for m in active_on_t2] == ["RS256"]
    assert repo.get_memory(prod_resp.memory_id).status == MemoryStatus.ACTIVE  # type: ignore[union-attr]

    # Evidence for quarantined claims must be preserved
    assert len(repo.list_evidence_for_lineage(rumor_resp.lineage_id)) == 1  # type: ignore[arg-type]


def test_6_7_same_value_evidence_attachment_and_correlated_forwarding() -> None:
    repo = _repo_with_sources()
    kernel = TriageKernel(repo)
    t1 = utc(2026, 11, 15)
    t2 = utc(2026, 11, 16)
    t3 = utc(2026, 11, 17)

    base = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="RS256",
                raw_statement="Prod Auth uses RS256.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t1,
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                author_id="arch_lead",
                origin_ref="rfc-104",
                correlation_group_id="rfc-104",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="RFC-104 RS256",
            ),
            observed_at=t1,
            dry_run=False,
        )
    )

    # Independent same-value evidence -> UPDATE with EVIDENCE_ATTACHED_NO_VALUE_CHANGE, no new MemoryRecord
    corrob = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="rs256",
                raw_statement="Telemetry confirms RS256.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t2,
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                author_id="telemetry_daemon",
                origin_ref="log-88",
                correlation_group_id="log-88",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="Token header alg=RS256",
            ),
            observed_at=t2,
            dry_run=False,
        )
    )
    assert corrob.decision == IngestionDecision.UPDATE
    assert corrob.resulting_status == MemoryStatus.ACTIVE
    assert corrob.committed is True
    assert corrob.lineage_id == base.lineage_id
    assert corrob.memory_id == base.memory_id
    assert corrob.explanation.bitemporal_action == "EVIDENCE_ATTACHED_NO_VALUE_CHANGE"
    assert corrob.explanation.correlated_duplicate_detected is False
    assert len(repo.list_all_memories()) == 1  # No extra temporal slice created!

    # Forwarded copy citing the same correlation_group_id="log-88" -> is_independent=False
    forwarded = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="RS256",
                raw_statement="Fwd: Telemetry says RS256.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t3,
            ),
            evidence=EvidenceInput(
                source_name="senior_engineer",
                author_id="eng_bob",
                origin_ref="slack-fwd-99",
                correlation_group_id="log-88",
                evidence_type=EvidenceType.DIRECT_ASSERTION,
                raw_text="Fwd log-88: alg=RS256",
            ),
            observed_at=t3,
            dry_run=False,
        )
    )
    assert forwarded.decision == IngestionDecision.UPDATE
    assert forwarded.explanation.bitemporal_action == "EVIDENCE_ATTACHED_NO_VALUE_CHANGE"
    assert forwarded.explanation.correlated_duplicate_detected is True
    assert len(repo.list_all_memories()) == 1

    ev_list = repo.list_evidence_for_lineage(base.lineage_id)  # type: ignore[arg-type]
    assert len(ev_list) == 3
    assert [e.is_independent for e in ev_list] == [True, True, False]
    assert len(repo.list_events()) == 3


def test_8_9_high_impact_update_confirmation_gate_and_commit() -> None:
    repo = _repo_with_sources()
    kernel = TriageKernel(repo)
    t_nov15 = utc(2026, 11, 15)
    t_nov28 = utc(2026, 11, 28)
    t_dec2 = utc(2026, 12, 2)

    auth = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="RS256",
                raw_statement="Prod Auth uses RS256.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_nov15,
                criticality="HIGH",
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-104",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="RFC-104",
            ),
            observed_at=t_nov15,
            dry_run=False,
        )
    )

    webhook = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="PartnerWebhook",
                predicate="verify_mode",
                object_value="JWKS",
                raw_statement="PartnerWebhook verifies via JWKS.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_nov15,
                depends_on=[DependencyRef(subject="AuthService", predicate="auth_mode", relation_type="DEPENDS_ON")],
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-105",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="RFC-105",
            ),
            observed_at=t_nov15,
            dry_run=False,
        )
    )

    snap = repo.save_query_snapshot(
        QuerySnapshotRecord(
            snapshot_id=uuid4(),
            question="How does PartnerWebhook verify?",
            answer_summary="JWKS via RS256",
            cited_lineages=[webhook.lineage_id],  # type: ignore[list-item]
            created_at=t_nov15,
        )
    )

    update_claim = ExtractedClaim(
        subject="AuthService",
        predicate="auth_mode",
        object_value="Opaque",
        raw_statement="Audit: Prod Auth migrated to Opaque effective Nov 28.",
        context={"env": ["prod"]},
        scope_mode=ScopeMode.EXPLICIT,
        valid_from=t_nov28,
        criticality="HIGH",
    )
    update_ev = EvidenceInput(
        source_name="security_audit",
        author_id="sec_lead",
        origin_ref="audit-119",
        evidence_type=EvidenceType.SIGNED_SPEC,
        raw_text="Signed audit: migrated Nov 28.",
    )

    # Without confirmation -> ZERO writes, committed=False, AWAITING_HIGH_IMPACT_CONFIRMATION
    unconfirmed = kernel.ingest(
        IngestClaimRequest(
            claim=update_claim,
            evidence=update_ev,
            observed_at=t_dec2,
            dry_run=False,
            confirm_high_impact=False,
        )
    )
    assert unconfirmed.decision == IngestionDecision.UPDATE
    assert unconfirmed.committed is False
    assert unconfirmed.explanation.bitemporal_action == "AWAITING_HIGH_IMPACT_CONFIRMATION"
    assert unconfirmed.impact_report.requires_confirmation is True
    assert unconfirmed.impact_report.direct_count == 1
    assert repo.get_memory(webhook.memory_id).integrity_state == IntegrityState.VALID  # type: ignore[union-attr]
    assert len(repo.list_events()) == 2  # No update event written

    # With confirmation -> commits atomically, updates AuthService and flags PartnerWebhook NEEDS_RECHECK
    confirmed = kernel.ingest(
        IngestClaimRequest(
            claim=update_claim,
            evidence=update_ev,
            observed_at=t_dec2,
            dry_run=False,
            confirm_high_impact=True,
        )
    )
    assert confirmed.decision == IngestionDecision.UPDATE
    assert confirmed.resulting_status == MemoryStatus.ACTIVE
    assert confirmed.committed is True
    assert confirmed.explanation.bitemporal_action == "RETROACTIVE_BITEMPORAL_UPDATE"
    assert repo.get_memory(webhook.memory_id).integrity_state == IntegrityState.NEEDS_RECHECK  # type: ignore[union-attr]
    assert repo.list_query_snapshots()[0].snapshot_id == snap.snapshot_id
    assert repo.list_query_snapshots()[0].integrity_state == "STALE_ANSWER"

    events = repo.list_events()
    assert len(events) == 4
    upd_evt = events[-2]
    flag_evt = events[-1]
    assert upd_evt.event_type == EventType.MEMORY_UPDATED
    assert len(upd_evt.impact_snapshot) == 1
    assert upd_evt.before_state is not None
    assert upd_evt.after_state is not None
    assert flag_evt.event_type == EventType.DEPENDENCY_FLAGGED
    assert flag_evt.primary_lineage_id == webhook.lineage_id
    assert repo.get_memory(webhook.memory_id).needs_review is True  # type: ignore[union-attr]
    assert auth.lineage_id == confirmed.lineage_id


def test_10_transaction_failure_leaves_repository_state_unchanged() -> None:
    repo = _repo_with_sources()
    kernel = TriageKernel(repo)
    t1 = utc(2026, 11, 15)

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
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-1",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="RFC-1",
            ),
            observed_at=t1,
            dry_run=False,
        )
    )

    before_memories = [m.model_dump() for m in repo.list_all_memories()]
    before_events = [e.model_dump() for e in repo.list_events()]

    # Force failure when appending the event inside the atomic UPDATE transaction
    orig_append = repo.append_event

    def broken_append(evt):
        raise RuntimeError("Simulated event ledger crash")

    repo.append_event = broken_append  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="Simulated event ledger crash"):
        kernel.ingest(
            IngestClaimRequest(
                claim=ExtractedClaim(
                    subject="AuthService",
                    predicate="auth_mode",
                    object_value="Opaque",
                    raw_statement="Prod Opaque.",
                    context={"env": ["prod"]},
                    scope_mode=ScopeMode.EXPLICIT,
                    valid_from=utc(2026, 12, 1),
                ),
                evidence=EvidenceInput(
                    source_name="security_audit",
                    origin_ref="audit-2",
                    evidence_type=EvidenceType.SIGNED_SPEC,
                    raw_text="Audit 2",
                ),
                observed_at=utc(2026, 12, 1),
                dry_run=False,
                confirm_high_impact=True,
            )
        )

    repo.append_event = orig_append  # type: ignore[method-assign]

    assert [m.model_dump() for m in repo.list_all_memories()] == before_memories
    assert [e.model_dump() for e in repo.list_events()] == before_events


def test_unknown_source_raises_explicit_error() -> None:
    repo = _repo_with_sources()
    kernel = TriageKernel(repo)
    with pytest.raises(UnknownSourceError):
        kernel.ingest(
            IngestClaimRequest(
                claim=ExtractedClaim(
                    subject="Svc",
                    predicate="k",
                    object_value="v",
                    raw_statement="Svc k=v",
                ),
                evidence=EvidenceInput(
                    source_name="unregistered_source",
                    origin_ref="x-1",
                    raw_text="x",
                ),
            )
        )

