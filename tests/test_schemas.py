"""Unit tests for MemoraX Pydantic domain schemas."""

from datetime import datetime, timezone
import pytest
from pydantic import ValidationError

from app.models.schemas import (
    ContextRelation,
    ExtractedClaim,
    IngestionDecision,
    IntegrityState,
    MemoryStatus,
    ScopeMode,
)


def test_exact_architectural_enums() -> None:
    assert [d.value for d in IngestionDecision] == ["CREATE", "UPDATE", "COEXIST", "REJECT"]
    assert [s.value for s in MemoryStatus] == ["ACTIVE", "SUPERSEDED", "QUARANTINED", "REVERTED"]
    assert [i.value for i in IntegrityState] == ["VALID", "NEEDS_RECHECK", "INVALIDATED"]
    assert [c.value for c in ContextRelation] == ["DISJOINT", "OVERLAPPING", "UNKNOWN"]


def test_extracted_claim_half_open_interval_validation() -> None:
    t1 = datetime(2026, 11, 15, tzinfo=timezone.utc)
    t2 = datetime(2026, 11, 20, tzinfo=timezone.utc)

    valid_claim = ExtractedClaim(
        subject="Auth",
        predicate="signing_alg",
        object_value="RS256",
        raw_statement="Auth uses RS256.",
        context={"env": ["prod"]},
        scope_mode=ScopeMode.EXPLICIT,
        valid_from=t1,
        valid_to=t2,
    )
    assert valid_claim.valid_from == t1

    with pytest.raises(ValidationError):
        ExtractedClaim(
            subject="Auth",
            predicate="signing_alg",
            object_value="RS256",
            raw_statement="Invalid equal endpoints.",
            valid_from=t1,
            valid_to=t1,
        )

