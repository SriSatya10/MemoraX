"""FastAPI entrypoint for the MemoraX memory governance engine."""

from typing import Optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.dependencies import build_container
from app.api.routes import claims, events, health, memories, quarantine
from app.repositories.base import MemoryRepository, RepositoryError
from app.services.event_ledger import EventLedgerError
from app.services.impact_simulator import CycleDetectedError, ImpactSimulatorError
from app.services.quarantine_service import (
    QuarantineAlreadyReviewedError,
    QuarantineError,
    QuarantineNotFoundError,
)
from app.services.temporal_engine import TemporalConflictError, TemporalValidationError
from app.services.triage_kernel import TriageError, UnknownSourceError


def create_app(repo: Optional[MemoryRepository] = None) -> FastAPI:
    """Create and configure a FastAPI application backed by MemoraX services."""
    application = FastAPI(
        title="MemoraX Governance API",
        version="0.1.0",
        description="Auditable bitemporal memory evolution, impact simulation, and governance API.",
    )

    application.state.container = build_container(repo=repo)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(UnknownSourceError)
    @application.exception_handler(TriageError)
    async def handle_triage_error(_: Request, exc: TriageError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @application.exception_handler(TemporalValidationError)
    async def handle_temporal_validation(_: Request, exc: TemporalValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @application.exception_handler(TemporalConflictError)
    @application.exception_handler(CycleDetectedError)
    @application.exception_handler(EventLedgerError)
    @application.exception_handler(RepositoryError)
    async def handle_conflict_error(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @application.exception_handler(ImpactSimulatorError)
    async def handle_simulator_error(_: Request, exc: ImpactSimulatorError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @application.exception_handler(QuarantineNotFoundError)
    async def handle_quarantine_not_found(_: Request, exc: QuarantineNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @application.exception_handler(QuarantineAlreadyReviewedError)
    async def handle_quarantine_conflict(_: Request, exc: QuarantineAlreadyReviewedError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @application.exception_handler(QuarantineError)
    async def handle_quarantine_error(_: Request, exc: QuarantineError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    application.include_router(health.router)
    application.include_router(claims.router)
    application.include_router(memories.router)
    application.include_router(events.router)
    application.include_router(quarantine.router)

    return application


app = create_app()

