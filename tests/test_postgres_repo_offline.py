"""Offline tests for PostgresMemoryRepository, migrations, DI config, and Protocol parity.

These tests run strictly without a live PostgreSQL server or credentials.
"""

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import inspect
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg.types.json import Jsonb

from app.api.dependencies import build_container, default_sources
from app.config import Settings
from app.db.migrate import compute_migration_checksum
from app.db.session import DatabaseConnectionError, redact_database_url
from app.main import create_app
from app.models.schemas import (
    EdgeRecord,
    EventType,
    EvidenceRecord,
    EvidenceType,
    IngestionDecision,
    IntegrityState,
    MemoryEventRecord,
    MemoryRecord,
    MemoryStatus,
    QuerySnapshotRecord,
    RelationType,
    ScopeMode,
    SourceConfig,
)
from app.repositories import (
    InMemoryMemoryRepository,
    MemoryRepository,
    PostgresMemoryRepository,
    RepositoryError,
)


def utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


class _FakeTransaction:
    def __init__(self, conn: "_FakePGConnection") -> None:
        self._conn = conn
        self._snapshot: dict[str, Any] | None = None

    def __enter__(self) -> "_FakeTransaction":
        self._snapshot = deepcopy(self._conn.db)
        self._conn.tx_depth += 1
        self._conn.max_tx_depth = max(self._conn.max_tx_depth, self._conn.tx_depth)
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is not None and self._snapshot is not None:
            self._conn.db = self._snapshot
        self._conn.tx_depth -= 1
        return False


