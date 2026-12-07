"""Tests for context-aware, bitemporal, explainable retrieval (POST /retrieve)."""

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.api.dependencies import default_sources
from app.main import create_app
from app.models.schemas import (
    DependencyRef,
    EvidenceInput,
    EvidenceType,
    ExtractedClaim,
    IngestClaimRequest,
    RetrieveRequest,
    ScopeMode,
)
from app.repositories import InMemoryMemoryRepository
from app.services.retrieval_service import RetrievalService
from app.services.triage_kernel import TriageKernel


def _utc(day: int, hour: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, 0, tzinfo=timezone.utc)


def _seed_retrieval_fixture() -> tuple[InMemoryMemoryRepository, TriageKernel]:
    repo = InMemoryMemoryRepository(initial_sources=default_sources())
    kernel = TriageKernel(repo)

    # Day 1: Server A uses Python 3.10 in prod
    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="Server A",
                predicate="python_version",
                object_value="3.10",
                raw_statement="Server A uses Python 3.10 in prod.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(1),
            ),
            evidence=EvidenceInput(
                source_name="senior_engineer",
                origin_ref="eng-1",
                evidence_type=EvidenceType.DIRECT_ASSERTION,
                raw_text="Server A uses Python 3.10 in prod",
            ),
            observed_at=_utc(1),
            dry_run=False,
        )
    )

    # Day 2: Dependency billing_service -> server_a runtime
    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="billing_service",
                predicate="runtime_dependency",
                object_value="server_a",
                raw_statement="Billing service requires Server A runtime.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(2),
                depends_on=[DependencyRef(subject="server_a", predicate="runtime")],
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                origin_ref="rfc-bill-1",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="billing depends on server_a runtime",
            ),
            observed_at=_utc(2),
            dry_run=False,
        )
    )

    # Day 3: Staging coexists with 3.11
    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="srv-a",
                predicate="runtime",
                object_value="3.11",
                raw_statement="Staging Server A runs Python 3.11.",
                context={"env": ["staging"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(3),
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                origin_ref="tel-stg-1",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="staging runtime=3.11",
            ),
            observed_at=_utc(3),
            dry_run=False,
        )
    )

    # Day 4: Prod migrated to 3.12 (UPDATE, 3.10 becomes superseded)
    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="Server A",
                predicate="runtime",
                object_value="3.12",
                raw_statement="Production Server A migrated to Python 3.12.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(4),
            ),
            evidence=EvidenceInput(
                source_name="telemetry_log",
                origin_ref="tel-prod-2",
                evidence_type=EvidenceType.DIRECT_LOG,
                raw_text="prod runtime=3.12",
            ),
            observed_at=_utc(4),
            dry_run=False,
            confirm_high_impact=True,
        )
    )

    # Day 5: Prod Slack rumor claiming 3.10 -> REJECT / QUARANTINED
    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.10",
                raw_statement="Rumor: Server A is still on Python 3.10 in prod.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(5),
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                origin_ref="slack-rumor-1",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="still on 3.10",
            ),
            observed_at=_utc(5),
            dry_run=False,
        )
    )

    # Day 5: Staging Slack rumor -> must NOT leak into prod retrieval
    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="server_a",
                predicate="runtime",
                object_value="3.9",
                raw_statement="Staging rumor: 3.9",
                context={"env": ["staging"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(5),
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                origin_ref="slack-stg-rumor",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="staging 3.9",
            ),
            observed_at=_utc(5),
            dry_run=False,
        )
    )

    return repo, kernel


