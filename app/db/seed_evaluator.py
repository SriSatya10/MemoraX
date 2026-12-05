"""Guarded, idempotent CLI seeder for populating an empty PostgreSQL evaluator database.

Usage:
    EVALUATOR_SEED_ALLOWED=true python -m app.db.seed_evaluator
"""

import sys
from typing import Any, Callable, Literal, Optional

from pydantic import BaseModel

from app.config import Settings, get_settings
from app.db.session import close_pool, redact_database_url
from app.models.schemas import MemoryRecord
from app.repositories import MemoryRepository, PostgresMemoryRepository
from app.scenarios import run_novapay_scenario


class EvaluatorSeedError(RuntimeError):
    """Raised when evaluator seed guardrails fail or seeding cannot complete."""


class EvaluatorSeedSummary(BaseModel):
    """Concise, secret-free summary of the evaluator database seed outcome."""

    status: Literal["seeded", "skipped"]
    target: str
    completed_through_step: Optional[int] = None
    memories_count: int
    events_count: int
    evidence_count: int
    sources_count: int
    dependencies_count: int
    quarantined_count: int
    rollback_executed: bool = False
    reason: str = ""


def _count_evidence(repo: MemoryRepository, memories: list[MemoryRecord]) -> int:
    lineage_ids = {mem.lineage_id for mem in memories}
    return sum(len(repo.list_evidence_for_lineage(lid)) for lid in lineage_ids)


def _collect_counts(repo: MemoryRepository) -> dict[str, int]:
    memories = repo.list_all_memories()
    events = repo.list_events()
    return {
        "memories_count": len(memories),
        "events_count": len(events),
        "evidence_count": _count_evidence(repo, memories),
        "sources_count": len(repo.list_sources()),
        "dependencies_count": len(repo.list_edges(active_only=True)),
        "quarantined_count": len(repo.list_quarantined_with_evidence()),
    }


def _validate_seed_guards(settings: Settings) -> None:
    if not settings.evaluator_seed_allowed:
        raise EvaluatorSeedError(
            "Evaluator seed is disabled. Set EVALUATOR_SEED_ALLOWED=true to run."
        )
    if settings.app_env.strip().lower() == "production":
        raise EvaluatorSeedError(
            "Refusing to run evaluator seed when APP_ENV=production."
        )
    if settings.repository_backend != "postgres":
        raise EvaluatorSeedError(
            f"Refusing to run PostgreSQL evaluator seed when REPOSITORY_BACKEND={settings.repository_backend!r} (expected 'postgres')."
        )


def run_evaluator_seed(
    settings: Optional[Settings] = None,
    repo: Optional[MemoryRepository] = None,
    scenario_runner: Callable[..., Any] = run_novapay_scenario,
) -> EvaluatorSeedSummary:
    """Validate guardrails and atomically seed an empty PostgreSQL evaluator DB once."""
    active_settings = settings if settings is not None else get_settings()
    _validate_seed_guards(active_settings)

    safe_target = (
        redact_database_url(active_settings.database_url)
        if active_settings.database_url
        else "postgres-repo"
    )
    target_repo: MemoryRepository = (
        repo
        if repo is not None
        else PostgresMemoryRepository(database_url=active_settings.database_url)
    )

    with target_repo.transaction():
        existing_memories = target_repo.list_all_memories()
        existing_events = target_repo.list_events()
        if existing_memories or existing_events:
            counts = _collect_counts(target_repo)
            return EvaluatorSeedSummary(
                status="skipped",
                target=safe_target,
                completed_through_step=None,
                rollback_executed=False,
                reason=(
                    f"Database already contains data "
                    f"(memories={len(existing_memories)}, events={len(existing_events)}); "
                    f"skipped without modifying existing records."
                ),
                **counts,
            )

        result, _, _, _, _ = scenario_runner(repo=target_repo, max_step=6)
        if (
            result.completed_through_step != 6
            or result.rollback_committed is None
            or not result.rollback_committed.success
        ):
            raise EvaluatorSeedError(
                "NovaPay scenario did not complete cleanly through Step 6 with committed rollback."
            )

        counts = _collect_counts(target_repo)
        return EvaluatorSeedSummary(
            status="seeded",
            target=safe_target,
            completed_through_step=result.completed_through_step,
            rollback_executed=True,
            reason="NovaPay 6-stage evaluator scenario seeded atomically.",
            **counts,
        )


def main() -> int:
    """CLI entrypoint returning 0 on seeded/skipped and nonzero on failure."""
    try:
        get_settings.cache_clear()
        settings = get_settings()
        summary = run_evaluator_seed(settings=settings)
    except EvaluatorSeedError as exc:
        print(f"Evaluator seed blocked: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Evaluator seed failed ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1
    finally:
        close_pool()

    print(
        f"status={summary.status} target={summary.target} "
        f"completed_through_step={summary.completed_through_step} "
        f"rollback_executed={summary.rollback_executed}"
    )
    print(
        f"memories={summary.memories_count} events={summary.events_count} "
        f"evidence={summary.evidence_count} sources={summary.sources_count} "
        f"dependencies={summary.dependencies_count} quarantined={summary.quarantined_count}"
    )
    if summary.reason:
        print(f"note={summary.reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
