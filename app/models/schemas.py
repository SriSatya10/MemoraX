"""Pydantic v2 domain models for MemoraX.

Strictly separates:
- IngestionDecision (5): CREATE, UPDATE, MODIFY, COEXIST, REJECT
- MemoryStatus (4): ACTIVE, SUPERSEDED, QUARANTINED, REVERTED
- IntegrityState (3): VALID, NEEDS_RECHECK, INVALIDATED
- ContextRelation (3): DISJOINT, OVERLAPPING, UNKNOWN
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


# Optional compatibility constant for external callers; internal logic prefers None for unbounded intervals.
INFINITY_TS = datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone.utc)


def ensure_utc(dt: datetime) -> datetime:
    """Validate that a datetime is timezone-aware and normalize it to UTC."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Datetime values in MemoraX must be timezone-aware UTC timestamps.")
    return dt.astimezone(timezone.utc)


class IngestionDecision(str, Enum):
    """Exact five ingestion decisions permitted by the MemoraX architecture."""

    CREATE = "CREATE"
    UPDATE = "UPDATE"
    MODIFY = "MODIFY"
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
        if self.valid_from is not None:
            self.valid_from = ensure_utc(self.valid_from)
        if self.valid_to is not None:
            self.valid_to = ensure_utc(self.valid_to)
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

    @model_validator(mode="after")
    def validate_utc(self) -> "IngestClaimRequest":
        if self.observed_at is not None:
            self.observed_at = ensure_utc(self.observed_at)
        return self


class ImpactClassification(str, Enum):
    """Granular downstream impact categories produced by the simulator."""

    DIRECT = "DIRECT"
    TRANSITIVE = "TRANSITIVE"
    CONTEXT_CONFLICT = "CONTEXT_CONFLICT"
    TEMPORAL_CONFLICT = "TEMPORAL_CONFLICT"
    NEEDS_REVIEW = "NEEDS_REVIEW"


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
    impact_type: ImpactClassification = ImpactClassification.DIRECT
    impact_flags: list[ImpactClassification] = Field(default_factory=list)
    reason: str = ""


class ImpactReport(BaseModel):
    """Read-only pre-commit blast radius report."""

    risk_level: Literal["NONE", "LOW", "MEDIUM", "HIGH"]
    requires_confirmation: bool
    cycle_detected: bool = False
    direct_count: int = 0
    transitive_count: int = 0
    heuristic_risk_score: Optional[int] = None
    summary: str = ""
    impacted_memories: list[ImpactedNode] = Field(default_factory=list)
    unaffected_lineages: list[UUID] = Field(default_factory=list)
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
    modify_subtype: Optional[Literal["REFINEMENT", "ADDITIVE"]] = None
    modify_reason: Optional[str] = None
    refined_from_memory_id: Optional[UUID] = None
    raw_subject: Optional[str] = None
    canonical_subject: Optional[str] = None
    raw_predicate: Optional[str] = None
    canonical_predicate: Optional[str] = None


class EvidenceRecord(BaseModel):
    """Persisted provenance record attached to a logical memory lineage."""

    evidence_id: UUID
    lineage_id: UUID
    memory_id: Optional[UUID] = None
    source_name: str = Field(min_length=1)
    author_id: Optional[str] = None
    origin_ref: str = Field(min_length=1)
    correlation_group_id: str = Field(min_length=1)
    evidence_type: EvidenceType
    raw_text: str = Field(min_length=1)
    claim_fingerprint: str = Field(min_length=1)
    item_confidence: float = Field(ge=0.0, le=1.0)
    is_independent: bool = True
    ingested_at: datetime

    @model_validator(mode="after")
    def validate_utc(self) -> "EvidenceRecord":
        self.ingested_at = ensure_utc(self.ingested_at)
        return self