class _FakeCursor:
    def __init__(self, conn: "_FakePGConnection") -> None:
        self._conn = conn
        self._rows: list[tuple] = []

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False

    def execute(self, sql: str, params: tuple = ()) -> None:
        self._conn.executed.append((sql.strip(), params))
        norm = " ".join(sql.split())

        if "INSERT INTO sources" in norm:
            sid, name, stype, prior, is_ill = params
            existing = self._conn.db["sources"].get(name)
            row = (existing[0] if existing else sid, name, stype, prior, is_ill)
            self._conn.db["sources"][name] = row
            self._rows = [row]
        elif "FROM sources WHERE name = %s" in norm:
            row = self._conn.db["sources"].get(params[0])
            self._rows = [row] if row else []
        elif "FROM sources ORDER BY" in norm:
            self._rows = list(self._conn.db["sources"].values())
        elif "INSERT INTO memories" in norm:
            (
                mid, lin, bg, subj, pred, obj, raw, ctx, scope, crit,
                status, integ, conf, rej, vf, vt, tf, tt, ceid, nrev,
            ) = params
            assert isinstance(ctx, Jsonb)
            if mid in self._conn.db["memories"]:
                raise RepositoryError("Duplicate memory_id")
            row = (
                mid, lin, bg, subj, pred, obj, raw, deepcopy(ctx.obj), scope, crit,
                status, integ, conf, rej, vf, vt, tf, tt, ceid, bool(nrev),
            )
            self._conn.db["memories"][mid] = row
            self._conn.db["memory_order"].append(mid)
            self._rows = [row]
        elif "SELECT tx_from, tx_to FROM memories WHERE memory_id = %s FOR UPDATE" in norm:
            row = self._conn.db["memories"].get(params[0])
            self._rows = [(row[16], row[17])] if row else []
        elif "UPDATE memories SET tx_to = %s" in norm:
            tx_to, new_status, mid = params
            row = list(self._conn.db["memories"][mid])
            row[17] = tx_to
            if new_status is not None:
                row[10] = new_status
            updated = tuple(row)
            self._conn.db["memories"][mid] = updated
            self._rows = [updated]
        elif "UPDATE memories SET integrity_state = %s" in norm:
            integ, mid = params
            if mid not in self._conn.db["memories"]:
                self._rows = []
            else:
                row = list(self._conn.db["memories"][mid])
                row[11] = integ
                updated = tuple(row)
                self._conn.db["memories"][mid] = updated
                self._rows = [updated]
        elif "UPDATE memories SET needs_review = %s" in norm:
            nrev, mid = params
            if mid not in self._conn.db["memories"]:
                self._rows = []
            else:
                row = list(self._conn.db["memories"][mid])
                row[19] = bool(nrev)
                updated = tuple(row)
                self._conn.db["memories"][mid] = updated
                self._rows = [updated]
        elif "FROM memories WHERE memory_id = %s" in norm:
            row = self._conn.db["memories"].get(params[0])
            self._rows = [row] if row else []
        elif "FROM memories WHERE lineage_id = %s AND tx_to IS NULL" in norm:
            lin = params[0]
            self._rows = [
                self._conn.db["memories"][mid]
                for mid in self._conn.db["memory_order"]
                if self._conn.db["memories"][mid][1] == lin and self._conn.db["memories"][mid][17] is None
            ]
        elif "FROM memories WHERE lineage_id = %s" in norm:
            lin = params[0]
            self._rows = [
                self._conn.db["memories"][mid]
                for mid in self._conn.db["memory_order"]
                if self._conn.db["memories"][mid][1] == lin
            ]
        elif "FROM memories" in norm:
            rows = [self._conn.db["memories"][mid] for mid in self._conn.db["memory_order"]]
            p_idx = 0
            if "LOWER(subject) = LOWER(%s)" in norm:
                s = params[p_idx].lower()
                p_idx += 1
                rows = [r for r in rows if r[3].lower() == s]
            if "LOWER(predicate) = LOWER(%s)" in norm:
                p = params[p_idx].lower()
                p_idx += 1
                rows = [r for r in rows if r[4].lower() == p]
            if "status = %s" in norm:
                st = params[p_idx]
                p_idx += 1
                rows = [r for r in rows if r[10] == st]
            if "tx_to IS NULL" in norm:
                rows = [r for r in rows if r[17] is None]
            self._rows = rows
        elif "INSERT INTO evidence_records" in norm:
            row = tuple(params)
            self._conn.db["evidence"].append(row)
            self._rows = [row]
        elif "FROM evidence_records WHERE evidence_id = %s" in norm:
            self._rows = [r for r in self._conn.db["evidence"] if r[0] == params[0]]
        elif "FROM evidence_records WHERE lineage_id = %s" in norm:
            self._rows = [r for r in self._conn.db["evidence"] if r[1] == params[0]]
        elif "FROM evidence_records WHERE claim_fingerprint = %s" in norm:
            self._rows = [r for r in self._conn.db["evidence"] if r[9] == params[0]]
        elif "SELECT edge_id, active FROM memory_edges" in norm:
            found = self._conn.db["edges"].get(params)
            self._rows = [(found[0], found[4])] if found else []
        elif "INSERT INTO memory_edges" in norm:
            row = tuple(params)
            self._conn.db["edges"][(row[1], row[2], row[3])] = row
            self._rows = [row]
        elif "UPDATE memory_edges SET active = FALSE" in norm:
            key = params
            found = self._conn.db["edges"].get(key)
            if found and found[4]:
                updated = (found[0], found[1], found[2], found[3], False)
                self._conn.db["edges"][key] = updated
                self._rows = [updated]
            else:
                self._rows = []
        elif "FROM memory_edges WHERE to_lineage_id = %s" in norm:
            rows = [r for r in self._conn.db["edges"].values() if r[2] == params[0]]
            if "active = TRUE" in norm:
                rows = [r for r in rows if r[4]]
            self._rows = rows
        elif "FROM memory_edges WHERE from_lineage_id = %s" in norm:
            rows = [r for r in self._conn.db["edges"].values() if r[1] == params[0]]
            if "active = TRUE" in norm:
                rows = [r for r in rows if r[4]]
            self._rows = rows
        elif "FROM memory_edges" in norm:
            rows = list(self._conn.db["edges"].values())
            if "active = TRUE" in norm:
                rows = [r for r in rows if r[4]]
            self._rows = rows
        elif "INSERT INTO memory_events" in norm:
            if len(params) == 13:
                eid, dec, etype, plin, teid, is_rev, actor, reason, expl, imp, bef, aft, cat = params
                seq = self._conn.db["next_seq"]
                self._conn.db["next_seq"] += 1
            else:
                eid, seq, dec, etype, plin, teid, is_rev, actor, reason, expl, imp, bef, aft, cat = params
                self._conn.db["next_seq"] = max(self._conn.db["next_seq"], seq + 1)
            row = (
                eid, seq, dec, etype, plin, teid, is_rev, actor, reason,
                deepcopy(expl.obj), deepcopy(imp.obj),
                deepcopy(bef.obj) if bef is not None else None,
                deepcopy(aft.obj) if aft is not None else None,
                cat,
            )
            self._conn.db["events"][eid] = row
            self._conn.db["event_order"].append(eid)
            self._rows = [row]
        elif "setval(pg_get_serial_sequence" in norm:
            self._rows = [(self._conn.db["next_seq"],)]
        elif "FROM memory_events WHERE event_id = %s" in norm:
            row = self._conn.db["events"].get(params[0])
            self._rows = [row] if row else []
        elif "FROM memory_events ORDER BY seq_no" in norm:
            self._rows = [self._conn.db["events"][eid] for eid in self._conn.db["event_order"]]
        elif "INSERT INTO query_snapshots" in norm:
            row = tuple(params)
            self._conn.db["snapshots"][row[0]] = row
            self._rows = [row]
        elif "UPDATE query_snapshots SET integrity_state = %s" in norm:
            integ, sid = params
            found = self._conn.db["snapshots"].get(sid)
            if not found:
                self._rows = []
            else:
                updated = (found[0], found[1], found[2], found[3], integ, found[5])
                self._conn.db["snapshots"][sid] = updated
                self._rows = [updated]
        elif "FROM query_snapshots" in norm:
            self._rows = list(self._conn.db["snapshots"].values())

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class _FakePGConnection:
    def __init__(self) -> None:
        self.db: dict[str, Any] = {
            "sources": {},
            "memories": {},
            "memory_order": [],
            "evidence": [],
            "edges": {},
            "events": {},
            "event_order": [],
            "next_seq": 1,
            "snapshots": {},
        }
        self.tx_depth = 0
        self.max_tx_depth = 0
        self.executed: list[tuple[str, tuple]] = []
        self.checked_out = 0
        self.returned = 0

    def transaction(self) -> _FakeTransaction:
        return _FakeTransaction(self)

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)


