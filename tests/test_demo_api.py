"""Offline FastAPI tests for guarded demo seed/reset API (Phase F5.2.2)."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import logging

from fastapi import Depends, Request
from fastapi.testclient import TestClient

from app.api.dependencies import (
    MemoraXContainer,
    default_sources,
    get_event_ledger,
    get_repository,
)
from app.config import Settings, get_settings
from app.main import create_app
from app.repositories import InMemoryMemoryRepository, PostgresMemoryRepository
from app.scenarios import NovaPayScenarioError
from app.services.extractor import ClaimExtractor


class _StubExtractor(ClaimExtractor):
    def extract(self, request):  # type: ignore[override]
        raise AssertionError("Extractor should not be invoked during demo seed/reset")


def test_demo_endpoints_forbidden_when_demo_mode_disabled() -> None:
    app = create_app()
    assert app.state.demo_mode_enabled is False
    client = TestClient(app)

    r_seed = client.post("/demo/novapay/seed")
    assert r_seed.status_code == 403
    assert "disabled" in r_seed.json()["detail"].lower()

    r_reset = client.post("/demo/reset")
    assert r_reset.status_code == 403
    assert client.get("/health").json()["memories_count"] == 0


def test_demo_endpoints_reject_postgres_and_unsupported_backends(monkeypatch) -> None:
    # 1. Active PostgresMemoryRepository instance -> 409 without touching DB
    pg_repo = PostgresMemoryRepository(database_url="postgresql://unused:unused@localhost:5432/unused")
    pg_app = create_app(repo=pg_repo, demo_mode=True)
    pg_client = TestClient(pg_app)

    assert pg_client.post("/demo/novapay/seed").status_code == 409
    assert pg_client.post("/demo/reset").status_code == 409
    assert pg_app.state.container.repo is pg_repo

    # 2. Settings repository_backend == "postgres" -> 409 even on an in-memory container
    monkeypatch.setattr(
        "app.api.routes.demo.get_settings",
        lambda: Settings(repository_backend="postgres", demo_mode_enabled=True),
    )
    app_with_pg_setting = create_app(demo_mode=True)
    client_pg_setting = TestClient(app_with_pg_setting)
    assert client_pg_setting.post("/demo/novapay/seed").status_code == 409
    assert client_pg_setting.post("/demo/reset").status_code == 409


def test_health_reports_actual_persistence_mode() -> None:
    in_mem_client = TestClient(create_app())
    assert in_mem_client.get("/health").json()["persistence_mode"] == "in_memory"

    class _FakeCursor:
        def execute(self, *_args, **_kwargs) -> None:
            return None

        def fetchall(self):
            return []

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    class _FakeConn:
        def cursor(self):
            return _FakeCursor()

    @contextmanager
    def _fake_conn_provider():
        yield _FakeConn()

    pg_repo = PostgresMemoryRepository(connection_provider=_fake_conn_provider)
    pg_client = TestClient(create_app(repo=pg_repo))
    health = pg_client.get("/health")
    assert health.status_code == 200
    assert health.json()["persistence_mode"] == "postgres"


def test_full_seed_reset_repeatability_and_no_stale_references() -> None:
    stub_ext = _StubExtractor()
    app = create_app(extractor=stub_ext, demo_mode=True)
    client = TestClient(app)

    # First full Step 6 seed
    r1 = client.post("/demo/novapay/seed", json={"max_step": 6})
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["seeded"] is True
    assert d1["completed_through_step"] == 6
    assert d1["rollback_executed"] is True
    assert d1["quarantined_count"] == 2
    assert d1["memories_count"] > 0
    assert d1["events_count"] > 0

    c1 = app.state.container
    assert c1.extractor is stub_ext
    assert c1.temporal._repo is c1.repo
    assert c1.simulator._repo is c1.repo
    assert c1.ledger._repo is c1.repo
    assert c1.kernel._repo is c1.repo
    assert c1.quarantine._repo is c1.repo

    # Verify bitemporal replay queries work through API routes
    q_then = client.post(
        "/memories/query-temporal",
        json={
            "subject": "AuthService",
            "predicate": "auth_mode",
            "world_time": "2026-11-30T12:00:00Z",
            "knowledge_time": "2026-11-30T12:00:00Z",
        },
    ).json()
    assert [m["object_value"] for m in q_then["memories"]] == ["RS256"]

    q_restored = client.post(
        "/memories/query-temporal",
        json={
            "subject": "AuthService",
            "predicate": "auth_mode",
            "world_time": "2026-12-03T12:00:00Z",
            "knowledge_time": "2026-12-04T12:00:00Z",
        },
    ).json()
    assert [m["object_value"] for m in q_restored["memories"]] == ["opaque"]

    # Reset cleanly restores fresh empty workspace with default_sources()
    r_reset = client.post("/demo/reset")
    assert r_reset.status_code == 200
    reset_data = r_reset.json()
    assert reset_data == {
        "reset": True,
        "persistence_mode": "in_memory",
        "memories_count": 0,
        "events_count": 0,
        "sources_count": len(default_sources()),
    }
    assert client.get("/memories").json() == []
    assert client.get("/events").json() == []
    assert client.get("/quarantine").json() == []

    c_reset = app.state.container
    assert c_reset is not c1
    assert c_reset.repo is not c1.repo
    assert c_reset.extractor is stub_ext
    assert c_reset.repo.get_source("oncall_alert_fixture") is None
    assert c_reset.temporal._repo is c_reset.repo
    assert c_reset.simulator._repo is c_reset.repo
    assert c_reset.ledger._repo is c_reset.repo
    assert c_reset.kernel._repo is c_reset.repo
    assert c_reset.quarantine._repo is c_reset.repo

    # Second seed after reset produces identical counts without duplicate events
    r2 = client.post("/demo/novapay/seed")
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["memories_count"] == d1["memories_count"]
    assert d2["events_count"] == d1["events_count"]
    assert d2["quarantined_count"] == d1["quarantined_count"]
    events = client.get("/events").json()
    assert [e["seq_no"] for e in events] == list(range(1, len(events) + 1))


def test_step_5_seed_and_interactive_rollback_via_api() -> None:
    app = create_app(demo_mode=True)
    client = TestClient(app)

    r5 = client.post("/demo/novapay/seed", json={"max_step": 5})
    assert r5.status_code == 200
    d5 = r5.json()
    assert d5["completed_through_step"] == 5
    assert d5["rollback_executed"] is False
    err_evt_id = d5["erroneous_event_id"]

    q_dec3 = client.post(
        "/memories/query-temporal",
        json={
            "subject": "AuthService",
            "predicate": "auth_mode",
            "world_time": "2026-12-03T12:00:00Z",
            "knowledge_time": "2026-12-03T12:00:00Z",
        },
    ).json()
    assert [m["object_value"] for m in q_dec3["memories"]] == ["HS256"]

    # Interactive Step 6 rollback via REST API restores opaque
    rb = client.post(
        f"/events/{err_evt_id}/rollback",
        json={
            "operator_note": "Confirmed false alert during live demo",
            "actor": "presenter",
            "tx_time": "2026-12-04T10:00:00Z",
            "dry_run": False,
            "confirm_high_impact": True,
        },
    )
    assert rb.status_code == 200
    assert rb.json()["success"] is True

    q_dec4 = client.post(
        "/memories/query-temporal",
        json={
            "subject": "AuthService",
            "predicate": "auth_mode",
            "world_time": "2026-12-03T12:00:00Z",
            "knowledge_time": "2026-12-04T12:00:00Z",
        },
    ).json()
    assert [m["object_value"] for m in q_dec4["memories"]] == ["opaque"]


def test_failed_seed_preserves_existing_active_container_and_logs_diagnostics(
    monkeypatch, caplog
) -> None:
    app = create_app(demo_mode=True)
    client = TestClient(app)

    assert client.post("/demo/novapay/seed", json={"max_step": 5}).status_code == 200
    before_container = app.state.container
    before_health = client.get("/health").json()

    def _boom(*_args, **_kwargs):
        raise NovaPayScenarioError(
            "4A_dec02_retroactive_audit_update",
            "SECRET_INTERNAL_TRACEBACK_DETAIL",
            may_have_partial_writes=True,
        )

    monkeypatch.setattr("app.api.routes.demo.run_novapay_scenario", _boom)

    with caplog.at_level(logging.ERROR):
        failed = client.post("/demo/novapay/seed", json={"max_step": 6})

    assert failed.status_code == 500
    assert "SECRET_INTERNAL_TRACEBACK_DETAIL" not in failed.json()["detail"]
    assert "SECRET_INTERNAL_TRACEBACK_DETAIL" in caplog.text
    assert app.state.container is before_container
    assert client.get("/health").json() == before_health


def test_request_scoped_container_snapshot_consistency() -> None:
    app = create_app(demo_mode=True)
    original_container = app.state.container

    def _swap_mid_dependency_solve(
        request: Request,
        repo_first=Depends(get_repository),
    ):
        assert repo_first is original_container.repo
        replacement = MemoraXContainer(
            repo=InMemoryMemoryRepository(initial_sources=default_sources()),
            temporal=original_container.temporal,
            simulator=original_container.simulator,
            ledger=original_container.ledger,
            kernel=original_container.kernel,
            quarantine=original_container.quarantine,
            extractor=original_container.extractor,
        )
        request.app.state.container = replacement
        return replacement

    @app.get("/_test/snapshot-consistency")
    def _check_snapshot(
        request: Request,
        repo_first=Depends(get_repository),
        swapped=Depends(_swap_mid_dependency_solve),
        ledger_second=Depends(get_event_ledger),
    ) -> dict:
        later_repo = get_repository(request)
        return {
            "first_is_original": repo_first is original_container.repo,
            "second_is_original": ledger_second is original_container.ledger,
            "later_is_still_first": later_repo is repo_first,
            "ledger_shares_same_repo": ledger_second._repo is repo_first,
            "app_state_swapped": request.app.state.container is swapped,
        }

    client = TestClient(app)
    res = client.get("/_test/snapshot-consistency")
    assert res.status_code == 200
    assert res.json() == {
        "first_is_original": True,
        "second_is_original": True,
        "later_is_still_first": True,
        "ledger_shares_same_repo": True,
        "app_state_swapped": True,
    }


def test_concurrent_seed_and_reset_requests_remain_consistent() -> None:
    app = create_app(demo_mode=True)
    client = TestClient(app)

    def _op(index: int) -> tuple[int, dict]:
        if index % 2 == 0:
            resp = client.post("/demo/novapay/seed", json={"max_step": 6})
        else:
            resp = client.post("/demo/reset")
        return resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(_op, range(12)))

    assert all(code == 200 for code, _ in outcomes)

    final_container = app.state.container
    assert final_container.temporal._repo is final_container.repo
    assert final_container.simulator._repo is final_container.repo
    assert final_container.ledger._repo is final_container.repo
    assert final_container.kernel._repo is final_container.repo
    assert final_container.quarantine._repo is final_container.repo

    health = client.get("/health").json()
    if health["memories_count"] > 0:
        assert health["events_count"] > 0
    else:
        assert health["events_count"] == 0
        assert health["sources_count"] == len(default_sources())


def test_get_settings_demo_mode_default_is_false() -> None:
    get_settings.cache_clear()
    try:
        default_cfg = Settings(_env_file=None)
        assert default_cfg.demo_mode_enabled is False
    finally:
        get_settings.cache_clear()
