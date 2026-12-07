export type IngestionDecision =
  | "CREATE"
  | "UPDATE"
  | "MODIFY"
  | "COEXIST"
  | "REJECT";

export type MemoryStatus =
  | "ACTIVE"
  | "SUPERSEDED"
  | "QUARANTINED"
  | "REVERTED";

export type IntegrityState = "VALID" | "NEEDS_RECHECK" | "INVALIDATED";

export type ContextRelation = "DISJOINT" | "OVERLAPPING" | "UNKNOWN";

export type ScopeMode = "EXPLICIT" | "GLOBAL_WILDCARD" | "UNSPECIFIED";

export type EvidenceType =
  | "SIGNED_SPEC"
  | "DIRECT_LOG"
  | "DIRECT_ASSERTION"
  | "HEARSAY_RUMOR";

export type ImpactClassification =
  | "DIRECT"
  | "TRANSITIVE"
  | "CONTEXT_CONFLICT"
  | "TEMPORAL_CONFLICT"
  | "NEEDS_REVIEW";

export type EventType =
  | "MEMORY_CREATED"
  | "MEMORY_UPDATED"
  | "MEMORY_MODIFIED"
  | "BRANCH_COEXISTED"
  | "CLAIM_QUARANTINED"
  | "EVENT_REVERTED"
  | "QUARANTINE_PROMOTED"
  | "QUARANTINE_DISMISSED"
  | "DEPENDENCY_FLAGGED";

export type RelationType = "DEPENDS_ON" | "DERIVED_FROM" | "VALIDATES";

export type QuarantineReviewOutcome = "PROMOTE" | "DISMISS";

export type CriticalityLevel = "NORMAL" | "HIGH";

export type RiskLevel = "NONE" | "LOW" | "MEDIUM" | "HIGH";

export type ContextMap = Record<string, string[]>;

export interface HealthResponse {
  status: string;
  persistence_mode: string;
  memories_count: number;
  events_count: number;
  sources_count: number;
}

export interface DependencyRef {
  subject: string;
  predicate: string;
  relation_type: RelationType;
}

export interface ExtractedClaim {
  subject: string;
  predicate: string;
  object_value: string;
  raw_statement: string;
  context: ContextMap;
  scope_mode: ScopeMode;
  valid_from?: string | null;
  valid_to?: string | null;
  criticality: CriticalityLevel;
  depends_on: DependencyRef[];
}

export interface EvidenceInput {
  source_name: string;
  author_id?: string | null;
  origin_ref: string;
  correlation_group_id?: string | null;
  evidence_type: EvidenceType;
  raw_text: string;
}

export interface IngestClaimRequest {
  claim: ExtractedClaim;
  evidence: EvidenceInput;
  observed_at?: string | null;
  dry_run?: boolean;
  confirm_high_impact?: boolean;
}

export interface ImpactedNode {
  lineage_id: string;
  memory_id: string;
  subject: string;
  predicate: string;
  object_value: string;
  hop_distance: number;
  relation_type: string;
  predicted_integrity: IntegrityState;
  impact_type: ImpactClassification;
  impact_flags: ImpactClassification[];
  reason: string;
}

export interface ImpactReport {
  risk_level: RiskLevel;
  requires_confirmation: boolean;
  cycle_detected: boolean;
  direct_count: number;
  transitive_count: number;
  heuristic_risk_score?: number | null;
  summary: string;
  impacted_memories: ImpactedNode[];
  unaffected_lineages: string[];
  stale_query_ids: string[];
}

export interface TriageExplanation {
  context_relation?: ContextRelation | null;
  context_detail: string;
  new_confidence: number;
  existing_confidence?: number | null;
  correlated_duplicate_detected: boolean;
  rejection_reason?: string | null;
  bitemporal_action: string;
  modify_subtype?: "REFINEMENT" | "ADDITIVE" | null;
  modify_reason?: string | null;
  refined_from_memory_id?: string | null;
  raw_subject?: string | null;
  canonical_subject?: string | null;
  raw_predicate?: string | null;
  canonical_predicate?: string | null;
}

export interface IngestResponse {
  decision: IngestionDecision;
  resulting_status: MemoryStatus;
  committed: boolean;
  event_id?: string | null;
  memory_id?: string | null;
  lineage_id?: string | null;
  extracted_claim: ExtractedClaim;
  explanation: TriageExplanation;
  impact_report: ImpactReport;
}

export interface ClaimExtractionRequest {
  raw_text: string;
  source_hint?: string | null;
  context_hint?: ContextMap | null;
  reference_time?: string | null;
}

export interface ExtractedClaimCandidate {
  claim: ExtractedClaim;
  source_attribution?: string | null;
  evidence_span: string;
  extraction_confidence: number;
  uncertainty_notes: string[];
  ambiguity_warnings: string[];
}