def test_all_protocol_methods_and_signatures_match() -> None:
    proto_methods = [
        name
        for name, member in MemoryRepository.__dict__.items()
        if not name.startswith("_") and callable(member)
    ]
    assert len(proto_methods) == 30

    for cls in (InMemoryMemoryRepository, PostgresMemoryRepository):
        for method_name in proto_methods:
            assert hasattr(cls, method_name), f"{cls.__name__} missing {method_name}"
            proto_params = list(inspect.signature(getattr(MemoryRepository, method_name)).parameters.keys())[1:]
            impl_params = list(inspect.signature(getattr(cls, method_name)).parameters.keys())[1:]
            assert impl_params == proto_params, f"Signature mismatch on {cls.__name__}.{method_name}"

    assert isinstance(InMemoryMemoryRepository(), MemoryRepository)
    assert isinstance(PostgresMemoryRepository(), MemoryRepository)


def test_lazy_initialization_and_credential_redaction() -> None:
    # Instantiating PostgresMemoryRepository or FastAPI app must NOT connect at init/import time
    repo = PostgresMemoryRepository(database_url="postgresql://postgres:super_secret_pw@localhost:5432/memorax")
    assert isinstance(repo, MemoryRepository)

    redacted = redact_database_url("postgresql://postgres:super_secret_pw@db.internal:5432/memorax")
    assert "super_secret_pw" not in redacted
    assert "db.internal:5432/memorax" in redacted

    # Missing DATABASE_URL fails safely without leaking secrets
    empty_repo = PostgresMemoryRepository(database_url="")
    with pytest.raises(DatabaseConnectionError, match="DATABASE_URL is not configured"):
        empty_repo.list_sources()

    # DI respects Settings.repository_backend without connecting eagerly
    pg_settings = Settings(repository_backend="postgres", database_url=None, _env_file=None)  # type: ignore[call-arg]
    assert pg_settings.repository_backend == "postgres"
    app = create_app(repo=InMemoryMemoryRepository(initial_sources=default_sources()))
    assert isinstance(build_container(repo=PostgresMemoryRepository()).repo, PostgresMemoryRepository)
    assert app is not None


