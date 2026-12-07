"""Central dependency container for MemoraX FastAPI application.

Holds shared repository and deterministic service instances in app state so
requests operate consistently on the same memory store without re-creating
a repository per request.
"""

from dataclasses import dataclass
from typing import Optional

from fastapi import Header, HTTPException, Request

from app.config import get_settings
from app.models.schemas import SourceConfig
from app.repositories import InMemoryMemoryRepository, MemoryRepository, PostgresMemoryRepository
from app.services.auth import (
    AuthConfigurationError,
    AuthInvalidTokenError,
    AuthUser,
    verify_session_token,
)
from app.services.event_ledger import EventLedger
from app.services.extractor import ClaimExtractor, GeminiClaimExtractor
from app.services.impact_simulator import DependencyImpactSimulator
from app.services.quarantine_service import QuarantineService
from app.services.retrieval_service import RetrievalService
from app.services.temporal_engine import TemporalEngine
from app.services.triage_kernel import TriageKernel


def default_sources() -> list[SourceConfig]:
    """Configurable illustrative source priors initialized for the in-memory runtime."""
    return [
        SourceConfig(name="official_rfc", source_type="architecture_spec", reliability_prior=0.92),
        SourceConfig(name="security_audit", source_type="signed_audit", reliability_prior=0.95),
        SourceConfig(name="telemetry_log", source_type="system_telemetry", reliability_prior=0.90),
        SourceConfig(name="senior_engineer", source_type="human_expert", reliability_prior=0.84),
        SourceConfig(name="oncall_alert", source_type="monitoring_bot", reliability_prior=0.78),
        SourceConfig(name="chat_slack", source_type="informal_chat", reliability_prior=0.35),
    ]


@dataclass
class MemoraXContainer:
    """Shared service container bound to FastAPI app.state."""

    repo: MemoryRepository
    temporal: TemporalEngine
    simulator: DependencyImpactSimulator
    ledger: EventLedger
    kernel: TriageKernel
    quarantine: QuarantineService
    extractor: ClaimExtractor
    retrieval: Optional[RetrievalService] = None


def build_container(
    repo: Optional[MemoryRepository] = None,
    extractor: Optional[ClaimExtractor] = None,
) -> MemoraXContainer:
    """Construct a wired MemoraXContainer over the configured repository backend."""
    if repo is not None:
        repository: MemoryRepository = repo
    else:
        settings = get_settings()
        if settings.repository_backend == "postgres":
            repository = PostgresMemoryRepository(database_url=settings.database_url)
        else:
            repository = InMemoryMemoryRepository(initial_sources=default_sources())

    temporal = TemporalEngine(repository)
    simulator = DependencyImpactSimulator(repository)
    ledger = EventLedger(repository)
    kernel = TriageKernel(repository, temporal=temporal, simulator=simulator, ledger=ledger)
    quarantine = QuarantineService(repository, kernel=kernel, ledger=ledger)
    claim_extractor: ClaimExtractor = extractor or GeminiClaimExtractor()
    retrieval = RetrievalService(repository)
    return MemoraXContainer(
        repo=repository,
        temporal=temporal,
        simulator=simulator,
        ledger=ledger,
        kernel=kernel,
        quarantine=quarantine,
        extractor=claim_extractor,
        retrieval=retrieval,
    )


def get_container(request: Request) -> MemoraXContainer:
    """Return a request-scoped snapshot of the app-scoped MemoraXContainer."""
    cached = getattr(request.state, "_memorax_container", None)
    if isinstance(cached, MemoraXContainer):
        return cached
    container = request.app.state.container
    request.state._memorax_container = container
    return container


def get_repository(request: Request) -> MemoryRepository:
    return get_container(request).repo


def get_triage_kernel(request: Request) -> TriageKernel:
    return get_container(request).kernel


def get_temporal_engine(request: Request) -> TemporalEngine:
    return get_container(request).temporal


def get_impact_simulator(request: Request) -> DependencyImpactSimulator:
    return get_container(request).simulator


def get_event_ledger(request: Request) -> EventLedger:
    return get_container(request).ledger


def get_quarantine_service(request: Request) -> QuarantineService:
    return get_container(request).quarantine


def get_claim_extractor(request: Request) -> ClaimExtractor:
    return get_container(request).extractor


def get_retrieval_service(request: Request) -> RetrievalService:
    container = get_container(request)
    return container.retrieval or RetrievalService(container.repo)


def require_authenticated_user(
    request: Request,
    authorization: Optional[str] = Header(default=None),
) -> Optional[AuthUser]:
    """Enforce signed Bearer session tokens when Google auth is enabled."""
    if not getattr(request.app.state, "google_auth_enabled", False):
        return None

    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Please sign in with Google.",
        )

    token = authorization[7:].strip()
    secret_key = getattr(request.app.state, "auth_secret_key", None)
    if secret_key is None:
        secret_key = get_settings().auth_secret_key

    try:
        return verify_session_token(token=token, secret_key=secret_key)
    except AuthConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except AuthInvalidTokenError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from None

