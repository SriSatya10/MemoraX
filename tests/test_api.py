"""FastAPI TestClient tests for the MemoraX Governance REST API (Phase F1)."""

from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def _ingest_payload(
    subject: str,
    predicate: str,
    value: str,
    context: dict[str, list[str]],
    scope_mode: str = "EXPLICIT",
    valid_from: str = "2026-11-15T09:00:00Z",
    observed_at: str = "2026-11-15T09:00:00Z",
    source_name: str = "official_rfc",
    evidence_type: str = "SIGNED_SPEC",
    origin_ref: str = "rfc-104",
    criticality: str = "NORMAL",
    depends_on: list[dict] | None = None,
    dry_run: bool = False,
    confirm_high_impact: bool = False,
) -> dict:
    return {
        "claim": {
            "subject": subject,
            "predicate": predicate,
            "object_value": value,
            "raw_statement": f"{subject}.{predicate} = {value}",
            "context": context,
            "scope_mode": scope_mode,
            "valid_from": valid_from,
            "criticality": criticality,
            "depends_on": depends_on or [],
        },
        "evidence": {
            "source_name": source_name,
            "author_id": source_name,
            "origin_ref": origin_ref,
            "evidence_type": evidence_type,
            "raw_text": f"{origin_ref}: {value}",
        },
        "observed_at": observed_at,
        "dry_run": dry_run,
        "confirm_high_impact": confirm_high_impact,
    }


def test_health_and_validation_errors() -> None:
    client = _client()

    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["persistence_mode"] == "in_memory"
    assert body["sources_count"] >= 5

    # Unknown source -> 400
    unknown_src = client.post(
        "/claims/ingest",
        json=_ingest_payload("AuthService", "auth_mode", "RS256", {"env": ["prod"]}, source_name="ghost_source"),
    )
    assert unknown_src.status_code == 400

    # Naive datetime rejected -> 422
    naive_payload = _ingest_payload(
        "AuthService",
        "auth_mode",
        "RS256",
        {"env": ["prod"]},
        valid_from="2026-11-15T09:00:00",
    )
    naive_resp = client.post("/claims/ingest", json=naive_payload)
    assert naive_resp.status_code == 422


