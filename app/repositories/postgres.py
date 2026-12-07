"""PostgreSQL implementation of MemoryRepository using parameterized psycopg3 SQL.

Design highlights:
- Never connects at module import or __init__ time.
- Uses a per-instance ContextVar with reset tokens in finally blocks for safe,
  re-entrant transactions (outer BEGIN/COMMIT/ROLLBACK + inner SAVEPOINTs).
- Always returns checked-out connections to the pool.
- Stores NULL for unbounded valid_to / tx_to upper bounds and enforces UTC timestamps.
- Treats memory_events as strictly append-only.
"""

from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Any, Callable, Iterator, Literal, Optional
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from app.db.session import DatabaseConnectionError, get_connection
from app.models.schemas import (
    EdgeRecord,
    EvidenceRecord,
    EvidenceType,
    EventType,
    IngestionDecision,
    IntegrityState,
    MemoryEventRecord,
    MemoryRecord,
    MemoryStatus,
    QuerySnapshotRecord,
    RelationType,
    ScopeMode,
    SourceConfig,
    ensure_utc,
)
from app.repositories.base import RepositoryError


_MEMORY_COLUMNS = """
    memory_id, lineage_id, branch_group_id, subject, predicate, object_value,
    raw_statement, context_json, scope_mode, criticality, status,
    integrity_state, confidence, rejection_reason, valid_from, valid_to,
    tx_from, tx_to, created_event_id, needs_review
"""

_EVIDENCE_COLUMNS = """
    evidence_id, lineage_id, memory_id, source_name, author_id, origin_ref,
    correlation_group_id, evidence_type, raw_text, claim_fingerprint,
    item_confidence, is_independent, ingested_at
"""

_EVENT_COLUMNS = """
    event_id, seq_no, decision, event_type, primary_lineage_id,
    target_event_id, is_reverted, actor, reason, explanation,
    impact_snapshot, before_state, after_state, created_at
"""


