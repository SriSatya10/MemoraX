"""Deterministic, reproducible NovaPay end-to-end demonstration scenario.

Simulated timeline (demonstration dates only, not external events):
1. Nov 15: Signed RFC establishes prod AuthService.auth_mode=RS256 & token_ttl=15m (CREATE),
           plus explicitly seeded downstream dependencies (PartnerWebhook, MobileGateway, ReportingService).
2. Nov 18: DevOps establishes staging AuthService.token_ttl=24h (COEXIST via DISJOINT context).
3. Nov 22: Unverified Slack rumour + forwarded copy claim prod AuthService migrated to Opaque (REJECT -> QUARANTINED).
4. Dec 02: Signed audit + telemetry confirm prod migrated to Opaque effective Nov 28 (pre-commit impact + retroactive UPDATE).
5. Dec 03: Controlled erroneous alert fixture claims prod reverted to HS256 (committed UPDATE eligible for rollback).
6. Dec 04: Dry-run + confirmed compensating rollback restores Opaque as a new ACTIVE revision while preserving HS256 history.
"""

from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.schemas import (
    DependencyRef,
    EvidenceInput,
    EvidenceType,
    ExtractedClaim,
    ImpactReport,
    IngestClaimRequest,
    IngestionDecision,
    KnowledgeLagDiff,
    MemoryRecord,
    MemoryStatus,
    RollbackRequest,
    RollbackResponse,
    ScopeMode,
    SourceConfig,
)
from app.repositories import InMemoryMemoryRepository
from app.services.event_ledger import EventLedger
from app.services.impact_simulator import DependencyImpactSimulator
from app.services.temporal_engine import TemporalEngine
from app.services.triage_kernel import TriageKernel


def _utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


class NovaPayStepResult(BaseModel):
    """Structured record of one demonstration step."""

    step_name: str
    simulated_date: datetime
    decision: Optional[IngestionDecision] = None
    resulting_status: Optional[MemoryStatus] = None
    committed: bool
    event_id: Optional[UUID] = None
    seq_no: Optional[int] = None
    lineage_id: Optional[UUID] = None
    memory_id: Optional[UUID] = None
    valid_time_effect: str
    knowledge_time_effect: str
    impact_summary: str = ""
    details: dict[str, Any] = Field(default_factory=dict)


class NovaPayScenarioResult(BaseModel):
    """Complete structured output of the reproducible NovaPay scenario."""

    steps: list[NovaPayStepResult]
    auth_lineage_id: UUID
    prod_ttl_lineage_id: UUID
    staging_ttl_lineage_id: UUID
    webhook_lineage_id: UUID
    mobile_lineage_id: UUID
    reporting_lineage_id: UUID
    rumor_lineage_id: UUID
    forwarded_rumor_lineage_id: UUID
    erroneous_event_id: UUID
    erroneous_memory_id: UUID
    dec2_impact_preview: ImpactReport
    rollback_dry_run: RollbackResponse
    rollback_committed: RollbackResponse
    temporal_queries: dict[str, list[str]]
    knowledge_lag_nov30: list[KnowledgeLagDiff]
    final_active_memories: list[MemoryRecord]
    audit_history: list[dict[str, Any]]


def _default_novapay_sources() -> list[SourceConfig]:
    """Configurable illustrative source priors for the NovaPay demo."""
    return [
        SourceConfig(name="official_rfc", source_type="architecture_spec", reliability_prior=0.92),
        SourceConfig(name="security_audit", source_type="signed_audit", reliability_prior=0.95),
        SourceConfig(name="telemetry_log", source_type="system_telemetry", reliability_prior=0.90),
        SourceConfig(name="senior_engineer", source_type="human_expert", reliability_prior=0.84),
        # Deliberate demo fixture prior so Step 5's erroneous alert passes the gate for rollback demo
        SourceConfig(name="oncall_alert_fixture", source_type="monitoring_fixture", reliability_prior=0.96),
        SourceConfig(name="chat_slack", source_type="informal_chat", reliability_prior=0.35),
    ]