export interface ClaimExtractionResponse {
  candidates: ExtractedClaimCandidate[];
  warnings: string[];
  model_used: string;
  input_length: number;
  committed: false;
}

export interface MemoryRecord {
  memory_id: string;
  lineage_id: string;
  branch_group_id: string;
  subject: string;
  predicate: string;
  object_value: string;
  raw_statement: string;
  context_json: ContextMap;
  scope_mode: ScopeMode;
  criticality: CriticalityLevel;
  status: MemoryStatus;
  integrity_state: IntegrityState;
  needs_review?: boolean;
  confidence: number;
  rejection_reason?: string | null;
  valid_from: string;
  valid_to?: string | null;
  tx_from: string;
  tx_to?: string | null;
  created_event_id?: string | null;
}

export interface EvidenceRecord {
  evidence_id: string;
  lineage_id: string;
  memory_id?: string | null;
  source_name: string;
  author_id?: string | null;
  origin_ref: string;
  correlation_group_id: string;
  evidence_type: EvidenceType;
  raw_text: string;
  claim_fingerprint: string;
  item_confidence: number;
  is_independent: boolean;
  ingested_at: string;
}

export interface EdgeRecord {
  edge_id?: string | null;
  from_lineage_id: string;
  to_lineage_id: string;
  relation_type: RelationType;
  active: boolean;
}

export interface MemoryEventRecord {
  event_id: string;
  seq_no?: number | null;
  decision?: IngestionDecision | null;
  event_type: EventType;
  primary_lineage_id: string;
  target_event_id?: string | null;
  is_reverted: boolean;
  actor?: string | null;
  reason: string;
  explanation: Record<string, unknown>;
  impact_snapshot: Record<string, unknown>[];
  before_state?: Record<string, unknown> | null;
  after_state?: Record<string, unknown> | null;
  created_at: string;
}

export interface BitemporalQueryRequest {
  subject?: string | null;
  predicate?: string | null;
  world_time: string;
  knowledge_time: string;
  context_filter?: ContextMap | null;
}

export interface KnowledgeLagDiff {
  lineage_id: string;
  subject: string;
  predicate: string;
  believed_then_value?: string | null;
  known_now_value?: string | null;
  became_true_at?: string | null;
  corrected_at_tx?: string | null;
  explanation: string;
}

export interface BitemporalQueryResponse {
  world_time: string;
  knowledge_time: string;
  memories: MemoryRecord[];
  knowledge_lag_diffs: KnowledgeLagDiff[];
}

export interface MemoryLineageResponse {
  lineage_id: string;
  open_slices: MemoryRecord[];
  revisions: MemoryRecord[];
  evidence: EvidenceRecord[];
}

export interface MemoryTimelineResponse {
  lineage_id: string;
  revisions: MemoryRecord[];
  events: MemoryEventRecord[];
}

export interface DiscoveredDependent {
  lineage_id: string;
  hop_distance: number;
  relation_type: string;
}

export interface MemoryDependenciesResponse {
  lineage_id: string;
  upstream_dependencies: string[];
  direct_dependents: string[];
  discovered_dependents: DiscoveredDependent[];
  cycle_detected: boolean;
  outgoing_edges: EdgeRecord[];
  incoming_edges: EdgeRecord[];
}

export interface ListMemoriesParams {
  subject?: string;
  predicate?: string;
  status?: MemoryStatus;
  open_tx_only?: boolean;
}

export interface ListEventsParams {
  lineage_id?: string;
  event_type?: EventType;
}

export interface EventDetailResponse {
  event: MemoryEventRecord;
  derived_is_reverted: boolean;
  targeting_events: MemoryEventRecord[];
}

export interface RollbackPayload {
  operator_note: string;
  actor?: string;
  tx_time?: string | null;
  dry_run?: boolean;
  confirm_high_impact?: boolean;
}

export interface RollbackResponse {
  success: boolean;
  reverted_event_id: string;
  compensating_event_id?: string | null;
  restored_memory_id?: string | null;
  healed_lineages: string[];
  affected_recheck_lineages: string[];
  rejected_reason?: string | null;
  impact_report?: ImpactReport | null;
}

export interface QuarantineReviewRequest {
  outcome: QuarantineReviewOutcome;
  reviewer: string;
  reason: string;
  operator_approved?: boolean;
  verification_evidence?: EvidenceInput | null;
  context_override?: ContextMap | null;
  scope_mode_override?: ScopeMode | null;
  confirm_high_impact?: boolean;
  reviewed_at?: string | null;
}

