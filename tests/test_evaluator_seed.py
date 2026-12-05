"""Offline tests for the guarded PostgreSQL NovaPay evaluator CLI seeder."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import default_sources
from app.config import Settings
from app.db import seed_evaluator as seed_mod
from app.db.seed_evaluator import EvaluatorSeedError, run_evaluator_seed
from app.main import create_app
from app.models.schemas import (
    EventType,
    IngestionDecision,
    IntegrityState,
    MemoryEventRecord,
    MemoryRecord,
    MemoryStatus,
    ScopeMode,
)
from app.repositories import InMemoryMemoryRepository


def _eval_settings(**overrides) -> Settings:
    base = {
        "repository_backend": "postgres",
        "database_url": "postgresql://memorax_app:secret_never_print@localhost:5432/memorax",
        "app_env": "development",
        "evaluator_seed_allowed": True,
        "_env_file": None,
    }
    base.update(overrides)
    return Settings(**base)


def test_evaluator_seed_disabled_by_default() -> None:
    default_settings = Settings(_env_file=None, repository_backend="postgres")
    assert default_settings.evaluator_seed_allowed is False

    repo = InMemoryMemoryRepository(initial_sources=default_sources())
    with pytest.raises(EvaluatorSeedError, match="disabled"):
        run_evaluator_seed(settings=default_settings, repo=repo)

    assert repo.list_all_memories() == []
    assert repo.list_events() == []


def test_evaluator_seed_rejects_production_environment() -> None:
    prod_settings = _eval_settings(app_env="production")
    repo = InMemoryMemoryRepository(initial_sources=default_sources())

    with pytest.raises(EvaluatorSeedError, match="APP_ENV=production"):
        run_evaluator_seed(settings=prod_settings, repo=repo)

    assert repo.list_all_memories() == []
    assert repo.list_events() == []


def test_evaluator_seed_rejects_non_postgres_backend() -> None:
    in_mem_settings = _eval_settings(repository_backend="in_memory")
    repo = InMemoryMemoryRepository(initial_sources=default_sources())

    with pytest.raises(EvaluatorSeedError, match="REPOSITORY_BACKEND"):
        run_evaluator_seed(settings=in_mem_settings, repo=repo)

    assert repo.list_all_memories() == []
    assert repo.list_events() == []


def test_evaluator_seed_populates_empty_db_and_skips_repeat_runs() -> None:
    repo = InMemoryMemoryRepository(initial_sources=default_sources())
    settings = _eval_settings()

    first = run_evaluator_seed(settings=settings, repo=repo)
    assert first.status == "seeded"
    assert first.completed_through_step == 6
    assert first.rollback_executed is True
    assert first.memories_count > 0
    assert first.events_count > 0
    assert first.evidence_count > 0
    assert first.sources_count == 7  # 6 default sources + oncall_alert_fixture
    assert first.dependencies_count == 3
    assert first.quarantined_count == 2
    assert "secret_never_print" not in first.target
    assert repo.get_source("oncall_alert_fixture") is not None

    # Repeat invocation must safely skip without duplicating records
    second = run_evaluator_seed(settings=settings, repo=repo)
    assert second.status == "skipped"
    assert second.completed_through_step is None
    assert second.memories_count == first.memories_count
    assert second.events_count == first.events_count
    assert second.evidence_count == first.evidence_count
    assert second.sources_count == first.sources_count
    assert second.dependencies_count == first.dependencies_count
    assert second.quarantined_count == first.quarantined_count


def test_evaluator_seed_skips_when_only_events_exist() -> None:
    repo = InMemoryMemoryRepository(initial_sources=default_sources())
    repo.append_event(
        MemoryEventRecord(
            event_id=uuid4(),
            decision=IngestionDecision.CREATE,
            event_type=EventType.MEMORY_CREATED,
            primary_lineage_id=uuid4(),
            actor="existing_operator",
            reason="Pre-existing event",
            explanation={"existing": True},
            created_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
        )
    )

    summary = run_evaluator_seed(settings=_eval_settings(), repo=repo)
    assert summary.status == "skipped"
    assert summary.memories_count == 0
    assert summary.events_count == 1
    assert repo.get_source("oncall_alert_fixture") is None


def test_evaluator_seed_skips_when_memories_already_exist() -> None:
    repo = InMemoryMemoryRepository(initial_sources=default_sources())
    repo.create_memory(
        MemoryRecord(
            memory_id=uuid4(),
            lineage_id=uuid4(),
            branch_group_id=uuid4(),
            subject="ExistingSvc",
            predicate="mode",
            object_value="strict",
            raw_statement="Existing memory.",
            context_json={},
            scope_mode=ScopeMode.GLOBAL_WILDCARD,
            criticality="NORMAL",
            status=MemoryStatus.ACTIVE,
            integrity_state=IntegrityState.VALID,
            confidence=0.9,
            valid_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
            tx_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
        )
    )

    summary = run_evaluator_seed(settings=_eval_settings(), repo=repo)
    assert summary.status == "skipped"
    assert summary.memories_count == 1
    assert summary.events_count == 0


def test_evaluator_seed_rolls_back_atomically_on_failure() -> None:
    class FailingStep5Repo(InMemoryMemoryRepository):
        def create_memory(self, memory: MemoryRecord) -> MemoryRecord:
            if memory.object_value == "HS256":
                raise RuntimeError("Simulated mid-scenario DB failure")
            return super().create_memory(memory)

    repo = FailingStep5Repo(initial_sources=default_sources())

    with pytest.raises(RuntimeError, match="Simulated mid-scenario DB failure"):
        run_evaluator_seed(settings=_eval_settings(), repo=repo)

    # Outer transaction must revert all earlier steps AND fixture source registration
    assert repo.list_all_memories() == []
    assert repo.list_events() == []
    assert repo.list_edges(active_only=False) == []
    assert repo.get_source("oncall_alert_fixture") is None


def test_evaluator_seed_cli_main_exit_codes_and_no_secret_leak(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = InMemoryMemoryRepository(initial_sources=default_sources())

    monkeypatch.setattr(seed_mod, "PostgresMemoryRepository", lambda database_url=None: repo)
    monkeypatch.setattr(seed_mod, "close_pool", lambda: None)

    # Blocked when disabled
    monkeypatch.setattr(seed_mod, "get_settings", _make_settings_loader(evaluator_seed_allowed=False))
    assert seed_mod.main() == 1
    captured_disabled = capsys.readouterr()
    assert "disabled" in captured_disabled.err.lower()
    assert "secret_never_print" not in captured_disabled.err

    # Succeeds when enabled
    monkeypatch.setattr(seed_mod, "get_settings", _make_settings_loader(evaluator_seed_allowed=True))
    assert seed_mod.main() == 0
    captured_ok = capsys.readouterr()
    assert "status=seeded" in captured_ok.out
    assert "secret_never_print" not in captured_ok.out
    assert "secret_never_print" not in captured_ok.err

    # Repeat CLI call skips cleanly with exit 0
    assert seed_mod.main() == 0
    captured_skip = capsys.readouterr()
    assert "status=skipped" in captured_skip.out


def _make_settings_loader(**overrides):
    def _loader():
        return _eval_settings(**overrides)

    _loader.cache_clear = lambda: None
    return _loader


def test_existing_in_memory_demo_remains_functional(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REPOSITORY_BACKEND", "in_memory")
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        app = create_app(repo=InMemoryMemoryRepository(initial_sources=default_sources()), demo_mode=True)
        client = TestClient(app)

        seed_resp = client.post("/demo/novapay/seed", json={"max_step": 6})
        assert seed_resp.status_code == 200
        assert seed_resp.json()["rollback_executed"] is True

        reset_resp = client.post("/demo/reset")
        assert reset_resp.status_code == 200
        assert reset_resp.json()["memories_count"] == 0
    finally:
        get_settings.cache_clear()
