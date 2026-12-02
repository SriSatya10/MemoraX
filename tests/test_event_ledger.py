"""Focused unit tests for the append-only EventLedger (Phase E3)."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.models.schemas import (
    EventType,
    EvidenceInput,
    EvidenceType,
    ExtractedClaim,
    IngestClaimRequest,
    IngestionDecision,
    MemoryEventRecord,
    ScopeMode,
    SourceConfig,
)
from app.repositories import InMemoryMemoryRepository
from app.services.event_ledger import EventLedger, EventLedgerError
from app.services.triage_kernel import TriageKernel


def utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def _make_event(
    lineage_id=None,
    decision: IngestionDecision | None = IngestionDecision.CREATE,
    event_type: EventType = EventType.MEMORY_CREATED,
    target_event_id=None,
    actor: str = "arch_lead",
    reason: str = "Initial RFC",
    before_state: dict | None = None,
    after_state: dict | None = None,
    impact_snapshot: list[dict] | None = None,
    created_at: datetime | None = None,
    seq_no: int | None = None,
) -> MemoryEventRecord:
    return MemoryEventRecord(
        event_id=uuid4(),
        seq_no=seq_no,
        decision=decision,
        event_type=event_type,
        primary_lineage_id=lineage_id or uuid4(),
        target_event_id=target_event_id,
        actor=actor,
        reason=reason,
        explanation={"detail": reason},
        impact_snapshot=impact_snapshot or [],
        before_state=before_state,
        after_state=after_state,
        created_at=created_at or utc(2026, 11, 15),
    )


def test_append_retrieval_ordering_and_monotonic_seq_no() -> None:
    repo = InMemoryMemoryRepository()
    ledger = EventLedger(repo)
    lin = uuid4()

    e1 = ledger.append_event(_make_event(lineage_id=lin, created_at=utc(2026, 11, 15)))
    e2 = ledger.append_event(
        _make_event(
            lineage_id=lin,
            decision=IngestionDecision.UPDATE,
            event_type=EventType.MEMORY_UPDATED,
            created_at=utc(2026, 11, 20),
        )
    )
    e3 = ledger.append_event(_make_event(created_at=utc(2026, 11, 25)))

    assert [e1.seq_no, e2.seq_no, e3.seq_no] == [1, 2, 3]
    assert ledger.get_event(e2.event_id) == e2
    assert [e.event_id for e in ledger.list_events()] == [e1.event_id, e2.event_id, e3.event_id]

    # Reject explicit non-monotonic sequence numbers
    with pytest.raises(EventLedgerError, match="Non-monotonic seq_no"):
        ledger.append_event(_make_event(seq_no=2))


def test_snapshot_actor_reason_and_lineage_target_queries() -> None:
    repo = InMemoryMemoryRepository()
    ledger = EventLedger(repo)
    lin_a = uuid4()
    lin_b = uuid4()

    e_create = ledger.append_event(
        _make_event(
            lineage_id=lin_a,
            actor="rfc_author",
            reason="Established RS256",
            before_state=None,
            after_state={"value": "RS256"},
            created_at=utc(2026, 11, 15),
        )
    )
    e_other = ledger.append_event(
        _make_event(
            lineage_id=lin_b,
            actor="devops_lead",
            reason="Staging TTL",
            after_state={"value": "24h"},
            created_at=utc(2026, 11, 18),
        )
    )
    e_update = ledger.append_event(
        _make_event(
            lineage_id=lin_a,
            decision=IngestionDecision.UPDATE,
            event_type=EventType.MEMORY_UPDATED,
            target_event_id=e_create.event_id,
            actor="sec_auditor",
            reason="Retroactive audit migration",
            before_state={"value": "RS256"},
            after_state={"value": "Opaque"},
            impact_snapshot=[{"subject": "PartnerWebhook", "predicted": "NEEDS_RECHECK"}],
            created_at=utc(2026, 12, 2),
        )
    )

    lin_a_events = ledger.get_events_for_lineage(lin_a)
    assert [e.event_id for e in lin_a_events] == [e_create.event_id, e_update.event_id]
    assert e_update.actor == "sec_auditor"
    assert e_update.reason == "Retroactive audit migration"
    assert e_update.before_state == {"value": "RS256"}
    assert e_update.after_state == {"value": "Opaque"}
    assert len(e_update.impact_snapshot) == 1

    targeting = ledger.get_events_targeting(e_create.event_id)
    assert [e.event_id for e in targeting] == [e_update.event_id]
    assert e_other.event_id not in [e.event_id for e in lin_a_events]


def test_reverted_status_derived_without_mutating_original_event() -> None:
    repo = InMemoryMemoryRepository()
    ledger = EventLedger(repo)
    lin = uuid4()

    e_bad = ledger.append_event(
        _make_event(
            lineage_id=lin,
            decision=IngestionDecision.UPDATE,
            event_type=EventType.MEMORY_UPDATED,
            actor="oncall_bot",
            reason="Erroneous HS256 alert",
            before_state={"value": "Opaque"},
            after_state={"value": "HS256"},
            created_at=utc(2026, 12, 3),
        )
    )
    original_dump = e_bad.model_dump()

    assert ledger.is_event_reverted(e_bad.event_id) is False

    # Append a compensating EVENT_REVERTED event referencing target_event_id
    e_comp = ledger.append_event(
        _make_event(
            lineage_id=lin,
            decision=None,
            event_type=EventType.EVENT_REVERTED,
            target_event_id=e_bad.event_id,
            actor="incident_commander",
            reason="Compensating rollback of false alert",
            before_state={"value": "HS256"},
            after_state={"value": "Opaque"},
            created_at=utc(2026, 12, 4),
        )
    )

    # Derived reverted detection works purely from the compensating event
    assert ledger.is_event_reverted(e_bad.event_id) is True
    assert ledger.is_event_reverted(e_comp.event_id) is False

    # Original event record remains byte-for-byte / logically identical (is_reverted never mutated)
    fetched_orig = ledger.get_event(e_bad.event_id)
    assert fetched_orig is not None
    assert fetched_orig.is_reverted is False
    assert fetched_orig.model_dump() == original_dump

    history = ledger.get_chronological_history(lineage_id=lin)
    assert len(history) == 2
    assert history[0]["reverted"] is True
    assert history[1]["event_type"] == "EVENT_REVERTED"
    assert history[1]["reverted"] is False


def test_defensive_copy_isolation_on_ledger_reads_and_writes() -> None:
    repo = InMemoryMemoryRepository()
    ledger = EventLedger(repo)
    evt = _make_event(
        actor="arch_lead",
        reason="Original reason",
        before_state={"nested": ["a"]},
        after_state={"nested": ["b"]},
    )

    stored = ledger.append_event(evt)
    evt.reason = "MUTATED_CALLER"
    evt.after_state["nested"].append("hacked")  # type: ignore[index]

    stored.actor = "MUTATED_RETURN"
    stored.after_state["nested"].append("hacked2")  # type: ignore[index]

    fetched = ledger.get_event(stored.event_id)
    assert fetched is not None
    assert fetched.actor == "arch_lead"
    assert fetched.reason == "Original reason"
    assert fetched.after_state == {"nested": ["b"]}

    listed = ledger.list_events()[0]
    listed.after_state["nested"].append("hacked3")  # type: ignore[index]
    assert ledger.get_event(stored.event_id).after_state == {"nested": ["b"]}  # type: ignore[union-attr]


def test_failed_transaction_leaves_no_event_and_does_not_consume_seq_no() -> None:
    repo = InMemoryMemoryRepository()
    ledger = EventLedger(repo)

    e1 = ledger.append_event(_make_event(reason="First committed event"))
    assert e1.seq_no == 1

    with pytest.raises(RuntimeError, match="abort mid-tx"):
        with repo.transaction():
            e_aborted = ledger.append_event(_make_event(reason="Aborted event"))
            assert e_aborted.seq_no == 2
            raise RuntimeError("abort mid-tx")

    # Aborted event must not exist, and next committed event must receive seq_no == 2 (no gap!)
    assert len(ledger.list_events()) == 1
    e2 = ledger.append_event(_make_event(reason="Second committed event"))
    assert e2.seq_no == 2
    assert [e.seq_no for e in ledger.list_events()] == [1, 2]


def test_triage_kernel_integration_records_all_decisions_via_event_ledger() -> None:
    repo = InMemoryMemoryRepository(
        initial_sources=[
            SourceConfig(name="official_rfc", source_type="spec", reliability_prior=0.90),
            SourceConfig(name="senior_engineer", source_type="expert", reliability_prior=0.82),
            SourceConfig(name="chat_slack", source_type="chat", reliability_prior=0.35),
        ]
    )
    ledger = EventLedger(repo)
    kernel = TriageKernel(repo, ledger=ledger)
    t1 = utc(2026, 11, 15)

    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="token_ttl",
                object_value="15m",
                raw_statement="Prod TTL is 15m.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t1,
            ),
            evidence=EvidenceInput(
                source_name="official_rfc",
                author_id="arch_lead",
                origin_ref="rfc-1",
                evidence_type=EvidenceType.SIGNED_SPEC,
                raw_text="Prod TTL 15m",
            ),
            observed_at=t1,
            dry_run=False,
        )
    )
    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="token_ttl",
                object_value="24h",
                raw_statement="Staging TTL is 24h.",
                context={"env": ["staging"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t1 + timedelta(days=3),
            ),
            evidence=EvidenceInput(
                source_name="senior_engineer",
                author_id="devops",
                origin_ref="dev-1",
                evidence_type=EvidenceType.DIRECT_ASSERTION,
                raw_text="Staging TTL 24h",
            ),
            observed_at=t1 + timedelta(days=3),
            dry_run=False,
        )
    )
    kernel.ingest(
        IngestClaimRequest(
            claim=ExtractedClaim(
                subject="AuthService",
                predicate="token_ttl",
                object_value="1m",
                raw_statement="Rumor: TTL is 1m.",
                context={"env": ["prod"]},
                scope_mode=ScopeMode.EXPLICIT,
                valid_from=t1 + timedelta(days=5),
            ),
            evidence=EvidenceInput(
                source_name="chat_slack",
                author_id="intern",
                origin_ref="slack-1",
                evidence_type=EvidenceType.HEARSAY_RUMOR,
                raw_text="TTL 1m?",
            ),
            observed_at=t1 + timedelta(days=5),
            dry_run=False,
        )
    )

    history = ledger.get_chronological_history()
    assert [h["seq_no"] for h in history] == [1, 2, 3]
    assert [h["decision"] for h in history] == ["CREATE", "COEXIST", "REJECT"]
    assert [h["event_type"] for h in history] == [
        "MEMORY_CREATED",
        "BRANCH_COEXISTED",
        "CLAIM_QUARANTINED",
    ]
    assert [h["actor"] for h in history] == ["arch_lead", "devops", "intern"]