def run_novapay_scenario() -> tuple[
    NovaPayScenarioResult,
    InMemoryMemoryRepository,
    TemporalEngine,
    DependencyImpactSimulator,
    EventLedger,
]:
    """Execute the complete deterministic six-step NovaPay scenario on a fresh repository."""
    repo = InMemoryMemoryRepository(initial_sources=_default_novapay_sources())
    temporal = TemporalEngine(repo)
    simulator = DependencyImpactSimulator(repo)
    ledger = EventLedger(repo)
    kernel = TriageKernel(repo, temporal=temporal, simulator=simulator, ledger=ledger)

    steps: list[NovaPayStepResult] = []

    t_nov15 = _utc(2026, 11, 15, 9)
    t_nov18 = _utc(2026, 11, 18, 10)
    t_nov22_1 = _utc(2026, 11, 22, 11)
    t_nov22_2 = _utc(2026, 11, 22, 11)
    t_nov28 = _utc(2026, 11, 28, 0)
    t_dec02 = _utc(2026, 12, 2, 10)
    t_dec02_tel = _utc(2026, 12, 2, 11)
    t_dec03 = _utc(2026, 12, 3, 10)
    t_dec04 = _utc(2026, 12, 4, 10)

    # ------------------------------------------------------------------
    # STEP 1 (Nov 15): Initial production memories + explicit dependency graph
    # ------------------------------------------------------------------
    auth_resp = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="RS256",
                raw_statement="In production, AuthService uses RS256 signing.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_nov15,
                criticality="HIGH",
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                author_id="arch_lead",
                origin_ref="rfc-104-auth",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="RFC-104: Prod AuthService signing algorithm is RS256.",
            ),
            observed_at=t_nov15,
            dry_run=False,
        )
    )
    auth_evt = ledger.get_event(auth_resp.event_id)  # type: ignore[arg-type]
    steps.append(
        NovaPayStepResult(
            step_name="1A_nov15_prod_auth_rs256",
            simulated_date=t_nov15,
            decision=auth_resp.decision,
            resulting_status=auth_resp.resulting_status,
            committed=auth_resp.committed,
            event_id=auth_resp.event_id,
            seq_no=auth_evt.seq_no if auth_evt else None,
            lineage_id=auth_resp.lineage_id,
            memory_id=auth_resp.memory_id,
            valid_time_effect=f"[{t_nov15.isoformat()}, None)",
            knowledge_time_effect=f"[{t_nov15.isoformat()}, None)",
            impact_summary=auth_resp.impact_report.summary,
        )
    )

    ttl_prod_resp = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="token_ttl",
                object_value="15 minutes",
                raw_statement="In production, AuthService token TTL is 15 minutes.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_nov15,
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                author_id="arch_lead",
                origin_ref="rfc-104-ttl",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="RFC-104: Prod token TTL is 15 minutes.",
            ),
            observed_at=t_nov15,
            dry_run=False,
        )
    )
    ttl_prod_evt = ledger.get_event(ttl_prod_resp.event_id)  # type: ignore[arg-type]
    steps.append(
        NovaPayStepResult(
            step_name="1B_nov15_prod_ttl_15m",
            simulated_date=t_nov15,
            decision=ttl_prod_resp.decision,
            resulting_status=ttl_prod_resp.resulting_status,
            committed=ttl_prod_resp.committed,
            event_id=ttl_prod_resp.event_id,
            seq_no=ttl_prod_evt.seq_no if ttl_prod_evt else None,
            lineage_id=ttl_prod_resp.lineage_id,
            memory_id=ttl_prod_resp.memory_id,
            valid_time_effect=f"[{t_nov15.isoformat()}, None)",
            knowledge_time_effect=f"[{t_nov15.isoformat()}, None)",
            impact_summary=ttl_prod_resp.impact_report.summary,
        )
    )

    # Seed explicit dependency graph:
    # PartnerWebhook.verify_mode -> AuthService.auth_mode
    # MobileGateway.auth_mode -> AuthService.auth_mode
    # ReportingService.token_check -> MobileGateway.auth_mode
    webhook_resp = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="PartnerWebhook",
                predicate="verify_mode",
                object_value="JWKS_RS256",
                raw_statement="PartnerWebhook verifies tokens via RS256 JWKS.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_nov15,
                depends_on=[DependencyRef(subject="AuthService", predicate="auth_mode")],
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                author_id="arch_lead",
                origin_ref="rfc-105-webhook",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="RFC-105: PartnerWebhook verify_mode depends on AuthService.auth_mode.",
            ),
            observed_at=t_nov15,
            dry_run=False,
        )
    )
    mobile_resp = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="MobileGateway",
                predicate="auth_mode",
                object_value="JWT_RS256",
                raw_statement="MobileGateway uses RS256 tokens from AuthService.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_nov15,
                depends_on=[DependencyRef(subject="AuthService", predicate="auth_mode")],
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                author_id="arch_lead",
                origin_ref="rfc-106-mobile",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="RFC-106: MobileGateway auth_mode depends on AuthService.auth_mode.",
            ),
            observed_at=t_nov15,
            dry_run=False,
        )
    )
    reporting_resp = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="ReportingService",
                predicate="token_check",
                object_value="MobileGateway_Token",
                raw_statement="ReportingService validates MobileGateway auth tokens.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_nov15,
                depends_on=[DependencyRef(subject="MobileGateway", predicate="auth_mode")],
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                author_id="arch_lead",
                origin_ref="rfc-107-reporting",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="RFC-107: ReportingService token_check depends on MobileGateway.auth_mode.",
            ),
            observed_at=t_nov15,
            dry_run=False,
        )
    )

    # ------------------------------------------------------------------
    # STEP 2 (Nov 18): Staging TTL (DISJOINT context -> COEXIST)
    # ------------------------------------------------------------------
    ttl_staging_resp = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="token_ttl",
                object_value="24 hours",
                raw_statement="In staging, AuthService token TTL is 24 hours.",
                context={"env": ["staging"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_nov18,
            ),
            evidence=EvidenceInput(
                source_name="senior_engineer",
                author_id="devops_lead",
                origin_ref="devops-cfg-18",
                evidence_type=EvidenceType.DIRECT_ASSERTION,
                raw_text="DevOps config: staging token TTL is 24 hours.",
            ),
            observed_at=t_nov18,
            dry_run=False,
        )
    )
    ttl_staging_evt = ledger.get_event(ttl_staging_resp.event_id)  # type: ignore[arg-type]
    steps.append(
        NovaPayStepResult(
            step_name="2_nov18_staging_ttl_coexist",
            simulated_date=t_nov18,
            decision=ttl_staging_resp.decision,
            resulting_status=ttl_staging_resp.resulting_status,
            committed=ttl_staging_resp.committed,
            event_id=ttl_staging_resp.event_id,
            seq_no=ttl_staging_evt.seq_no if ttl_staging_evt else None,
            lineage_id=ttl_staging_resp.lineage_id,
            memory_id=ttl_staging_resp.memory_id,
            valid_time_effect=f"[{t_nov18.isoformat()}, None)",
            knowledge_time_effect=f"[{t_nov18.isoformat()}, None)",
            impact_summary=ttl_staging_resp.impact_report.summary,
            details={"context_relation": ttl_staging_resp.explanation.context_relation.value},  # type: ignore[union-attr]
        )
    )

    # ------------------------------------------------------------------
    # STEP 3 (Nov 22): Unverified Slack rumour + forwarded copy -> REJECT + QUARANTINED
    # ------------------------------------------------------------------
    rumor_resp = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="opaque",
                raw_statement="Slack rumour: production AuthService migrated to opaque tokens.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_nov22_1,
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                author_id="junior_dev_alice",
                origin_ref="slack-msg-2201",
                correlation_group_id="slack-rumor-thread-22",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="Heard prod AuthService migrated to opaque tokens.",
            ),
            observed_at=t_nov22_1,
            dry_run=False,
        )
    )
    rumor_evt = ledger.get_event(rumor_resp.event_id)  # type: ignore[arg-type]
    steps.append(
        NovaPayStepResult(
            step_name="3A_nov22_slack_rumor_rejected",
            simulated_date=t_nov22_1,
            decision=rumor_resp.decision,
            resulting_status=rumor_resp.resulting_status,
            committed=rumor_resp.committed,
            event_id=rumor_resp.event_id,
            seq_no=rumor_evt.seq_no if rumor_evt else None,
            lineage_id=rumor_resp.lineage_id,
            memory_id=rumor_resp.memory_id,
            valid_time_effect="QUARANTINED (not applied to active reality)",
            knowledge_time_effect=f"Preserved in quarantine at {t_nov22_1.isoformat()}",
            details={"rejection_reason": rumor_resp.explanation.rejection_reason},
        )
    )

    fwd_resp = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="opaque",
                raw_statement="Forwarded Slack rumour: production AuthService uses opaque tokens.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_nov22_2,
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                author_id="dev_bob",
                origin_ref="slack-msg-2202",
                correlation_group_id="slack-rumor-thread-22",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="Fwd from Alice: prod AuthService migrated to opaque tokens.",
            ),
            observed_at=t_nov22_2,
            dry_run=False,
        )
    )
    fwd_evt = ledger.get_event(fwd_resp.event_id)  # type: ignore[arg-type]
    steps.append(
        NovaPayStepResult(
            step_name="3B_nov22_forwarded_rumor_correlated",
            simulated_date=t_nov22_2,
            decision=fwd_resp.decision,
            resulting_status=fwd_resp.resulting_status,
            committed=fwd_resp.committed,
            event_id=fwd_resp.event_id,
            seq_no=fwd_evt.seq_no if fwd_evt else None,
            lineage_id=fwd_resp.lineage_id,
            memory_id=fwd_resp.memory_id,
            valid_time_effect="QUARANTINED (correlated duplicate, zero corroboration boost)",
            knowledge_time_effect=f"Preserved in quarantine at {t_nov22_2.isoformat()}",
            details={
                "correlated_duplicate_detected": fwd_resp.explanation.correlated_duplicate_detected,
                "rejection_reason": fwd_resp.explanation.rejection_reason,
            },
        )
    )

    # ------------------------------------------------------------------
    # STEP 4 (Dec 2): Verified retroactive correction effective Nov 28
    # ------------------------------------------------------------------
    audit_claim = ExtractedClaim(
        subject="AuthService",
        predicate="auth_mode",
        object_value="opaque",
        raw_statement="Signed security audit: production AuthService migrated to opaque tokens effective Nov 28.",
        context={"env": ["prod"]},
        scope_mode=ScopeMode.EXPLICIT,
        valid_from=t_nov28,
        criticality="HIGH",
    )
    audit_evidence = EvidenceInput(
        source_name="security_audit",
        author_id="sec_auditor",
        origin_ref="audit-119",
        correlation_group_id="audit-119",
        evidence_type=EvidenceType.SIGNED_SPEC,
        raw_text="Audit RFC-119: Prod AuthService migrated to opaque tokens on Nov 28.",
    )

    # 4A: Mandatory read-only impact preview first
    dec2_preview = kernel.ingest(
        IngestClaimRequest(
            claim=audit_claim,
            evidence=audit_evidence,
            observed_at=t_dec02,
            dry_run=True,
            confirm_high_impact=False,
        )
    )

    # 4B: Approved retroactive UPDATE commit
    dec2_commit = kernel.ingest(
        IngestClaimRequest(
            claim=audit_claim,
            evidence=audit_evidence,
            observed_at=t_dec02,
            dry_run=False,
            confirm_high_impact=True,
        )
    )
    dec2_evt = ledger.get_event(dec2_commit.event_id)  # type: ignore[arg-type]
    steps.append(
        NovaPayStepResult(
            step_name="4A_dec02_retroactive_audit_update",
            simulated_date=t_dec02,
            decision=dec2_commit.decision,
            resulting_status=dec2_commit.resulting_status,
            committed=dec2_commit.committed,
            event_id=dec2_commit.event_id,
            seq_no=dec2_evt.seq_no if dec2_evt else None,
            lineage_id=dec2_commit.lineage_id,
            memory_id=dec2_commit.memory_id,
            valid_time_effect=f"RS256 [{t_nov15.isoformat()}, {t_nov28.isoformat()}), opaque [{t_nov28.isoformat()}, None)",
            knowledge_time_effect=f"Closed RS256-open at {t_dec02.isoformat()}; corrected slices from {t_dec02.isoformat()}",
            impact_summary=dec2_commit.impact_report.summary,
            details={"bitemporal_action": dec2_commit.explanation.bitemporal_action},
        )
    )

    # 4C: Corroborating telemetry log confirms opaque tokens (EVIDENCE_ATTACHED_NO_VALUE_CHANGE)
    tel_attach = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="opaque",
                raw_statement="Production telemetry confirms opaque tokens active.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_nov28,
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                author_id="gateway_telemetry",
                origin_ref="tel-dec02-01",
                correlation_group_id="tel-dec02-01",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="Telemetry stream: token_format=opaque in prod.",
            ),
            observed_at=t_dec02_tel,
            dry_run=False,
        )
    )
    tel_evt = ledger.get_event(tel_attach.event_id)  # type: ignore[arg-type]
    steps.append(
        NovaPayStepResult(
            step_name="4B_dec02_telemetry_corroboration",
            simulated_date=t_dec02_tel,
            decision=tel_attach.decision,
            resulting_status=tel_attach.resulting_status,
            committed=tel_attach.committed,
            event_id=tel_attach.event_id,
            seq_no=tel_evt.seq_no if tel_evt else None,
            lineage_id=tel_attach.lineage_id,
            memory_id=tel_attach.memory_id,
            valid_time_effect="No new temporal slice (same value)",
            knowledge_time_effect=f"Evidence attached at {t_dec02_tel.isoformat()}",
            details={"bitemporal_action": tel_attach.explanation.bitemporal_action},
        )
    )

    # ------------------------------------------------------------------
    # STEP 5 (Dec 3): Controlled erroneous HS256 alert fixture
    # ------------------------------------------------------------------
    erroneous_resp = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="auth_mode",
                object_value="HS256",
                raw_statement="Erroneous alert fixture: prod AuthService reverted to HS256.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_dec03,
                criticality="HIGH",
            ),
            evidence=EvidenceInput(
                source_name="oncall_alert_fixture",
                author_id="misconfigured_alert_bot",
                origin_ref="alert-fixture-1203",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="Controlled demo fixture: alert claims prod reverted to HS256.",
            ),
            observed_at=t_dec03,
            dry_run=False,
            confirm_high_impact=True,
        )
    )
    err_evt = ledger.get_event(erroneous_resp.event_id)  # type: ignore[arg-type]
    steps.append(
        NovaPayStepResult(
            step_name="5_dec03_erroneous_hs256_update",
            simulated_date=t_dec03,
            decision=erroneous_resp.decision,
            resulting_status=erroneous_resp.resulting_status,
            committed=erroneous_resp.committed,
            event_id=erroneous_resp.event_id,
            seq_no=err_evt.seq_no if err_evt else None,
            lineage_id=erroneous_resp.lineage_id,
            memory_id=erroneous_resp.memory_id,
            valid_time_effect=f"opaque [{t_nov28.isoformat()}, {t_dec03.isoformat()}), HS256 [{t_dec03.isoformat()}, None)",
            knowledge_time_effect=f"[{t_dec03.isoformat()}, None)",
            impact_summary=erroneous_resp.impact_report.summary,
        )
    )

    # ------------------------------------------------------------------
    # STEP 6 (Dec 4): Dry-run rollback + verified compensating rollback
    # ------------------------------------------------------------------
    rollback_dry_run = ledger.rollback_event(
        RollbackRequest(
            event_id=erroneous_resp.event_id,  # type: ignore[arg-type]
            operator_note="Dry-run verification before reverting false HS256 alert.",
            actor="incident_commander",
            tx_time=t_dec04,
            dry_run=True,
            confirm_high_impact=False,
        ),
        simulator=simulator,
    )

    rollback_committed = ledger.rollback_event(
        RollbackRequest(
            event_id=erroneous_resp.event_id,  # type: ignore[arg-type]
            operator_note="Confirmed false alert from misconfigured cluster; restoring opaque.",
            actor="incident_commander",
            tx_time=t_dec04,
            dry_run=False,
            confirm_high_impact=True,
        ),
        simulator=simulator,
    )
    comp_evt = ledger.get_event(rollback_committed.compensating_event_id)  # type: ignore[arg-type]
    steps.append(
        NovaPayStepResult(
            step_name="6_dec04_verified_compensating_rollback",
            simulated_date=t_dec04,
            decision=None,
            resulting_status=MemoryStatus.ACTIVE,
            committed=rollback_committed.success,
            event_id=rollback_committed.compensating_event_id,
            seq_no=comp_evt.seq_no if comp_evt else None,
            lineage_id=auth_resp.lineage_id,
            memory_id=rollback_committed.restored_memory_id,
            valid_time_effect=f"Restored opaque [{t_nov28.isoformat()}, None); HS256 marked REVERTED",
            knowledge_time_effect=f"HS256 closed [{t_dec03.isoformat()}, {t_dec04.isoformat()}); restored opaque [{t_dec04.isoformat()}, None)",
            impact_summary=rollback_committed.impact_report.summary if rollback_committed.impact_report else "",
            details={"reverted_event_id": str(rollback_committed.reverted_event_id)},
        )
    )

    # Collect key bitemporal replay queries
    auth_lin = auth_resp.lineage_id  # type: ignore[assignment]
    temporal_queries = {
        "nov30_at_nov30": [
            m.object_value
            for m in temporal.query_at(_utc(2026, 11, 30, 12), _utc(2026, 11, 30, 12), lineage_id=auth_lin)
        ],
        "nov30_at_dec02_after_audit": [
            m.object_value
            for m in temporal.query_at(_utc(2026, 11, 30, 12), _utc(2026, 12, 2, 12), lineage_id=auth_lin)
        ],
        "dec03_at_dec03_after_hs256": [
            m.object_value
            for m in temporal.query_at(_utc(2026, 12, 3, 12), _utc(2026, 12, 3, 12), lineage_id=auth_lin)
        ],
        "dec03_at_dec04_after_rollback": [
            m.object_value
            for m in temporal.query_at(_utc(2026, 12, 3, 12), _utc(2026, 12, 4, 12), lineage_id=auth_lin)
        ],
    }

    knowledge_lag_nov30 = temporal.compare_knowledge_lag(
        world_time=_utc(2026, 11, 30, 12),
        earlier_knowledge_time=_utc(2026, 11, 30, 12),
        current_knowledge_time=_utc(2026, 12, 4, 12),
        lineage_id=auth_lin,
    )

    final_active = [
        m
        for m in repo.find_memories(status=MemoryStatus.ACTIVE, open_tx_only=True)
    ]

    result = NovaPayScenarioResult(
        steps=steps,
        auth_lineage_id=auth_lin,
        prod_ttl_lineage_id=ttl_prod_resp.lineage_id,  # type: ignore[arg-type]
        staging_ttl_lineage_id=ttl_staging_resp.lineage_id,  # type: ignore[arg-type]
        webhook_lineage_id=webhook_resp.lineage_id,  # type: ignore[arg-type]
        mobile_lineage_id=mobile_resp.lineage_id,  # type: ignore[arg-type]
        reporting_lineage_id=reporting_resp.lineage_id,  # type: ignore[arg-type]
        rumor_lineage_id=rumor_resp.lineage_id,  # type: ignore[arg-type]
        forwarded_rumor_lineage_id=fwd_resp.lineage_id,  # type: ignore[arg-type]
        erroneous_event_id=erroneous_resp.event_id,  # type: ignore[arg-type]
        erroneous_memory_id=erroneous_resp.memory_id,  # type: ignore[arg-type]
        dec2_impact_preview=dec2_preview.impact_report,
        rollback_dry_run=rollback_dry_run,
        rollback_committed=rollback_committed,
        temporal_queries=temporal_queries,
        knowledge_lag_nov30=knowledge_lag_nov30,
        final_active_memories=final_active,
        audit_history=ledger.get_chronological_history(),
    )

    return result, repo, temporal, simulator, ledger

