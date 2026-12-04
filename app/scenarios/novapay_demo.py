"""Deterministic, reproducible NovaPay end-to-end demonstration scenario.

Simulated timeline (demonstration dates only, not external events):
1. Nov 15: Signed RFC establishes prod AuthService.auth_mode=RS256 & token_ttl=15m (CREATE),
           plus explicitly seeded downstream dependencies (PartnerWebhook, MobileGateway, ReportingService).
2. Nov 18: DevOps establishes staging AuthService.token_ttl=24h (COEXIST via DISJOINT context).
3. Nov 22: Unverified Slack rumour + forwarded copy claim prod AuthService migrated to Opaque (REJECT -> QUARANTINED).
4. Dec 02: Signed audit + telemetry confirm prod migrated to Opaque effective Nov 28 (pre-commit impact + retroactive UPDATE).
5. Dec 03: Controlled erroneous alert fixture claims prod reverted to HS256 (committed UPDATE eligible for rollback).
6. Dec 04: Dry-run + confirmed compensating rollback restores Opaque as a new ACTIVE revision while preserving HS256 history.

Atomicity note:
    Each individual ingestion or rollback step executes atomically inside
    ``MemoryRepository.transaction()``, but multi-step scenario execution across
    stages is NOT wrapped in a single cross-stage transaction. When running
    against a caller-injected repository, a failure mid-scenario leaves earlier
    completed writes intact rather than wiping caller data.
"""

from datetime import datetime, timezone
import math
from typing import Any, Literal, Optional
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
from app.repositories import InMemoryMemoryRepository, MemoryRepository
from app.services.event_ledger import EventLedger
from app.services.impact_simulator import DependencyImpactSimulator
from app.services.temporal_engine import TemporalEngine
from app.services.triage_kernel import TriageKernel


def _utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


class NovaPayStepResult(BaseModel):
    """Structured record of one completed demonstration step."""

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

    completed_through_step: Literal[5, 6] = 6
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
    rollback_dry_run: Optional[RollbackResponse] = None
    rollback_committed: Optional[RollbackResponse] = None
    temporal_queries: dict[str, list[str]]
    knowledge_lag_nov30: list[KnowledgeLagDiff]
    final_active_memories: list[MemoryRecord]
    audit_history: list[dict[str, Any]]


class NovaPayScenarioError(RuntimeError):
    """Raised when NovaPay scenario validation, source setup, or a stage fails."""

    def __init__(
        self,
        stage: str,
        message: str,
        *,
        completed_steps: Optional[list[NovaPayStepResult]] = None,
        may_have_partial_writes: bool = False,
    ) -> None:
        self.stage = stage
        self.completed_steps = list(completed_steps or [])
        self.may_have_partial_writes = may_have_partial_writes
        partial_note = (
            " Repository may contain partial writes from completed or interrupted stages; no automatic cleanup was performed."
            if may_have_partial_writes
            else ""
        )
        super().__init__(
            f"NovaPay scenario failed at stage '{stage}' "
            f"(completed_steps={len(self.completed_steps)}): {message}{partial_note}"
        )


def _default_novapay_sources() -> list[SourceConfig]:
    """Configurable illustrative source priors required by the NovaPay scenario."""
    return [
        SourceConfig(name="official_rfc", source_type="architecture_spec", reliability_prior=0.92),
        SourceConfig(name="security_audit", source_type="signed_audit", reliability_prior=0.95),
        SourceConfig(name="telemetry_log", source_type="system_telemetry", reliability_prior=0.90),
        SourceConfig(name="senior_engineer", source_type="human_expert", reliability_prior=0.84),
        # Deliberate demo fixture prior so Step 5's erroneous alert passes the gate for rollback demo
        SourceConfig(name="oncall_alert_fixture", source_type="monitoring_fixture", reliability_prior=0.96),
        SourceConfig(name="chat_slack", source_type="informal_chat", reliability_prior=0.35),
    ]