class MemoryRecord(BaseModel):
    """Persisted bitemporal memory slice using half-open [start, end) intervals (None = unbounded)."""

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
    needs_review: bool = False
    confidence: float = Field(ge=0.0, le=1.0)
    rejection_reason: Optional[str] = None
    valid_from: datetime
    valid_to: Optional[datetime] = None
    tx_from: datetime
    tx_to: Optional[datetime] = None
    created_event_id: Optional[UUID] = None

    @model_validator(mode="after")
    def validate_bitemporal_intervals(self) -> "MemoryRecord":
        self.valid_from = ensure_utc(self.valid_from)
        self.tx_from = ensure_utc(self.tx_from)
        if self.valid_to is not None:
            self.valid_to = ensure_utc(self.valid_to)
            if self.valid_from >= self.valid_to:
                raise ValueError("valid_from must be strictly earlier than valid_to.")
        if self.tx_to is not None:
            self.tx_to = ensure_utc(self.tx_to)
            if self.tx_from >= self.tx_to:
                raise ValueError("tx_from must be strictly earlier than tx_to.")
        return self


class EventType(str, Enum):
    """Append-only event sourcing log types."""

    MEMORY_CREATED = "MEMORY_CREATED"
    MEMORY_UPDATED = "MEMORY_UPDATED"
    MEMORY_MODIFIED = "MEMORY_MODIFIED"
    BRANCH_COEXISTED = "BRANCH_COEXISTED"
    CLAIM_QUARANTINED = "CLAIM_QUARANTINED"
    EVENT_REVERTED = "EVENT_REVERTED"
    QUARANTINE_PROMOTED = "QUARANTINE_PROMOTED"
    QUARANTINE_DISMISSED = "QUARANTINE_DISMISSED"
    DEPENDENCY_FLAGGED = "DEPENDENCY_FLAGGED"


class RelationType(str, Enum):
    """Dependency graph edge types (dependent -> dependency)."""

    DEPENDS_ON = "DEPENDS_ON"
    DERIVED_FROM = "DERIVED_FROM"
    VALIDATES = "VALIDATES"


class EdgeRecord(BaseModel):
    """Directed dependency edge pointing from dependent lineage to dependency lineage."""

    edge_id: Optional[UUID] = None
    from_lineage_id: UUID
    to_lineage_id: UUID
    relation_type: RelationType = RelationType.DEPENDS_ON
    active: bool = True


class MemoryEventRecord(BaseModel):
    """Immutable audit log entry supporting compensating rollback."""

    event_id: UUID
    seq_no: Optional[int] = None
    decision: Optional[IngestionDecision] = None
    event_type: EventType
    primary_lineage_id: UUID
    target_event_id: Optional[UUID] = None
    is_reverted: bool = False
    actor: Optional[str] = None
    reason: str = ""
    explanation: dict
    impact_snapshot: list[dict] = Field(default_factory=list)
    before_state: Optional[dict] = None
    after_state: Optional[dict] = None
    created_at: datetime

    @model_validator(mode="after")
    def validate_utc(self) -> "MemoryEventRecord":
        self.created_at = ensure_utc(self.created_at)
        return self


class QuerySnapshotRecord(BaseModel):
    """Cached query snapshot linked to cited lineages for stale-answer detection."""

    snapshot_id: UUID
    question: str
    answer_summary: str
    cited_lineages: list[UUID]
    integrity_state: Literal["VALID", "STALE_ANSWER"] = "VALID"
    created_at: datetime

    @model_validator(mode="after")
    def validate_utc(self) -> "QuerySnapshotRecord":
        self.created_at = ensure_utc(self.created_at)
        return self


class BitemporalQueryRequest(BaseModel):
    """Dual-axis time-travel query across World Time and Knowledge Time."""

    subject: Optional[str] = None
    predicate: Optional[str] = None
    world_time: datetime
    knowledge_time: datetime
    context_filter: Optional[dict[str, list[str]]] = None

    @model_validator(mode="after")
    def validate_utc(self) -> "BitemporalQueryRequest":
        self.world_time = ensure_utc(self.world_time)
        self.knowledge_time = ensure_utc(self.knowledge_time)
        return self


