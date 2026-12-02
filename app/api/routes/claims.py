"""Claim extraction, ingestion, and read-only simulation routes."""

from fastapi import APIRouter, Depends

from app.api.dependencies import get_claim_extractor, get_triage_kernel
from app.models.schemas import (
    ClaimExtractionRequest,
    ClaimExtractionResponse,
    IngestClaimRequest,
    IngestResponse,
)
from app.services.extractor import ClaimExtractor
from app.services.triage_kernel import TriageKernel


router = APIRouter(prefix="/claims", tags=["claims"])


@router.post("/extract", response_model=ClaimExtractionResponse)
def extract_claims(
    request: ClaimExtractionRequest,
    extractor: ClaimExtractor = Depends(get_claim_extractor),
) -> ClaimExtractionResponse:
    """Extract validated structured claim candidates without committing to memory."""
    return extractor.extract(request)


@router.post("/ingest", response_model=IngestResponse)
def ingest_claim(
    request: IngestClaimRequest,
    kernel: TriageKernel = Depends(get_triage_kernel),
) -> IngestResponse:
    """Evaluate a claim via the four-way triage engine and commit if approved."""
    return kernel.ingest(request)


@router.post("/simulate", response_model=IngestResponse)
def simulate_claim(
    request: IngestClaimRequest,
    kernel: TriageKernel = Depends(get_triage_kernel),
) -> IngestResponse:
    """Run a guaranteed read-only dry-run triage and impact simulation."""
    dry_request = request.model_copy(update={"dry_run": True})
    return kernel.ingest(dry_request)

