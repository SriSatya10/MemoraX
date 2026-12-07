"""Deterministic four-way memory triage kernel for MemoraX.

Orchestrates:
1. Context normalization & three-way comparison (DISJOINT / OVERLAPPING / UNKNOWN)
2. Configurable trust & correlated-evidence assessment
3. Bitemporal forward / retroactive slicing
4. Read-only pre-commit impact simulation & high-impact confirmation gating
5. Atomic persistence of memories, evidence, dependency edges, and events

Decisions cover: CREATE, UPDATE, MODIFY, COEXIST, REJECT.
Lifecycle statuses are strictly: ACTIVE, SUPERSEDED, QUARANTINED, REVERTED.
"""

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID, uuid4

from app.models.schemas import (
    ContextEnvelope,
    ContextRelation,
    EventType,
    EvidenceInput,
    EvidenceRecord,
    ExtractedClaim,
    ImpactReport,
    IngestClaimRequest,
    IngestResponse,
    IngestionDecision,
    IntegrityState,
    MemoryEventRecord,
    MemoryRecord,
    MemoryStatus,
    RelationType,
    ScopeMode,
    TriageExplanation,
    ensure_utc,
)
from app.repositories.base import MemoryRepository
from app.services.canonicalizer import (
    canonicalize_predicate,
    canonicalize_subject,
    resolve_storage_predicate,
    resolve_storage_subject,
)
from app.services.context_engine import classify_context, normalize_envelope
from app.services.event_ledger import EventLedger
from app.services.impact_simulator import DependencyImpactSimulator
from app.services.predicate_registry import (
    classify_modification,
    compute_additive_union,
    get_predicate_cardinality,
    load_predicate_registry,
)
from app.services.temporal_engine import TemporalEngine, intervals_overlap
from app.services.trust_engine import (
    ExistingEvidenceView,
    assess_incoming_trust,
    compute_claim_fingerprint,
)


class TriageError(Exception):
    """Base exception for deterministic triage failures."""


class UnknownSourceError(TriageError):
    """Raised when an incoming claim cites an unconfigured source name."""


def _empty_impact_report(summary: str = "No downstream dependencies affected.") -> ImpactReport:
    return ImpactReport(
        risk_level="NONE",
        requires_confirmation=False,
        cycle_detected=False,
        direct_count=0,
        transitive_count=0,
        heuristic_risk_score=0,
        summary=summary,
        impacted_memories=[],
        unaffected_lineages=[],
        stale_query_ids=[],
    )


def _values_equivalent(val1: str, val2: str) -> bool:
    return val1.strip().lower() == val2.strip().lower()


