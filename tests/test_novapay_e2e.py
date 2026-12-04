"""End-to-end verification tests for the NovaPay demonstration scenario (Phase E5)."""

from datetime import datetime, timezone

import pytest

from app.api.dependencies import default_sources
from app.models.schemas import (
    EventType,
    ImpactClassification,
    IngestClaimRequest,
    IngestionDecision,
    IntegrityState,
    MemoryStatus,
    RollbackRequest,
    ScopeMode,
    SourceConfig,
    ExtractedClaim,
    EvidenceInput,
    EvidenceType,
)
from app.repositories import InMemoryMemoryRepository
from app.scenarios.novapay_demo import NovaPayScenarioError, run_novapay_scenario
from app.services.temporal_engine import intervals_overlap
from app.services.triage_kernel import TriageKernel


def utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def test_novapay_end_to_end_lifecycle_and_all_invariants() -> None:
    res, repo, temporal, simulator, ledger = run_novapay_scenario()

    by_step = {s.step_name: s for s in res.steps}

    # 1. Production CREATE succeeds
    assert by_step["1A_nov15_prod_auth_rs256"].decision == IngestionDecision.CREATE
    assert by_step["1A_nov15_prod_auth_rs256"].resulting_status == MemoryStatus.ACTIVE
    assert by_step["1B_nov15_prod_ttl_15m"].decision == IngestionDecision.CREATE

    # 2. Staging COEXIST succeeds only with proven DISJOINT context
    assert by_step["2_nov18_staging_ttl_coexist"].decision == IngestionDecision.COEXIST
    assert by_step["2_nov18_staging_ttl_coexist"].resulting_status == MemoryStatus.ACTIVE
    assert by_step["2_nov18_staging_ttl_coexist"].details["context_relation"] == "DISJOINT"
    assert res.prod_ttl_lineage_id != res.staging_ttl_lineage_id

    # 3 & 4. Slack rumour REJECTED & QUARANTINED; forwarded copy correlated (not independent)
    assert by_step["3A_nov22_slack_rumor_rejected"].decision == IngestionDecision.REJECT
    assert by_step["3A_nov22_slack_rumor_rejected"].resulting_status == MemoryStatus.QUARANTINED
    assert by_step["3B_nov22_forwarded_rumor_correlated"].decision == IngestionDecision.REJECT
    assert by_step["3B_nov22_forwarded_rumor_correlated"].resulting_status == MemoryStatus.QUARANTINED
    assert by_step["3B_nov22_forwarded_rumor_correlated"].details["correlated_duplicate_detected"] is True

    rumor_mem = repo.get_memory(by_step["3A_nov22_slack_rumor_rejected"].memory_id)  # type: ignore[arg-type]
    assert rumor_mem is not None and rumor_mem.status == MemoryStatus.QUARANTINED
    fwd_ev = repo.list_evidence_for_lineage(res.forwarded_rumor_lineage_id)
    assert len(fwd_ev) == 1 and fwd_ev[0].is_independent is False

    # 5. Retroactive UPDATE creates correct valid-time slices & attaches telemetry cleanly
    assert by_step["4A_dec02_retroactive_audit_update"].decision == IngestionDecision.UPDATE
    assert by_step["4A_dec02_retroactive_audit_update"].details["bitemporal_action"] == "RETROACTIVE_BITEMPORAL_UPDATE"
    assert by_step["4B_dec02_telemetry_corroboration"].decision == IngestionDecision.UPDATE
    assert by_step["4B_dec02_telemetry_corroboration"].details["bitemporal_action"] == "EVIDENCE_ATTACHED_NO_VALUE_CHANGE"

    # 6. Pre-commit impact simulation identifies direct (PartnerWebhook, MobileGateway) & transitive (ReportingService)
    impact = res.dec2_impact_preview
    assert impact.direct_count == 2
    assert impact.transitive_count == 1
    impact_by_subj = {n.subject: n for n in impact.impacted_memories}
    assert set(impact_by_subj.keys()) == {"PartnerWebhook", "MobileGateway", "ReportingService"}
    assert impact_by_subj["PartnerWebhook"].impact_type == ImpactClassification.DIRECT
    assert impact_by_subj["MobileGateway"].impact_type == ImpactClassification.DIRECT
    assert impact_by_subj["ReportingService"].impact_type == ImpactClassification.TRANSITIVE
    # None are automatically claimed invalid with invented replacements
    assert all(n.predicted_integrity == IntegrityState.NEEDS_RECHECK for n in impact.impacted_memories)

    # 7. Controlled erroneous HS256 fixture committed on Dec 3
    assert by_step["5_dec03_erroneous_hs256_update"].decision == IngestionDecision.UPDATE
    assert by_step["5_dec03_erroneous_hs256_update"].committed is True
    err_mem = repo.get_memory(res.erroneous_memory_id)
    assert err_mem is not None
    assert err_mem.status == MemoryStatus.REVERTED  # After Step 6 rollback
    assert err_mem.object_value == "HS256"
    assert err_mem.tx_from == utc(2026, 12, 3, 10)
    assert err_mem.tx_to == utc(2026, 12, 4, 10)

    # 8 & 9. Dry-run rollback produced preview (no commit); confirmed rollback succeeded
    assert res.rollback_dry_run.success is False
    assert res.rollback_dry_run.rejected_reason == "DRY_RUN_ROLLBACK_PREVIEW"
    assert res.rollback_committed.success is True
    assert res.rollback_committed.reverted_event_id == res.erroneous_event_id
    assert res.rollback_committed.compensating_event_id is not None

    # 10 & 11. Original HS256 event unchanged; compensating EVENT_REVERTED points to it
    orig_err_evt = ledger.get_event(res.erroneous_event_id)
    assert orig_err_evt is not None
    assert orig_err_evt.is_reverted is False  # Original event record never mutated
    assert ledger.is_event_reverted(res.erroneous_event_id) is True

    comp_evt = ledger.get_event(res.rollback_committed.compensating_event_id)
    assert comp_evt is not None
    assert comp_evt.event_type == EventType.EVENT_REVERTED
    assert comp_evt.target_event_id == res.erroneous_event_id

    # 12 & 13. Critical bitemporal assertions
    assert res.temporal_queries["nov30_at_nov30"] == ["RS256"]
    assert res.temporal_queries["nov30_at_dec02_after_audit"] == ["opaque"]
    assert res.temporal_queries["dec03_at_dec03_after_hs256"] == ["HS256"]
    assert res.temporal_queries["dec03_at_dec04_after_rollback"] == ["opaque"]

    # Knowledge lag explains Nov 30 belief shift (RS256 -> opaque, became true Nov 28, learned Dec 2)
    assert len(res.knowledge_lag_nov30) == 1
    lag = res.knowledge_lag_nov30[0]
    assert lag.believed_then_value == "RS256"
    assert lag.known_now_value == "opaque"
    assert lag.became_true_at == utc(2026, 11, 28, 0)

    # Current knowledge after rollback returns opaque for prod AuthService.auth_mode
    current_prod_auth = temporal.query_at(utc(2026, 12, 4, 12), knowledge_time=None, lineage_id=res.auth_lineage_id)
    assert [m.object_value for m in current_prod_auth] == ["opaque"]

    # Current knowledge returns both prod (15m) and staging (24h) TTL simultaneously
    ttls_now = temporal.query_at(utc(2026, 12, 4, 12), knowledge_time=None, subject="AuthService", predicate="token_ttl")
    assert sorted(m.object_value for m in ttls_now) == ["15 minutes", "24 hours"]

    # 14. No overlapping open-tx intervals in AuthService.auth_mode
    open_auth = sorted(
        [m for m in repo.list_open_tx_memories(res.auth_lineage_id) if m.status in (MemoryStatus.ACTIVE, MemoryStatus.SUPERSEDED)],
        key=lambda m: m.valid_from,
    )
    assert len(open_auth) == 2
    assert (open_auth[0].object_value, open_auth[0].valid_from, open_auth[0].valid_to) == (
        "RS256",
        utc(2026, 11, 15, 9),
        utc(2026, 11, 28, 0),
    )
    assert (open_auth[1].object_value, open_auth[1].valid_from, open_auth[1].valid_to) == (
        "opaque",
        utc(2026, 11, 28, 0),
        None,
    )
    assert intervals_overlap(open_auth[0].valid_from, open_auth[0].valid_to, open_auth[1].valid_from, open_auth[1].valid_to) is False

    # 15. Event history monotonic, complete, and auditable
    seq_nos = [h["seq_no"] for h in res.audit_history]
    assert seq_nos == list(range(1, len(seq_nos) + 1))
    assert any(h["reverted"] is True and h["event_id"] == res.erroneous_event_id for h in res.audit_history)

    # Dependents marked NEEDS_RECHECK without invented replacement values
    for dep_lin in (res.webhook_lineage_id, res.mobile_lineage_id, res.reporting_lineage_id):
        dep_active = repo.list_open_tx_memories(dep_lin)
        assert len(dep_active) == 1
        assert dep_active[0].integrity_state == IntegrityState.NEEDS_RECHECK

    # Intervening-change safety: rollback of Dec 2 audit event must be rejected because Dec 4 rollback/history sits after it
    dec2_event_id = by_step["4A_dec02_retroactive_audit_update"].event_id
    # Inject a new valid Dec 5 update, then verify reverting Dec 4 rollback is rejected
    kernel = TriageKernel(repo, temporal=temporal, simulator=simulator, ledger=ledger)
    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="opaque_v2",
                raw_statement="Dec 5 upgrade to opaque_v2.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=utc(2026, 12, 5, 10),
                criticality="HIGH",
            ),
            evidence=EvidenceInput(
                source_name="security_audit",
                origin_ref="audit-125",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="Upgrade to opaque_v2",
            ),
            observed_at=utc(2026, 12, 5, 10),
            dry_run=False,
            confirm_high_impact=True,
        )
    )
    blocked = ledger.rollback_event(
        RollbackRequest(
            event_id=dec2_event_id,  # type: ignore[arg-type]
            operator_note="Attempt unsafe rollback over Dec 5",
            tx_time=utc(2026, 12, 6, 10),
        )
    )
    assert blocked.success is False
    assert "intervening" in (blocked.rejected_reason or "").lower()


