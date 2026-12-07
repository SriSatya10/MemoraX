"""Guarded demonstration seed and reset routes (strictly in-memory only)."""

import logging
import threading
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Body, HTTPException, Request
from pydantic import BaseModel

from app.api.dependencies import MemoraXContainer, build_container, default_sources
from app.config import get_settings
from app.repositories import InMemoryMemoryRepository, PostgresMemoryRepository
from app.scenarios import (
    NovaPayScenarioError,
    PythonDemoStepResult,
    PythonRetrievalSnapshot,
    run_novapay_scenario,
    run_server_python_scenario,
)
from app.models.schemas import KnowledgeLagDiff


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/demo", tags=["demo"])


class DemoSeedRequest(BaseModel):
    """Request payload for seeding the deterministic NovaPay demonstration scenario."""

    max_step: Literal[5, 6] = 6


class DemoSeedResponse(BaseModel):
    """Summary returned after atomically publishing a seeded NovaPay container."""

    seeded: bool = True
    scenario: Literal["novapay"] = "novapay"
    completed_through_step: Literal[5, 6]
    steps_executed: int
    memories_count: int
    events_count: int
    sources_count: int
    auth_lineage_id: UUID
    erroneous_event_id: UUID
    erroneous_memory_id: UUID
    quarantined_count: int
    rollback_executed: bool


class PythonDemoSeedResponse(BaseModel):
    """Complete 10-step Server A / Python demo payload returned after seeding."""

    seeded: bool = True
    scenario: Literal["python"] = "python"
    memories_count: int
    events_count: int
    sources_count: int
    quarantined_count: int
    runtime_lineage_id: UUID
    billing_lineage_id: UUID
    steps: list[PythonDemoStepResult]
    knowledge_lag: list[KnowledgeLagDiff]
    retrieval_snapshots: list[PythonRetrievalSnapshot]


class DemoResetResponse(BaseModel):
    """Summary returned after resetting the in-memory workspace cleanly."""

    reset: bool = True
    persistence_mode: Literal["in_memory"] = "in_memory"
    memories_count: int = 0
    events_count: int = 0
    sources_count: int


def _require_demo_mode(request: Request) -> None:
    if not getattr(request.app.state, "demo_mode_enabled", False):
        raise HTTPException(
            status_code=403,
            detail="Demo endpoints are disabled. Enable DEMO_MODE_ENABLED=true for local in-memory demos.",
        )


def _get_demo_lock(request: Request) -> threading.Lock:
    lock = getattr(request.app.state, "demo_lock", None)
    if lock is None:
        lock = threading.Lock()
        request.app.state.demo_lock = lock
    return lock


def _ensure_safe_in_memory_backend(container: MemoraXContainer) -> None:
    settings = get_settings()
    if settings.repository_backend == "postgres" or isinstance(
        container.repo, PostgresMemoryRepository
    ):
        raise HTTPException(
            status_code=409,
            detail="Demo seed and reset are forbidden when PostgreSQL persistence is active.",
        )
    if not isinstance(container.repo, InMemoryMemoryRepository):
        raise HTTPException(
            status_code=409,
            detail="Demo seed and reset require an active InMemoryMemoryRepository.",
        )