class KnowledgeLagDiff(BaseModel):
    """Difference between what the system believed at T and what it knows now about T."""

    lineage_id: UUID
    subject: str
    predicate: str
    believed_then_value: Optional[str] = None
    known_now_value: Optional[str] = None
    became_true_at: Optional[datetime] = None
    corrected_at_tx: Optional[datetime] = None
    explanation: str = ""


class BitemporalQueryResponse(BaseModel):
    """Time-travel query result plus retroactive Knowledge Lag diffs."""

    world_time: datetime
    knowledge_time: datetime
    memories: list[MemoryRecord] = Field(default_factory=list)
    knowledge_lag_diffs: list[KnowledgeLagDiff] = Field(default_factory=list)


class RollbackRequest(BaseModel):
    """Operator request to execute a compensating rollback event."""

    event_id: UUID
    operator_note: str = Field(min_length=1)
    actor: str = Field(default="operator", min_length=1)
    tx_time: Optional[datetime] = None
    dry_run: bool = False
    confirm_high_impact: bool = False

    @model_validator(mode="after")
    def validate_utc(self) -> "RollbackRequest":
        if self.tx_time is not None:
            self.tx_time = ensure_utc(self.tx_time)
        return self


class RollbackResponse(BaseModel):
    """Result of a compensating rollback without erasing historical records."""

    success: bool = False
    reverted_event_id: UUID
    compensating_event_id: Optional[UUID] = None
    restored_memory_id: Optional[UUID] = None
    healed_lineages: list[UUID] = Field(default_factory=list)
    affected_recheck_lineages: list[UUID] = Field(default_factory=list)
    rejected_reason: Optional[str] = None
    impact_report: Optional[ImpactReport] = None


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


class QuarantineReviewOutcome(str, Enum):
    """Exact two operator review outcomes for quarantined claims."""

    PROMOTE = "PROMOTE"
    DISMISS = "DISMISS"


class QuarantineReviewRequest(BaseModel):
    """Operator review payload for a quarantined evidence item."""

    outcome: QuarantineReviewOutcome
    reviewer: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    operator_approved: bool = False
    verification_evidence: Optional[EvidenceInput] = None
    context_override: Optional[dict[str, list[str]]] = None
    scope_mode_override: Optional[ScopeMode] = None
    confirm_high_impact: bool = False
    reviewed_at: Optional[datetime] = None

    @model_validator(mode="after")
    def validate_utc(self) -> "QuarantineReviewRequest":
        if self.reviewed_at is not None:
            self.reviewed_at = ensure_utc(self.reviewed_at)
        return self


class QuarantineReviewResponse(BaseModel):
    """Auditable outcome of reviewing a quarantined claim."""

    success: bool = False
    evidence_id: UUID
    quarantined_lineage_id: UUID
    quarantined_memory_id: UUID
    original_quarantine_event_id: Optional[UUID] = None
    outcome: QuarantineReviewOutcome
    review_event_id: Optional[UUID] = None
    promoted_ingest_result: Optional[IngestResponse] = None
    rejected_reason: Optional[str] = None


class ClaimExtractionRequest(BaseModel):
    """Natural-language text submission for structured claim extraction (read-only)."""

    raw_text: str = Field(min_length=1)
    source_hint: Optional[str] = None
    context_hint: Optional[dict[str, list[str]]] = None
    reference_time: Optional[datetime] = None

    @model_validator(mode="after")
    def validate_utc(self) -> "ClaimExtractionRequest":
        if self.reference_time is not None:
            self.reference_time = ensure_utc(self.reference_time)
        return self