def test_novapay_scenario_is_deterministic_across_runs() -> None:
    res1, _, _, _, _ = run_novapay_scenario()
    res2, _, _, _, _ = run_novapay_scenario()

    assert [(s.step_name, s.decision, s.resulting_status, s.seq_no) for s in res1.steps] == [
        (s.step_name, s.decision, s.resulting_status, s.seq_no) for s in res2.steps
    ]
    assert res1.temporal_queries == res2.temporal_queries
    assert res1.dec2_impact_preview.direct_count == res2.dec2_impact_preview.direct_count
    assert res1.dec2_impact_preview.transitive_count == res2.dec2_impact_preview.transitive_count


def test_novapay_injected_repository_identity_and_missing_fixture_registration() -> None:
    injected = InMemoryMemoryRepository(initial_sources=default_sources())
    assert injected.get_source("oncall_alert") is not None
    assert injected.get_source("oncall_alert_fixture") is None

    res, returned_repo, temporal, _, ledger = run_novapay_scenario(repo=injected)

    assert returned_repo is injected
    assert res.completed_through_step == 6
    assert injected.get_source("oncall_alert") is not None
    assert injected.get_source("oncall_alert").reliability_prior == 0.78  # type: ignore[union-attr]
    assert injected.get_source("oncall_alert_fixture") is not None
    assert injected.get_source("oncall_alert_fixture").reliability_prior == 0.96  # type: ignore[union-attr]
    assert res.temporal_queries["dec03_at_dec04_after_rollback"] == ["opaque"]
    assert ledger.is_event_reverted(res.erroneous_event_id) is True
    assert [
        m.object_value
        for m in temporal.query_at(utc(2026, 12, 4, 12), None, lineage_id=res.auth_lineage_id)
    ] == ["opaque"]