def test_sql_migrations_constraints_and_checksums() -> None:
    mig_dir = Path(__file__).resolve().parent.parent / "app" / "db" / "migrations"
    sql_001 = (mig_dir / "001_init_schema.sql").read_text(encoding="utf-8")
    sql_002 = (mig_dir / "002_seed_sources.sql").read_text(encoding="utf-8")
    sql_003 = (mig_dir / "003_event_immutability_trigger.sql").read_text(encoding="utf-8")

    # Authoritative NULL upper-bound temporal checks (no 9999 sentinel)
    assert "9999-12-31" not in sql_001
    assert "valid_to          TIMESTAMPTZ NULL" in sql_001
    assert "tx_to             TIMESTAMPTZ NULL" in sql_001
    assert "CHECK (valid_to IS NULL OR valid_from < valid_to)" in sql_001
    assert "CHECK (tx_to IS NULL OR tx_from < tx_to)" in sql_001

    # Valid FK references
    assert "name                   TEXT UNIQUE NOT NULL" in sql_001
    assert "source_name          TEXT NOT NULL REFERENCES sources(name)" in sql_001
    assert "QUARANTINE_DISMISSED" in sql_001
    assert "actor              TEXT" in sql_001

    # Seed sources match default_sources()
    for src in default_sources():
        assert f"'{src.name}'" in sql_002
        assert f"{src.reliability_prior:.2f}" in sql_002

    # Trigger strictly forbids both UPDATE and DELETE on memory_events
    assert "BEFORE UPDATE OR DELETE ON memory_events" in sql_003
    assert "RAISE EXCEPTION" in sql_003

    # Deterministic checksum handles CRLF/LF identically
    assert compute_migration_checksum("SELECT 1;\r\n") == compute_migration_checksum("SELECT 1;\n")