class PostgresMemoryRepository:
    """Parameterized psycopg3 PostgreSQL repository implementing MemoryRepository."""

    def __init__(
        self,
        database_url: Optional[str] = None,
        connection_provider: Optional[Callable[[], AbstractContextManager[Any]]] = None,
    ) -> None:
        self._database_url = database_url
        self._connection_provider = connection_provider
        self._active_conn_var: ContextVar[Optional[Any]] = ContextVar(
            f"memorax_pg_active_conn_{id(self)}",
            default=None,
        )

    @contextmanager
    def _acquire_connection(self) -> Iterator[Any]:
        if self._connection_provider is not None:
            with self._connection_provider() as conn:
                yield conn
        else:
            with get_connection(database_url=self._database_url) as conn:
                yield conn

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Run operations atomically; nested calls execute inside PostgreSQL SAVEPOINTs."""
        existing = self._active_conn_var.get()
        if existing is None:
            with self._acquire_connection() as conn:
                token = self._active_conn_var.set(conn)
                try:
                    with conn.transaction():
                        yield
                finally:
                    self._active_conn_var.reset(token)
        else:
            with existing.transaction():
                yield

    @contextmanager
    def _cursor(self, write: bool = False) -> Iterator[Any]:
        active = self._active_conn_var.get()
        if active is not None:
            with active.cursor() as cur:
                yield cur
            return

        with self._acquire_connection() as conn:
            if write:
                with conn.transaction():
                    with conn.cursor() as cur:
                        yield cur
            else:
                with conn.cursor() as cur:
                    yield cur

    @staticmethod
    def _map_pg_error(exc: Exception) -> RepositoryError:
        if isinstance(exc, RepositoryError):
            return exc
        if isinstance(exc, DatabaseConnectionError):
            raise exc
        if isinstance(exc, psycopg.errors.UniqueViolation):
            return RepositoryError("Unique constraint violated in PostgreSQL repository.")
        if isinstance(exc, psycopg.errors.ForeignKeyViolation):
            return RepositoryError("Foreign-key constraint violated in PostgreSQL repository.")
        if isinstance(exc, psycopg.errors.CheckViolation):
            return RepositoryError("Check constraint violated in PostgreSQL repository.")
        if isinstance(exc, psycopg.errors.RaiseException):
            return RepositoryError(str(exc))
        return RepositoryError(f"PostgreSQL repository error ({type(exc).__name__}).")

    # --- Row Mappers (always construct fresh Pydantic models) ---
    @staticmethod
    def _row_to_source(row: tuple) -> SourceConfig:
        return SourceConfig(
            source_id=row[0],
            name=row[1],
            source_type=row[2],
            reliability_prior=float(row[3]),
            is_illustrative_prior=bool(row[4]),
        )

    @staticmethod
    def _row_to_memory(row: tuple) -> MemoryRecord:
        return MemoryRecord(
            memory_id=row[0],
            lineage_id=row[1],
            branch_group_id=row[2],
            subject=row[3],
            predicate=row[4],
            object_value=row[5],
            raw_statement=row[6],
            context_json=dict(row[7] or {}),
            scope_mode=ScopeMode(row[8]),
            criticality=row[9],
            status=MemoryStatus(row[10]),
            integrity_state=IntegrityState(row[11]),
            confidence=float(row[12]),
            rejection_reason=row[13],
            valid_from=ensure_utc(row[14]),
            valid_to=ensure_utc(row[15]) if row[15] is not None else None,
            tx_from=ensure_utc(row[16]),
            tx_to=ensure_utc(row[17]) if row[17] is not None else None,
            created_event_id=row[18],
            needs_review=bool(row[19]) if len(row) > 19 else False,
        )

    @staticmethod
    def _row_to_evidence(row: tuple) -> EvidenceRecord:
        return EvidenceRecord(
            evidence_id=row[0],
            lineage_id=row[1],
            memory_id=row[2],
            source_name=row[3],
            author_id=row[4],
            origin_ref=row[5],
            correlation_group_id=row[6],
            evidence_type=EvidenceType(row[7]),
            raw_text=row[8],
            claim_fingerprint=row[9],
            item_confidence=float(row[10]),
            is_independent=bool(row[11]),
            ingested_at=ensure_utc(row[12]),
        )

    @staticmethod
    def _row_to_edge(row: tuple) -> EdgeRecord:
        return EdgeRecord(
            edge_id=row[0],
            from_lineage_id=row[1],
            to_lineage_id=row[2],
            relation_type=RelationType(row[3]),
            active=bool(row[4]),
        )

    @staticmethod
    def _row_to_event(row: tuple) -> MemoryEventRecord:
        return MemoryEventRecord(
            event_id=row[0],
            seq_no=row[1],
            decision=IngestionDecision(row[2]) if row[2] is not None else None,
            event_type=EventType(row[3]),
            primary_lineage_id=row[4],
            target_event_id=row[5],
            is_reverted=bool(row[6]),
            actor=row[7],
            reason=row[8] or "",
            explanation=dict(row[9] or {}),
            impact_snapshot=list(row[10] or []),
            before_state=dict(row[11]) if row[11] is not None else None,
            after_state=dict(row[12]) if row[12] is not None else None,
            created_at=ensure_utc(row[13]),
        )

    @staticmethod
    def _row_to_snapshot(row: tuple) -> QuerySnapshotRecord:
        return QuerySnapshotRecord(
            snapshot_id=row[0],
            question=row[1],
            answer_summary=row[2],
            cited_lineages=list(row[3] or []),
            integrity_state=row[4],
            created_at=ensure_utc(row[5]),
        )

    # --- Sources ---
    def upsert_source(self, source: SourceConfig) -> SourceConfig:
        source_id = source.source_id or uuid4()
        sql = """
            INSERT INTO sources (source_id, name, source_type, reliability_prior, is_illustrative_prior)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (name) DO UPDATE SET
                source_type = EXCLUDED.source_type,
                reliability_prior = EXCLUDED.reliability_prior,
                is_illustrative_prior = EXCLUDED.is_illustrative_prior
            RETURNING source_id, name, source_type, reliability_prior, is_illustrative_prior;
        """
        try:
            with self._cursor(write=True) as cur:
                cur.execute(
                    sql,
                    (
                        source_id,
                        source.name,
                        source.source_type,
                        source.reliability_prior,
                        source.is_illustrative_prior,
                    ),
                )
                return self._row_to_source(cur.fetchone())
        except Exception as exc:
            raise self._map_pg_error(exc) from None

    def get_source(self, name: str) -> Optional[SourceConfig]:
        sql = """
            SELECT source_id, name, source_type, reliability_prior, is_illustrative_prior
            FROM sources
            WHERE name = %s;
        """
        with self._cursor(write=False) as cur:
            cur.execute(sql, (name,))
            row = cur.fetchone()
            return self._row_to_source(row) if row is not None else None

    def list_sources(self) -> list[SourceConfig]:
        sql = """
            SELECT source_id, name, source_type, reliability_prior, is_illustrative_prior
            FROM sources
            ORDER BY created_at ASC, name ASC;
        """
        with self._cursor(write=False) as cur:
            cur.execute(sql)
            return [self._row_to_source(row) for row in cur.fetchall()]

    # --- Memories ---
    def create_memory(self, memory: MemoryRecord) -> MemoryRecord:
        sql = f"""
            INSERT INTO memories (
                memory_id, lineage_id, branch_group_id, subject, predicate, object_value,
                raw_statement, context_json, scope_mode, criticality, status,
                integrity_state, confidence, rejection_reason, valid_from, valid_to,
                tx_from, tx_to, created_event_id, needs_review
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {_MEMORY_COLUMNS};
        """
        params = (
            memory.memory_id,
            memory.lineage_id,
            memory.branch_group_id,
            memory.subject,
            memory.predicate,
            memory.object_value,
            memory.raw_statement,
            Jsonb(memory.context_json),
            memory.scope_mode.value,
            memory.criticality,
            memory.status.value,
            memory.integrity_state.value,
            memory.confidence,
            memory.rejection_reason,
            ensure_utc(memory.valid_from),
            ensure_utc(memory.valid_to) if memory.valid_to is not None else None,
            ensure_utc(memory.tx_from),
            ensure_utc(memory.tx_to) if memory.tx_to is not None else None,
            memory.created_event_id,
            memory.needs_review,
        )
        try:
            with self._cursor(write=True) as cur:
                cur.execute(sql, params)
                return self._row_to_memory(cur.fetchone())
        except Exception as exc:
            raise self._map_pg_error(exc) from None

    def get_memory(self, memory_id: UUID) -> Optional[MemoryRecord]:
        sql = f"SELECT {_MEMORY_COLUMNS} FROM memories WHERE memory_id = %s;"
        with self._cursor(write=False) as cur:
            cur.execute(sql, (memory_id,))
            row = cur.fetchone()
            return self._row_to_memory(row) if row is not None else None

    def list_memories_by_lineage(self, lineage_id: UUID) -> list[MemoryRecord]:
        sql = f"SELECT {_MEMORY_COLUMNS} FROM memories WHERE lineage_id = %s ORDER BY created_seq ASC;"
        with self._cursor(write=False) as cur:
            cur.execute(sql, (lineage_id,))
            return [self._row_to_memory(row) for row in cur.fetchall()]

    def list_open_tx_memories(self, lineage_id: UUID) -> list[MemoryRecord]:
        sql = f"""
            SELECT {_MEMORY_COLUMNS}
            FROM memories
            WHERE lineage_id = %s AND tx_to IS NULL
            ORDER BY created_seq ASC;
        """
        with self._cursor(write=False) as cur:
            cur.execute(sql, (lineage_id,))
            return [self._row_to_memory(row) for row in cur.fetchall()]

    def find_memories(
        self,
        subject: Optional[str] = None,
        predicate: Optional[str] = None,
        status: Optional[MemoryStatus] = None,
        open_tx_only: bool = False,
    ) -> list[MemoryRecord]:
        clauses: list[str] = []
        params: list[Any] = []

        if subject is not None:
            clauses.append("LOWER(subject) = LOWER(%s)")
            params.append(subject.strip())
        if predicate is not None:
            clauses.append("LOWER(predicate) = LOWER(%s)")
            params.append(predicate.strip())
        if status is not None:
            clauses.append("status = %s")
            params.append(status.value)
        if open_tx_only:
            clauses.append("tx_to IS NULL")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT {_MEMORY_COLUMNS} FROM memories {where_sql} ORDER BY created_seq ASC;"
        with self._cursor(write=False) as cur:
            cur.execute(sql, tuple(params))
            return [self._row_to_memory(row) for row in cur.fetchall()]

    def list_all_memories(self) -> list[MemoryRecord]:
        sql = f"SELECT {_MEMORY_COLUMNS} FROM memories ORDER BY created_seq ASC;"
        with self._cursor(write=False) as cur:
            cur.execute(sql)
            return [self._row_to_memory(row) for row in cur.fetchall()]

    def close_tx_window(
        self,
        memory_id: UUID,
        tx_to: datetime,
        new_status: Optional[MemoryStatus] = None,
    ) -> MemoryRecord:
        tx_to_utc = ensure_utc(tx_to)
        select_sql = "SELECT tx_from, tx_to FROM memories WHERE memory_id = %s FOR UPDATE;"
        update_sql = f"""
            UPDATE memories
            SET tx_to = %s,
                status = COALESCE(%s, status)
            WHERE memory_id = %s AND tx_to IS NULL
            RETURNING {_MEMORY_COLUMNS};
        """
        try:
            with self._cursor(write=True) as cur:
                cur.execute(select_sql, (memory_id,))
                row = cur.fetchone()
                if row is None:
                    raise RepositoryError(f"Memory revision not found: {memory_id}")

                existing_tx_from = ensure_utc(row[0])
                existing_tx_to = row[1]
                if existing_tx_to is not None:
                    raise RepositoryError(
                        f"Memory revision {memory_id} already has closed tx_to={ensure_utc(existing_tx_to).isoformat()}"
                    )
                if tx_to_utc <= existing_tx_from:
                    raise RepositoryError(
                        f"tx_to ({tx_to_utc.isoformat()}) must be strictly after tx_from ({existing_tx_from.isoformat()})"
                    )

                cur.execute(
                    update_sql,
                    (tx_to_utc, new_status.value if new_status is not None else None, memory_id),
                )
                return self._row_to_memory(cur.fetchone())
        except Exception as exc:
            raise self._map_pg_error(exc) from None

    def update_integrity_state(
        self,
        memory_id: UUID,
        integrity_state: IntegrityState,
    ) -> MemoryRecord:
        sql = f"""
            UPDATE memories
            SET integrity_state = %s
            WHERE memory_id = %s
            RETURNING {_MEMORY_COLUMNS};
        """
        with self._cursor(write=True) as cur:
            cur.execute(sql, (integrity_state.value, memory_id))
            row = cur.fetchone()
            if row is None:
                raise RepositoryError(f"Memory revision not found: {memory_id}")
            return self._row_to_memory(row)

    def set_needs_review(
        self,
        memory_id: UUID,
        needs_review: bool,
    ) -> MemoryRecord:
        sql = f"""
            UPDATE memories
            SET needs_review = %s
            WHERE memory_id = %s
            RETURNING {_MEMORY_COLUMNS};
        """
        with self._cursor(write=True) as cur:
            cur.execute(sql, (needs_review, memory_id))
            row = cur.fetchone()
            if row is None:
                raise RepositoryError(f"Memory revision not found: {memory_id}")
            return self._row_to_memory(row)

    # --- Evidence ---
    def add_evidence(self, record: EvidenceRecord) -> EvidenceRecord:
        sql = f"""
            INSERT INTO evidence_records (
                evidence_id, lineage_id, memory_id, source_name, author_id,
                origin_ref, correlation_group_id, evidence_type, raw_text,
                claim_fingerprint, item_confidence, is_independent, ingested_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {_EVIDENCE_COLUMNS};
        """
        params = (
            record.evidence_id,
            record.lineage_id,
            record.memory_id,
            record.source_name,
            record.author_id,
            record.origin_ref,
            record.correlation_group_id,
            record.evidence_type.value,
            record.raw_text,
            record.claim_fingerprint,
            record.item_confidence,
            record.is_independent,
            ensure_utc(record.ingested_at),
        )
        try:
            with self._cursor(write=True) as cur:
                cur.execute(sql, params)
                return self._row_to_evidence(cur.fetchone())
        except Exception as exc:
            raise self._map_pg_error(exc) from None

    def get_evidence(self, evidence_id: UUID) -> Optional[EvidenceRecord]:
        sql = f"SELECT {_EVIDENCE_COLUMNS} FROM evidence_records WHERE evidence_id = %s;"
        with self._cursor(write=False) as cur:
            cur.execute(sql, (evidence_id,))
            row = cur.fetchone()
            return self._row_to_evidence(row) if row is not None else None

    def list_quarantined_with_evidence(self) -> list[tuple[MemoryRecord, list[EvidenceRecord]]]:
        quarantined = self.find_memories(status=MemoryStatus.QUARANTINED, open_tx_only=False)
        return [
            (mem, self.list_evidence_for_lineage(mem.lineage_id))
            for mem in quarantined
        ]

    def list_evidence_for_lineage(self, lineage_id: UUID) -> list[EvidenceRecord]:
        sql = f"SELECT {_EVIDENCE_COLUMNS} FROM evidence_records WHERE lineage_id = %s ORDER BY ingested_seq ASC;"
        with self._cursor(write=False) as cur:
            cur.execute(sql, (lineage_id,))
            return [self._row_to_evidence(row) for row in cur.fetchall()]

    def list_evidence_by_fingerprint(self, claim_fingerprint: str) -> list[EvidenceRecord]:
        sql = f"SELECT {_EVIDENCE_COLUMNS} FROM evidence_records WHERE claim_fingerprint = %s ORDER BY ingested_seq ASC;"
        with self._cursor(write=False) as cur:
            cur.execute(sql, (claim_fingerprint,))
            return [self._row_to_evidence(row) for row in cur.fetchall()]

    # --- Dependency Edges ---
    def add_edge(self, edge: EdgeRecord) -> EdgeRecord:
        check_sql = """
            SELECT edge_id, active
            FROM memory_edges
            WHERE from_lineage_id = %s AND to_lineage_id = %s AND relation_type = %s;
        """
        insert_sql = """
            INSERT INTO memory_edges (edge_id, from_lineage_id, to_lineage_id, relation_type, active)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING edge_id, from_lineage_id, to_lineage_id, relation_type, active;
        """
        reactivate_sql = """
            UPDATE memory_edges
            SET active = %s
            WHERE edge_id = %s
            RETURNING edge_id, from_lineage_id, to_lineage_id, relation_type, active;
        """
        try:
            with self._cursor(write=True) as cur:
                cur.execute(
                    check_sql,
                    (edge.from_lineage_id, edge.to_lineage_id, edge.relation_type.value),
                )
                existing = cur.fetchone()
                if existing is not None:
                    if existing[1] and edge.active:
                        raise RepositoryError(
                            f"Active edge already exists: {edge.from_lineage_id} -[{edge.relation_type.value}]-> {edge.to_lineage_id}"
                        )
                    cur.execute(reactivate_sql, (edge.active, existing[0]))
                    return self._row_to_edge(cur.fetchone())

                edge_id = edge.edge_id or uuid4()
                cur.execute(
                    insert_sql,
                    (edge_id, edge.from_lineage_id, edge.to_lineage_id, edge.relation_type.value, edge.active),
                )
                return self._row_to_edge(cur.fetchone())
        except Exception as exc:
            raise self._map_pg_error(exc) from None

    def deactivate_edge(
        self,
        from_lineage_id: UUID,
        to_lineage_id: UUID,
        relation_type: str,
        authorized: bool = False,
    ) -> EdgeRecord:
        if not authorized:
            raise RepositoryError("Explicit authorization is required to deactivate a dependency edge.")
        sql = """
            UPDATE memory_edges
            SET active = FALSE
            WHERE from_lineage_id = %s AND to_lineage_id = %s AND relation_type = %s AND active = TRUE
            RETURNING edge_id, from_lineage_id, to_lineage_id, relation_type, active;
        """
        with self._cursor(write=True) as cur:
            cur.execute(sql, (from_lineage_id, to_lineage_id, relation_type))
            row = cur.fetchone()
            if row is None:
                raise RepositoryError(
                    f"Active edge not found: {(from_lineage_id, to_lineage_id, relation_type)}"
                )
            return self._row_to_edge(row)

    def list_edges(self, active_only: bool = True) -> list[EdgeRecord]:
        where = "WHERE active = TRUE" if active_only else ""
        sql = f"SELECT edge_id, from_lineage_id, to_lineage_id, relation_type, active FROM memory_edges {where} ORDER BY created_at ASC, edge_id ASC;"
        with self._cursor(write=False) as cur:
            cur.execute(sql)
            return [self._row_to_edge(row) for row in cur.fetchall()]

    def get_incoming_edges(self, to_lineage_id: UUID, active_only: bool = True) -> list[EdgeRecord]:
        active_clause = "AND active = TRUE" if active_only else ""
        sql = f"""
            SELECT edge_id, from_lineage_id, to_lineage_id, relation_type, active
            FROM memory_edges
            WHERE to_lineage_id = %s {active_clause}
            ORDER BY created_at ASC, edge_id ASC;
        """
        with self._cursor(write=False) as cur:
            cur.execute(sql, (to_lineage_id,))
            return [self._row_to_edge(row) for row in cur.fetchall()]

    def get_outgoing_edges(self, from_lineage_id: UUID, active_only: bool = True) -> list[EdgeRecord]:
        active_clause = "AND active = TRUE" if active_only else ""
        sql = f"""
            SELECT edge_id, from_lineage_id, to_lineage_id, relation_type, active
            FROM memory_edges
            WHERE from_lineage_id = %s {active_clause}
            ORDER BY created_at ASC, edge_id ASC;
        """
        with self._cursor(write=False) as cur:
            cur.execute(sql, (from_lineage_id,))
            return [self._row_to_edge(row) for row in cur.fetchall()]

    # --- Immutable Append-Only Events ---
    def append_event(self, event: MemoryEventRecord) -> MemoryEventRecord:
        if event.seq_no is None:
            sql = f"""
                INSERT INTO memory_events (
                    event_id, decision, event_type, primary_lineage_id,
                    target_event_id, is_reverted, actor, reason, explanation,
                    impact_snapshot, before_state, after_state, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING {_EVENT_COLUMNS};
            """
            params = (
                event.event_id,
                event.decision.value if event.decision is not None else None,
                event.event_type.value,
                event.primary_lineage_id,
                event.target_event_id,
                event.is_reverted,
                event.actor,
                event.reason,
                Jsonb(event.explanation),
                Jsonb(event.impact_snapshot),
                Jsonb(event.before_state) if event.before_state is not None else None,
                Jsonb(event.after_state) if event.after_state is not None else None,
                ensure_utc(event.created_at),
            )
        else:
            sql = f"""
                INSERT INTO memory_events (
                    event_id, seq_no, decision, event_type, primary_lineage_id,
                    target_event_id, is_reverted, actor, reason, explanation,
                    impact_snapshot, before_state, after_state, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING {_EVENT_COLUMNS};
            """
            params = (
                event.event_id,
                event.seq_no,
                event.decision.value if event.decision is not None else None,
                event.event_type.value,
                event.primary_lineage_id,
                event.target_event_id,
                event.is_reverted,
                event.actor,
                event.reason,
                Jsonb(event.explanation),
                Jsonb(event.impact_snapshot),
                Jsonb(event.before_state) if event.before_state is not None else None,
                Jsonb(event.after_state) if event.after_state is not None else None,
                ensure_utc(event.created_at),
            )

        try:
            with self._cursor(write=True) as cur:
                cur.execute(sql, params)
                row = cur.fetchone()
                if event.seq_no is not None:
                    cur.execute(
                        "SELECT setval(pg_get_serial_sequence('memory_events', 'seq_no'), "
                        "GREATEST((SELECT COALESCE(MAX(seq_no), 1) FROM memory_events), %s));",
                        (event.seq_no,),
                    )
                return self._row_to_event(row)
        except Exception as exc:
            raise self._map_pg_error(exc) from None

    def get_event(self, event_id: UUID) -> Optional[MemoryEventRecord]:
        sql = f"SELECT {_EVENT_COLUMNS} FROM memory_events WHERE event_id = %s;"
        with self._cursor(write=False) as cur:
            cur.execute(sql, (event_id,))
            row = cur.fetchone()
            return self._row_to_event(row) if row is not None else None

    def list_events(self) -> list[MemoryEventRecord]:
        sql = f"SELECT {_EVENT_COLUMNS} FROM memory_events ORDER BY seq_no ASC;"
        with self._cursor(write=False) as cur:
            cur.execute(sql)
            return [self._row_to_event(row) for row in cur.fetchall()]

    def mark_event_reverted(self, event_id: UUID) -> MemoryEventRecord:
        """Strictly forbidden on PostgreSQL: memory_events is append-only."""
        raise RepositoryError(
            "memory_events is strictly append-only; UPDATE is forbidden. "
            "Append an EVENT_REVERTED compensating event via EventLedger instead."
        )

    # --- Query Snapshots ---
    def save_query_snapshot(self, snapshot: QuerySnapshotRecord) -> QuerySnapshotRecord:
        sql = """
            INSERT INTO query_snapshots (
                snapshot_id, question, answer_summary, cited_lineages, integrity_state, created_at
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING snapshot_id, question, answer_summary, cited_lineages, integrity_state, created_at;
        """
        try:
            with self._cursor(write=True) as cur:
                cur.execute(
                    sql,
                    (
                        snapshot.snapshot_id,
                        snapshot.question,
                        snapshot.answer_summary,
                        snapshot.cited_lineages,
                        snapshot.integrity_state,
                        ensure_utc(snapshot.created_at),
                    ),
                )
                return self._row_to_snapshot(cur.fetchone())
        except Exception as exc:
            raise self._map_pg_error(exc) from None

    def list_query_snapshots(self) -> list[QuerySnapshotRecord]:
        sql = """
            SELECT snapshot_id, question, answer_summary, cited_lineages, integrity_state, created_at
            FROM query_snapshots
            ORDER BY created_at ASC, snapshot_id ASC;
        """
        with self._cursor(write=False) as cur:
            cur.execute(sql)
            return [self._row_to_snapshot(row) for row in cur.fetchall()]

    def update_query_snapshot_integrity(
        self,
        snapshot_id: UUID,
        integrity_state: Literal["VALID", "STALE_ANSWER"],
    ) -> QuerySnapshotRecord:
        sql = """
            UPDATE query_snapshots
            SET integrity_state = %s
            WHERE snapshot_id = %s
            RETURNING snapshot_id, question, answer_summary, cited_lineages, integrity_state, created_at;
        """
        with self._cursor(write=True) as cur:
            cur.execute(sql, (integrity_state, snapshot_id))
            row = cur.fetchone()
            if row is None:
                raise RepositoryError(f"Query snapshot not found: {snapshot_id}")
            return self._row_to_snapshot(row)