class TriageKernel:
    """Deterministic four-way ingestion governance orchestrator."""

    def __init__(
        self,
        repo: MemoryRepository,
        temporal: Optional[TemporalEngine] = None,
        simulator: Optional[DependencyImpactSimulator] = None,
        ledger: Optional[EventLedger] = None,
        taxonomy: Optional[dict] = None,
        predicate_registry: Optional[dict] = None,
        entity_aliases: Optional[dict] = None,
    ) -> None:
        self._repo = repo
        self._taxonomy = taxonomy
        self._predicate_registry = (
            predicate_registry if predicate_registry is not None else load_predicate_registry()
        )
        self._entity_aliases = entity_aliases
        self._temporal = temporal or TemporalEngine(repo, taxonomy=taxonomy)
        self._simulator = simulator or DependencyImpactSimulator(repo, taxonomy=taxonomy)
        self._ledger = ledger or EventLedger(repo)

    def _to_evidence_views(self, records: list[EvidenceRecord]) -> list[ExistingEvidenceView]:
        return [
            ExistingEvidenceView(
                claim_fingerprint=r.claim_fingerprint,
                origin_ref=r.origin_ref,
                correlation_group_id=r.correlation_group_id,
                author_id=r.author_id,
                item_confidence=r.item_confidence,
                is_independent=r.is_independent,
            )
            for r in records
        ]

    def _build_evidence_record(
        self,
        lineage_id: UUID,
        memory_id: Optional[UUID],
        evidence: EvidenceInput,
        claim_fingerprint: str,
        item_confidence: float,
        is_independent: bool,
        ingested_at: datetime,
    ) -> EvidenceRecord:
        return EvidenceRecord(
            evidence_id=uuid4(),
            lineage_id=lineage_id,
            memory_id=memory_id,
            source_name=evidence.source_name,
            author_id=evidence.author_id,
            origin_ref=evidence.origin_ref,
            correlation_group_id=evidence.correlation_group_id or evidence.origin_ref,
            evidence_type=evidence.evidence_type,
            raw_text=evidence.raw_text,
            claim_fingerprint=claim_fingerprint,
            item_confidence=item_confidence,
            is_independent=is_independent,
            ingested_at=ingested_at,
        )

    def _wire_dependencies(
        self,
        from_lineage_id: UUID,
        claim: ExtractedClaim,
        from_env: ContextEnvelope,
    ) -> None:
        """Resolve ExtractedClaim.depends_on references into active dependency edges."""
        active_open = self._repo.find_memories(
            status=MemoryStatus.ACTIVE,
            open_tx_only=True,
        )
        for dep in claim.depends_on:
            dep_subj = canonicalize_subject(dep.subject, entity_aliases=self._entity_aliases)
            dep_pred = canonicalize_predicate(dep.predicate, predicate_registry=self._predicate_registry)
            candidates = [
                m
                for m in active_open
                if canonicalize_subject(m.subject, entity_aliases=self._entity_aliases) == dep_subj
                and canonicalize_predicate(m.predicate, predicate_registry=self._predicate_registry) == dep_pred
            ]
            if not candidates:
                continue

            # Prefer matching/overlapping context lineage if multiple branches exist
            chosen_lineage: Optional[UUID] = None
            seen: set[UUID] = set()
            for cand in candidates:
                if cand.lineage_id in seen:
                    continue
                seen.add(cand.lineage_id)
                cand_env = normalize_envelope(
                    cand.context_json, cand.scope_mode, taxonomy=self._taxonomy
                )
                if classify_context(from_env, cand_env, taxonomy=self._taxonomy).relation == ContextRelation.OVERLAPPING:
                    chosen_lineage = cand.lineage_id
                    break

            if chosen_lineage is None:
                chosen_lineage = candidates[0].lineage_id

            existing_out = self._repo.get_outgoing_edges(from_lineage_id, active_only=True)
            already_linked = any(
                e.to_lineage_id == chosen_lineage and e.relation_type.value == dep.relation_type
                for e in existing_out
            )
            if not already_linked:
                self._simulator.add_dependency(
                    from_lineage_id=from_lineage_id,
                    to_lineage_id=chosen_lineage,
                    relation_type=RelationType(dep.relation_type),
                )

    def _select_target_slice(
        self,
        slices: list[MemoryRecord],
        v_from: datetime,
        v_to: Optional[datetime],
    ) -> MemoryRecord:
        overlapping = [
            s for s in slices if intervals_overlap(v_from, v_to, s.valid_from, s.valid_to)
        ]
        pool = overlapping if overlapping else slices
        active_pool = [s for s in pool if s.status == MemoryStatus.ACTIVE]
        chosen_pool = active_pool if active_pool else pool
        return max(chosen_pool, key=lambda s: s.valid_from)

    def _persist_quarantine(
        self,
        req: IngestClaimRequest,
        storage_subject: str,
        storage_predicate: str,
        canon_subject: str,
        canon_predicate: str,
        normalized_env: ContextEnvelope,
        claim_fp: str,
        v_from: datetime,
        v_to: Optional[datetime],
        tx_now: datetime,
        confidence: float,
        is_independent: bool,
        correlated_dup: bool,
        rejection_reason: str,
        context_relation: Optional[ContextRelation],
        context_detail: str,
        existing_confidence: Optional[float],
        impact_report: ImpactReport,
    ) -> IngestResponse:
        event_id = uuid4()
        q_lineage_id = uuid4()
        q_memory_id = uuid4()
        q_branch_group_id = uuid4()
        actor = req.evidence.author_id or req.evidence.source_name

        q_record = MemoryRecord(
            memory_id=q_memory_id,
            lineage_id=q_lineage_id,
            branch_group_id=q_branch_group_id,
            subject=storage_subject,
            predicate=storage_predicate,
            object_value=req.claim.object_value,
            raw_statement=req.claim.raw_statement,
            context_json=normalized_env.attrs,
            scope_mode=normalized_env.scope_mode,
            criticality=req.claim.criticality,
            status=MemoryStatus.QUARANTINED,
            integrity_state=IntegrityState.VALID,
            confidence=confidence,
            rejection_reason=rejection_reason,
            valid_from=v_from,
            valid_to=v_to,
            tx_from=tx_now,
            tx_to=None,
            created_event_id=event_id,
        )

        ev_record = self._build_evidence_record(
            lineage_id=q_lineage_id,
            memory_id=q_memory_id,
            evidence=req.evidence,
            claim_fingerprint=claim_fp,
            item_confidence=confidence,
            is_independent=is_independent,
            ingested_at=tx_now,
        )

        explanation = TriageExplanation(
            context_relation=context_relation,
            context_detail=context_detail,
            new_confidence=confidence,
            existing_confidence=existing_confidence,
            correlated_duplicate_detected=correlated_dup,
            rejection_reason=rejection_reason,
            bitemporal_action="QUARANTINED_ON_REJECT",
            raw_subject=req.claim.subject,
            canonical_subject=canon_subject,
            raw_predicate=req.claim.predicate,
            canonical_predicate=canon_predicate,
        )

        with self._repo.transaction():
            self._repo.create_memory(q_record)
            self._repo.add_evidence(ev_record)
            self._ledger.append_event(
                MemoryEventRecord(
                    event_id=event_id,
                    decision=IngestionDecision.REJECT,
                    event_type=EventType.CLAIM_QUARANTINED,
                    primary_lineage_id=q_lineage_id,
                    actor=actor,
                    reason=rejection_reason,
                    explanation=explanation.model_dump(mode="json"),
                    before_state=None,
                    after_state=q_record.model_dump(mode="json"),
                    created_at=tx_now,
                )
            )

        return IngestResponse(
            decision=IngestionDecision.REJECT,
            resulting_status=MemoryStatus.QUARANTINED,
            committed=True,
            event_id=event_id,
            memory_id=q_memory_id,
            lineage_id=q_lineage_id,
            extracted_claim=req.claim,
            explanation=explanation,
            impact_report=impact_report,
        )

    def ingest(self, req: IngestClaimRequest) -> IngestResponse:
        """Run the deterministic four-way ingestion decision and optional atomic commit."""
        tx_now = ensure_utc(req.observed_at) if req.observed_at is not None else datetime.now(timezone.utc)
        v_from = ensure_utc(req.claim.valid_from) if req.claim.valid_from is not None else tx_now
        v_to = ensure_utc(req.claim.valid_to) if req.claim.valid_to is not None else None

        source = self._repo.get_source(req.evidence.source_name)
        if source is None:
            raise UnknownSourceError(
                f"Unknown source '{req.evidence.source_name}'. Configure source priors before ingestion."
            )

        incoming_env = normalize_envelope(
            req.claim.context, req.claim.scope_mode, taxonomy=self._taxonomy
        )
        raw_subject = req.claim.subject
        raw_predicate = req.claim.predicate
        canon_subject = canonicalize_subject(raw_subject, entity_aliases=self._entity_aliases)
        canon_predicate = canonicalize_predicate(
            raw_predicate, predicate_registry=self._predicate_registry
        )
        storage_subject = resolve_storage_subject(raw_subject, entity_aliases=self._entity_aliases)
        storage_predicate = resolve_storage_predicate(
            raw_predicate, predicate_registry=self._predicate_registry
        )
        storage_claim = req.claim.model_copy(
            update={"subject": storage_subject, "predicate": storage_predicate}
        )

        claim_fp = compute_claim_fingerprint(
            canon_subject,
            canon_predicate,
            req.claim.object_value,
            incoming_env.attrs,
        )
        fp_evidence_views = self._to_evidence_views(
            self._repo.list_evidence_by_fingerprint(claim_fp)
        )
        actor = req.evidence.author_id or req.evidence.source_name

        # Retrieve open-tx non-quarantined/non-reverted logical memories matching canonical (subject, predicate)
        open_candidates = [
            m
            for m in self._repo.find_memories(open_tx_only=True)
            if m.status in (MemoryStatus.ACTIVE, MemoryStatus.SUPERSEDED)
            and canonicalize_subject(m.subject, entity_aliases=self._entity_aliases) == canon_subject
            and canonicalize_predicate(m.predicate, predicate_registry=self._predicate_registry)
            == canon_predicate
        ]

        # ------------------------------------------------------------------
        # PATH 1: No matching logical memory exists -> CREATE (or REJECT)
        # ------------------------------------------------------------------
        if not open_candidates:
            trust = assess_incoming_trust(
                source=source,
                evidence=req.evidence,
                claim_fingerprint=claim_fp,
                existing_records=fp_evidence_views,
                conflicting_active_confidence=None,
                is_high_impact=(req.claim.criticality == "HIGH"),
            )
            impact = _empty_impact_report("No existing logical memory; creating initial lineage.")

            if not trust.passes_gate:
                if req.dry_run:
                    return IngestResponse(
                        decision=IngestionDecision.REJECT,
                        resulting_status=MemoryStatus.QUARANTINED,
                        committed=False,
                        extracted_claim=req.claim,
                        explanation=TriageExplanation(
                            context_relation=None,
                            context_detail="No existing memory to compare context.",
                            new_confidence=trust.effective_confidence,
                            existing_confidence=None,
                            correlated_duplicate_detected=trust.correlated_duplicate_detected,
                            rejection_reason=trust.rejection_reason,
                            bitemporal_action="DRY_RUN_QUARANTINE_PREVIEW",
                            raw_subject=raw_subject,
                            canonical_subject=canon_subject,
                            raw_predicate=raw_predicate,
                            canonical_predicate=canon_predicate,
                        ),
                        impact_report=impact,
                    )
                return self._persist_quarantine(
                    req=req,
                    storage_subject=storage_subject,
                    storage_predicate=storage_predicate,
                    canon_subject=canon_subject,
                    canon_predicate=canon_predicate,
                    normalized_env=incoming_env,
                    claim_fp=claim_fp,
                    v_from=v_from,
                    v_to=v_to,
                    tx_now=tx_now,
                    confidence=trust.effective_confidence,
                    is_independent=trust.is_independent,
                    correlated_dup=trust.correlated_duplicate_detected,
                    rejection_reason=trust.rejection_reason or "TRUST_GATE_FAILED",
                    context_relation=None,
                    context_detail="No existing memory to compare context.",
                    existing_confidence=None,
                    impact_report=impact,
                )

            explanation = TriageExplanation(
                context_relation=None,
                context_detail="No existing logical memory found for subject+predicate.",
                new_confidence=trust.effective_confidence,
                existing_confidence=None,
                correlated_duplicate_detected=trust.correlated_duplicate_detected,
                rejection_reason=None,
                bitemporal_action="DRY_RUN_CREATE_PREVIEW" if req.dry_run else "CREATED_INITIAL_SLICE",
                raw_subject=raw_subject,
                canonical_subject=canon_subject,
                raw_predicate=raw_predicate,
                canonical_predicate=canon_predicate,
            )
            initial_status = (
                MemoryStatus.SUPERSEDED
                if (v_to is not None and v_to <= tx_now)
                else MemoryStatus.ACTIVE
            )
            if req.dry_run:
                return IngestResponse(
                    decision=IngestionDecision.CREATE,
                    resulting_status=initial_status,
                    committed=False,
                    extracted_claim=req.claim,
                    explanation=explanation,
                    impact_report=impact,
                )

            event_id = uuid4()
            lineage_id = uuid4()
            branch_group_id = uuid4()
            with self._repo.transaction():
                created_mem = self._temporal.create_initial_slice(
                    claim=storage_claim,
                    confidence=trust.effective_confidence,
                    valid_from=v_from,
                    valid_to=v_to,
                    tx_from=tx_now,
                    lineage_id=lineage_id,
                    branch_group_id=branch_group_id,
                    status=initial_status,
                    created_event_id=event_id,
                )
                self._repo.add_evidence(
                    self._build_evidence_record(
                        lineage_id=lineage_id,
                        memory_id=created_mem.memory_id,
                        evidence=req.evidence,
                        claim_fingerprint=claim_fp,
                        item_confidence=trust.item_confidence,
                        is_independent=trust.is_independent,
                        ingested_at=tx_now,
                    )
                )
                self._wire_dependencies(lineage_id, req.claim, incoming_env)
                self._ledger.append_event(
                    MemoryEventRecord(
                        event_id=event_id,
                        decision=IngestionDecision.CREATE,
                        event_type=EventType.MEMORY_CREATED,
                        primary_lineage_id=lineage_id,
                        actor=actor,
                        reason=trust.explanation,
                        explanation=explanation.model_dump(mode="json"),
                        before_state=None,
                        after_state=created_mem.model_dump(mode="json"),
                        created_at=tx_now,
                    )
                )

            return IngestResponse(
                decision=IngestionDecision.CREATE,
                resulting_status=initial_status,
                committed=True,
                event_id=event_id,
                memory_id=created_mem.memory_id,
                lineage_id=lineage_id,
                extracted_claim=req.claim,
                explanation=explanation,
                impact_report=impact,
            )

        # ------------------------------------------------------------------
        # PATH 2: Existing candidates found -> Classify Context per Lineage
        # ------------------------------------------------------------------
        by_lineage: dict[UUID, list[MemoryRecord]] = {}
        for rec in open_candidates:
            by_lineage.setdefault(rec.lineage_id, []).append(rec)

        overlapping_branches: list[tuple[UUID, list[MemoryRecord], str]] = []
        disjoint_details: list[str] = []

        for lin_id, slices in by_lineage.items():
            rep = self._select_target_slice(slices, v_from, v_to)
            rep_env = normalize_envelope(rep.context_json, rep.scope_mode, taxonomy=self._taxonomy)
            ctx_cmp = classify_context(incoming_env, rep_env, taxonomy=self._taxonomy)

            if ctx_cmp.relation == ContextRelation.UNKNOWN:
                # Ambiguous context must NEVER be treated as DISJOINT or silently overwrite
                impact = _empty_impact_report("Ambiguous context prevented safe resolution.")
                if req.dry_run:
                    return IngestResponse(
                        decision=IngestionDecision.REJECT,
                        resulting_status=MemoryStatus.QUARANTINED,
                        committed=False,
                        extracted_claim=req.claim,
                        explanation=TriageExplanation(
                            context_relation=ContextRelation.UNKNOWN,
                            context_detail=ctx_cmp.detail,
                            new_confidence=source.reliability_prior,
                            existing_confidence=rep.confidence,
                            correlated_duplicate_detected=False,
                            rejection_reason="AMBIGUOUS_CONTEXT_SCOPE",
                            bitemporal_action="DRY_RUN_QUARANTINE_PREVIEW",
                            raw_subject=raw_subject,
                            canonical_subject=canon_subject,
                            raw_predicate=raw_predicate,
                            canonical_predicate=canon_predicate,
                        ),
                        impact_report=impact,
                    )
                trust_ambig = assess_incoming_trust(
                    source=source,
                    evidence=req.evidence,
                    claim_fingerprint=claim_fp,
                    existing_records=fp_evidence_views,
                    conflicting_active_confidence=None,
                )
                return self._persist_quarantine(
                    req=req,
                    storage_subject=storage_subject,
                    storage_predicate=storage_predicate,
                    canon_subject=canon_subject,
                    canon_predicate=canon_predicate,
                    normalized_env=incoming_env,
                    claim_fp=claim_fp,
                    v_from=v_from,
                    v_to=v_to,
                    tx_now=tx_now,
                    confidence=trust_ambig.item_confidence,
                    is_independent=trust_ambig.is_independent,
                    correlated_dup=trust_ambig.correlated_duplicate_detected,
                    rejection_reason="AMBIGUOUS_CONTEXT_SCOPE",
                    context_relation=ContextRelation.UNKNOWN,
                    context_detail=ctx_cmp.detail,
                    existing_confidence=rep.confidence,
                    impact_report=impact,
                )

            if ctx_cmp.relation == ContextRelation.DISJOINT:
                disjoint_details.append(ctx_cmp.detail)
                continue

            # OVERLAPPING
            if (
                ctx_cmp.sub_relation == "GLOBAL_VS_SPECIFIC"
                and rep_env.scope_mode == ScopeMode.GLOBAL_WILDCARD
                and incoming_env.scope_mode == ScopeMode.EXPLICIT
            ):
                disjoint_details.append("Scoped override of global wildcard baseline.")
                continue

            overlapping_branches.append((lin_id, slices, ctx_cmp.detail))

        # ------------------------------------------------------------------
        # PATH 2A: All branches demonstrably DISJOINT -> COEXIST (or REJECT)
        # ------------------------------------------------------------------
        if not overlapping_branches:
            trust = assess_incoming_trust(
                source=source,
                evidence=req.evidence,
                claim_fingerprint=claim_fp,
                existing_records=fp_evidence_views,
                conflicting_active_confidence=None,
                is_high_impact=(req.claim.criticality == "HIGH"),
            )
            ctx_summary = "; ".join(disjoint_details) if disjoint_details else "Disjoint reality branch."
            impact = _empty_impact_report("New disjoint context branch; existing branches unaffected.")

            if not trust.passes_gate:
                if req.dry_run:
                    return IngestResponse(
                        decision=IngestionDecision.REJECT,
                        resulting_status=MemoryStatus.QUARANTINED,
                        committed=False,
                        extracted_claim=req.claim,
                        explanation=TriageExplanation(
                            context_relation=ContextRelation.DISJOINT,
                            context_detail=ctx_summary,
                            new_confidence=trust.effective_confidence,
                            existing_confidence=None,
                            correlated_duplicate_detected=trust.correlated_duplicate_detected,
                            rejection_reason=trust.rejection_reason,
                            bitemporal_action="DRY_RUN_QUARANTINE_PREVIEW",
                            raw_subject=raw_subject,
                            canonical_subject=canon_subject,
                            raw_predicate=raw_predicate,
                            canonical_predicate=canon_predicate,
                        ),
                        impact_report=impact,
                    )
                return self._persist_quarantine(
                    req=req,
                    storage_subject=storage_subject,
                    storage_predicate=storage_predicate,
                    canon_subject=canon_subject,
                    canon_predicate=canon_predicate,
                    normalized_env=incoming_env,
                    claim_fp=claim_fp,
                    v_from=v_from,
                    v_to=v_to,
                    tx_now=tx_now,
                    confidence=trust.effective_confidence,
                    is_independent=trust.is_independent,
                    correlated_dup=trust.correlated_duplicate_detected,
                    rejection_reason=trust.rejection_reason or "TRUST_GATE_FAILED",
                    context_relation=ContextRelation.DISJOINT,
                    context_detail=ctx_summary,
                    existing_confidence=None,
                    impact_report=impact,
                )

            explanation = TriageExplanation(
                context_relation=ContextRelation.DISJOINT,
                context_detail=ctx_summary,
                new_confidence=trust.effective_confidence,
                existing_confidence=None,
                correlated_duplicate_detected=trust.correlated_duplicate_detected,
                rejection_reason=None,
                bitemporal_action="DRY_RUN_COEXIST_PREVIEW" if req.dry_run else "CREATED_COEXISTING_BRANCH",
                raw_subject=raw_subject,
                canonical_subject=canon_subject,
                raw_predicate=raw_predicate,
                canonical_predicate=canon_predicate,
            )
            initial_status = (
                MemoryStatus.SUPERSEDED
                if (v_to is not None and v_to <= tx_now)
                else MemoryStatus.ACTIVE
            )
            if req.dry_run:
                return IngestResponse(
                    decision=IngestionDecision.COEXIST,
                    resulting_status=initial_status,
                    committed=False,
                    extracted_claim=req.claim,
                    explanation=explanation,
                    impact_report=impact,
                )

            event_id = uuid4()
            new_lineage_id = uuid4()
            shared_branch_group_id = open_candidates[0].branch_group_id
            with self._repo.transaction():
                created_mem = self._temporal.create_initial_slice(
                    claim=storage_claim,
                    confidence=trust.effective_confidence,
                    valid_from=v_from,
                    valid_to=v_to,
                    tx_from=tx_now,
                    lineage_id=new_lineage_id,
                    branch_group_id=shared_branch_group_id,
                    status=initial_status,
                    created_event_id=event_id,
                )
                self._repo.add_evidence(
                    self._build_evidence_record(
                        lineage_id=new_lineage_id,
                        memory_id=created_mem.memory_id,
                        evidence=req.evidence,
                        claim_fingerprint=claim_fp,
                        item_confidence=trust.item_confidence,
                        is_independent=trust.is_independent,
                        ingested_at=tx_now,
                    )
                )
                self._wire_dependencies(new_lineage_id, req.claim, incoming_env)
                self._ledger.append_event(
                    MemoryEventRecord(
                        event_id=event_id,
                        decision=IngestionDecision.COEXIST,
                        event_type=EventType.BRANCH_COEXISTED,
                        primary_lineage_id=new_lineage_id,
                        actor=actor,
                        reason=ctx_summary,
                        explanation=explanation.model_dump(mode="json"),
                        before_state=None,
                        after_state=created_mem.model_dump(mode="json"),
                        created_at=tx_now,
                    )
                )

            return IngestResponse(
                decision=IngestionDecision.COEXIST,
                resulting_status=initial_status,
                committed=True,
                event_id=event_id,
                memory_id=created_mem.memory_id,
                lineage_id=new_lineage_id,
                extracted_claim=req.claim,
                explanation=explanation,
                impact_report=impact,
            )

        # ------------------------------------------------------------------
        # PATH 2B: OVERLAPPING compatible context -> MODIFY, UPDATE, or REJECT
        # ------------------------------------------------------------------
        target_lineage_id, target_slices, overlap_detail = overlapping_branches[0]
        target_slice = self._select_target_slice(target_slices, v_from, v_to)
        lineage_evidence_views = self._to_evidence_views(
            self._repo.list_evidence_for_lineage(target_lineage_id)
        )
        # Combine lineage evidence + fingerprint evidence for correlation checking
        combined_ev_views = lineage_evidence_views + fp_evidence_views
        cardinality = get_predicate_cardinality(req.claim.predicate, self._predicate_registry)
        already_present_many = (
            cardinality == "MANY"
            and not compute_additive_union(target_slice.object_value, req.claim.object_value)[0]
        )

        # 2B-i: Same-value (or already-present MANY item) claim -> attach evidence without creating new slice
        if _values_equivalent(req.claim.object_value, target_slice.object_value) or already_present_many:
            trust = assess_incoming_trust(
                source=source,
                evidence=req.evidence,
                claim_fingerprint=claim_fp,
                existing_records=combined_ev_views,
                conflicting_active_confidence=None,
                is_high_impact=False,
            )
            impact = _empty_impact_report("Same-value evidence attachment; no memory value change.")

            if not trust.passes_gate:
                if req.dry_run:
                    return IngestResponse(
                        decision=IngestionDecision.REJECT,
                        resulting_status=MemoryStatus.QUARANTINED,
                        committed=False,
                        extracted_claim=req.claim,
                        explanation=TriageExplanation(
                            context_relation=ContextRelation.OVERLAPPING,
                            context_detail=overlap_detail,
                            new_confidence=trust.effective_confidence,
                            existing_confidence=target_slice.confidence,
                            correlated_duplicate_detected=trust.correlated_duplicate_detected,
                            rejection_reason=trust.rejection_reason,
                            bitemporal_action="DRY_RUN_QUARANTINE_PREVIEW",
                            raw_subject=raw_subject,
                            canonical_subject=canon_subject,
                            raw_predicate=raw_predicate,
                            canonical_predicate=canon_predicate,
                        ),
                        impact_report=impact,
                    )
                return self._persist_quarantine(
                    req=req,
                    storage_subject=storage_subject,
                    storage_predicate=storage_predicate,
                    canon_subject=canon_subject,
                    canon_predicate=canon_predicate,
                    normalized_env=incoming_env,
                    claim_fp=claim_fp,
                    v_from=v_from,
                    v_to=v_to,
                    tx_now=tx_now,
                    confidence=trust.effective_confidence,
                    is_independent=trust.is_independent,
                    correlated_dup=trust.correlated_duplicate_detected,
                    rejection_reason=trust.rejection_reason or "INSUFFICIENT_SOURCE_CONFIDENCE",
                    context_relation=ContextRelation.OVERLAPPING,
                    context_detail=overlap_detail,
                    existing_confidence=target_slice.confidence,
                    impact_report=impact,
                )

            explanation = TriageExplanation(
                context_relation=ContextRelation.OVERLAPPING,
                context_detail=overlap_detail,
                new_confidence=trust.effective_confidence,
                existing_confidence=target_slice.confidence,
                correlated_duplicate_detected=trust.correlated_duplicate_detected,
                rejection_reason=None,
                bitemporal_action="EVIDENCE_ATTACHED_NO_VALUE_CHANGE",
                raw_subject=raw_subject,
                canonical_subject=canon_subject,
                raw_predicate=raw_predicate,
                canonical_predicate=canon_predicate,
            )
            if req.dry_run:
                return IngestResponse(
                    decision=IngestionDecision.UPDATE,
                    resulting_status=target_slice.status,
                    committed=False,
                    memory_id=target_slice.memory_id,
                    lineage_id=target_lineage_id,
                    extracted_claim=req.claim,
                    explanation=explanation,
                    impact_report=impact,
                )

            event_id = uuid4()
            with self._repo.transaction():
                ev = self._build_evidence_record(
                    lineage_id=target_lineage_id,
                    memory_id=target_slice.memory_id,
                    evidence=req.evidence,
                    claim_fingerprint=claim_fp,
                    item_confidence=trust.item_confidence,
                    is_independent=trust.is_independent,
                    ingested_at=tx_now,
                )
                self._repo.add_evidence(ev)
                self._ledger.append_event(
                    MemoryEventRecord(
                        event_id=event_id,
                        decision=IngestionDecision.UPDATE,
                        event_type=EventType.MEMORY_UPDATED,
                        primary_lineage_id=target_lineage_id,
                        actor=actor,
                        reason=(
                            "Correlated duplicate evidence attached without boosting independence."
                            if trust.correlated_duplicate_detected
                            else "Independent supporting evidence attached without value change."
                        ),
                        explanation=explanation.model_dump(mode="json"),
                        before_state=target_slice.model_dump(mode="json"),
                        after_state=target_slice.model_dump(mode="json"),
                        created_at=tx_now,
                    )
                )

            return IngestResponse(
                decision=IngestionDecision.UPDATE,
                resulting_status=target_slice.status,
                committed=True,
                event_id=event_id,
                memory_id=target_slice.memory_id,
                lineage_id=target_lineage_id,
                extracted_claim=req.claim,
                explanation=explanation,
                impact_report=impact,
            )

        # 2B-ii: Check non-contradictory MODIFY (REFINEMENT / ADDITIVE) vs conflicting UPDATE
        mod_match = classify_modification(
            existing_value=target_slice.object_value,
            incoming_value=req.claim.object_value,
            cardinality=cardinality,
        )

        direct_deps = self._simulator.get_dependents(target_lineage_id)
        is_high_impact = (
            target_slice.criticality == "HIGH"
            or req.claim.criticality == "HIGH"
            or len(direct_deps) > 0
        )

        # Compatible REFINEMENT / ADDITIVE claims do not contradict the baseline value,
        # so they are gated on baseline source trust (>= min_accept_confidence) rather than
        # having to outscore a prior active claim by an adversarial conflict margin.
        trust = assess_incoming_trust(
            source=source,
            evidence=req.evidence,
            claim_fingerprint=claim_fp,
            existing_records=combined_ev_views,
            conflicting_active_confidence=(None if mod_match is not None else target_slice.confidence),
            is_high_impact=(False if mod_match is not None else is_high_impact),
        )

        if not trust.passes_gate:
            impact = _empty_impact_report("Update rejected by trust gate; active memory untouched.")
            if req.dry_run:
                return IngestResponse(
                    decision=IngestionDecision.REJECT,
                    resulting_status=MemoryStatus.QUARANTINED,
                    committed=False,
                    extracted_claim=req.claim,
                    explanation=TriageExplanation(
                        context_relation=ContextRelation.OVERLAPPING,
                        context_detail=overlap_detail,
                        new_confidence=trust.effective_confidence,
                        existing_confidence=target_slice.confidence,
                        correlated_duplicate_detected=trust.correlated_duplicate_detected,
                        rejection_reason=trust.rejection_reason,
                        bitemporal_action="DRY_RUN_QUARANTINE_PREVIEW",
                        raw_subject=raw_subject,
                        canonical_subject=canon_subject,
                        raw_predicate=raw_predicate,
                        canonical_predicate=canon_predicate,
                    ),
                    impact_report=impact,
                )
            return self._persist_quarantine(
                req=req,
                storage_subject=storage_subject,
                storage_predicate=storage_predicate,
                canon_subject=canon_subject,
                canon_predicate=canon_predicate,
                normalized_env=incoming_env,
                claim_fp=claim_fp,
                v_from=v_from,
                v_to=v_to,
                tx_now=tx_now,
                confidence=trust.effective_confidence,
                is_independent=trust.is_independent,
                correlated_dup=trust.correlated_duplicate_detected,
                rejection_reason=trust.rejection_reason or "INSUFFICIENT_TRUST_VS_ACTIVE",
                context_relation=ContextRelation.OVERLAPPING,
                context_detail=overlap_detail,
                existing_confidence=target_slice.confidence,
                impact_report=impact,
            )

        if mod_match is not None:
            modify_subtype, effective_new_value, modify_reason = mod_match
            decision = IngestionDecision.MODIFY
            event_type = EventType.MEMORY_MODIFIED
            refined_from_memory_id = target_slice.memory_id
            dry_run_action = f"DRY_RUN_MODIFY_{modify_subtype}_PREVIEW"
            resolved_detail = f"{overlap_detail} | {modify_reason}"
        else:
            modify_subtype = None
            modify_reason = None
            refined_from_memory_id = None
            effective_new_value = req.claim.object_value
            decision = IngestionDecision.UPDATE
            event_type = EventType.MEMORY_UPDATED
            dry_run_action = "DRY_RUN_UPDATE_PREVIEW"
            resolved_detail = overlap_detail

        # Mandatory pre-commit read-only impact simulation BEFORE any UPDATE/MODIFY write
        impact_report = self._simulator.simulate_change(
            target_lineage_id=target_lineage_id,
            proposed_object_value=effective_new_value,
            proposed_valid_from=v_from,
            proposed_valid_to=v_to,
            proposed_context=incoming_env.attrs,
            proposed_scope_mode=incoming_env.scope_mode,
        )

        if req.dry_run:
            return IngestResponse(
                decision=decision,
                resulting_status=MemoryStatus.ACTIVE,
                committed=False,
                lineage_id=target_lineage_id,
                extracted_claim=req.claim,
                explanation=TriageExplanation(
                    context_relation=ContextRelation.OVERLAPPING,
                    context_detail=resolved_detail,
                    new_confidence=trust.effective_confidence,
                    existing_confidence=target_slice.confidence,
                    correlated_duplicate_detected=trust.correlated_duplicate_detected,
                    rejection_reason=None,
                    bitemporal_action=dry_run_action,
                    modify_subtype=modify_subtype,
                    modify_reason=modify_reason,
                    refined_from_memory_id=refined_from_memory_id,
                    raw_subject=raw_subject,
                    canonical_subject=canon_subject,
                    raw_predicate=raw_predicate,
                    canonical_predicate=canon_predicate,
                ),
                impact_report=impact_report,
            )

        if impact_report.requires_confirmation and not req.confirm_high_impact:
            return IngestResponse(
                decision=decision,
                resulting_status=MemoryStatus.ACTIVE,
                committed=False,
                lineage_id=target_lineage_id,
                extracted_claim=req.claim,
                explanation=TriageExplanation(
                    context_relation=ContextRelation.OVERLAPPING,
                    context_detail=resolved_detail,
                    new_confidence=trust.effective_confidence,
                    existing_confidence=target_slice.confidence,
                    correlated_duplicate_detected=trust.correlated_duplicate_detected,
                    rejection_reason=None,
                    bitemporal_action="AWAITING_HIGH_IMPACT_CONFIRMATION",
                    modify_subtype=modify_subtype,
                    modify_reason=modify_reason,
                    refined_from_memory_id=refined_from_memory_id,
                    raw_subject=raw_subject,
                    canonical_subject=canon_subject,
                    raw_predicate=raw_predicate,
                    canonical_predicate=canon_predicate,
                ),
                impact_report=impact_report,
            )

        # Approved atomic UPDATE / MODIFY commit
        event_id = uuid4()
        before_snapshot = [s.model_dump(mode="json") for s in target_slices]
        is_retroactive = (v_from < target_slice.valid_from) or (v_from < tx_now)
        if modify_subtype is not None:
            action_label = f"MODIFY_{modify_subtype}"
        else:
            action_label = "RETROACTIVE_BITEMPORAL_UPDATE" if is_retroactive else "FORWARD_BITEMPORAL_UPDATE"

        explanation = TriageExplanation(
            context_relation=ContextRelation.OVERLAPPING,
            context_detail=resolved_detail,
            new_confidence=trust.effective_confidence,
            existing_confidence=target_slice.confidence,
            correlated_duplicate_detected=trust.correlated_duplicate_detected,
            rejection_reason=None,
            bitemporal_action=action_label,
            modify_subtype=modify_subtype,
            modify_reason=modify_reason,
            refined_from_memory_id=refined_from_memory_id,
            raw_subject=raw_subject,
            canonical_subject=canon_subject,
            raw_predicate=raw_predicate,
            canonical_predicate=canon_predicate,
        )

        with self._repo.transaction():
            created_slices = self._temporal.apply_bitemporal_correction(
                lineage_id=target_lineage_id,
                new_object_value=effective_new_value,
                new_raw_statement=req.claim.raw_statement,
                new_confidence=trust.effective_confidence,
                valid_from=v_from,
                valid_to=v_to,
                tx_from=tx_now,
                criticality=req.claim.criticality,
                created_event_id=event_id,
            )
            primary_new = next(
                (s for s in created_slices if s.object_value == effective_new_value and s.valid_from == v_from),
                created_slices[-1],
            )
            self._repo.add_evidence(
                self._build_evidence_record(
                    lineage_id=target_lineage_id,
                    memory_id=primary_new.memory_id,
                    evidence=req.evidence,
                    claim_fingerprint=claim_fp,
                    item_confidence=trust.item_confidence,
                    is_independent=trust.is_independent,
                    ingested_at=tx_now,
                )
            )
            self._wire_dependencies(target_lineage_id, req.claim, incoming_env)

            # Propagate approved integrity updates and NEEDS_REVIEW cascade flags to dependents
            impact_snapshot: list[dict] = []
            for node in impact_report.impacted_memories:
                dep_mem = self._repo.get_memory(node.memory_id)
                prev_int = dep_mem.integrity_state.value if dep_mem else IntegrityState.VALID.value
                prev_nr = bool(dep_mem.needs_review) if dep_mem else False
                self._repo.update_integrity_state(node.memory_id, node.predicted_integrity)
                self._repo.set_needs_review(node.memory_id, True)
                impact_snapshot.append(
                    {
                        "lineage_id": str(node.lineage_id),
                        "memory_id": str(node.memory_id),
                        "prev_integrity_state": prev_int,
                        "new_integrity_state": node.predicted_integrity.value,
                        "prev_needs_review": prev_nr,
                        "new_needs_review": True,
                    }
                )

            for snap_id in impact_report.stale_query_ids:
                self._repo.update_query_snapshot_integrity(snap_id, "STALE_ANSWER")

            self._ledger.append_event(
                MemoryEventRecord(
                    event_id=event_id,
                    decision=decision,
                    event_type=event_type,
                    primary_lineage_id=target_lineage_id,
                    actor=actor,
                    reason=modify_reason or trust.explanation,
                    explanation=explanation.model_dump(mode="json"),
                    impact_snapshot=impact_snapshot,
                    before_state={"slices": before_snapshot},
                    after_state={"slices": [s.model_dump(mode="json") for s in created_slices]},
                    created_at=tx_now,
                )
            )

            # Write one append-only ledger event per newly flagged dependent
            for node in impact_report.impacted_memories:
                self._ledger.append_event(
                    MemoryEventRecord(
                        event_id=uuid4(),
                        decision=None,
                        event_type=EventType.DEPENDENCY_FLAGGED,
                        primary_lineage_id=node.lineage_id,
                        target_event_id=event_id,
                        actor=actor,
                        reason=(
                            f"NEEDS_REVIEW flagged ({node.impact_type.value}, hop={node.hop_distance}) "
                            f"after {decision.value} on upstream {target_slice.subject}.{target_slice.predicate}."
                        ),
                        explanation={
                            "upstream_lineage_id": str(target_lineage_id),
                            "upstream_event_id": str(event_id),
                            "upstream_subject": target_slice.subject,
                            "upstream_predicate": target_slice.predicate,
                            "hop_distance": node.hop_distance,
                            "impact_type": node.impact_type.value,
                        },
                        before_state={"memory_id": str(node.memory_id), "needs_review": False},
                        after_state={"memory_id": str(node.memory_id), "needs_review": True},
                        created_at=tx_now,
                    )
                )

        return IngestResponse(
            decision=decision,
            resulting_status=primary_new.status,
            committed=True,
            event_id=event_id,
            memory_id=primary_new.memory_id,
            lineage_id=target_lineage_id,
            extracted_claim=req.claim,
            explanation=explanation,
            impact_report=impact_report,
        )
