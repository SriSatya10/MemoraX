"""FastAPI entrypoint for the MemoraX memory governance engine."""

import threading
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.dependencies import build_container
from app.api.routes import claims, demo, events, health, memories, quarantine
from app.config import get_settings
from app.repositories.base import MemoryRepository, RepositoryError
from app.services.event_ledger import EventLedgerError
from app.services.extractor import (
    ClaimExtractor,
    ExtractionConfigurationError,
    ExtractionError,
    ExtractionMalformedOutputError,
    ExtractionRateLimitError,
    ExtractionTimeoutError,
)
from app.services.impact_simulator import CycleDetectedError, ImpactSimulatorError
from app.services.quarantine_service import (
    QuarantineAlreadyReviewedError,
    QuarantineError,
    QuarantineNotFoundError,
)
from app.services.temporal_engine import TemporalConflictError, TemporalValidationError
from app.services.triage_kernel import TriageError, UnknownSourceError


def create_app(
    repo: Optional[MemoryRepository] = None,
    extractor: Optional[ClaimExtractor] = None,
    demo_mode: Optional[bool] = None,
) -> FastAPI:
    """Create and configure a FastAPI application backed by MemoraX services."""
    application = FastAPI(
        title="MemoraX Governance API",
        version="0.1.0",
        description="Auditable bitemporal memory evolution, impact simulation, and governance API.",
    )

    application.state.container = build_container(repo=repo, extractor=extractor)
    application.state.demo_mode_enabled = (
        demo_mode if demo_mode is not None else get_settings().demo_mode_enabled
    )
    application.state.demo_lock = threading.Lock()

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

    @application.exception_handler(ExtractionConfigurationError)
    async def handle_extraction_config(_: Request, exc: ExtractionConfigurationError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @application.exception_handler(ExtractionTimeoutError)
    async def handle_extraction_timeout(_: Request, exc: ExtractionTimeoutError) -> JSONResponse:
        return JSONResponse(status_code=504, content={"detail": str(exc)})

    @application.exception_handler(ExtractionRateLimitError)
    async def handle_extraction_rate_limit(_: Request, exc: ExtractionRateLimitError) -> JSONResponse:
        return JSONResponse(status_code=429, content={"detail": str(exc)})

    @application.exception_handler(ExtractionMalformedOutputError)
    @application.exception_handler(ExtractionError)
    async def handle_extraction_error(_: Request, exc: ExtractionError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    application.include_router(health.router)
    application.include_router(claims.router)
    application.include_router(memories.router)
    application.include_router(events.router)
    application.include_router(quarantine.router)
    application.include_router(demo.router)

    return application


app = create_app()