def _sources_compatible(existing: SourceConfig, required: SourceConfig) -> bool:
    return (
        existing.source_type == required.source_type
        and math.isclose(
            existing.reliability_prior,
            required.reliability_prior,
            rel_tol=0.0,
            abs_tol=1e-9,
        )
        and existing.is_illustrative_prior == required.is_illustrative_prior
    )


def _ensure_novapay_sources(repo: MemoryRepository) -> None:
    """Validate existing source priors in two passes before registering missing sources.

    Pass 1 inspects every required source on ``repo`` without mutating anything.
    If any existing source conflicts, fails before registering missing sources or
    writing scenario memories/events.
    Pass 2 registers missing sources via ``repo.upsert_source()``.
    """
    required = _default_novapay_sources()
    missing_sources: list[SourceConfig] = []

    for req_src in required:
        try:
            existing = repo.get_source(req_src.name)
        except Exception as exc:
            raise NovaPayScenarioError(
                "source_validation",
                f"Failed to inspect required source '{req_src.name}': {exc}",
            ) from exc

        if existing is None:
            missing_sources.append(req_src)
            continue

        if not _sources_compatible(existing, req_src):
            raise NovaPayScenarioError(
                "source_validation",
                f"Conflicting source configuration for '{req_src.name}': "
                f"expected (source_type={req_src.source_type!r}, "
                f"reliability_prior={req_src.reliability_prior}, "
                f"is_illustrative_prior={req_src.is_illustrative_prior}), "
                f"found (source_type={existing.source_type!r}, "
                f"reliability_prior={existing.reliability_prior}, "
                f"is_illustrative_prior={existing.is_illustrative_prior}).",
            )

    upsert_fn = getattr(repo, "upsert_source", None)
    if missing_sources and not callable(upsert_fn):
        missing_names = ", ".join(s.name for s in missing_sources)
        raise NovaPayScenarioError(
            "source_registration",
            f"Repository does not support upsert_source() to register missing source(s): {missing_names}.",
        )

    registered_any = False
    for src in missing_sources:
        try:
            upsert_fn(src)  # type: ignore[misc]
            registered_any = True
        except Exception as exc:
            raise NovaPayScenarioError(
                "source_registration",
                f"Unable to register required source '{src.name}': {exc}",
                may_have_partial_writes=registered_any,
            ) from exc