def test_novapay_stage_5_stops_before_rollback_and_supports_interactive_rollback() -> None:
    injected = InMemoryMemoryRepository(initial_sources=default_sources())
    res5, returned_repo, temporal, simulator, ledger = run_novapay_scenario(
        repo=injected, max_step=5
    )

    assert returned_repo is injected
    assert res5.completed_through_step == 5
    assert res5.rollback_dry_run is None
    assert res5.rollback_committed is None
    assert len(res5.steps) == 8
    assert res5.steps[-1].step_name == "5_dec03_erroneous_hs256_update"
    assert res5.erroneous_event_id == res5.steps[-1].event_id
    assert ledger.is_event_reverted(res5.erroneous_event_id) is False
    assert ledger.list_events(event_type=EventType.EVENT_REVERTED) == []
    assert res5.temporal_queries == {
        "nov30_at_nov30": ["RS256"],
        "nov30_at_dec02_after_audit": ["opaque"],
        "dec03_at_dec03_after_hs256": ["HS256"],
    }
    assert [
        m.object_value
        for m in temporal.query_at(utc(2026, 12, 3, 12), None, lineage_id=res5.auth_lineage_id)
    ] == ["HS256"]

    # Interactive Step 6 rollback executes cleanly afterward using exposed erroneous_event_id
    rb = ledger.rollback_event(
        RollbackRequest(
            event_id=res5.erroneous_event_id,
            operator_note="Interactive Stage 6 rollback verification",
            actor="demo_operator",
            tx_time=utc(2026, 12, 4, 10),
            dry_run=False,
            confirm_high_impact=True,
        ),
        simulator=simulator,
    )
    assert rb.success is True
    assert ledger.is_event_reverted(res5.erroneous_event_id) is True
    assert [
        m.object_value
        for m in temporal.query_at(utc(2026, 12, 4, 12), None, lineage_id=res5.auth_lineage_id)
    ] == ["opaque"]


