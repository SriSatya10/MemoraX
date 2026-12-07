"""Context-aware retrieval route for MemoraX."""

from fastapi import APIRouter, Depends

from app.api.dependencies import get_retrieval_service
from app.models.schemas import RetrieveRequest, RetrieveResponse
from app.services.retrieval_service import RetrievalService


router = APIRouter(tags=["retrieval"])


@router.post("/retrieve", response_model=RetrieveResponse)
def retrieve_memories(
    request: RetrieveRequest,
    retrieval: RetrievalService = Depends(get_retrieval_service),
) -> RetrieveResponse:
    """Retrieve ranked current answers, optional history, and unresolved conflicts."""
    return retrieval.retrieve(request)
