"""Tests for deterministic MODIFY decisions (REFINEMENT and ADDITIVE), rollback, and trust gating."""

from datetime import datetime, timezone

from app.api.dependencies import default_sources
from app.models.schemas import (
    EventType,
    EvidenceInput,
    EvidenceType,
    ExtractedClaim,
    IngestClaimRequest,
    IngestionDecision,
    MemoryStatus,
    RollbackRequest,
    ScopeMode,
)
from app.repositories import InMemoryMemoryRepository
from app.services.predicate_registry import get_predicate_cardinality
from app.services.triage_kernel import TriageKernel


def _utc(day: int, hour: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, 0, tzinfo=timezone.utc)


def _new_kernel() -> tuple[InMemoryMemoryRepository, TriageKernel]:
    repo = InMemoryMemoryRepository(initial_sources=default_sources())
    return repo, TriageKernel(repo)


def test_unknown_predicate_defaults_to_one() -> None:
    assert get_predicate_cardinality("runtime") == "ONE"
    assert get_predicate_cardinality("supported_runtimes") == "MANY"
    assert get_predicate_cardinality("never_seen_before_predicate") == "ONE"


def test_modify_refinement_versions_and_region_hierarchy() -> None:
    repo, kernel = _new_kernel()

    # 1. Seed runtime = 3.12
    c1 = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.12",
                raw_statement="Server A runs Python 3.12 in prod.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(1),
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                origin_ref="tel-1",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="python=3.12",
            ),
            observed_at=_utc(1),
            dry_run=False,
        )
    )
    assert c1.decision == IngestionDecision.CREATE
    orig_mem_id = c1.memory_id

    # 2. Refine 3.12 -> 3.12.4
    c2 = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.12.4",
                raw_statement="Server A patch level is Python 3.12.4 in prod.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(2),
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                origin_ref="tel-2",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="python=3.12.4",
            ),
            observed_at=_utc(2),
            dry_run=False,
        )
    )
    assert c2.decision == IngestionDecision.MODIFY
    assert c2.resulting_status == MemoryStatus.ACTIVE
    assert c2.lineage_id == c1.lineage_id
    assert c2.explanation.modify_subtype == "REFINEMENT"
    assert c2.explanation.refined_from_memory_id == orig_mem_id
    assert "REFINEMENT" in (c2.explanation.modify_reason or "")

    open_slices = repo.list_open_tx_memories(c1.lineage_id)
    assert {s.object_value: s.status for s in open_slices} == {
        "3.12": MemoryStatus.SUPERSEDED,
        "3.12.4": MemoryStatus.ACTIVE,
    }
    events = kernel._ledger.list_events(lineage_id=c1.lineage_id)
    assert events[-1].event_type == EventType.MEMORY_MODIFIED

    # 3. Also verify region refinement: "eu" -> "eu-west-1"
    r1 = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="gateway",
                predicate="deployment_region",
                object_value="eu",
                raw_statement="Gateway deployed in eu.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(1),
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-region-1",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="eu",
            ),
            observed_at=_utc(1),
            dry_run=False,
        )
    )
    r2 = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="gateway",
                predicate="deployment_region",
                object_value="eu-west-1",
                raw_statement="Gateway specifically in eu-west-1.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(2),
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                origin_ref="tel-region-2",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="eu-west-1",
            ),
            observed_at=_utc(2),
            dry_run=False,
        )
    )
    assert r2.decision == IngestionDecision.MODIFY
    assert r2.explanation.modify_subtype == "REFINEMENT"
    assert r2.lineage_id == r1.lineage_id