@router.post("/novapay/seed", response_model=DemoSeedResponse)
def seed_novapay_demo(
    request: Request,
    payload: DemoSeedRequest = Body(default_factory=DemoSeedRequest),
) -> DemoSeedResponse:
    """Seed a fresh in-memory container with NovaPay and swap app state on success."""
    _require_demo_mode(request)

    with _get_demo_lock(request):
        current: MemoraXContainer = request.app.state.container
        _ensure_safe_in_memory_backend(current)

        candidate_repo = InMemoryMemoryRepository(initial_sources=default_sources())
        try:
            result, _, _, _, ledger = run_novapay_scenario(
                repo=candidate_repo,
                max_step=payload.max_step,
            )
            new_container = build_container(
                repo=candidate_repo,
                extractor=current.extractor,
            )
        except NovaPayScenarioError as exc:
            logger.exception("NovaPay demo seeding failed at stage '%s'", exc.stage)
            raise HTTPException(
                status_code=500,
                detail=f"NovaPay scenario seeding failed at stage '{exc.stage}'. Active state was preserved.",
            ) from None
        except Exception:
            logger.exception("Unexpected failure while building NovaPay demo container")
            raise HTTPException(
                status_code=500,
                detail="Demo seeding failed due to an internal error. Active state was preserved.",
            ) from None

        if payload.max_step == 5:
            if result.completed_through_step != 5 or result.rollback_committed is not None:
                logger.error("Stage 5 seed result validation failed: %s", result.completed_through_step)
                raise HTTPException(
                    status_code=500,
                    detail="NovaPay stage 5 seed validation failed. Active state was preserved.",
                )
            rollback_executed = False
        else:
            if (
                result.completed_through_step != 6
                or result.rollback_committed is None
                or not result.rollback_committed.success
                or result.rollback_committed.compensating_event_id is None
            ):
                logger.error("Stage 6 seed result validation failed: rollback missing or uncommitted")
                raise HTTPException(
                    status_code=500,
                    detail="NovaPay stage 6 seed validation failed. Active state was preserved.",
                )
            rollback_executed = True

        # Atomic swap only after complete candidate validation & scenario success
        request.app.state.container = new_container

        return DemoSeedResponse(
            seeded=True,
            scenario="novapay",
            completed_through_step=result.completed_through_step,
            steps_executed=len(result.steps),
            memories_count=len(candidate_repo.list_all_memories()),
            events_count=len(ledger.list_events()),
            sources_count=len(candidate_repo.list_sources()),
            auth_lineage_id=result.auth_lineage_id,
            erroneous_event_id=result.erroneous_event_id,
            erroneous_memory_id=result.erroneous_memory_id,
            quarantined_count=len(candidate_repo.list_quarantined_with_evidence()),
            rollback_executed=rollback_executed,
        )


@router.post("/python/seed", response_model=PythonDemoSeedResponse)
def seed_python_demo(request: Request) -> PythonDemoSeedResponse:
    """Seed a fresh in-memory container with the 10-step Server A Python scenario."""
    _require_demo_mode(request)

    with _get_demo_lock(request):
        current: MemoraXContainer = request.app.state.container
        _ensure_safe_in_memory_backend(current)

        candidate_repo = InMemoryMemoryRepository(initial_sources=default_sources())
        try:
            result, _, _, _, ledger, _ = run_server_python_scenario(repo=candidate_repo)
            new_container = build_container(
                repo=candidate_repo,
                extractor=current.extractor,
            )
        except Exception:
            logger.exception("Unexpected failure while building Server A Python demo container")
            raise HTTPException(
                status_code=500,
                detail="Python demo seeding failed due to an internal error. Active state was preserved.",
            ) from None

        request.app.state.container = new_container

        return PythonDemoSeedResponse(
            seeded=True,
            scenario="python",
            memories_count=len(candidate_repo.list_all_memories()),
            events_count=len(ledger.list_events()),
            sources_count=len(candidate_repo.list_sources()),
            quarantined_count=len(candidate_repo.list_quarantined_with_evidence()),
            runtime_lineage_id=result.runtime_lineage_id,
            billing_lineage_id=result.billing_lineage_id,
            steps=result.steps,
            knowledge_lag=result.knowledge_lag,
            retrieval_snapshots=result.retrieval_snapshots,
        )


@router.post("/reset", response_model=DemoResetResponse)
def reset_demo_workspace(request: Request) -> DemoResetResponse:
    """Replace the active in-memory workspace with a clean empty repository."""
    _require_demo_mode(request)

    with _get_demo_lock(request):
        current: MemoraXContainer = request.app.state.container
        _ensure_safe_in_memory_backend(current)

        try:
            fresh_repo = InMemoryMemoryRepository(initial_sources=default_sources())
            new_container = build_container(
                repo=fresh_repo,
                extractor=current.extractor,
            )
        except Exception:
            logger.exception("Unexpected failure while resetting demo container")
            raise HTTPException(
                status_code=500,
                detail="Demo reset failed due to an internal error. Active state was preserved.",
            ) from None

        request.app.state.container = new_container

        return DemoResetResponse(
            reset=True,
            persistence_mode="in_memory",
            memories_count=0,
            events_count=0,
            sources_count=len(fresh_repo.list_sources()),
        )
