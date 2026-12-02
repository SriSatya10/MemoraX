"""Quarantine inspection and operator review routes."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.dependencies import get_quarantine_service
from app.models.schemas import QuarantineReviewRequest, QuarantineReviewResponse
from app.services.quarantine_service import QuarantineService


router = APIRouter(prefix="/quarantine", tags=["quarantine"])


@router.get("")
def list_quarantined_claims(
    service: QuarantineService = Depends(get_quarantine_service),
) -> list[dict]:
    """List all quarantined claims, their preserved evidence, and review status."""
    return service.list_quarantined()


@router.post("/{evidence_id}/review", response_model=QuarantineReviewResponse)
def review_quarantined_evidence(
    evidence_id: UUID,
    request: QuarantineReviewRequest,
    service: QuarantineService = Depends(get_quarantine_service),
) -> QuarantineReviewResponse:
    """Execute an auditable PROMOTE or DISMISS review for a quarantined claim."""
    return service.review_evidence(evidence_id=evidence_id, req=request)