export interface QuarantineReviewResponse {
  success: boolean;
  evidence_id: string;
  quarantined_lineage_id: string;
  quarantined_memory_id: string;
  original_quarantine_event_id?: string | null;
  outcome: QuarantineReviewOutcome;
  review_event_id?: string | null;
  promoted_ingest_result?: IngestResponse | null;
  rejected_reason?: string | null;
}

export interface QuarantineItem {
  memory: MemoryRecord;
  evidence: EvidenceRecord[];
  original_quarantine_event_id?: string | null;
  reviewed: boolean;
  review_event?: MemoryEventRecord | null;
}

export type NovaPayMaxStep = 5 | 6;

export interface DemoSeedRequest {
  max_step?: NovaPayMaxStep;
}

export interface DemoSeedResponse {
  seeded: boolean;
  scenario: "novapay";
  completed_through_step: NovaPayMaxStep;
  steps_executed: number;
  memories_count: number;
  events_count: number;
  sources_count: number;
  auth_lineage_id: string;
  erroneous_event_id: string;
  erroneous_memory_id: string;
  quarantined_count: number;
  rollback_executed: boolean;
}

export interface DemoResetResponse {
  reset: boolean;
  persistence_mode: "in_memory";
  memories_count: number;
  events_count: number;
  sources_count: number;
}

export interface AuthUser {
  sub: string;
  email: string;
  name?: string | null;
  picture?: string | null;
}

export interface ProvenanceSummary {
  source_names: string[];
  independent_groups_count: number;
  total_evidence_count: number;
  correlated_duplicate_detected: boolean;
}

export interface DependencyCounts {
  depends_on_count: number;
  dependents_count: number;
}

export interface RetrievedMemoryItem {
  memory_id: string;
  lineage_id: string;
  subject: string;
  predicate: string;
  value: string;
  raw_statement: string;
  confidence: number;
  valid_from: string;
  valid_to?: string | null;
  tx_from: string;
  tx_to?: string | null;
  context: ContextMap;
  scope_mode: ScopeMode;
  status: MemoryStatus;
  integrity_state: IntegrityState;
  needs_review?: boolean;
  stale_dependency?: string | null;
  provenance: ProvenanceSummary;
  dependency_counts: DependencyCounts;
  why_ranked: string;
}

export interface RetrievedConflictItem {
  memory_id: string;
  lineage_id: string;
  subject: string;
  predicate: string;
  value: string;
  raw_statement: string;
  confidence: number;
  valid_from: string;
  valid_to?: string | null;
  context: ContextMap;
  scope_mode: ScopeMode;
  status: MemoryStatus;
  rejection_reason?: string | null;
  provenance: ProvenanceSummary;
  dependency_counts: DependencyCounts;
  why_ranked: string;
}

export interface RetrieveRequest {
  query?: string | null;
  subject?: string | null;
  predicate?: string | null;
  context?: ContextMap | null;
  as_of?: string | null;
  knowledge_time?: string | null;
  include_historical?: boolean;
  include_conflicts?: boolean;
  top_k?: number;
}

export interface RetrieveResponse {
  as_of: string;
  knowledge_time: string;
  resolved_subject?: string | null;
  resolved_predicate?: string | null;
  resolved_context?: ContextMap | null;
  answers: RetrievedMemoryItem[];
  historical: RetrievedMemoryItem[];
  conflicts: RetrievedConflictItem[];
}

export interface PythonDemoStepResult {
  step_number: number;
  step_kind: "INGEST" | "QUERY";
  title: string;
  raw_input: string;
  source_name: string;
  source_trust: number;
  decision?: IngestionDecision | null;
  resulting_status?: MemoryStatus | null;
  plain_reason: string;
  confidence: number;
  impact_summary: string;
  subject: string;
  predicate: string;
  before_value?: string | null;
  after_value?: string | null;
  context: ContextMap;
  valid_from: string;
  valid_to?: string | null;
  event_id?: string | null;
  memory_id?: string | null;
  lineage_id?: string | null;
  explanation: TriageExplanation;
  impact_report: ImpactReport;
}

export interface PythonRetrievalSnapshot {
  label: string;
  as_of: string;
  result: RetrieveResponse;
}

export interface PythonDemoSeedResponse {
  seeded: boolean;
  scenario: "python";
  memories_count: number;
  events_count: number;
  sources_count: number;
  quarantined_count: number;
  runtime_lineage_id: string;
  billing_lineage_id: string;
  steps: PythonDemoStepResult[];
  knowledge_lag: KnowledgeLagDiff[];
  retrieval_snapshots: PythonRetrievalSnapshot[];
}

export interface AuthConfigResponse {
  auth_enabled: boolean;
  google_client_id?: string | null;
}

export interface AuthSessionResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: AuthUser;
}

export interface AuthMeResponse {
  auth_enabled: boolean;
  user?: AuthUser | null;
}