class ExtractedClaimCandidate(BaseModel):
    """Validated claim candidate produced by an extraction provider.

    Note: extraction_confidence measures extraction certainty only; it must NEVER
    be treated as source reliability, factual truth, or ingestion trust.
    """

    claim: ExtractedClaim
    source_attribution: Optional[str] = None
    evidence_span: str = Field(min_length=1)
    extraction_confidence: float = Field(ge=0.0, le=1.0)
    uncertainty_notes: list[str] = Field(default_factory=list)
    ambiguity_warnings: list[str] = Field(default_factory=list)


class ClaimExtractionResponse(BaseModel):
    """Structured extraction result; extraction never commits memories automatically."""

    candidates: list[ExtractedClaimCandidate] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    model_used: str
    input_length: int
    committed: Literal[False] = False


class ProvenanceSummary(BaseModel):
    """Compact provenance metadata attached to a retrieved memory or conflict."""

    source_names: list[str] = Field(default_factory=list)
    independent_groups_count: int = 0
    total_evidence_count: int = 0
    correlated_duplicate_detected: bool = False


class DependencyCounts(BaseModel):
    """Inbound and outbound dependency edge counts for a memory lineage."""

    depends_on_count: int = 0
    dependents_count: int = 0


class RetrievedMemoryItem(BaseModel):
    """Context-aware retrieved answer or historical slice with explainable ranking."""

    memory_id: UUID
    lineage_id: UUID
    subject: str
    predicate: str
    value: str
    raw_statement: str
    confidence: float = Field(ge=0.0, le=1.0)
    valid_from: datetime
    valid_to: Optional[datetime] = None
    tx_from: datetime
    tx_to: Optional[datetime] = None
    context: dict[str, list[str]] = Field(default_factory=dict)
    scope_mode: ScopeMode
    status: MemoryStatus
    integrity_state: IntegrityState = IntegrityState.VALID
    needs_review: bool = False
    stale_dependency: Optional[str] = None
    provenance: ProvenanceSummary
    dependency_counts: DependencyCounts
    why_ranked: str


class RetrievedConflictItem(BaseModel):
    """Quarantined or rejected conflicting claim matching the retrieved topic."""

    memory_id: UUID
    lineage_id: UUID
    subject: str
    predicate: str
    value: str
    raw_statement: str
    confidence: float = Field(ge=0.0, le=1.0)
    valid_from: datetime
    valid_to: Optional[datetime] = None
    context: dict[str, list[str]] = Field(default_factory=dict)
    scope_mode: ScopeMode
    status: MemoryStatus
    rejection_reason: Optional[str] = None
    provenance: ProvenanceSummary
    dependency_counts: DependencyCounts
    why_ranked: str


class RetrieveRequest(BaseModel):
    """Context-aware and bitemporal retrieval query."""

    query: Optional[str] = None
    subject: Optional[str] = None
    predicate: Optional[str] = None
    context: Optional[dict[str, list[str]]] = None
    as_of: Optional[datetime] = None
    knowledge_time: Optional[datetime] = None
    include_historical: bool = False
    include_conflicts: bool = True
    top_k: int = Field(default=10, ge=1, le=100)

    @model_validator(mode="after")
    def validate_utc(self) -> "RetrieveRequest":
        if self.as_of is not None:
            self.as_of = ensure_utc(self.as_of)
        if self.knowledge_time is not None:
            self.knowledge_time = ensure_utc(self.knowledge_time)
        return self


class RetrieveResponse(BaseModel):
    """Structured retrieval result separating current answers, history, and conflicts."""

    as_of: datetime
    knowledge_time: datetime
    resolved_subject: Optional[str] = None
    resolved_predicate: Optional[str] = None
    resolved_context: Optional[dict[str, list[str]]] = None
    answers: list[RetrievedMemoryItem] = Field(default_factory=list)
    historical: list[RetrievedMemoryItem] = Field(default_factory=list)
    conflicts: list[RetrievedConflictItem] = Field(default_factory=list)


