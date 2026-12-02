"""Health check route."""

from fastapi import APIRouter, Depends

from app.api.dependencies import MemoraXContainer, get_container


router = APIRouter(tags=["health"])


@router.get("/health")
def health_check(container: MemoraXContainer = Depends(get_container)) -> dict:
    """Report application readiness and current in-memory store counts."""
    return {
        "status": "ok",
        "persistence_mode": "in_memory",
        "memories_count": len(container.repo.list_all_memories()),
        "events_count": len(container.ledger.list_events()),
        "sources_count": len(container.repo.list_sources()),
    }

