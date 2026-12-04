"""Health check route."""

from fastapi import APIRouter, Depends

from app.api.dependencies import MemoraXContainer, get_container
from app.repositories import InMemoryMemoryRepository, PostgresMemoryRepository


router = APIRouter(tags=["health"])


@router.get("/health")
def health_check(container: MemoraXContainer = Depends(get_container)) -> dict:
    """Report application readiness, active persistence mode, and store counts."""
    if isinstance(container.repo, PostgresMemoryRepository):
        persistence_mode = "postgres"
    elif isinstance(container.repo, InMemoryMemoryRepository):
        persistence_mode = "in_memory"
    else:
        persistence_mode = type(container.repo).__name__

    return {
        "status": "ok",
        "persistence_mode": persistence_mode,
        "memories_count": len(container.repo.list_all_memories()),
        "events_count": len(container.ledger.list_events()),
        "sources_count": len(container.repo.list_sources()),
    }