def run_novapay_scenario(
    repo: Optional[MemoryRepository] = None,
    *,
    max_step: Literal[5, 6] = 6,
) -> tuple[
    NovaPayScenarioResult,
    MemoryRepository,
    TemporalEngine,
    DependencyImpactSimulator,
    EventLedger,
]:
    """Execute the deterministic NovaPay demonstration scenario through Step 5 or Step 6.

    Args:
        repo: Optional existing ``MemoryRepository`` implementation to populate
            directly without clearing or replacing it. When ``None``, creates a
            fresh isolated ``InMemoryMemoryRepository``.
        max_step: Final stage to execute (``5`` stops cleanly after the
            erroneous HS256 alert for interactive rollback; ``6`` executes the
            complete six-stage lifecycle including dry-run and confirmed rollback).

    Note:
        Individual ingestion and rollback operations run inside
        ``repo.transaction()``, but multi-step execution is not a single
        cross-stage transaction. If a stage fails after earlier writes,
        ``NovaPayScenarioError`` identifies the failing stage and notes that
        partial writes may remain in the repository.
    """
    if isinstance(max_step, bool) or max_step not in (5, 6):
        raise NovaPayScenarioError(
            "stage_validation",
            f"Unsupported max_step={max_step!r}; supported stages are 5 (pre-rollback) or 6 (complete).",
        )

    target_repo: MemoryRepository = (
        repo
        if repo is not None
        else InMemoryMemoryRepository(initial_sources=_default_novapay_sources())
    )
    if repo is not None:
        _ensure_novapay_sources(target_repo)

    temporal = TemporalEngine(target_repo)
    simulator = DependencyImpactSimulator(target_repo)
    ledger = EventLedger(target_repo)
    kernel = TriageKernel(
        target_repo, temporal=temporal, simulator=simulator, ledger=ledger
    )

    steps: list[NovaPayStepResult] = []
    current_stage = "initialization"
    writes_attempted = False

    t_nov15 = _utc(2026, 11, 15, 9)
    t_nov18 = _utc(2026, 11, 18, 10)
    t_nov22_1 = _utc(2026, 11, 22, 11)
    t_nov22_2 = _utc(2026, 11, 22, 11)
    t_nov28 = _utc(2026, 11, 28, 0)
    t_dec02 = _utc(2026, 12, 2, 10)
    t_dec02_tel = _utc(2026, 12, 2, 11)
    t_dec03 = _utc(2026, 12, 3, 10)
    t_dec04 = _utc(2026, 12, 4, 10)

    try:
        # ------------------------------------------------------------------
        # STEP 1 (Nov 15): Initial production memories + explicit dependency graph
        # ------------------------------------------------------------------
        current_stage = "1A_nov15_prod_auth_rs256"
        writes_attempted = True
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
        if not auth_resp.committed:
            raise RuntimeError(
                f"Expected committed CREATE for AuthService.auth_mode, got "
                f"decision={auth_resp.decision.value}, action={auth_resp.explanation.bitemporal_action}"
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

        current_stage = "1B_nov15_prod_ttl_15m"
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
        if not ttl_prod_resp.committed:
            raise RuntimeError(
                f"Expected committed CREATE for AuthService.token_ttl, got "
                f"decision={ttl_prod_resp.decision.value}"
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
        current_stage = "1C_nov15_dependency_webhook"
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

        current_stage = "1D_nov15_dependency_mobile"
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

        current_stage = "1E_nov15_dependency_reporting"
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
        current_stage = "2_nov18_staging_ttl_coexist"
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
        if not ttl_staging_resp.committed:
            raise RuntimeError(
                f"Expected committed COEXIST for staging TTL, got "
                f"decision={ttl_staging_resp.decision.value}"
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
                details={
                    "context_relation": ttl_staging_resp.explanation.context_relation.value  # type: ignore[union-attr]
                },
            )
        )

        # ------------------------------------------------------------------
        # STEP 3 (Nov 22): Unverified Slack rumour + forwarded copy -> REJECT + QUARANTINED
        # ------------------------------------------------------------------
        current_stage = "3A_nov22_slack_rumor_rejected"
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

        current_stage = "3B_nov22_forwarded_rumor_correlated"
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
        current_stage = "4A_dec02_retroactive_audit_preview"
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
        current_stage = "4A_dec02_retroactive_audit_update"
        dec2_commit = kernel.ingest(
            IngestClaimRequest(
                claim=audit_claim,
                evidence=audit_evidence,
                observed_at=t_dec02,
                dry_run=False,
                confirm_high_impact=True,
            )
        )
        if not dec2_commit.committed:
            raise RuntimeError(
                f"Expected committed retroactive UPDATE, got "
                f"decision={dec2_commit.decision.value}, action={dec2_commit.explanation.bitemporal_action}"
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
        current_stage = "4B_dec02_telemetry_corroboration"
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
        if not tel_attach.committed:
            raise RuntimeError(
                f"Expected committed telemetry corroboration, got "
                f"decision={tel_attach.decision.value}"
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
        current_stage = "5_dec03_erroneous_hs256_update"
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
        if not erroneous_resp.committed or erroneous_resp.event_id is None:
            raise RuntimeError(
                f"Expected committed erroneous HS256 UPDATE, got "
                f"decision={erroneous_resp.decision.value}, action={erroneous_resp.explanation.bitemporal_action}"
            )
        err_evt = ledger.get_event(erroneous_resp.event_id)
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
        rollback_dry_run: Optional[RollbackResponse] = None
        rollback_committed: Optional[RollbackResponse] = None

        if max_step == 6:
            current_stage = "6_dec04_dry_run_rollback"
            rollback_dry_run = ledger.rollback_event(
                RollbackRequest(
                    event_id=erroneous_resp.event_id,
                    operator_note="Dry-run verification before reverting false HS256 alert.",
                    actor="incident_commander",
                    tx_time=t_dec04,
                    dry_run=True,
                    confirm_high_impact=False,
                ),
                simulator=simulator,
            )

            current_stage = "6_dec04_verified_compensating_rollback"
            rollback_committed = ledger.rollback_event(
                RollbackRequest(
                    event_id=erroneous_resp.event_id,
                    operator_note="Confirmed false alert from misconfigured cluster; restoring opaque.",
                    actor="incident_commander",
                    tx_time=t_dec04,
                    dry_run=False,
                    confirm_high_impact=True,
                ),
                simulator=simulator,
            )
            if not rollback_committed.success or rollback_committed.compensating_event_id is None:
                raise RuntimeError(
                    f"Rollback failed: {rollback_committed.rejected_reason or 'unknown rollback failure'}"
                )
            comp_evt = ledger.get_event(rollback_committed.compensating_event_id)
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
                    impact_summary=(
                        rollback_committed.impact_report.summary
                        if rollback_committed.impact_report
                        else ""
                    ),
                    details={"reverted_event_id": str(rollback_committed.reverted_event_id)},
                )
            )

        # Collect key bitemporal replay queries matching the completed stage
        current_stage = "post_scenario_queries"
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
        }
        if max_step == 6:
            temporal_queries["dec03_at_dec04_after_rollback"] = [
                m.object_value
                for m in temporal.query_at(_utc(2026, 12, 3, 12), _utc(2026, 12, 4, 12), lineage_id=auth_lin)
            ]

        lag_target_time = _utc(2026, 12, 4, 12) if max_step == 6 else _utc(2026, 12, 3, 12)
        knowledge_lag_nov30 = temporal.compare_knowledge_lag(
            world_time=_utc(2026, 11, 30, 12),
            earlier_knowledge_time=_utc(2026, 11, 30, 12),
            current_knowledge_time=lag_target_time,
            lineage_id=auth_lin,
        )

        final_active = [
            m
            for m in target_repo.find_memories(status=MemoryStatus.ACTIVE, open_tx_only=True)
        ]

        result = NovaPayScenarioResult(
            completed_through_step=max_step,
            steps=steps,
            auth_lineage_id=auth_lin,
            prod_ttl_lineage_id=ttl_prod_resp.lineage_id,  # type: ignore[arg-type]
            staging_ttl_lineage_id=ttl_staging_resp.lineage_id,  # type: ignore[arg-type]
            webhook_lineage_id=webhook_resp.lineage_id,  # type: ignore[arg-type]
            mobile_lineage_id=mobile_resp.lineage_id,  # type: ignore[arg-type]
            reporting_lineage_id=reporting_resp.lineage_id,  # type: ignore[arg-type]
            rumor_lineage_id=rumor_resp.lineage_id,  # type: ignore[arg-type]
            forwarded_rumor_lineage_id=fwd_resp.lineage_id,  # type: ignore[arg-type]
            erroneous_event_id=erroneous_resp.event_id,
            erroneous_memory_id=erroneous_resp.memory_id,  # type: ignore[arg-type]
            dec2_impact_preview=dec2_preview.impact_report,
            rollback_dry_run=rollback_dry_run,
            rollback_committed=rollback_committed,
            temporal_queries=temporal_queries,
            knowledge_lag_nov30=knowledge_lag_nov30,
            final_active_memories=final_active,
            audit_history=ledger.get_chronological_history(),
        )

        return result, target_repo, temporal, simulator, ledger
    except NovaPayScenarioError:
        raise
    except Exception as exc:
        raise NovaPayScenarioError(
            current_stage,
            str(exc),
            completed_steps=steps,
            may_have_partial_writes=writes_attempted,
        ) from exc
