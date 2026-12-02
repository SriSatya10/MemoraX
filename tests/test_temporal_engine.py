"""Comprehensive unit tests for the MemoraX bitemporal TemporalEngine."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.models.schemas import (
    BitemporalQueryRequest,
    ExtractedClaim,
    MemoryStatus,
    ScopeMode,
)
from app.repositories import InMemoryMemoryRepository
from app.services.temporal_engine import (
    TemporalConflictError,
    TemporalEngine,
    TemporalValidationError,
    intervals_overlap,
    is_in_half_open,
)


def utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def _auth_claim(
    value: str = "JWT-v1",
    context: dict[str, list[str]] | None = None,
    scope_mode: ScopeMode = ScopeMode.EXPLICIT,
) -> ExtractedClaim:
    return ExtractedClaim(
        subject="AuthService",
        predicate="auth_mode",
        object_value=value,
        raw_statement=f"AuthService auth_mode is {value}.",
        context=context if context is not None else {"env": ["prod"]},
        scope_mode=scope_mode,
        criticality="HIGH",
    )


def test_1_forward_update_preserves_prior_snapshot() -> None:
    repo = InMemoryMemoryRepository()
    engine = TemporalEngine(repo)

    t_nov1 = utc(2026, 11, 1)
    t_dec1 = utc(2026, 12, 1)

    initial = engine.create_initial_slice(
        claim=_auth_claim("JWT-v1"),
        confidence=0.90,
        valid_from=t_nov1,
        tx_from=t_nov1,
    )
    created = engine.apply_forward_update(
        lineage_id=initial.lineage_id,
        new_object_value="JWT-v2",
        new_raw_statement="AuthService upgraded to JWT-v2.",
        new_confidence=0.92,
        effective_at=t_dec1,
        recorded_at=t_dec1,
    )

    assert len(created) == 2
    old_bounded, new_active = created[0], created[1]
    assert old_bounded.object_value == "JWT-v1"
    assert old_bounded.valid_from == t_nov1 and old_bounded.valid_to == t_dec1
    assert old_bounded.tx_from == t_dec1 and old_bounded.tx_to is None
    assert old_bounded.status == MemoryStatus.SUPERSEDED

    assert new_active.object_value == "JWT-v2"
    assert new_active.valid_from == t_dec1 and new_active.valid_to is None
    assert new_active.tx_from == t_dec1 and new_active.tx_to is None
    assert new_active.status == MemoryStatus.ACTIVE

    # Prior knowledge snapshot remains intact with closed tx_to = t_dec1
    closed_initial = repo.get_memory(initial.memory_id)
    assert closed_initial is not None
    assert closed_initial.tx_from == t_nov1
    assert closed_initial.tx_to == t_dec1
    assert closed_initial.valid_to is None


def test_2_retroactive_correction_splits_intervals_accurately() -> None:
    repo = InMemoryMemoryRepository()
    engine = TemporalEngine(repo)

    t_nov1 = utc(2026, 11, 1)
    t_nov25 = utc(2026, 11, 25)
    t_dec1 = utc(2026, 12, 1)
    t_dec4 = utc(2026, 12, 4)

    # Initial belief: JWT-v1 effective Nov 1 onward, learned Dec 1
    initial = engine.create_initial_slice(
        claim=_auth_claim("JWT-v1"),
        confidence=0.90,
        valid_from=t_nov1,
        tx_from=t_dec1,
    )

    # Audit on Dec 4 establishes JWT-v2 became effective Nov 25
    corrected = engine.apply_bitemporal_correction(
        lineage_id=initial.lineage_id,
        new_object_value="JWT-v2",
        new_raw_statement="Audit: JWT-v2 became effective Nov 25.",
        new_confidence=0.94,
        valid_from=t_nov25,
        valid_to=None,
        tx_from=t_dec4,
    )

    assert len(corrected) == 2
    s_before, s_after = corrected[0], corrected[1]
    assert s_before.object_value == "JWT-v1"
    assert s_before.valid_from == t_nov1 and s_before.valid_to == t_nov25
    assert s_before.tx_from == t_dec4 and s_before.tx_to is None

    assert s_after.object_value == "JWT-v2"
    assert s_after.valid_from == t_nov25 and s_after.valid_to is None
    assert s_after.tx_from == t_dec4 and s_after.tx_to is None

    # Previous snapshot (Dec 1..Dec 4) still queryable and shows JWT-v1 on Nov 26
    prev_snapshot = repo.get_memory(initial.memory_id)
    assert prev_snapshot is not None
    assert prev_snapshot.tx_from == t_dec1 and prev_snapshot.tx_to == t_dec4
    assert prev_snapshot.valid_from == t_nov1 and prev_snapshot.valid_to is None


def test_3_late_arriving_bounded_fact_creates_before_during_after_slices() -> None:
    repo = InMemoryMemoryRepository()
    engine = TemporalEngine(repo)

    t_nov1 = utc(2026, 11, 1)
    t_nov25 = utc(2026, 11, 25)
    t_nov27 = utc(2026, 11, 27)
    t_nov28 = utc(2026, 11, 28)
    t_dec1 = utc(2026, 12, 1)
    t_dec4 = utc(2026, 12, 4)
    t_dec12 = utc(2026, 12, 12)

    initial = engine.create_initial_slice(
        claim=_auth_claim("JWT-v1"), confidence=0.90, valid_from=t_nov1, tx_from=t_dec1
    )
    engine.apply_bitemporal_correction(
        lineage_id=initial.lineage_id,
        new_object_value="JWT-v2",
        new_raw_statement="Audit: JWT-v2 from Nov 25.",
        new_confidence=0.94,
        valid_from=t_nov25,
        tx_from=t_dec4,
    )

    # Dec 12: learn HS256 was used during bounded window [Nov 27, Nov 28)
    slices = engine.apply_bitemporal_correction(
        lineage_id=initial.lineage_id,
        new_object_value="HS256",
        new_raw_statement="Incident log: HS256 used Nov 27-28.",
        new_confidence=0.88,
        valid_from=t_nov27,
        valid_to=t_nov28,
        tx_from=t_dec12,
    )

    assert len(slices) == 3
    assert (slices[0].object_value, slices[0].valid_from, slices[0].valid_to) == ("JWT-v2", t_nov25, t_nov27)
    assert (slices[1].object_value, slices[1].valid_from, slices[1].valid_to) == ("HS256", t_nov27, t_nov28)
    assert (slices[2].object_value, slices[2].valid_from, slices[2].valid_to) == ("JWT-v2", t_nov28, None)
    assert slices[2].status == MemoryStatus.ACTIVE

    # Verify via bitemporal query on Dec 12 across all 4 segments
    assert engine.query_at(utc(2026, 11, 10), t_dec12)[0].object_value == "JWT-v1"
    assert engine.query_at(utc(2026, 11, 26), t_dec12)[0].object_value == "JWT-v2"
    assert engine.query_at(utc(2026, 11, 27, 12), t_dec12)[0].object_value == "HS256"
    assert engine.query_at(utc(2026, 11, 29), t_dec12)[0].object_value == "JWT-v2"

    # Earlier Dec 4 snapshot still sees JWT-v2 on Nov 27
    assert engine.query_at(utc(2026, 11, 27, 12), utc(2026, 12, 5))[0].object_value == "JWT-v2"


def test_4_5_15_bitemporal_query_matrix_and_snapshot_preservation() -> None:
    repo = InMemoryMemoryRepository()
    engine = TemporalEngine(repo)

    t_nov1 = utc(2026, 11, 1)
    t_nov25 = utc(2026, 11, 25)
    t_dec1 = utc(2026, 12, 1)
    t_dec4 = utc(2026, 12, 4)

    initial = engine.create_initial_slice(
        claim=_auth_claim("JWT-v1"), confidence=0.90, valid_from=t_nov1, tx_from=t_dec1
    )
    engine.apply_bitemporal_correction(
        lineage_id=initial.lineage_id,
        new_object_value="JWT-v2",
        new_raw_statement="JWT-v2 effective Nov 25.",
        new_confidence=0.94,
        valid_from=t_nov25,
        tx_from=t_dec4,
    )

    # A. Historical world time (Nov 26) & historical knowledge time (Dec 2) -> JWT-v1
    res_hist_hist = engine.query_at(utc(2026, 11, 26), utc(2026, 12, 2))
    assert [r.object_value for r in res_hist_hist] == ["JWT-v1"]

    # B. Historical world time (Nov 26) & current knowledge time (Dec 10) -> JWT-v2
    res_hist_curr = engine.query_at(utc(2026, 11, 26), utc(2026, 12, 10))
    assert [r.object_value for r in res_hist_curr] == ["JWT-v2"]

    # C. Current world time (Dec 10) & historical knowledge time (Dec 2) -> JWT-v1
    res_curr_hist = engine.query_at(utc(2026, 12, 10), utc(2026, 12, 2))
    assert [r.object_value for r in res_curr_hist] == ["JWT-v1"]

    # D. Historical world time (Nov 10) & current knowledge time (Dec 10) -> JWT-v1 (even though SUPERSEDED!)
    res_superseded = engine.query_at(utc(2026, 11, 10), utc(2026, 12, 10))
    assert len(res_superseded) == 1
    assert res_superseded[0].object_value == "JWT-v1"
    assert res_superseded[0].status == MemoryStatus.SUPERSEDED


def test_6_7_8_exact_boundaries_open_ended_and_adjacent_intervals() -> None:
    t1 = utc(2026, 11, 1)
    t2 = utc(2026, 11, 25)
    t3 = utc(2026, 12, 1)

    # Half-open [t1, t2) includes t1, excludes t2
    assert is_in_half_open(t1, t1, t2) is True
    assert is_in_half_open(t2, t1, t2) is False
    # Open-ended [t2, None) includes t2 and any later date
    assert is_in_half_open(t2, t2, None) is True
    assert is_in_half_open(utc(2099, 1, 1), t2, None) is True
    # Adjacent [t1, t2) and [t2, t3) do NOT overlap
    assert intervals_overlap(t1, t2, t2, t3) is False
    assert intervals_overlap(t1, t2, t2, None) is False

    repo = InMemoryMemoryRepository()
    engine = TemporalEngine(repo)
    initial = engine.create_initial_slice(_auth_claim("JWT-v1"), 0.9, valid_from=t1, tx_from=t1)
    engine.apply_forward_update(initial.lineage_id, "JWT-v2", "Upgrade", 0.9, effective_at=t2, recorded_at=t2)

    # Exact boundary world_time=t2, knowledge_time=t2 -> strictly JWT-v2, never JWT-v1
    at_boundary = engine.query_at(world_time=t2, knowledge_time=t2)
    assert [m.object_value for m in at_boundary] == ["JWT-v2"]

    # Before first tx_from -> empty
    assert engine.query_at(world_time=t1, knowledge_time=utc(2026, 10, 31)) == []


def test_9_12_13_interval_validation_utc_normalization_and_naive_rejection() -> None:
    repo = InMemoryMemoryRepository()
    engine = TemporalEngine(repo)

    t1 = utc(2026, 11, 10)
    t2 = utc(2026, 11, 5)

    # Inverted interval valid_from > valid_to rejected
    with pytest.raises(TemporalValidationError):
        engine.create_initial_slice(_auth_claim("JWT-v1"), 0.9, valid_from=t1, valid_to=t2, tx_from=t1)

    # Equal endpoints valid_from == valid_to rejected
    with pytest.raises(TemporalValidationError):
        engine.create_initial_slice(_auth_claim("JWT-v1"), 0.9, valid_from=t1, valid_to=t1, tx_from=t1)

    # Naive datetime rejected everywhere
    naive = datetime(2026, 11, 10, 12, 0)
    with pytest.raises(ValueError, match="timezone-aware"):
        engine.create_initial_slice(_auth_claim("JWT-v1"), 0.9, valid_from=naive, tx_from=t1)
    with pytest.raises(ValueError, match="timezone-aware"):
        engine.query_at(world_time=naive, knowledge_time=t1)

    # Non-UTC aware datetime normalized to UTC cleanly
    ist = timezone(timedelta(hours=5, minutes=30))
    ist_dt = datetime(2026, 11, 15, 15, 30, tzinfo=ist)  # == 10:00 UTC
    created = engine.create_initial_slice(_auth_claim("JWT-v1"), 0.9, valid_from=ist_dt, tx_from=ist_dt)
    assert created.valid_from.tzinfo == timezone.utc
    assert created.valid_from.hour == 10

    # Correction tx_from <= existing tx_from rejected
    with pytest.raises(TemporalValidationError):
        engine.apply_bitemporal_correction(
            lineage_id=created.lineage_id,
            new_object_value="JWT-v2",
            new_raw_statement="Invalid tx_from",
            new_confidence=0.9,
            valid_from=utc(2026, 11, 20),
            tx_from=created.tx_from,
        )


def test_10_11_overlapping_rejected_while_disjoint_context_coexists() -> None:
    repo = InMemoryMemoryRepository()
    engine = TemporalEngine(repo)
    t1 = utc(2026, 11, 15)

    engine.create_initial_slice(
        claim=_auth_claim("RS256", context={"env": ["prod"]}, scope_mode=ScopeMode.EXPLICIT),
        confidence=0.90,
        valid_from=t1,
        tx_from=t1,
    )

    # Separate lineage in overlapping/compatible context (prod-eu overlaps prod) -> REJECTED
    with pytest.raises(TemporalConflictError):
        engine.create_initial_slice(
            claim=_auth_claim("HS256", context={"env": ["prod-eu"]}, scope_mode=ScopeMode.EXPLICIT),
            confidence=0.90,
            valid_from=t1,
            tx_from=t1,
        )

    # Separate lineage with UNKNOWN/unspecified context -> REJECTED (never treated as disjoint!)
    with pytest.raises(TemporalConflictError):
        engine.create_initial_slice(
            claim=_auth_claim("HS256", context={}, scope_mode=ScopeMode.UNSPECIFIED),
            confidence=0.90,
            valid_from=t1,
            tx_from=t1,
        )

    # Separate lineage in DISJOINT context (staging) -> ALLOWED
    staging = engine.create_initial_slice(
        claim=_auth_claim("HS256", context={"env": ["staging"]}, scope_mode=ScopeMode.EXPLICIT),
        confidence=0.85,
        valid_from=t1,
        tx_from=t1,
    )
    assert staging.context_json == {"env": ["staging"]}
    assert len(engine.query_at(world_time=t1, knowledge_time=t1)) == 2


def test_14_knowledge_lag_distinguishes_world_and_knowledge_times() -> None:
    repo = InMemoryMemoryRepository()
    engine = TemporalEngine(repo)

    t_nov1 = utc(2026, 11, 1)
    t_nov25 = utc(2026, 11, 25)
    t_dec1 = utc(2026, 12, 1)
    t_dec4 = utc(2026, 12, 4)

    initial = engine.create_initial_slice(
        claim=_auth_claim("JWT-v1"), confidence=0.90, valid_from=t_nov1, tx_from=t_dec1
    )
    engine.apply_bitemporal_correction(
        lineage_id=initial.lineage_id,
        new_object_value="JWT-v2",
        new_raw_statement="Audit: JWT-v2 effective Nov 25.",
        new_confidence=0.94,
        valid_from=t_nov25,
        tx_from=t_dec4,
    )

    resp = engine.query_bitemporal(
        BitemporalQueryRequest(
            subject="AuthService",
            predicate="auth_mode",
            world_time=utc(2026, 11, 28),
            knowledge_time=utc(2026, 12, 2),
        )
    )
    assert [m.object_value for m in resp.memories] == ["JWT-v1"]
    assert len(resp.knowledge_lag_diffs) == 1

    diff = resp.knowledge_lag_diffs[0]
    assert diff.believed_then_value == "JWT-v1"
    assert diff.known_now_value == "JWT-v2"
    assert diff.became_true_at == t_nov25
    assert diff.corrected_at_tx == t_dec4
    assert "2026-11-25" in diff.explanation
    assert "2026-12-04" in diff.explanation


def test_16_atomic_rollback_after_simulated_failure() -> None:
    repo = InMemoryMemoryRepository()
    engine = TemporalEngine(repo)
    t_nov1 = utc(2026, 11, 1)
    t_dec4 = utc(2026, 12, 4)

    initial = engine.create_initial_slice(
        claim=_auth_claim("JWT-v1"), confidence=0.90, valid_from=t_nov1, tx_from=t_nov1
    )

    # Inject a mid-transaction failure right after close_tx_window / partial create_memory
    original_create = repo.create_memory
    call_count = 0

    def failing_create(mem):
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise RuntimeError("Simulated persistence failure mid-slice")
        return original_create(mem)

    repo.create_memory = failing_create  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="Simulated persistence failure"):
        engine.apply_bitemporal_correction(
            lineage_id=initial.lineage_id,
            new_object_value="JWT-v2",
            new_raw_statement="Should fail atomically.",
            new_confidence=0.92,
            valid_from=utc(2026, 11, 25),
            tx_from=t_dec4,
        )

    repo.create_memory = original_create  # type: ignore[method-assign]

    # Repository must be completely unchanged: only initial open slice exists with tx_to=None
    all_rows = repo.list_memories_by_lineage(initial.lineage_id)
    assert len(all_rows) == 1
    assert all_rows[0].memory_id == initial.memory_id
    assert all_rows[0].tx_to is None
    assert all_rows[0].object_value == "JWT-v1"


def test_17_multiple_successive_corrections_spanning_multiple_slices() -> None:
    repo = InMemoryMemoryRepository()
    engine = TemporalEngine(repo)

    initial = engine.create_initial_slice(
        claim=_auth_claim("JWT-v1"), confidence=0.90, valid_from=utc(2026, 11, 1), tx_from=utc(2026, 11, 1)
    )
    # Correction 1 (Dec 4): JWT-v2 from Nov 25
    engine.apply_bitemporal_correction(
        initial.lineage_id, "JWT-v2", "Audit 1", 0.92, valid_from=utc(2026, 11, 25), tx_from=utc(2026, 12, 4)
    )
    # Correction 2 (Dec 12): HS256 bounded [Nov 27, Nov 28)
    engine.apply_bitemporal_correction(
        initial.lineage_id, "HS256", "Audit 2", 0.88, valid_from=utc(2026, 11, 27), valid_to=utc(2026, 11, 28), tx_from=utc(2026, 12, 12)
    )
    # Correction 3 (Dec 15): EdDSA spanning across [Nov 26, Nov 29), superseding parts of all 3 prior slices
    engine.apply_bitemporal_correction(
        initial.lineage_id, "EdDSA", "Audit 3", 0.96, valid_from=utc(2026, 11, 26), valid_to=utc(2026, 11, 29), tx_from=utc(2026, 12, 15)
    )

    t_latest = utc(2026, 12, 20)
    assert engine.query_at(utc(2026, 11, 15), t_latest)[0].object_value == "JWT-v1"
    assert engine.query_at(utc(2026, 11, 25, 12), t_latest)[0].object_value == "JWT-v2"
    assert engine.query_at(utc(2026, 11, 27, 12), t_latest)[0].object_value == "EdDSA"
    assert engine.query_at(utc(2026, 11, 30), t_latest)[0].object_value == "JWT-v2"

    # Prior Dec 13 snapshot still faithfully sees HS256 on Nov 27
    assert engine.query_at(utc(2026, 11, 27, 12), utc(2026, 12, 13))[0].object_value == "HS256"

