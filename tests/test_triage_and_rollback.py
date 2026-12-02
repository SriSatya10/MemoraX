"""Comprehensive tests for verified compensating rollback (Phase E4)."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.models.schemas import (
    DependencyRef,
    EventType,
    EvidenceInput,
    EvidenceType,
    ExtractedClaim,
    IngestClaimRequest,
    IntegrityState,
    MemoryStatus,
    RollbackRequest,
    ScopeMode,
    SourceConfig,
)
from app.repositories import InMemoryMemoryRepository
from app.services.event_ledger import EventLedger
from app.services.temporal_engine import TemporalEngine, intervals_overlap
from app.services.triage_kernel import TriageKernel


def utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def _setup_kernel() -> tuple[InMemoryMemoryRepository, EventLedger, TriageKernel, TemporalEngine]:
    repo = InMemoryMemoryRepository(
        initial_sources=[
            SourceConfig(name="official_rfc", source_type="spec", reliability_prior=0.90),
            SourceConfig(name="security_audit", source_type="audit", reliability_prior=0.95),
            SourceConfig(name="telemetry_log", source_type="telemetry", reliability_prior=0.92),
            SourceConfig(name="oncall_alert", source_type="alert", reliability_prior=0.96),
            SourceConfig(name="chat_slack", source_type="chat", reliability_prior=0.35),
        ]
    )
    ledger = EventLedger(repo)
    temporal = TemporalEngine(repo)
    kernel = TriageKernel(repo, temporal=temporal, ledger=ledger)
    return repo, ledger, kernel, temporal


def _ingest_prod_auth(
    kernel: TriageKernel,
    value: str,
    valid_from: datetime,
    observed_at: datetime,
    source_name: str = "official_rfc",
    evidence_type: EvidenceType = EvidenceType.SIGNED_SPEC,
    origin_ref: str = "ref-1",
    criticality: str = "NORMAL",
    confirm_high_impact: bool = True,
):
    return kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value=value,
                raw_statement=f"Prod AuthService auth_mode = {value}",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=valid_from,
                criticality=criticality,  # type: ignore[arg-type]
            ),
            evidence=EvidenceInput(
                source_name=source_name,
                author_id=source_name,
                origin_ref=origin_ref,
                evidence_type=evidence_type,
                raw_text=f"{origin_ref}: {value}",
            ),
            observed_at=observed_at,
            dry_run=False,
            confirm_high_impact=confirm_high_impact,
        )
    )


def test_safe_rollback_and_temporal_history_invariants() -> None:
    repo, ledger, kernel, temporal = _setup_kernel()

    # Create RS256 on Nov 15, update to Opaque on Dec 2 (effective Nov 28), bad HS256 on Dec 3
    r1 = _ingest_prod_auth(kernel, "RS256", utc(2026, 11, 15), utc(2026, 11, 15), origin_ref="rfc-104")
    r2 = _ingest_prod_auth(
        kernel, "Opaque", utc(2026, 11, 28), utc(2026, 12, 2), source_name="security_audit", origin_ref="audit-119"
    )
    r3_bad = _ingest_prod_auth(
        kernel, "HS256", utc(2026, 12, 3), utc(2026, 12, 3), source_name="oncall_alert", evidence_type=EvidenceType.DIRECT_LOG, origin_ref="alert-99"
    )

    # Unrelated update on a separate lineage must NOT block rollback of AuthService
    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="BillingService",
                predicate="timeout",
                object_value="10s",
                raw_statement="Billing timeout 10s.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=utc(2026, 12, 3, 12),
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-billing",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="10s",
            ),
            observed_at=utc(2026, 12, 3, 12),
            dry_run=False,
        )
    )

    orig_bad_event = ledger.get_event(r3_bad.event_id)  # type: ignore[arg-type]
    assert orig_bad_event is not None
    orig_bad_dump = orig_bad_event.model_dump()

    rb = ledger.rollback_event(
        RollbackRequest(
            event_id=r3_bad.event_id,  # type: ignore[arg-type]
            operator_note="False alert from wrong cluster",
            actor="incident_commander",
            tx_time=utc(2026, 12, 4),
            confirm_high_impact=True,
        )
    )

    assert rb.success is True
    assert rb.reverted_event_id == r3_bad.event_id
    assert rb.compensating_event_id is not None
    assert rb.restored_memory_id is not None
    assert rb.rejected_reason is None

    # Erroneous HS256 row became REVERTED with closed tx_to = Dec 4
    err_row = repo.get_memory(r3_bad.memory_id)  # type: ignore[arg-type]
    assert err_row is not None
    assert err_row.status == MemoryStatus.REVERTED
    assert err_row.tx_to == utc(2026, 12, 4)

    # Old Opaque row from Dec 2 was NEVER reactivated; restored value is a brand-new ACTIVE revision
    assert rb.restored_memory_id != r2.memory_id
    restored_row = repo.get_memory(rb.restored_memory_id)
    assert restored_row is not None
    assert restored_row.object_value == "Opaque"
    assert restored_row.status == MemoryStatus.ACTIVE
    assert restored_row.valid_from == utc(2026, 11, 28)
    assert restored_row.valid_to is None
    assert restored_row.tx_from == utc(2026, 12, 4)
    assert restored_row.tx_to is None

    # Historical event contents remain untouched; reverted status derived via compensating event
    fetched_orig = ledger.get_event(r3_bad.event_id)  # type: ignore[arg-type]
    assert fetched_orig is not None
    assert fetched_orig.is_reverted is False
    assert fetched_orig.model_dump() == orig_bad_dump
    assert ledger.is_event_reverted(r3_bad.event_id) is True  # type: ignore[arg-type]

    comp_evt = ledger.get_event(rb.compensating_event_id)
    assert comp_evt is not None
    assert comp_evt.event_type == EventType.EVENT_REVERTED
    assert comp_evt.target_event_id == r3_bad.event_id
    assert comp_evt.actor == "incident_commander"
    assert comp_evt.reason == "False alert from wrong cluster"

    # Bitemporal queries before and after rollback
    assert temporal.query_at(utc(2026, 12, 3, 12), utc(2026, 12, 3, 12), lineage_id=r1.lineage_id)[0].object_value == "HS256"
    assert temporal.query_at(utc(2026, 12, 3, 12), utc(2026, 12, 4, 12), lineage_id=r1.lineage_id)[0].object_value == "Opaque"
    assert temporal.query_at(utc(2026, 11, 20), utc(2026, 12, 4, 12), lineage_id=r1.lineage_id)[0].object_value == "RS256"

    # Open-tx slices remain pairwise non-overlapping
    open_slices = sorted(repo.list_open_tx_memories(r1.lineage_id), key=lambda s: s.valid_from)  # type: ignore[arg-type]
    assert len(open_slices) == 2
    assert intervals_overlap(
        open_slices[0].valid_from, open_slices[0].valid_to, open_slices[1].valid_from, open_slices[1].valid_to
    ) is False


def test_rollback_rejects_intervening_conflict_nonexistent_ineligible_and_double_revert() -> None:
    repo, ledger, kernel, _ = _setup_kernel()

    r1 = _ingest_prod_auth(kernel, "RS256", utc(2026, 11, 15), utc(2026, 11, 15), origin_ref="rfc-1")
    r2 = _ingest_prod_auth(kernel, "Opaque", utc(2026, 12, 1), utc(2026, 12, 1), source_name="security_audit", origin_ref="audit-2")
    r3 = _ingest_prod_auth(kernel, "EdDSA", utc(2026, 12, 2), utc(2026, 12, 2), source_name="oncall_alert", evidence_type=EvidenceType.DIRECT_LOG, origin_ref="alert-3")

    # 1. Nonexistent event
    missing = ledger.rollback_event(RollbackRequest(event_id=uuid4(), operator_note="Missing", tx_time=utc(2026, 12, 5)))
    assert missing.success is False
    assert "not found" in (missing.rejected_reason or "").lower()

    # 2. Intervening conflicting update: cannot revert r2 while r3 sits on top
    intervening = ledger.rollback_event(RollbackRequest(event_id=r2.event_id, operator_note="Skip r3", tx_time=utc(2026, 12, 5)))  # type: ignore[arg-type]
    assert intervening.success is False
    assert "intervening" in (intervening.rejected_reason or "").lower()

    # 3. Ineligible event: QUARANTINED claim
    rumor = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="Plaintext",
                raw_statement="Slack rumor.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=utc(2026, 12, 2, 12),
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                origin_ref="slack-1",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="Plaintext",
            ),
            observed_at=utc(2026, 12, 2, 12),
            dry_run=False,
        )
    )
    inelig_q = ledger.rollback_event(RollbackRequest(event_id=rumor.event_id, operator_note="Not mutating", tx_time=utc(2026, 12, 5)))  # type: ignore[arg-type]
    assert inelig_q.success is False
    assert "not eligible" in (inelig_q.rejected_reason or "").lower()

    # 4. Ineligible event: EVIDENCE_ATTACHED_NO_VALUE_CHANGE
    attach = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="EdDSA",
                raw_statement="Telemetry confirms EdDSA.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=utc(2026, 12, 2, 18),
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                origin_ref="log-eddsa",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="EdDSA",
            ),
            observed_at=utc(2026, 12, 2, 18),
            dry_run=False,
        )
    )
    inelig_attach = ledger.rollback_event(RollbackRequest(event_id=attach.event_id, operator_note="Attach only", tx_time=utc(2026, 12, 5)))  # type: ignore[arg-type]
    assert inelig_attach.success is False
    assert "not eligible" in (inelig_attach.rejected_reason or "").lower()

    # 5. Revert r3 cleanly, then verify double-revert and reverting the EVENT_REVERTED event itself fail
    ok = ledger.rollback_event(RollbackRequest(event_id=r3.event_id, operator_note="Revert r3", tx_time=utc(2026, 12, 5)))  # type: ignore[arg-type]
    assert ok.success is True

    double_rb = ledger.rollback_event(RollbackRequest(event_id=r3.event_id, operator_note="Revert again", tx_time=utc(2026, 12, 6)))  # type: ignore[arg-type]
    assert double_rb.success is False
    assert "already been reverted" in (double_rb.rejected_reason or "").lower()

    revert_comp = ledger.rollback_event(RollbackRequest(event_id=ok.compensating_event_id, operator_note="Revert comp", tx_time=utc(2026, 12, 6)))  # type: ignore[arg-type]
    assert revert_comp.success is False
    assert "not eligible" in (revert_comp.rejected_reason or "").lower()
    assert r1.lineage_id == r2.lineage_id


def test_dry_run_and_high_impact_approval_with_dependent_revalidation() -> None:
    repo, ledger, kernel, _ = _setup_kernel()

    auth = _ingest_prod_auth(
        kernel, "RS256", utc(2026, 11, 15), utc(2026, 11, 15), origin_ref="rfc-104", criticality="HIGH"
    )
    webhook = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="PartnerWebhook",
                predicate="verify_mode",
                object_value="JWKS",
                raw_statement="PartnerWebhook uses JWKS.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=utc(2026, 11, 15),
                depends_on=[DependencyRef(subject="AuthService", predicate="auth_mode")],
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-105",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="JWKS",
            ),
            observed_at=utc(2026, 11, 15),
            dry_run=False,
        )
    )
    bad = _ingest_prod_auth(
        kernel,
        "HS256",
        utc(2026, 12, 3),
        utc(2026, 12, 3),
        source_name="oncall_alert",
        evidence_type=EvidenceType.DIRECT_LOG,
        origin_ref="alert-99",
        criticality="HIGH",
        confirm_high_impact=True,
    )

    before_mems = [m.model_dump() for m in repo.list_all_memories()]
    before_evts = [e.model_dump() for e in repo.list_events()]

    # Dry-run rollback -> zero writes, returns ImpactReport preview
    dry = ledger.rollback_event(
        RollbackRequest(
            event_id=bad.event_id,  # type: ignore[arg-type]
            operator_note="Dry run check",
            tx_time=utc(2026, 12, 4),
            dry_run=True,
            confirm_high_impact=False,
        )
    )
    assert dry.success is False
    assert dry.rejected_reason == "DRY_RUN_ROLLBACK_PREVIEW"
    assert dry.impact_report is not None and dry.impact_report.requires_confirmation is True
    assert webhook.lineage_id in dry.affected_recheck_lineages
    assert [m.model_dump() for m in repo.list_all_memories()] == before_mems
    assert [e.model_dump() for e in repo.list_events()] == before_evts

    # Unconfirmed high-impact rollback -> zero writes
    unconf = ledger.rollback_event(
        RollbackRequest(
            event_id=bad.event_id,  # type: ignore[arg-type]
            operator_note="Unconfirmed attempt",
            tx_time=utc(2026, 12, 4),
            dry_run=False,
            confirm_high_impact=False,
        )
    )
    assert unconf.success is False
    assert unconf.rejected_reason == "AWAITING_HIGH_IMPACT_ROLLBACK_CONFIRMATION"
    assert [m.model_dump() for m in repo.list_all_memories()] == before_mems
    assert [e.model_dump() for e in repo.list_events()] == before_evts

    # Confirmed high-impact rollback -> commits & keeps PartnerWebhook flagged NEEDS_RECHECK (no invented value)
    conf = ledger.rollback_event(
        RollbackRequest(
            event_id=bad.event_id,  # type: ignore[arg-type]
            operator_note="Approved rollback",
            tx_time=utc(2026, 12, 4),
            dry_run=False,
            confirm_high_impact=True,
        )
    )
    assert conf.success is True
    assert webhook.lineage_id in conf.affected_recheck_lineages
    webhook_mem = repo.get_memory(webhook.memory_id)  # type: ignore[arg-type]
    assert webhook_mem is not None
    assert webhook_mem.integrity_state == IntegrityState.NEEDS_RECHECK
    assert webhook_mem.object_value == "JWKS"  # Never invented replacement value!
    assert auth.lineage_id == bad.lineage_id


def test_failed_rollback_transaction_leaves_zero_partial_writes() -> None:
    repo, ledger, kernel, _ = _setup_kernel()

    _ingest_prod_auth(kernel, "RS256", utc(2026, 11, 15), utc(2026, 11, 15), origin_ref="rfc-1")
    r_bad = _ingest_prod_auth(
        kernel, "HS256", utc(2026, 12, 3), utc(2026, 12, 3), source_name="oncall_alert", evidence_type=EvidenceType.DIRECT_LOG, origin_ref="alert-1"
    )

    before_mems = [m.model_dump() for m in repo.list_all_memories()]
    before_evts = [e.model_dump() for e in repo.list_events()]

    orig_append = repo.append_event

    def fail_append(evt):
        raise RuntimeError("Simulated rollback commit crash")

    repo.append_event = fail_append  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="Simulated rollback commit crash"):
        ledger.rollback_event(
            RollbackRequest(
                event_id=r_bad.event_id,  # type: ignore[arg-type]
                operator_note="Should abort atomically",
                tx_time=utc(2026, 12, 4),
                confirm_high_impact=True,
            )
        )

    repo.append_event = orig_append  # type: ignore[method-assign]

    assert [m.model_dump() for m in repo.list_all_memories()] == before_mems
    assert [e.model_dump() for e in repo.list_events()] == before_evts
    assert ledger.is_event_reverted(r_bad.event_id) is False  # type: ignore[arg-type]