def test_retrieve_current_vs_as_of_context_isolation_history_and_conflicts() -> None:
    repo, _ = _seed_retrieval_fixture()
    client = TestClient(create_app(repo=repo))

    # 1. Current prod query: returns 3.12 only (not staging 3.11), no historical when include_historical=False,
    #    and surfaces only prod conflict (3.10) — NOT staging rumor (3.9)
    prod_now = client.post(
        "/retrieve",
        json={
            "subject": "srv-a",
            "predicate": "python_version",
            "context": {"env": ["prod"]},
            "as_of": _utc(6).isoformat(),
            "knowledge_time": _utc(6).isoformat(),
            "include_historical": False,
            "include_conflicts": True,
        },
    )
    assert prod_now.status_code == 200
    body = prod_now.json()
    assert len(body["answers"]) == 1
    ans = body["answers"][0]
    assert ans["value"] == "3.12"
    assert ans["context"] == {"env": ["prod"]}
    assert ans["dependency_counts"]["dependents_count"] == 1
    assert ans["provenance"]["independent_groups_count"] >= 2
    assert "explicit context match" in ans["why_ranked"].lower()
    assert body["historical"] == []

    # Conflicts exclude disjoint staging rumor (3.9)
    assert [c["value"] for c in body["conflicts"]] == ["3.10"]
    assert body["conflicts"][0]["rejection_reason"] is not None

    # 2. include_historical=True surfaces superseded 3.10 slice with valid_to
    prod_hist = client.post(
        "/retrieve",
        json={
            "subject": "Server A",
            "predicate": "runtime",
            "context": {"env": ["prod"]},
            "as_of": _utc(6).isoformat(),
            "knowledge_time": _utc(6).isoformat(),
            "include_historical": True,
        },
    )
    assert prod_hist.status_code == 200
    hist_items = prod_hist.json()["historical"]
    assert len(hist_items) == 1
    assert hist_items[0]["value"] == "3.10"
    assert datetime.fromisoformat(hist_items[0]["valid_to"]) == _utc(4)

    # 3. Past as_of (Day 2) returns 3.10 as active answer
    past = client.post(
        "/retrieve",
        json={
            "subject": "server_a",
            "predicate": "runtime",
            "context": {"env": ["prod"]},
            "as_of": _utc(2).isoformat(),
            "knowledge_time": _utc(6).isoformat(),
        },
    )
    assert past.status_code == 200
    assert [a["value"] for a in past.json()["answers"]] == ["3.10"]

    # 4. Staging context returns 3.11 cleanly isolated from prod
    staging = client.post(
        "/retrieve",
        json={
            "subject": "server_a",
            "predicate": "runtime",
            "context": {"env": ["staging"]},
            "as_of": _utc(6).isoformat(),
            "knowledge_time": _utc(6).isoformat(),
        },
    )
    assert staging.status_code == 200
    assert [a["value"] for a in staging.json()["answers"]] == ["3.11"]
    assert [c["value"] for c in staging.json()["conflicts"]] == ["3.9"]


def test_retrieve_text_query_resolution_and_gemini_fallback() -> None:
    repo, _ = _seed_retrieval_fixture()
    service = RetrievalService(repo)

    res = service.retrieve(
        RetrieveRequest(
            query="What python version is srv-a running in staging?",
            as_of=_utc(6),
            knowledge_time=_utc(6),
        )
    )
    assert res.resolved_subject == "server_a"
    assert res.resolved_predicate == "runtime"
    assert res.resolved_context == {"env": ["staging"]}
    assert [a.value for a in res.answers] == ["3.11"]

    # Token fallback matches raw_statement without explicit subject alias
    kw_res = service.retrieve(
        RetrieveRequest(
            query="billing requires",
            as_of=_utc(6),
            knowledge_time=_utc(6),
        )
    )
    assert any(a.subject == "billing_service" for a in kw_res.answers)

    # Graceful fallback when optional parser raises
    def _failing_parser(_: str):
        raise RuntimeError("Gemini offline")

    fallback_service = RetrievalService(repo, query_parser=_failing_parser)
    fb_res = fallback_service.retrieve(
        RetrieveRequest(
            query="billing",
            as_of=_utc(6),
            knowledge_time=_utc(6),
        )
    )
    assert len(fb_res.answers) >= 1


def test_retrieve_ranking_prefers_explicit_specificity_over_wildcard_confidence() -> None:
    repo = InMemoryMemoryRepository(initial_sources=default_sources())
    kernel = TriageKernel(repo)

    # Wildcard baseline with higher confidence (security_audit * SIGNED_SPEC = 0.95)
    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="api_gateway",
                predicate="token_ttl",
                object_value="30m",
                raw_statement="Global default token TTL is 30m.",
                context={},
                scope_mode=ScopeMode.GLOBAL_WILDCARD,
                valid_from=_utc(1),
            ),
            evidence=EvidenceInput(
                source_name="security_audit",
                origin_ref="audit-wild",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="default 30m",
            ),
            observed_at=_utc(1),
            dry_run=False,
        )
    )

    # Explicit prod override with lower confidence (senior_engineer * DIRECT_ASSERTION = 0.714)
    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="api_gateway",
                predicate="token_ttl",
                object_value="10m",
                raw_statement="Prod API gateway overrides token TTL to 10m.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=_utc(2),
            ),
            evidence=EvidenceInput(
                source_name="senior_engineer",
                origin_ref="eng-prod",
                evidence_type=EvidenceType.DIRECT_ASSERTION,
                raw_text="prod 10m",
            ),
            observed_at=_utc(2),
            dry_run=False,
        )
    )

    svc = RetrievalService(repo)
    res = svc.retrieve(
        RetrieveRequest(
            subject="api_gateway",
            predicate="token_ttl",
            context={"env": ["prod"]},
            as_of=_utc(3),
            knowledge_time=_utc(3),
        )
    )
    # Explicit prod (10m) MUST outrank global wildcard (30m) despite lower confidence
    assert [a.value for a in res.answers] == ["10m", "30m"]
    assert "explicit context match" in res.answers[0].why_ranked.lower()
    assert "global wildcard fallback" in res.answers[1].why_ranked.lower()
