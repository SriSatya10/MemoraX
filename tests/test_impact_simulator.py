"""Comprehensive tests for DependencyImpactSimulator (Phases D2-D8)."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.models.schemas import (
    EdgeRecord,
    ExtractedClaim,
    ImpactClassification,
    IntegrityState,
    MemoryStatus,
    QuerySnapshotRecord,
    RelationType,
    ScopeMode,
)
from app.repositories import InMemoryMemoryRepository
from app.services.impact_simulator import (
    CycleDetectedError,
    DependencyImpactSimulator,
    UnauthorizedEdgeRemovalError,
)
from app.services.temporal_engine import TemporalEngine


def utc(year: int, month: int, day: int) -> datetime:
    return datetime(year, month, day, 0, 0, tzinfo=timezone.utc)


def _create_mem(
    temporal: TemporalEngine,
    subject: str,
    predicate: str,
    value: str,
    context: dict[str, list[str]],
    scope_mode: ScopeMode = ScopeMode.EXPLICIT,
    valid_from: datetime = utc(2026, 11, 15),
    valid_to: datetime | None = None,
    criticality: str = "NORMAL",
):
    claim = ExtractedClaim(
        subject=subject,
        predicate=predicate,
        object_value=value,
        raw_statement=f"{subject}.{predicate} = {value}",
        context=context,
        scope_mode=scope_mode,
        criticality=criticality,  # type: ignore[arg-type]
    )
    return temporal.create_initial_slice(
        claim=claim,
        confidence=0.90,
        valid_from=valid_from,
        valid_to=valid_to,
        tx_from=valid_from,
    )


def test_1_2_3_4_edge_direction_direct_transitive_and_multi_branch() -> None:
    repo = InMemoryMemoryRepository()
    temporal = TemporalEngine(repo)
    sim = DependencyImpactSimulator(repo)

    auth = _create_mem(temporal, "AuthService", "auth_mode", "RS256", {"env": ["prod"]}, criticality="HIGH")
    webhook = _create_mem(temporal, "PartnerWebhook", "verify_mode", "JWKS", {"env": ["prod"]})
    mobile = _create_mem(temporal, "MobileGateway", "auth_mode", "JWT_RS256", {"env": ["prod"]})
    reporting = _create_mem(temporal, "ReportingService", "token_check", "MobileToken", {"env": ["prod"]})

    # Edge convention: dependent -> dependency
    sim.add_dependency(webhook.lineage_id, auth.lineage_id, RelationType.DEPENDS_ON)
    sim.add_dependency(mobile.lineage_id, auth.lineage_id, RelationType.DEPENDS_ON)
    sim.add_dependency(reporting.lineage_id, mobile.lineage_id, RelationType.DEPENDS_ON)

    assert sim.get_dependencies(webhook.lineage_id) == [auth.lineage_id]
    assert set(sim.get_dependents(auth.lineage_id)) == {webhook.lineage_id, mobile.lineage_id}

    discovered, cycle = sim.discover_dependents(auth.lineage_id)
    assert cycle is False
    hop_map = {lin: hop for lin, hop, _ in discovered}
    assert hop_map == {
        webhook.lineage_id: 1,
        mobile.lineage_id: 1,
        reporting.lineage_id: 2,
    }


def test_5_cycle_rejection_and_authorized_edge_removal() -> None:
    repo = InMemoryMemoryRepository()
    temporal = TemporalEngine(repo)
    sim = DependencyImpactSimulator(repo)

    a = _create_mem(temporal, "SvcA", "cfg", "v1", {"env": ["prod"]})
    b = _create_mem(temporal, "SvcB", "cfg", "v1", {"env": ["prod"]})
    c = _create_mem(temporal, "SvcC", "cfg", "v1", {"env": ["prod"]})

    # Self-loop rejected
    with pytest.raises(CycleDetectedError):
        sim.add_dependency(a.lineage_id, a.lineage_id)

    # Chain A -> B -> C (A depends on B, B depends on C)
    sim.add_dependency(a.lineage_id, b.lineage_id)
    sim.add_dependency(b.lineage_id, c.lineage_id)

    # Adding C -> A creates cycle C -> A -> B -> C
    with pytest.raises(CycleDetectedError):
        sim.add_dependency(c.lineage_id, a.lineage_id)

    # Unauthorized removal rejected; authorized removal deactivates cleanly
    with pytest.raises(UnauthorizedEdgeRemovalError):
        sim.remove_dependency(a.lineage_id, b.lineage_id, authorized=False)

    deactivated = sim.remove_dependency(a.lineage_id, b.lineage_id, authorized=True)
    assert deactivated.active is False
    assert sim.get_dependents(b.lineage_id) == []


def test_6_traversal_cycle_protection_when_cycle_already_stored() -> None:
    repo = InMemoryMemoryRepository()
    temporal = TemporalEngine(repo)
    sim = DependencyImpactSimulator(repo)

    a = _create_mem(temporal, "SvcA", "cfg", "v1", {"env": ["prod"]})
    b = _create_mem(temporal, "SvcB", "cfg", "v1", {"env": ["prod"]})
    c = _create_mem(temporal, "SvcC", "cfg", "v1", {"env": ["prod"]})

    # Bypass add_dependency to inject a cycle directly into storage
    repo.add_edge(EdgeRecord(from_lineage_id=b.lineage_id, to_lineage_id=a.lineage_id))
    repo.add_edge(EdgeRecord(from_lineage_id=c.lineage_id, to_lineage_id=b.lineage_id))
    repo.add_edge(EdgeRecord(from_lineage_id=a.lineage_id, to_lineage_id=c.lineage_id))

    report = sim.simulate_change(a.lineage_id, "v2", utc(2026, 11, 28))
    assert report.cycle_detected is True
    assert report.risk_level == "HIGH"
    assert {n.lineage_id for n in report.impacted_memories} == {b.lineage_id, c.lineage_id}


def test_7_duplicate_diamond_paths_visited_once_without_false_cycle() -> None:
    repo = InMemoryMemoryRepository()
    temporal = TemporalEngine(repo)
    sim = DependencyImpactSimulator(repo)

    root = _create_mem(temporal, "AuthService", "auth_mode", "RS256", {"env": ["prod"]})
    left = _create_mem(temporal, "BranchLeft", "cfg", "L", {"env": ["prod"]})
    right = _create_mem(temporal, "BranchRight", "cfg", "R", {"env": ["prod"]})
    sink = _create_mem(temporal, "SinkAggregator", "cfg", "S", {"env": ["prod"]})

    sim.add_dependency(left.lineage_id, root.lineage_id)
    sim.add_dependency(right.lineage_id, root.lineage_id)
    sim.add_dependency(sink.lineage_id, left.lineage_id)
    sim.add_dependency(sink.lineage_id, right.lineage_id)

    discovered, cycle = sim.discover_dependents(root.lineage_id)
    assert cycle is False
    # Sink appears exactly once at shortest hop (2)
    sink_entries = [item for item in discovered if item[0] == sink.lineage_id]
    assert len(sink_entries) == 1
    assert sink_entries[0][1] == 2


def test_8_9_10_context_disjoint_unknown_and_overlapping_handling() -> None:
    repo = InMemoryMemoryRepository()
    temporal = TemporalEngine(repo)
    sim = DependencyImpactSimulator(repo)

    prod_auth = _create_mem(temporal, "AuthService", "auth_mode", "RS256", {"env": ["prod"]})
    staging_dep = _create_mem(temporal, "StagingQA", "check", "RSA_MOCK", {"env": ["staging"]})
    eu_dep = _create_mem(temporal, "EUWebhook", "verify", "JWKS", {"env": ["prod-eu"]})
    unknown_dep = _create_mem(temporal, "LegacyWorker", "verify", "JWKS", {}, scope_mode=ScopeMode.UNSPECIFIED)

    sim.add_dependency(staging_dep.lineage_id, prod_auth.lineage_id)
    sim.add_dependency(eu_dep.lineage_id, prod_auth.lineage_id)
    sim.add_dependency(unknown_dep.lineage_id, prod_auth.lineage_id)

    report = sim.simulate_change(prod_auth.lineage_id, "Opaque", utc(2026, 11, 28))

    # Staging-only dependent is demonstrably disjoint -> unaffected
    assert staging_dep.lineage_id in report.unaffected_lineages

    by_id = {n.lineage_id: n for n in report.impacted_memories}
    assert staging_dep.lineage_id not in by_id

    # prod-eu overlaps prod -> DIRECT + NEEDS_REVIEW -> NEEDS_RECHECK
    assert ImpactClassification.DIRECT in by_id[eu_dep.lineage_id].impact_flags
    assert ImpactClassification.NEEDS_REVIEW in by_id[eu_dep.lineage_id].impact_flags
    assert by_id[eu_dep.lineage_id].predicted_integrity == IntegrityState.NEEDS_RECHECK

    # Unknown context is NOT silently treated as unaffected -> CONTEXT_CONFLICT + NEEDS_REVIEW
    assert ImpactClassification.CONTEXT_CONFLICT in by_id[unknown_dep.lineage_id].impact_flags
    assert ImpactClassification.NEEDS_REVIEW in by_id[unknown_dep.lineage_id].impact_flags
    assert by_id[unknown_dep.lineage_id].predicted_integrity == IntegrityState.NEEDS_RECHECK


def test_11_12_13_temporal_non_overlap_partial_overlap_and_open_ended() -> None:
    repo = InMemoryMemoryRepository()
    temporal = TemporalEngine(repo)
    sim = DependencyImpactSimulator(repo)

    auth = _create_mem(temporal, "AuthService", "auth_mode", "RS256", {"env": ["prod"]}, valid_from=utc(2026, 11, 1))
    old_dep = _create_mem(
        temporal,
        "DeprecatedAdapter",
        "mode",
        "RSA",
        {"env": ["prod"]},
        valid_from=utc(2026, 11, 1),
        valid_to=utc(2026, 11, 20),
    )
    ongoing_dep = _create_mem(
        temporal,
        "LiveAdapter",
        "mode",
        "RSA",
        {"env": ["prod"]},
        valid_from=utc(2026, 11, 10),
        valid_to=None,
    )

    sim.add_dependency(old_dep.lineage_id, auth.lineage_id)
    sim.add_dependency(ongoing_dep.lineage_id, auth.lineage_id)

    # Change effective Nov 25 onward -> old_dep ended Nov 20 -> unaffected!
    # ongoing_dep started Nov 10 < Nov 25 -> partial valid-time overlap -> TEMPORAL_CONFLICT
    report = sim.simulate_change(auth.lineage_id, "Opaque", proposed_valid_from=utc(2026, 11, 25), proposed_valid_to=None)

    assert old_dep.lineage_id in report.unaffected_lineages
    assert len(report.impacted_memories) == 1
    node = report.impacted_memories[0]
    assert node.lineage_id == ongoing_dep.lineage_id
    assert ImpactClassification.TEMPORAL_CONFLICT in node.impact_flags


def test_14_15_16_17_classification_integrity_blast_radius_and_snapshots() -> None:
    repo = InMemoryMemoryRepository()
    temporal = TemporalEngine(repo)
    sim = DependencyImpactSimulator(repo)

    auth = _create_mem(temporal, "AuthService", "auth_mode", "RS256", {"env": ["prod"]}, criticality="HIGH")
    derived_cfg = _create_mem(temporal, "DerivedPolicy", "alg_copy", "RS256", {"env": ["prod"]})
    webhook = _create_mem(temporal, "PartnerWebhook", "verify_mode", "JWKS", {"env": ["prod"]})

    sim.add_dependency(derived_cfg.lineage_id, auth.lineage_id, RelationType.DERIVED_FROM)
    sim.add_dependency(webhook.lineage_id, auth.lineage_id, RelationType.DEPENDS_ON)

    snap = repo.save_query_snapshot(
        QuerySnapshotRecord(
            snapshot_id=uuid4(),
            question="How does PartnerWebhook verify tokens?",
            answer_summary="Uses JWKS via RS256",
            cited_lineages=[webhook.lineage_id],
            created_at=utc(2026, 11, 16),
        )
    )

    report = sim.simulate_change(auth.lineage_id, "Opaque", utc(2026, 11, 15))
    by_id = {n.lineage_id: n for n in report.impacted_memories}

    # DERIVED_FROM direct upstream value change -> INVALIDATED
    assert by_id[derived_cfg.lineage_id].predicted_integrity == IntegrityState.INVALIDATED
    assert by_id[derived_cfg.lineage_id].object_value == "RS256"  # No replacement value invented

    # DEPENDS_ON -> NEEDS_RECHECK + NEEDS_REVIEW (not automatically invalidated)
    assert by_id[webhook.lineage_id].predicted_integrity == IntegrityState.NEEDS_RECHECK
    assert ImpactClassification.NEEDS_REVIEW in by_id[webhook.lineage_id].impact_flags

    assert report.direct_count == 2
    assert report.transitive_count == 0
    assert report.risk_level == "HIGH"
    assert report.requires_confirmation is True
    assert report.heuristic_risk_score is not None and report.heuristic_risk_score > 0
    assert "heuristic" in report.summary.lower()
    assert report.stale_query_ids == [snap.snapshot_id]


def test_18_deterministic_output_ordering() -> None:
    repo = InMemoryMemoryRepository()
    temporal = TemporalEngine(repo)
    sim = DependencyImpactSimulator(repo)

    auth = _create_mem(temporal, "AuthService", "auth_mode", "RS256", {"env": ["prod"]})
    z_node = _create_mem(temporal, "ZetaSvc", "cfg", "v1", {"env": ["prod"]})
    a_node = _create_mem(temporal, "AlphaSvc", "cfg", "v1", {"env": ["prod"]})

    # Insert Zeta before Alpha
    sim.add_dependency(z_node.lineage_id, auth.lineage_id)
    sim.add_dependency(a_node.lineage_id, auth.lineage_id)

    r1 = sim.simulate_change(auth.lineage_id, "Opaque", utc(2026, 11, 15))
    r2 = sim.simulate_change(auth.lineage_id, "Opaque", utc(2026, 11, 15))

    assert [n.subject for n in r1.impacted_memories] == ["AlphaSvc", "ZetaSvc"]
    assert r1.model_dump() == r2.model_dump()


def test_19_20_21_read_only_guarantee_no_mutations_or_events() -> None:
    repo = InMemoryMemoryRepository()
    temporal = TemporalEngine(repo)
    sim = DependencyImpactSimulator(repo)

    auth = _create_mem(temporal, "AuthService", "auth_mode", "RS256", {"env": ["prod"]}, criticality="HIGH")
    derived = _create_mem(temporal, "DerivedPolicy", "alg_copy", "RS256", {"env": ["prod"]})
    webhook = _create_mem(temporal, "PartnerWebhook", "verify_mode", "JWKS", {"env": ["prod"]})

    sim.add_dependency(derived.lineage_id, auth.lineage_id, RelationType.DERIVED_FROM)
    sim.add_dependency(webhook.lineage_id, auth.lineage_id, RelationType.DEPENDS_ON)
    snap = repo.save_query_snapshot(
        QuerySnapshotRecord(
            snapshot_id=uuid4(),
            question="Auth mode?",
            answer_summary="RS256",
            cited_lineages=[auth.lineage_id],
            created_at=utc(2026, 11, 16),
        )
    )

    before_memories = [m.model_dump() for m in repo.list_all_memories()]
    before_edges = [e.model_dump() for e in repo.list_edges(active_only=False)]
    before_events = [e.model_dump() for e in repo.list_events()]
    before_snapshots = [s.model_dump() for s in repo.list_query_snapshots()]

    report = sim.simulate_change(auth.lineage_id, "Opaque", utc(2026, 11, 28))
    assert len(report.impacted_memories) == 2

    # Repository state must be byte-for-byte identical after simulation
    assert [m.model_dump() for m in repo.list_all_memories()] == before_memories
    assert [e.model_dump() for e in repo.list_edges(active_only=False)] == before_edges
    assert [e.model_dump() for e in repo.list_events()] == before_events
    assert [s.model_dump() for s in repo.list_query_snapshots()] == before_snapshots
    assert repo.get_memory(derived.memory_id).integrity_state == IntegrityState.VALID  # type: ignore[union-attr]
    assert repo.get_memory(webhook.memory_id).integrity_state == IntegrityState.VALID  # type: ignore[union-attr]
    assert repo.list_query_snapshots()[0].snapshot_id == snap.snapshot_id
    assert repo.list_query_snapshots()[0].integrity_state == "VALID"


def test_22_novapay_dependency_blast_radius_scenario() -> None:
    repo = InMemoryMemoryRepository()
    temporal = TemporalEngine(repo)
    sim = DependencyImpactSimulator(repo)

    auth = _create_mem(
        temporal, "AuthService", "auth_mode", "RS256", {"env": ["prod"]}, criticality="HIGH"
    )
    partner_webhook = _create_mem(
        temporal, "PartnerWebhook", "verify_mode", "JWKS_RS256", {"env": ["prod"]}
    )
    mobile_gateway = _create_mem(
        temporal, "MobileGateway", "auth_mode", "JWT_RS256", {"env": ["prod"]}
    )
    reporting_service = _create_mem(
        temporal, "ReportingService", "token_check", "MobileGateway_Token", {"env": ["prod"]}
    )
    staging_probe = _create_mem(
        temporal, "StagingProbe", "verify_mode", "MockToken", {"env": ["staging"]}
    )

    sim.add_dependency(partner_webhook.lineage_id, auth.lineage_id, RelationType.DEPENDS_ON)
    sim.add_dependency(mobile_gateway.lineage_id, auth.lineage_id, RelationType.DEPENDS_ON)
    sim.add_dependency(reporting_service.lineage_id, mobile_gateway.lineage_id, RelationType.DEPENDS_ON)
    sim.add_dependency(staging_probe.lineage_id, auth.lineage_id, RelationType.DEPENDS_ON)

    # Production-only change to Opaque tokens effective Nov 28
    report = sim.simulate_change(
        target_lineage_id=auth.lineage_id,
        proposed_object_value="Opaque",
        proposed_valid_from=utc(2026, 11, 28),
        proposed_context={"env": ["prod"]},
        proposed_scope_mode=ScopeMode.EXPLICIT,
    )

    assert report.direct_count == 2
    assert report.transitive_count == 1
    assert report.cycle_detected is False
    assert staging_probe.lineage_id in report.unaffected_lineages

    by_subj = {n.subject: n for n in report.impacted_memories}
    assert set(by_subj.keys()) == {"MobileGateway", "PartnerWebhook", "ReportingService"}

    assert by_subj["PartnerWebhook"].impact_type == ImpactClassification.DIRECT
    assert by_subj["PartnerWebhook"].predicted_integrity == IntegrityState.NEEDS_RECHECK
    assert ImpactClassification.NEEDS_REVIEW in by_subj["PartnerWebhook"].impact_flags

    assert by_subj["MobileGateway"].impact_type == ImpactClassification.DIRECT
    assert by_subj["MobileGateway"].predicted_integrity == IntegrityState.NEEDS_RECHECK

    assert by_subj["ReportingService"].impact_type == ImpactClassification.TRANSITIVE
    assert by_subj["ReportingService"].hop_distance == 2
    assert by_subj["ReportingService"].predicted_integrity == IntegrityState.NEEDS_RECHECK
    assert "revalidation" in by_subj["ReportingService"].reason.lower()