def test_novapay_two_pass_source_conflict_causes_zero_writes() -> None:
    # Include a conflict on oncall_alert_fixture AND omit chat_slack to prove
    # two-pass validation aborts before registering missing sources or writing data.
    conflicting_sources = [
        SourceConfig(name="official_rfc", source_type="architecture_spec", reliability_prior=0.92),
        SourceConfig(name="security_audit", source_type="signed_audit", reliability_prior=0.95),
        SourceConfig(name="telemetry_log", source_type="system_telemetry", reliability_prior=0.90),
        SourceConfig(name="senior_engineer", source_type="human_expert", reliability_prior=0.84),
        SourceConfig(name="oncall_alert_fixture", source_type="monitoring_fixture", reliability_prior=0.40),
    ]
    repo = InMemoryMemoryRepository(initial_sources=conflicting_sources)

    with pytest.raises(NovaPayScenarioError) as exc_info:
        run_novapay_scenario(repo=repo)

    err = exc_info.value
    assert err.stage == "source_validation"
    assert err.may_have_partial_writes is False
    assert err.completed_steps == []
    # Conflicting prior was NOT overwritten, missing chat_slack was NOT registered, zero memories/events created
    assert repo.get_source("oncall_alert_fixture").reliability_prior == 0.40  # type: ignore[union-attr]
    assert repo.get_source("chat_slack") is None
    assert repo.list_all_memories() == []
    assert repo.list_events() == []


def test_novapay_missing_upsert_source_fails_cleanly() -> None:
    repo = InMemoryMemoryRepository(initial_sources=default_sources())
    setattr(repo, "upsert_source", None)

    with pytest.raises(NovaPayScenarioError) as exc_info:
        run_novapay_scenario(repo=repo)

    assert exc_info.value.stage == "source_registration"
    assert exc_info.value.may_have_partial_writes is False
    assert repo.list_all_memories() == []
    assert repo.list_events() == []


def test_novapay_invalid_max_step_causes_zero_repository_mutation() -> None:
    repo = InMemoryMemoryRepository(initial_sources=default_sources())

    with pytest.raises(NovaPayScenarioError) as exc_info:
        run_novapay_scenario(repo=repo, max_step=4)  # type: ignore[arg-type]

    assert exc_info.value.stage == "stage_validation"
    assert exc_info.value.may_have_partial_writes is False
    assert repo.get_source("oncall_alert_fixture") is None
    assert repo.list_all_memories() == []
    assert repo.list_events() == []


def test_novapay_mid_scenario_failure_reports_failed_stage_and_partial_writes() -> None:
    class FailingStep5Repo(InMemoryMemoryRepository):
        def create_memory(self, memory):  # type: ignore[override]
            if memory.object_value == "HS256":
                raise RuntimeError("Simulated persistence failure on Step 5 HS256 write")
            return super().create_memory(memory)

    repo = FailingStep5Repo(initial_sources=default_sources())

    with pytest.raises(NovaPayScenarioError) as exc_info:
        run_novapay_scenario(repo=repo, max_step=6)

    err = exc_info.value
    assert err.stage == "5_dec03_erroneous_hs256_update"
    assert err.may_have_partial_writes is True
    # Only the 7 completed steps before Step 5 are counted
    assert len(err.completed_steps) == 7
    assert [s.step_name for s in err.completed_steps][-1] == "4B_dec02_telemetry_corroboration"
    assert "partial writes" in str(err).lower()
    # Earlier stages remained in the injected repository rather than falsely wiping caller state
    assert len(repo.list_all_memories()) > 0


