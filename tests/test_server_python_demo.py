"""End-to-end tests for the 10-step Server A / Python demo scenario and POST /demo/python/seed."""

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.main import create_app
from app.models.schemas import IngestionDecision, MemoryStatus
from app.repositories import PostgresMemoryRepository
from app.scenarios.server_python_demo import run_server_python_scenario


def test_server_python_scenario_10_steps_e2e() -> None:
    now_before = datetime.now(timezone.utc)
    res, repo, _, _, _ledger, _ = run_server_python_scenario()

    assert len(res.steps) == 10
    assert [s.step_number for s in res.steps] == list(range(1, 11))

    by_num = {s.step_number: s for s in res.steps}
    assert all(by_num[n].step_kind == "INGEST" and by_num[n].decision is not None for n in range(1, 10))
    assert by_num[1].decision == IngestionDecision.CREATE
    assert by_num[2].decision == IngestionDecision.CREATE
    assert by_num[3].decision == IngestionDecision.UPDATE
    assert by_num[3].impact_report.direct_count == 1
    assert by_num[4].decision == IngestionDecision.REJECT
    assert by_num[4].resulting_status == MemoryStatus.QUARANTINED
    assert by_num[5].decision == IngestionDecision.REJECT
    assert by_num[5].explanation.correlated_duplicate_detected is True
    assert by_num[6].decision == IngestionDecision.COEXIST
    assert by_num[6].after_value == "3.11"
    assert by_num[7].decision == IngestionDecision.MODIFY
    assert by_num[7].explanation.modify_subtype == "REFINEMENT"
    assert by_num[7].after_value == "3.12.4"
    assert by_num[8].decision == IngestionDecision.MODIFY
    assert by_num[8].explanation.modify_subtype == "ADDITIVE"
    assert by_num[8].after_value == "3.12.4, 3.10"
    assert by_num[9].decision == IngestionDecision.UPDATE
    assert by_num[9].explanation.bitemporal_action == "RETROACTIVE_BITEMPORAL_UPDATE"
    assert by_num[10].step_kind == "QUERY"
    assert by_num[10].decision is None
    assert by_num[10].resulting_status is None

    # Relative timestamp ordering: all scenario timestamps fall strictly before current UTC time
    assert by_num[1].valid_from < by_num[3].valid_from < by_num[7].valid_from < now_before
    assert by_num[9].valid_from < by_num[3].valid_from
    assert res.retrieval_snapshots[0].as_of < res.retrieval_snapshots[1].as_of < res.retrieval_snapshots[2].as_of < now_before

    # Billing dependent flagged NEEDS_REVIEW after Step 3 cascade
    billing_open = repo.list_open_tx_memories(res.billing_lineage_id)
    assert any(m.needs_review is True for m in billing_open)

    # Knowledge lag explains belief shift (3.10 -> 3.12)
    assert len(res.knowledge_lag) == 1
    assert res.knowledge_lag[0].believed_then_value == "3.10"
    assert res.knowledge_lag[0].known_now_value == "3.12"

    # 3 relative as-of retrieval snapshots
    assert len(res.retrieval_snapshots) == 3
    assert [a.value for a in res.retrieval_snapshots[0].result.answers] == ["3.10"]
    assert [a.value for a in res.retrieval_snapshots[1].result.answers] == ["3.12"]
    assert [a.value for a in res.retrieval_snapshots[2].result.answers] == ["3.12.4"]
    assert len(res.retrieval_snapshots[2].result.historical) >= 2
    assert len(res.retrieval_snapshots[2].result.conflicts) >= 2


def test_demo_python_seed_and_default_retrieve_returns_final_state() -> None:
    # Disabled by default -> 403
    disabled_client = TestClient(create_app(demo_mode=False))
    assert disabled_client.post("/demo/python/seed").status_code == 403

    # Active Postgres repo -> 409
    pg_repo = PostgresMemoryRepository(database_url="postgresql://unused:unused@localhost:5432/unused")
    pg_client = TestClient(create_app(repo=pg_repo, demo_mode=True))
    assert pg_client.post("/demo/python/seed").status_code == 409

    # Demo enabled in-memory -> 200 with full 10-step payload & updated shared container
    client = TestClient(create_app(demo_mode=True))
    resp = client.post("/demo/python/seed")
    assert resp.status_code == 200
    body = resp.json()
    assert body["seeded"] is True
    assert body["scenario"] == "python"
    assert len(body["steps"]) == 10
    assert body["steps"][-1]["step_kind"] == "QUERY"
    assert body["steps"][-1]["decision"] is None
    assert body["steps"][-1]["resulting_status"] is None
    assert len(body["retrieval_snapshots"]) == 3
    assert body["quarantined_count"] >= 2

    # Default POST /retrieve (NO as_of, NO knowledge_time) returns the final state cleanly on any date
    ret_runtime = client.post(
        "/retrieve",
        json={
            "subject": "server_a",
            "predicate": "runtime",
            "context": {"env": ["prod"]},
            "include_historical": True,
            "include_conflicts": True,
        },
    )
    assert ret_runtime.status_code == 200
    rt_body = ret_runtime.json()
    assert [a["value"] for a in rt_body["answers"]] == ["3.12.4"]
    hist_values = {h["value"] for h in rt_body["historical"]}
    assert {"3.10", "3.12"}.issubset(hist_values)
    assert len(rt_body["conflicts"]) >= 2

    ret_supported = client.post(
        "/retrieve",
        json={
            "subject": "server_a",
            "predicate": "supported_runtimes",
            "context": {"env": ["prod"]},
            "include_historical": True,
        },
    )
    assert ret_supported.status_code == 200
    assert [a["value"] for a in ret_supported.json()["answers"]] == ["3.12.4, 3.10"]

    ret_billing = client.post(
        "/retrieve",
        json={
            "subject": "billing_service",
            "context": {"env": ["prod"]},
        },
    )
    assert ret_billing.status_code == 200
    billing_ans = ret_billing.json()["answers"][0]
    assert billing_ans["needs_review"] is True
    assert billing_ans["stale_dependency"] is not None
    assert "stale_dependency" in billing_ans["stale_dependency"]