def test_modify_additive_for_many_predicate() -> None:
    repo, kernel = _new_kernel()

    c1 = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="supported_runtimes",
                object_value="3.12.4",
                raw_statement="Server A supports Python 3.12.4.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(1),
            ),
            evidence=EvidenceInput(
                source_name="senior_engineer",
                origin_ref="eng-1",
                evidence_type=EvidenceType.DIRECT_ASSERTION,
                raw_text="3.12.4",
            ),
            observed_at=_utc(1),
            dry_run=False,
        )
    )
    assert c1.decision == IngestionDecision.CREATE

    # Additive item on MANY predicate -> MODIFY (ADDITIVE) carrying union
    c2 = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="supported_runtimes",
                object_value="3.10",
                raw_statement="Server A also runs 3.10 for legacy cron jobs.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(2),
            ),
            evidence=EvidenceInput(
                source_name="senior_engineer",
                origin_ref="eng-2",
                evidence_type=EvidenceType.DIRECT_ASSERTION,
                raw_text="also 3.10",
            ),
            observed_at=_utc(2),
            dry_run=False,
        )
    )
    assert c2.decision == IngestionDecision.MODIFY
    assert c2.explanation.modify_subtype == "ADDITIVE"
    assert c2.lineage_id == c1.lineage_id

    active = [s for s in repo.list_open_tx_memories(c1.lineage_id) if s.status == MemoryStatus.ACTIVE]
    assert len(active) == 1
    assert active[0].object_value == "3.12.4, 3.10"

    # Re-stating an already present value attaches evidence without duplicating it
    c3 = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="supported_runtimes",
                object_value="3.10",
                raw_statement="Confirmed 3.10 still installed.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(3),
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                origin_ref="tel-3",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="3.10 present",
            ),
            observed_at=_utc(3),
            dry_run=False,
        )
    )
    assert c3.decision == IngestionDecision.UPDATE
    assert c3.explanation.bitemporal_action == "EVIDENCE_ATTACHED_NO_VALUE_CHANGE"
    active_after = [s for s in repo.list_open_tx_memories(c1.lineage_id) if s.status == MemoryStatus.ACTIVE]
    assert active_after[0].object_value == "3.12.4, 3.10"


def test_modify_rollback_restores_prior_slice() -> None:
    repo, kernel = _new_kernel()

    c1 = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.12",
                raw_statement="Server A runs 3.12.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(1),
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                origin_ref="tel-rb-1",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="3.12",
            ),
            observed_at=_utc(1),
            dry_run=False,
        )
    )
    c2 = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.12.4",
                raw_statement="Server A refined to 3.12.4.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(2),
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                origin_ref="tel-rb-2",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="3.12.4",
            ),
            observed_at=_utc(2),
            dry_run=False,
        )
    )
    assert c2.decision == IngestionDecision.MODIFY

    rb = kernel._ledger.rollback_event(
        RollbackRequest(
            event_id=c2.event_id,
            operator_note="Revert premature patch version.",
            actor="sre_lead",
            tx_time=_utc(3),
            dry_run=False,
            confirm_high_impact=True,
        )
    )
    assert rb.success is True
    active = [s for s in repo.list_open_tx_memories(c1.lineage_id) if s.status == MemoryStatus.ACTIVE]
    assert len(active) == 1
    assert active[0].object_value == "3.12"
    assert active[0].valid_to is None


def test_modify_blocked_by_low_trust_source_and_plain_update_preserved() -> None:
    repo, kernel = _new_kernel()

    c1 = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.12",
                raw_statement="Server A runs 3.12.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(1),
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-1",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="3.12",
            ),
            observed_at=_utc(1),
            dry_run=False,
        )
    )

    # Low-trust rumor proposing a refinement must REJECT/QUARANTINE, not MODIFY
    rumor = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.12.9",
                raw_statement="Heard in chat server A is 3.12.9.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(2),
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                origin_ref="slack-1",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="3.12.9?",
            ),
            observed_at=_utc(2),
            dry_run=False,
        )
    )
    assert rumor.decision == IngestionDecision.REJECT
    assert rumor.resulting_status == MemoryStatus.QUARANTINED

    # Plain incompatible change ("3.12" -> "3.13") remains UPDATE, not MODIFY
    plain_update = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.13",
                raw_statement="Server A upgraded to Python 3.13.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(3),
            ),
            evidence=EvidenceInput(
                source_name="security_audit",
                origin_ref="audit-1",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="3.13",
            ),
            observed_at=_utc(3),
            dry_run=False,
        )
    )
    assert plain_update.decision == IngestionDecision.UPDATE
    assert plain_update.lineage_id == c1.lineage_id
    assert plain_update.explanation.modify_subtype is None