def test_ingest_four_decisions_simulation_and_shared_state() -> None:
    client = _client()

    # 1. CREATE
    r_create = client.post(
        "/claims/ingest",
        json=_ingest_payload(
            "AuthService",
            "auth_mode",
            "RS256",
            {"env": ["prod"]},
            criticality="HIGH",
            origin_ref="rfc-104",
        ),
    )
    assert r_create.status_code == 200
    d_create = r_create.json()
    assert d_create["decision"] == "CREATE"
    assert d_create["resulting_status"] == "ACTIVE"
    assert d_create["committed"] is True
    auth_lineage_id = d_create["lineage_id"]

    # Seed dependent PartnerWebhook -> AuthService
    r_dep = client.post(
        "/claims/ingest",
        json=_ingest_payload(
            "PartnerWebhook",
            "verify_mode",
            "JWKS",
            {"env": ["prod"]},
            origin_ref="rfc-105",
            depends_on=[{"subject": "AuthService", "predicate": "auth_mode", "relation_type": "DEPENDS_ON"}],
        ),
    )
    assert r_dep.status_code == 200
    webhook_lineage_id = r_dep.json()["lineage_id"]

    # 2. COEXIST (disjoint staging context on separate predicate / same subject)
    r_ttl_prod = client.post(
        "/claims/ingest",
        json=_ingest_payload("AuthService", "token_ttl", "15m", {"env": ["prod"]}, origin_ref="rfc-104-ttl"),
    )
    assert r_ttl_prod.status_code == 200
    assert r_ttl_prod.json()["decision"] == "CREATE"

    r_coexist = client.post(
        "/claims/ingest",
        json=_ingest_payload(
            "AuthService",
            "token_ttl",
            "24h",
            {"env": ["staging"]},
            valid_from="2026-11-18T09:00:00Z",
            observed_at="2026-11-18T09:00:00Z",
            source_name="senior_engineer",
            evidence_type="DIRECT_ASSERTION",
            origin_ref="devops-18",
        ),
    )
    assert r_coexist.status_code == 200
    assert r_coexist.json()["decision"] == "COEXIST"
    assert r_coexist.json()["committed"] is True

    # 3. REJECT (low-trust Slack rumour)
    r_reject = client.post(
        "/claims/ingest",
        json=_ingest_payload(
            "AuthService",
            "auth_mode",
            "opaque",
            {"env": ["prod"]},
            valid_from="2026-11-22T09:00:00Z",
            observed_at="2026-11-22T09:00:00Z",
            source_name="chat_slack",
            evidence_type="HEARSAY_RUMOR",
            origin_ref="slack-22",
        ),
    )
    assert r_reject.status_code == 200
    assert r_reject.json()["decision"] == "REJECT"
    assert r_reject.json()["resulting_status"] == "QUARANTINED"
    quarantined_event_id = r_reject.json()["event_id"]

    # Simulate UPDATE via /claims/simulate even if dry_run=False is passed -> zero writes!
    before_health = client.get("/health").json()
    r_sim = client.post(
        "/claims/simulate",
        json=_ingest_payload(
            "AuthService",
            "auth_mode",
            "opaque",
            {"env": ["prod"]},
            valid_from="2026-11-28T00:00:00Z",
            observed_at="2026-12-02T10:00:00Z",
            source_name="security_audit",
            evidence_type="SIGNED_SPEC",
            origin_ref="audit-119",
            criticality="HIGH",
            dry_run=False,
            confirm_high_impact=True,
        ),
    )
    assert r_sim.status_code == 200
    d_sim = r_sim.json()
    assert d_sim["decision"] == "UPDATE"
    assert d_sim["committed"] is False
    assert d_sim["impact_report"]["direct_count"] == 1
    assert client.get("/health").json() == before_health

    # 4. Confirmed UPDATE commits cleanly
    r_update = client.post(
        "/claims/ingest",
        json=_ingest_payload(
            "AuthService",
            "auth_mode",
            "opaque",
            {"env": ["prod"]},
            valid_from="2026-11-28T00:00:00Z",
            observed_at="2026-12-02T10:00:00Z",
            source_name="security_audit",
            evidence_type="SIGNED_SPEC",
            origin_ref="audit-119",
            criticality="HIGH",
            dry_run=False,
            confirm_high_impact=True,
        ),
    )
    assert r_update.status_code == 200
    d_update = r_update.json()
    assert d_update["decision"] == "UPDATE"
    assert d_update["committed"] is True
    update_event_id = d_update["event_id"]

    # Verify memory listing, lineage inspection, timeline, and dependencies
    all_active = client.get("/memories?open_tx_only=true&status=ACTIVE").json()
    assert len(all_active) >= 4

    lineage_resp = client.get(f"/memories/{auth_lineage_id}")
    assert lineage_resp.status_code == 200
    assert len(lineage_resp.json()["open_slices"]) == 2

    timeline_resp = client.get(f"/memories/{auth_lineage_id}/timeline")
    assert timeline_resp.status_code == 200
    assert len(timeline_resp.json()["events"]) == 2

    deps_resp = client.get(f"/memories/{auth_lineage_id}/dependencies")
    assert deps_resp.status_code == 200
    assert deps_resp.json()["direct_dependents"] == [webhook_lineage_id]

    assert client.get(f"/memories/{uuid4()}").status_code == 404

    # Bitemporal queries across World Time x Knowledge Time
    q_then = client.post(
        "/memories/query-temporal",
        json={
            "subject": "AuthService",
            "predicate": "auth_mode",
            "world_time": "2026-11-30T12:00:00Z",
            "knowledge_time": "2026-11-30T12:00:00Z",
        },
    )
    assert q_then.status_code == 200
    assert [m["object_value"] for m in q_then.json()["memories"]] == ["RS256"]
    assert len(q_then.json()["knowledge_lag_diffs"]) == 1

    q_now = client.post(
        "/memories/query-temporal",
        json={
            "subject": "AuthService",
            "predicate": "auth_mode",
            "world_time": "2026-11-30T12:00:00Z",
            "knowledge_time": "2026-12-02T12:00:00Z",
        },
    )
    assert q_now.status_code == 200
    assert [m["object_value"] for m in q_now.json()["memories"]] == ["opaque"]

    # Event history & detail endpoints
    events_list = client.get("/events").json()
    assert len(events_list) == 7
    evt_detail = client.get(f"/events/{update_event_id}")
    assert evt_detail.status_code == 200
    assert evt_detail.json()["derived_is_reverted"] is False
    assert client.get(f"/events/{uuid4()}").status_code == 404

    # Dry-run rollback -> zero mutations
    rb_dry = client.post(
        f"/events/{update_event_id}/rollback",
        json={
            "operator_note": "Preview rollback",
            "actor": "lead",
            "tx_time": "2026-12-04T10:00:00Z",
            "dry_run": True,
            "confirm_high_impact": False,
        },
    )
    assert rb_dry.status_code == 200
    assert rb_dry.json()["success"] is False
    assert rb_dry.json()["rejected_reason"] == "DRY_RUN_ROLLBACK_PREVIEW"
    assert len(client.get("/events").json()) == 7

    # Successful confirmed rollback
    rb_ok = client.post(
        f"/events/{update_event_id}/rollback",
        json={
            "operator_note": "Confirmed rollback of audit",
            "actor": "lead",
            "tx_time": "2026-12-04T10:00:00Z",
            "dry_run": False,
            "confirm_high_impact": True,
        },
    )
    assert rb_ok.status_code == 200
    assert rb_ok.json()["success"] is True
    assert client.get(f"/events/{update_event_id}").json()["derived_is_reverted"] is True

    # Re-verifying restored active memory via temporal query
    q_after_rb = client.post(
        "/memories/query-temporal",
        json={
            "subject": "AuthService",
            "predicate": "auth_mode",
            "world_time": "2026-11-30T12:00:00Z",
            "knowledge_time": "2026-12-04T12:00:00Z",
        },
    )
    assert [m["object_value"] for m in q_after_rb.json()["memories"]] == ["RS256"]

    # Error paths: double rollback (409), ineligible quarantined event (400), missing event (404)
    assert client.post(
        f"/events/{update_event_id}/rollback",
        json={"operator_note": "Again", "tx_time": "2026-12-05T10:00:00Z"},
    ).status_code == 409

    assert client.post(
        f"/events/{quarantined_event_id}/rollback",
        json={"operator_note": "Quarantined", "tx_time": "2026-12-05T10:00:00Z"},
    ).status_code == 400

    assert client.post(
        f"/events/{uuid4()}/rollback",
        json={"operator_note": "Missing", "tx_time": "2026-12-05T10:00:00Z"},
    ).status_code == 404