def test_postgres_repository_crud_jsonb_transactions_savepoints_and_isolation() -> None:
    fake_conn = _FakePGConnection()

    @contextmanager
    def provider():
        fake_conn.checked_out += 1
        try:
            yield fake_conn
        finally:
            fake_conn.returned += 1

    pg_repo = PostgresMemoryRepository(connection_provider=provider)
    mem_repo = InMemoryMemoryRepository()

    # 1. Sources & parameter binding
    src = SourceConfig(name="official_rfc", source_type="spec", reliability_prior=0.92)
    assert pg_repo.upsert_source(src).name == mem_repo.upsert_source(src).name
    assert pg_repo.get_source("official_rfc") is not None

    # 2. Nested transactions (outer + inner savepoint) & ContextVar token reset
    t_nov15 = utc(2026, 11, 15)
    lin_up = uuid4()
    lin_dep = uuid4()
    mem_up = MemoryRecord(
        memory_id=uuid4(),
        lineage_id=lin_up,
        branch_group_id=uuid4(),
        subject="AuthService",
        predicate="auth_mode",
        object_value="RS256",
        raw_statement="Prod RS256.",
        context_json={"env": ["prod"]},
        scope_mode=ScopeMode.EXPLICIT,
        criticality="HIGH",
        status=MemoryStatus.ACTIVE,
        integrity_state=IntegrityState.VALID,
        confidence=0.92,
        valid_from=t_nov15,
        valid_to=None,
        tx_from=t_nov15,
        tx_to=None,
    )

    with pg_repo.transaction():
        created = pg_repo.create_memory(mem_up)
        assert created.valid_to is None and created.tx_to is None
        with pg_repo.transaction():  # Nested SAVEPOINT
            mem_dep = mem_up.model_copy(
                update={
                    "memory_id": uuid4(),
                    "lineage_id": lin_dep,
                    "subject": "PartnerWebhook",
                    "predicate": "verify_mode",
                    "object_value": "JWKS",
                }
            )
            pg_repo.create_memory(mem_dep)
            pg_repo.add_edge(
                EdgeRecord(
                    from_lineage_id=lin_dep,
                    to_lineage_id=lin_up,
                    relation_type=RelationType.DEPENDS_ON,
                )
            )

    assert fake_conn.max_tx_depth == 2
    assert pg_repo._active_conn_var.get() is None  # ContextVar token properly reset!
    assert fake_conn.checked_out == fake_conn.returned  # Pool connection always returned!

    # 3. Defensive copy isolation
    fetched = pg_repo.get_memory(mem_up.memory_id)
    assert fetched is not None
    fetched.context_json["env"].append("tampered")
    assert pg_repo.get_memory(mem_up.memory_id).context_json == {"env": ["prod"]}  # type: ignore[union-attr]

    # 4. Transaction rollback on failure restores exact state and resets ContextVar token
    with pytest.raises(RuntimeError, match="abort tx"):
        with pg_repo.transaction():
            pg_repo.close_tx_window(mem_up.memory_id, t_nov15 + timedelta(days=5), MemoryStatus.SUPERSEDED)
            pg_repo.append_event(
                MemoryEventRecord(
                    event_id=uuid4(),
                    decision=IngestionDecision.UPDATE,
                    event_type=EventType.MEMORY_UPDATED,
                    primary_lineage_id=lin_up,
                    actor="tester",
                    reason="Should rollback",
                    explanation={"note": "rollback"},
                    created_at=t_nov15 + timedelta(days=5),
                )
            )
            raise RuntimeError("abort tx")

    assert pg_repo._active_conn_var.get() is None
    assert fake_conn.checked_out == fake_conn.returned
    assert pg_repo.get_memory(mem_up.memory_id).tx_to is None  # type: ignore[union-attr]
    assert pg_repo.list_events() == []

    # 5. Evidence, quarantine listing, snapshots, and append-only event protection
    q_lin = uuid4()
    q_mem = mem_up.model_copy(
        update={
            "memory_id": uuid4(),
            "lineage_id": q_lin,
            "status": MemoryStatus.QUARANTINED,
            "rejection_reason": "INSUFFICIENT_SOURCE_CONFIDENCE",
        }
    )
    pg_repo.create_memory(q_mem)
    ev = pg_repo.add_evidence(
        EvidenceRecord(
            evidence_id=uuid4(),
            lineage_id=q_lin,
            memory_id=q_mem.memory_id,
            source_name="official_rfc",
            origin_ref="ref-q",
            correlation_group_id="ref-q",
            evidence_type=EvidenceType.HEARSAY_RUMOR,
            raw_text="Quarantined",
            claim_fingerprint="fp-q",
            item_confidence=0.3,
            is_independent=True,
            ingested_at=t_nov15,
        )
    )
    assert pg_repo.get_evidence(ev.evidence_id) is not None
    q_items = pg_repo.list_quarantined_with_evidence()
    assert len(q_items) == 1 and q_items[0][0].memory_id == q_mem.memory_id

    evt = pg_repo.append_event(
        MemoryEventRecord(
            event_id=uuid4(),
            decision=IngestionDecision.CREATE,
            event_type=EventType.MEMORY_CREATED,
            primary_lineage_id=lin_up,
            actor="arch_lead",
            reason="Initial RFC",
            explanation={"ok": True},
            created_at=t_nov15,
        )
    )
    assert evt.seq_no == 1
    with pytest.raises(RepositoryError, match="strictly append-only"):
        pg_repo.mark_event_reverted(evt.event_id)

    snap = pg_repo.save_query_snapshot(
        QuerySnapshotRecord(
            snapshot_id=uuid4(),
            question="Auth mode?",
            answer_summary="RS256",
            cited_lineages=[lin_up],
            created_at=t_nov15,
        )
    )
    assert pg_repo.update_query_snapshot_integrity(snap.snapshot_id, "STALE_ANSWER").integrity_state == "STALE_ANSWER"
    assert pg_repo.deactivate_edge(lin_dep, lin_up, "DEPENDS_ON", authorized=True).active is False
    assert all("%s" in sql or "SELECT" in sql or "UPDATE" in sql for sql, _ in fake_conn.executed)

