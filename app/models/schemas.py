"""Pydantic v2 domain models for MemoraX.

Strictly separates:
- IngestionDecision (4): CREATE, UPDATE, COEXIST, REJECT
- MemoryStatus (4): ACTIVE, SUPERSEDED, QUARANTINED, REVERTED
- IntegrityState (3): VALID, NEEDS_RECHECK, INVALIDATED
- ContextRelation (3): DISJOINT, OVERLAPPING, UNKNOWN
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


INFINITY_TS = datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone.utc)


class IngestionDecision(str, Enum):
    """Exact four ingestion decisions permitted by the MemoraX architecture."""

    CREATE = "CREATE"
    UPDATE = "UPDATE"
    COEXIST = "COEXIST"
    REJECT = "REJECT"


class MemoryStatus(str, Enum):
    """Exact four memory lifecycle statuses."""

    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    QUARANTINED = "QUARANTINED"
    REVERTED = "REVERTED"


class IntegrityState(str, Enum):
    """Orthogonal downstream validity state caused by upstream mutations."""

    VALID = "VALID"
    NEEDS_RECHECK = "NEEDS_RECHECK"
    INVALIDATED = "INVALIDATED"


class ContextRelation(str, Enum):
    """Exact three-way context comparison outcomes."""

    DISJOINT = "DISJOINT"
    OVERLAPPING = "OVERLAPPING"
    UNKNOWN = "UNKNOWN"


class ScopeMode(str, Enum):
    """Explicitness level of a memory's context envelope."""

    EXPLICIT = "EXPLICIT"
    GLOBAL_WILDCARD = "GLOBAL_WILDCARD"
    UNSPECIFIED = "UNSPECIFIED"


class EvidenceType(str, Enum):
    """Evidentiary strength categories."""

    SIGNED_SPEC = "SIGNED_SPEC"
    DIRECT_LOG = "DIRECT_LOG"
    DIRECT_ASSERTION = "DIRECT_ASSERTION"
    HEARSAY_RUMOR = "HEARSAY_RUMOR"


class ContextEnvelope(BaseModel):
    """Normalized key -> list[value] scope alongside explicitness mode."""

    attrs: dict[str, list[str]] = Field(default_factory=dict)
    scope_mode: ScopeMode = ScopeMode.UNSPECIFIED


class DependencyRef(BaseModel):
    """Directed dependency reference (dependent -> dependency)."""

    subject: str
    predicate: str
    relation_type: Literal["DEPENDS_ON", "DERIVED_FROM", "VALIDATES"] = "DEPENDS_ON"


class ExtractedClaim(BaseModel):
    """Structured claim representation produced by extraction or direct input."""

    subject: str = Field(min_length=1)
    predicate: str = Field(min_length=1)
    object_value: str = Field(min_length=1)
    raw_statement: str = Field(min_length=1)
    context: dict[str, list[str]] = Field(default_factory=dict)
    scope_mode: ScopeMode = ScopeMode.UNSPECIFIED
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None
    criticality: Literal["NORMAL", "HIGH"] = "NORMAL"
    depends_on: list[DependencyRef] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_valid_interval(self) -> "ExtractedClaim":
        if self.valid_from and self.valid_to and self.valid_from >= self.valid_to:
            raise ValueError("valid_from must be strictly earlier than valid_to for [start, end) intervals.")
        return self


class SourceConfig(BaseModel):
    """Configurable illustrative prior for a source."""

    source_id: Optional[UUID] = None
    name: str = Field(min_length=1)
    source_type: str = Field(min_length=1)
    reliability_prior: float = Field(gt=0.0, le=1.0)
    is_illustrative_prior: bool = True


class EvidenceInput(BaseModel):
    """Provenance metadata accompanying an incoming claim."""

    source_name: str = Field(min_length=1)
    author_id: Optional[str] = None
    origin_ref: str = Field(min_length=1)
    correlation_group_id: Optional[str] = None
    evidence_type: EvidenceType = EvidenceType.DIRECT_ASSERTION
    raw_text: str = Field(min_length=1)


class TrustAssessment(BaseModel):
    """Deterministic trust and correlation evaluation result."""

    item_confidence: float = Field(ge=0.0, le=1.0)
    effective_confidence: float = Field(ge=0.0, le=1.0)
    source_prior: float = Field(gt=0.0, le=1.0)
    is_illustrative_prior: bool = True
    is_independent: bool = True
    correlated_duplicate_detected: bool = False
    passes_gate: bool
    rejection_reason: Optional[str] = None
    explanation: str


class ContextComparisonResult(BaseModel):
    """Result of comparing two normalized ContextEnvelopes."""

    relation: ContextRelation
    sub_relation: str
    detail: str


class IngestClaimRequest(BaseModel):
    """Milestone 1 / Core ingestion request using structured claim input."""

    claim: ExtractedClaim
    evidence: EvidenceInput
    observed_at: Optional[datetime] = None
    dry_run: bool = True
    confirm_high_impact: bool = False


class ImpactedNode(BaseModel):
    """Downstream dependent node affected by an upstream mutation."""

    lineage_id: UUID
    memory_id: UUID
    subject: str
    predicate: str
    object_value: str
    hop_distance: int
    relation_type: str
    predicted_integrity: IntegrityState


class ImpactReport(BaseModel):
    """Pre-commit blast radius report."""

    risk_level: Literal["NONE", "LOW", "HIGH"]
    requires_confirmation: bool
    cycle_detected: bool = False
    impacted_memories: list[ImpactedNode] = Field(default_factory=list)
    stale_query_ids: list[UUID] = Field(default_factory=list)


class TriageExplanation(BaseModel):
    """Auditable deterministic decision trace."""

    context_relation: Optional[ContextRelation] = None
    context_detail: str
    new_confidence: float
    existing_confidence: Optional[float] = None
    correlated_duplicate_detected: bool = False
    rejection_reason: Optional[str] = None
    bitemporal_action: str


class MemoryRecord(BaseModel):
    """Persisted bitemporal memory slice."""

    memory_id: UUID
    lineage_id: UUID
    branch_group_id: UUID
    subject: str
    predicate: str
    object_value: str
    raw_statement: str
    context_json: dict[str, list[str]]
    scope_mode: ScopeMode
    criticality: Literal["NORMAL", "HIGH"]
    status: MemoryStatus
    integrity_state: IntegrityState
    confidence: float
    rejection_reason: Optional[str] = None
    valid_from: datetime
    valid_to: datetime
    tx_from: datetime
    tx_to: datetime


class IngestResponse(BaseModel):
    """Complete output of dry-run or committed ingestion."""

    decision: IngestionDecision
    resulting_status: MemoryStatus
    committed: bool
    event_id: Optional[UUID] = None
    memory_id: Optional[UUID] = None
    lineage_id: Optional[UUID] = None
    extracted_claim: ExtractedClaim
    explanation: TriageExplanation
    impact_report: ImpactReport

