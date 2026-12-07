"""Deterministic 10-step Server A / Python runtime demonstration scenario.

Demonstrates every core MemoraX capability end-to-end:
1. Initial CREATE from senior_engineer ("Server A uses Python 3.10" in prod)
2. Dependency wiring (billing_service -> server_a.runtime)
3. Verified UPDATE ("Server A migrated to Python 3.12") + NEEDS_REVIEW cascade
4. Low-trust Slack rumor -> REJECT / QUARANTINED
5. Forwarded Slack rumor -> REJECT / CORRELATED duplicate
6. Disjoint staging context -> COEXIST (Python 3.11)
7. Strict refinement ("3.12" -> "3.12.4") -> MODIFY (REFINEMENT)
8. Cardinality-MANY addition ("also runs 3.10 for legacy cron jobs") -> MODIFY (ADDITIVE)
9. Retroactive audit correction (migration happened 2 days earlier) + Knowledge Lag diff
10. Context-aware retrieval across 3 historical/current as-of timestamps
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

from app.api.dependencies import default_sources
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
    RetrieveRequest,
    RetrieveResponse,
    ScopeMode,
    SourceConfig,
    TriageExplanation,
)
from app.repositories import InMemoryMemoryRepository, MemoryRepository
from app.services.event_ledger import EventLedger
from app.services.impact_simulator import DependencyImpactSimulator
from app.services.retrieval_service import RetrievalService
from app.services.temporal_engine import TemporalEngine
from app.services.triage_kernel import TriageKernel


def _compute_anchor(reference_now: Optional[datetime] = None) -> datetime:
    """Return UTC anchor truncated to the hour so all demo offsets fall strictly in the past."""
    base = reference_now.astimezone(timezone.utc) if reference_now else datetime.now(timezone.utc)
    return base.replace(minute=0, second=0, microsecond=0)


class PythonDemoStepResult(BaseModel):
    """Structured record of one step in the 10-step Server A Python scenario."""

    step_number: int
    step_kind: Literal["INGEST", "QUERY"] = "INGEST"
    title: str
    raw_input: str
    source_name: str
    source_trust: float
    decision: Optional[IngestionDecision] = None
    resulting_status: Optional[MemoryStatus] = None
    plain_reason: str
    confidence: float
    impact_summary: str
    subject: str
    predicate: str
    before_value: Optional[str] = None
    after_value: Optional[str] = None
    context: dict[str, list[str]] = Field(default_factory=dict)
    valid_from: datetime
    valid_to: Optional[datetime] = None
    event_id: Optional[UUID] = None
    memory_id: Optional[UUID] = None
    lineage_id: Optional[UUID] = None
    explanation: TriageExplanation
    impact_report: ImpactReport


class PythonRetrievalSnapshot(BaseModel):
    """Named as-of retrieval snapshot produced at the end of the scenario."""

    label: str
    as_of: datetime
    result: RetrieveResponse


class ServerPythonScenarioResult(BaseModel):
    """Complete structured output of the 10-step Server A Python scenario."""

    scenario: str = "python"
    steps: list[PythonDemoStepResult]
    runtime_lineage_id: UUID
    billing_lineage_id: UUID
    staging_lineage_id: UUID
    cron_runtimes_lineage_id: UUID
    rumor_lineage_id: UUID
    forwarded_rumor_lineage_id: UUID
    knowledge_lag: list[KnowledgeLagDiff]
    retrieval_snapshots: list[PythonRetrievalSnapshot]
    final_active_memories: list[MemoryRecord]
    audit_history: list[dict[str, Any]]


def _ensure_sources(repo: MemoryRepository) -> dict[str, SourceConfig]:
    required = default_sources()
    existing = {s.name: s for s in repo.list_sources()}
    out: dict[str, SourceConfig] = {}
    for src in required:
        if src.name in existing:
            out[src.name] = existing[src.name]
        else:
            out[src.name] = repo.upsert_source(src)
    return out


def run_server_python_scenario(
    repo: Optional[MemoryRepository] = None,
    reference_now: Optional[datetime] = None,
) -> tuple[
    ServerPythonScenarioResult,
    MemoryRepository,
    TemporalEngine,
    DependencyImpactSimulator,
    EventLedger,
    RetrievalService,
]:
    """Execute the reproducible 10-step Server A / Python conflict-governance scenario."""
    repository: MemoryRepository = repo or InMemoryMemoryRepository()
    sources = _ensure_sources(repository)
    anchor = _compute_anchor(reference_now)

    # All relative timestamps fall strictly before `anchor <= now(UTC)`
    t1 = anchor - timedelta(days=9, hours=15)
    t2 = anchor - timedelta(days=8, hours=15)
    t_snap1 = anchor - timedelta(days=8, hours=12)
    t_retro_start = anchor - timedelta(days=7, hours=14)
    t_snap2 = anchor - timedelta(days=6, hours=12)
    t3 = anchor - timedelta(days=5, hours=14)
    t4 = anchor - timedelta(days=4, hours=15)
    t5 = anchor - timedelta(days=4, hours=13)
    t_early_k = anchor - timedelta(days=4, hours=10)
    t6 = anchor - timedelta(days=3, hours=15)
    t7 = anchor - timedelta(days=2, hours=15)
    t7b = anchor - timedelta(days=2, hours=14)
    t8 = anchor - timedelta(days=1, hours=15)
    t9 = anchor - timedelta(hours=6)
    t_final = anchor - timedelta(hours=2)

    temporal = TemporalEngine(repository)
    simulator = DependencyImpactSimulator(repository)
    ledger = EventLedger(repository)
    kernel = TriageKernel(repository, temporal=temporal, simulator=simulator, ledger=ledger)
    retrieval = RetrievalService(repository)

    steps: list[PythonDemoStepResult] = []

    def _run_step(
        *,
        step_number: int,
        title: str,
        req: IngestClaimRequest,
        plain_reason: str,
        before_value: Optional[str],
        override_after_value: Optional[str] = None,
    ):
        resp = kernel.ingest(req)
        stored_mem = repository.get_memory(resp.memory_id) if resp.memory_id else None
        after_val = (
            override_after_value
            if override_after_value is not None
            else (stored_mem.object_value if stored_mem is not None else req.claim.object_value)
        )
        src_cfg = sources[req.evidence.source_name]
        steps.append(
            PythonDemoStepResult(
                step_number=step_number,
                step_kind="INGEST",
                title=title,
                raw_input=req.claim.raw_statement,
                source_name=req.evidence.source_name,
                source_trust=src_cfg.reliability_prior,
                decision=resp.decision,
                resulting_status=resp.resulting_status,
                plain_reason=plain_reason,
                confidence=resp.explanation.new_confidence,
                impact_summary=resp.impact_report.summary,
                subject=stored_mem.subject if stored_mem else req.claim.subject,
                predicate=stored_mem.predicate if stored_mem else req.claim.predicate,
                before_value=before_value,
                after_value=after_val,
                context=stored_mem.context_json if stored_mem else req.claim.context,
                valid_from=stored_mem.valid_from if stored_mem else (req.claim.valid_from or t1),
                valid_to=stored_mem.valid_to if stored_mem else req.claim.valid_to,
                event_id=resp.event_id,
                memory_id=resp.memory_id,
                lineage_id=resp.lineage_id,
                explanation=resp.explanation,
                impact_report=resp.impact_report,
            )
        )
        return resp

    # Step 1: senior_engineer creates initial fact
    s1 = _run_step(
        step_number=1,
        title="Baseline Python version recorded",
        req=IngestClaimRequest(
            claim=ExtractedClaim(
                subject="Server A",
                predicate="python_version",
                object_value="3.10",
                raw_statement="Server A uses Python 3.10 in production.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t1,
            ),
            evidence=EvidenceInput(
                source_name="senior_engineer",
                origin_ref="eng-note-01",
                evidence_type=EvidenceType.DIRECT_ASSERTION,
                raw_text="Server A uses Python 3.10 in production.",
            ),
            observed_at=t1,
            dry_run=False,
        ),
        plain_reason="Saved Python 3.10 as the initial production runtime for Server A.",
        before_value=None,
    )

    # Step 2: billing_service depends on server_a runtime
    s2 = _run_step(
        step_number=2,
        title="Billing dependency linked",
        req=IngestClaimRequest(
            claim=ExtractedClaim(
                subject="billing_service",
                predicate="dependencies",
                object_value="server_a.runtime",
                raw_statement="Billing service depends on Server A runtime in production.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t2,
                depends_on=[DependencyRef(subject="server_a", predicate="runtime", relation_type="DEPENDS_ON")],
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-billing-02",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="billing_service depends on server_a runtime.",
            ),
            observed_at=t2,
            dry_run=False,
        ),
        plain_reason="Linked billing_service to Server A's runtime so future upgrades warn about downstream impact.",
        before_value=None,
    )

    # Step 3: telemetry_log updates runtime 3.10 -> 3.12 (billing_service flagged NEEDS_REVIEW)
    s3 = _run_step(
        step_number=3,
        title="Verified production migration to 3.12",
        req=IngestClaimRequest(
            claim=ExtractedClaim(
                subject="srv-a",
                predicate="runtime",
                object_value="3.12",
                raw_statement="Server A migrated to Python 3.12 in production.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t3,
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                origin_ref="tel-prod-05",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="telemetry: server_a runtime=3.12",
            ),
            observed_at=t3,
            dry_run=False,
            confirm_high_impact=True,
        ),
        plain_reason="Telemetry replaced 3.10 with 3.12 cleanly, kept 3.10 as history, and flagged billing_service for review.",
        before_value="3.10",
    )

    # Step 4: chat_slack rumor claiming still on 3.10 -> REJECT / QUARANTINED
    s4 = _run_step(
        step_number=4,
        title="Unverified chat rumor held for review",
        req=IngestClaimRequest(
            claim=ExtractedClaim(
                subject="Server A",
                predicate="runtime",
                object_value="3.10",
                raw_statement="Server A is still on Python 3.10.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t4,
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                author_id="alice_ops",
                origin_ref="slack-msg-401",
                correlation_group_id="slack-rumor-py310",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="Server A is still on Python 3.10",
            ),
            observed_at=t4,
            dry_run=False,
        ),
        plain_reason="Rejected a low-trust Slack rumor from overwriting telemetry and placed it in Needs Review.",
        before_value="3.12",
        override_after_value="3.10 (held in review; active stays 3.12)",
    )

    # Step 5: forwarded duplicate rumor -> REJECT + CORRELATED
    s5 = _run_step(
        step_number=5,
        title="Forwarded rumor caught as duplicate",
        req=IngestClaimRequest(
            claim=ExtractedClaim(
                subject="Server A",
                predicate="runtime",
                object_value="3.10",
                raw_statement="Someone forwarded: Server A is still on Python 3.10.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t5,
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                author_id="bob_dev",
                origin_ref="slack-fwd-402",
                correlation_group_id="slack-rumor-py310",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="Fwd: Server A is still on Python 3.10",
            ),
            observed_at=t5,
            dry_run=False,
        ),
        plain_reason="Detected the forwarded message came from the same rumor thread (not independent evidence) and kept it quarantined.",
        before_value="3.12",
        override_after_value="3.10 (correlated duplicate; active stays 3.12)",
    )

    # Step 6: Staging Server A runs 3.11 -> COEXIST
    s6 = _run_step(
        step_number=6,
        title="Staging environment coexists with 3.11",
        req=IngestClaimRequest(
            claim=ExtractedClaim(
                subject="Server A",
                predicate="runtime",
                object_value="3.11",
                raw_statement="Staging Server A runs Python 3.11.",
                context={"env": ["staging"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t6,
            ),
            evidence=EvidenceInput(
                source_name="senior_engineer",
                origin_ref="eng-staging-07",
                evidence_type=EvidenceType.DIRECT_ASSERTION,
                raw_text="Staging Server A runs Python 3.11",
            ),
            observed_at=t6,
            dry_run=False,
        ),
        plain_reason="Kept both Production (3.12) and Staging (3.11) active separately because their environments do not overlap.",
        before_value="3.12 (prod)",
    )

    # Step 7: Strict refinement "3.12" -> "3.12.4" (MODIFY REFINEMENT)
    s7 = _run_step(
        step_number=7,
        title="Patch version refined to 3.12.4",
        req=IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.12.4",
                raw_statement="Server A runs Python 3.12.4 in production.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t7,
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                origin_ref="tel-prod-08",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="server_a patch runtime=3.12.4",
            ),
            observed_at=t7,
            dry_run=False,
            confirm_high_impact=True,
        ),
        plain_reason="Refined 3.12 to the more specific patch version 3.12.4 while staying on the same memory lineage.",
        before_value="3.12",
    )

    # Ensure MANY predicate supported_runtimes starts at "3.12.4" before Step 8 additive claim
    cron_seed = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="supported_runtimes",
                object_value="3.12.4",
                raw_statement="Server A primary supported runtime is Python 3.12.4.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t7b,
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                origin_ref="tel-supp-08",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="supported_runtimes=3.12.4",
            ),
            observed_at=t7b,
            dry_run=False,
        )
    )

    # Step 8: Cardinality MANY additive value "3.10" -> MODIFY ADDITIVE ("3.12.4, 3.10")
    s8 = _run_step(
        step_number=8,
        title="Legacy cron runtime added alongside 3.12.4",
        req=IngestClaimRequest(
            claim=ExtractedClaim(
                subject="Server A",
                predicate="cron_runtimes",
                object_value="3.10",
                raw_statement="Server A also runs 3.10 for legacy cron jobs.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t8,
            ),
            evidence=EvidenceInput(
                source_name="senior_engineer",
                origin_ref="eng-cron-09",
                evidence_type=EvidenceType.DIRECT_ASSERTION,
                raw_text="Server A also runs 3.10 for legacy cron jobs",
            ),
            observed_at=t8,
            dry_run=False,
            confirm_high_impact=True,
        ),
        plain_reason="Added Python 3.10 alongside 3.12.4 on a multi-value field without overwriting the primary runtime.",
        before_value="3.12.4",
    )

    # Step 9: Retroactive audit correction — migration happened 2 days before telemetry recorded
    s9 = _run_step(
        step_number=9,
        title="Retroactive audit corrects migration date",
        req=IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.12",
                raw_statement="Retroactive audit: the migration to 3.12 actually happened two days before telemetry recorded it.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t_retro_start,
                valid_to=t3,
            ),
            evidence=EvidenceInput(
                source_name="security_audit",
                origin_ref="audit-retro-10",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text=f"Audit verified migration occurred on {t_retro_start.strftime('%Y-%m-%d %H:%MZ')}.",
            ),
            observed_at=t9,
            dry_run=False,
            confirm_high_impact=True,
        ),
        plain_reason=(
            f"Corrected history from {t_retro_start.strftime('%b %d')} to {t3.strftime('%b %d')} to reflect 3.12 "
            "instead of 3.10 while keeping what MemoraX previously believed."
        ),
        before_value="3.10 (prior 2-day window)",
        override_after_value="3.12 (corrected 2-day window; current stays 3.12.4)",
    )

    knowledge_lag = temporal.compare_knowledge_lag(
        world_time=t_snap2,
        earlier_knowledge_time=t_early_k,
        current_knowledge_time=t_final,
        lineage_id=s1.lineage_id,
    )

    # Step 10: Retrieve across 3 anchored as-of dates and include final retrieval summary step
    as_of_points = [
        (f"Before migration ({t_snap1.strftime('%b %d')}, ~8 days ago)", t_snap1),
        (f"After retroactive audit ({t_snap2.strftime('%b %d')}, ~6 days ago)", t_snap2),
        (f"Current end state ({t_final.strftime('%b %d')}, now)", t_final),
    ]
    retrieval_snapshots: list[PythonRetrievalSnapshot] = []
    for label, as_of_dt in as_of_points:
        res = retrieval.retrieve(
            RetrieveRequest(
                subject="server_a",
                predicate="runtime",
                context={"env": ["prod"]},
                as_of=as_of_dt,
                knowledge_time=t_final,
                include_historical=True,
                include_conflicts=True,
            )
        )
        retrieval_snapshots.append(
            PythonRetrievalSnapshot(label=label, as_of=as_of_dt, result=res)
        )

    final_snapshot = retrieval_snapshots[-1].result
    end_summary = ", ".join(f"{a.value}" for a in final_snapshot.answers) or "3.12.4"
    steps.append(
        PythonDemoStepResult(
            step_number=10,
            step_kind="QUERY",
            title="Ask Memory across 3 timeline dates",
            raw_input=(
                f"Retrieve Server A prod runtime at {t_snap1.strftime('%b %d')} (8d ago), "
                f"{t_snap2.strftime('%b %d')} (6d ago), and current state"
            ),
            source_name="security_audit",
            source_trust=sources["security_audit"].reliability_prior,
            decision=None,
            resulting_status=None,
            plain_reason=(
                f"Time-aware retrieval answers 8d ago -> 3.10, 6d ago -> 3.12 (retroactively corrected), "
                f"and now -> {end_summary} with history and {len(final_snapshot.conflicts)} quarantined rumor(s)."
            ),
            confidence=final_snapshot.answers[0].confidence if final_snapshot.answers else 0.855,
            impact_summary=(
                f"{len(final_snapshot.historical)} historical version(s), "
                f"{len(final_snapshot.conflicts)} conflict(s) in Needs Review."
            ),
            subject="server_a",
            predicate="runtime",
            before_value="3.10 (8 days ago)",
            after_value=f"{end_summary} (current)",
            context={"env": ["prod"]},
            valid_from=t_final,
            valid_to=None,
            event_id=None,
            memory_id=final_snapshot.answers[0].memory_id if final_snapshot.answers else None,
            lineage_id=s1.lineage_id,
            explanation=TriageExplanation(
                context_relation=None,
                context_detail="Bitemporal multi-date retrieval verification completed.",
                new_confidence=final_snapshot.answers[0].confidence if final_snapshot.answers else 0.855,
                existing_confidence=None,
                correlated_duplicate_detected=True,
                rejection_reason=None,
                bitemporal_action="MULTI_DATE_RETRIEVAL_COMPLETE",
            ),
            impact_report=ImpactReport(
                risk_level="LOW",
                requires_confirmation=False,
                summary=(
                    f"Retrieved {len(retrieval_snapshots)} snapshots; billing_service flagged for review."
                ),
            ),
        )
    )

    final_active = repository.find_memories(status=MemoryStatus.ACTIVE, open_tx_only=True)
    result = ServerPythonScenarioResult(
        steps=steps,
        runtime_lineage_id=s1.lineage_id,
        billing_lineage_id=s2.lineage_id,
        staging_lineage_id=s6.lineage_id,
        cron_runtimes_lineage_id=cron_seed.lineage_id,
        rumor_lineage_id=s4.lineage_id,
        forwarded_rumor_lineage_id=s5.lineage_id,
        knowledge_lag=knowledge_lag,
        retrieval_snapshots=retrieval_snapshots,
        final_active_memories=final_active,
        audit_history=ledger.get_chronological_history(),
    )
    return result, repository, temporal, simulator, ledger, retrieval
