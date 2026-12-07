"""Tests for subject and predicate canonicalization across triage, extraction, dependencies, and queries."""

from datetime import datetime, timezone
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api.dependencies import default_sources
from app.main import create_app
from app.models.schemas import (
    ClaimExtractionRequest,
    DependencyRef,
    EvidenceInput,
    EvidenceType,
    ExtractedClaim,
    IngestClaimRequest,
    IngestionDecision,
    MemoryStatus,
    ScopeMode,
)
from app.repositories import InMemoryMemoryRepository
from app.services.canonicalizer import canonicalize_predicate, canonicalize_subject
from app.services.extractor import GeminiClaimExtractor
from app.services.triage_kernel import TriageKernel


def _utc(day: int) -> datetime:
    return datetime(2026, 12, day, 0, 0, tzinfo=timezone.utc)


def test_pure_canonicalization_functions() -> None:
    assert canonicalize_subject("Server A") == "server_a"
    assert canonicalize_subject("  srv-a  ") == "server_a"
    assert canonicalize_subject("server_a") == "server_a"
    assert canonicalize_subject("Billing-Service") == "billing_service"
    assert canonicalize_subject("  Custom__Node-1 ") == "custom_node_1"

    assert canonicalize_predicate("python_version") == "runtime"
    assert canonicalize_predicate("Python-Runtime") == "runtime"
    assert canonicalize_predicate("runtime") == "runtime"
    assert canonicalize_predicate("signing_alg") == "auth_mode"
    assert canonicalize_predicate("  Custom-Attr ") == "custom_attr"


def test_alias_variants_produce_update_and_preserve_raw_strings() -> None:
    repo = InMemoryMemoryRepository(initial_sources=default_sources())
    kernel = TriageKernel(repo)

    c1 = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="Server A",
                predicate="python_version",
                object_value="3.10",
                raw_statement="Server A uses Python 3.10.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(1),
            ),
            evidence=EvidenceInput(
                source_name="senior_engineer",
                origin_ref="eng-alias-1",
                evidence_type=EvidenceType.DIRECT_ASSERTION,
                raw_text="Server A uses Python 3.10",
            ),
            observed_at=_utc(1),
            dry_run=False,
        )
    )
    assert c1.decision == IngestionDecision.CREATE
    assert c1.explanation.raw_subject == "Server A"
    assert c1.explanation.canonical_subject == "server_a"
    assert c1.explanation.raw_predicate == "python_version"
    assert c1.explanation.canonical_predicate == "runtime"

    # Incoming variant uses "srv-a" / "runtime" -> MUST match same lineage and produce UPDATE
    c2 = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="srv-a",
                predicate="runtime",
                object_value="3.12",
                raw_statement="srv-a migrated runtime to 3.12.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(2),
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                origin_ref="tel-alias-2",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="srv-a runtime=3.12",
            ),
            observed_at=_utc(2),
            dry_run=False,
        )
    )
    assert c2.decision == IngestionDecision.UPDATE
    assert c2.lineage_id == c1.lineage_id
    assert c2.explanation.raw_subject == "srv-a"
    assert c2.explanation.canonical_subject == "server_a"
    assert c2.explanation.raw_predicate == "runtime"
    assert c2.explanation.canonical_predicate == "runtime"

    # Stored slice preserves original raw_statement and evidence preserves original raw_text
    stored = repo.get_memory(c2.memory_id)
    assert stored is not None
    assert stored.raw_statement == "srv-a migrated runtime to 3.12."
    ev_list = repo.list_evidence_for_lineage(c1.lineage_id)
    assert {e.raw_text for e in ev_list} == {"Server A uses Python 3.10", "srv-a runtime=3.12"}

    # Dependency wiring via aliases links to server_a / runtime
    dep_res = kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="Billing Service",
                predicate="dependencies",
                object_value="python-runtime",
                raw_statement="Billing Service depends on srv-a python_version.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(2),
                depends_on=[DependencyRef(subject="Server A", predicate="python_version")],
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-dep-1",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="billing depends on Server A python_version",
            ),
            observed_at=_utc(2),
            dry_run=False,
        )
    )
    assert dep_res.decision == IngestionDecision.CREATE
    edges = repo.get_outgoing_edges(dep_res.lineage_id, active_only=True)
    assert len(edges) == 1
    assert edges[0].to_lineage_id == c1.lineage_id

    # Query API resolves aliases
    client = TestClient(create_app(repo=repo))
    listed = client.get(
        "/memories",
        params={"subject": "Server A", "predicate": "python_version", "status": "ACTIVE", "open_tx_only": True},
    )
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["object_value"] == "3.12"

    temporal = client.post(
        "/memories/query-temporal",
        json={
            "subject": "srv-a",
            "predicate": "python_version",
            "world_time": _utc(3).isoformat(),
            "knowledge_time": _utc(3).isoformat(),
        },
    )
    assert temporal.status_code == 200
    assert temporal.json()["memories"][0]["object_value"] == "3.12"


def test_extractor_feeds_through_canonicalizer() -> None:
    payload = {
        "candidates": [
            {
                "subject": "Server A",
                "predicate": "python_version",
                "object_value": "3.12",
                "raw_statement": "Server A uses Python 3.12.",
                "context_dimensions": [{"key": "env", "values": ["prod"]}],
                "scope_mode": "EXPLICIT",
                "valid_from": None,
                "valid_to": None,
                "criticality": "NORMAL",
                "depends_on": [
                    {"subject": "Billing Service", "predicate": "signing_alg", "relation_type": "DEPENDS_ON"}
                ],
                "source_attribution": "telemetry_log",
                "evidence_span": "Server A uses Python 3.12",
                "extraction_confidence": 0.94,
                "uncertainty_notes": [],
                "ambiguity_warnings": [],
            }
        ],
        "warnings": [],
    }
    fake_client = SimpleNamespace(
        models=SimpleNamespace(generate_content=lambda **kw: SimpleNamespace(text=json.dumps(payload)))
    )
    ext = GeminiClaimExtractor(
        api_key="dummy-key",
        model="gemini-3.5-flash-lite",
        client_factory=lambda _: fake_client,
    )
    res = ext.extract(ClaimExtractionRequest(raw_text="Server A uses Python 3.12."))
    claim = res.candidates[0].claim
    assert claim.subject == "server_a"
    assert claim.predicate == "runtime"
    assert claim.depends_on[0].subject == "billing_service"
    assert claim.depends_on[0].predicate == "auth_mode"
