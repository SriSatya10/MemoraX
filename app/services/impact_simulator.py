"""Deterministic, read-only dependency graph and pre-commit impact simulator.

Mandatory edge direction convention:
    from_lineage_id (dependent) --[relation_type]--> to_lineage_id (dependency)

Example:
    PartnerWebhook.verify_mode --[DEPENDS_ON]--> AuthService.auth_mode

When an upstream dependency changes, downstream dependents are discovered via
reverse traversal using networkx.DiGraph.predecessors(changed_node).

Read-only guarantee:
    simulate_change() never mutates memories, integrity states, edges, events,
    or query snapshots. It returns a proposed ImpactReport only.
"""

from collections import deque
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

import networkx as nx

from app.models.schemas import (
    ContextRelation,
    EdgeRecord,
    ImpactClassification,
    ImpactedNode,
    ImpactReport,
    IntegrityState,
    MemoryRecord,
    MemoryStatus,
    RelationType,
    ScopeMode,
    ensure_utc,
)
from app.repositories.base import MemoryRepository
from app.services.context_engine import classify_context, normalize_envelope
from app.services.temporal_engine import intervals_overlap


class ImpactSimulatorError(Exception):
    """Base error for dependency graph or impact simulation failures."""


class CycleDetectedError(ImpactSimulatorError):
    """Raised when adding an edge would create a cycle in the dependency graph."""


class UnauthorizedEdgeRemovalError(ImpactSimulatorError):
    """Raised when attempting to remove a dependency edge without authorization."""


class DependencyImpactSimulator:
    """NetworkX-backed dependency manager and read-only pre-commit blast radius analyzer."""

    def __init__(self, repo: MemoryRepository, taxonomy: Optional[dict] = None) -> None:
        self._repo = repo
        self._taxonomy = taxonomy

    def build_graph(self, active_only: bool = True) -> nx.DiGraph:
        """Construct a NetworkX DiGraph from persisted edges (dependent -> dependency)."""
        graph = nx.DiGraph()
        edges = self._repo.list_edges(active_only=active_only)
        # Sort edges deterministically before inserting into DiGraph
        for edge in sorted(
            edges,
            key=lambda e: (str(e.from_lineage_id), str(e.to_lineage_id), e.relation_type.value),
        ):
            graph.add_edge(
                edge.from_lineage_id,
                edge.to_lineage_id,
                relation_type=edge.relation_type.value,
                edge_id=edge.edge_id,
            )
        return graph

    def add_dependency(
        self,
        from_lineage_id: UUID,
        to_lineage_id: UUID,
        relation_type: RelationType = RelationType.DEPENDS_ON,
    ) -> EdgeRecord:
        """Add a directed edge (dependent -> dependency) after rejecting any cycle."""
        if from_lineage_id == to_lineage_id:
            raise CycleDetectedError(
                f"Self-loop dependency rejected: {from_lineage_id} -> {to_lineage_id}"
            )

        graph = self.build_graph(active_only=True)
        # Adding from -> to creates a cycle iff a directed path to -> ... -> from already exists.
        if to_lineage_id in graph and from_lineage_id in graph:
            if nx.has_path(graph, to_lineage_id, from_lineage_id):
                raise CycleDetectedError(
                    f"Adding edge {from_lineage_id} -> {to_lineage_id} would introduce a dependency cycle."
                )

        edge = EdgeRecord(
            from_lineage_id=from_lineage_id,
            to_lineage_id=to_lineage_id,
            relation_type=relation_type,
            active=True,
        )
        return self._repo.add_edge(edge)

    def remove_dependency(
        self,
        from_lineage_id: UUID,
        to_lineage_id: UUID,
        relation_type: RelationType = RelationType.DEPENDS_ON,
        authorized: bool = False,
    ) -> EdgeRecord:
        """Deactivate a dependency edge only when explicitly authorized."""
        if not authorized:
            raise UnauthorizedEdgeRemovalError(
                "Explicit authorization (authorized=True) is required to deactivate a dependency edge."
            )
        return self._repo.deactivate_edge(
            from_lineage_id=from_lineage_id,
            to_lineage_id=to_lineage_id,
            relation_type=relation_type.value,
            authorized=True,
        )

    def get_dependencies(self, lineage_id: UUID) -> list[UUID]:
        """Return direct upstream dependencies that lineage_id depends on (outgoing edges)."""
        graph = self.build_graph(active_only=True)
        if lineage_id not in graph:
            return []
        return sorted(graph.successors(lineage_id), key=lambda u: str(u))

    def get_dependents(self, lineage_id: UUID) -> list[UUID]:
        """Return direct downstream dependents relying on lineage_id (incoming edges)."""
        graph = self.build_graph(active_only=True)
        if lineage_id not in graph:
            return []
        return sorted(graph.predecessors(lineage_id), key=lambda u: str(u))

    def discover_dependents(
        self,
        changed_lineage_id: UUID,
        max_depth: int = 10,
    ) -> tuple[list[tuple[UUID, int, str]], bool]:
        """Traverse direct and transitive dependents using reverse BFS (G.predecessors).

        Protects against cycles and diamond duplicate paths using a visited set.
        Returns ([(dependent_lineage_id, hop_distance, relation_type), ...], cycle_detected).
        """
        graph = self.build_graph(active_only=True)
        if changed_lineage_id not in graph:
            return [], False

        visited: set[UUID] = {changed_lineage_id}
        queue: deque[tuple[UUID, int]] = deque([(changed_lineage_id, 0)])
        discovered: list[tuple[UUID, int, str]] = []
        cycle_detected = False

        while queue:
            curr, depth = queue.popleft()
            if depth >= max_depth:
                continue

            # Deterministic ordering of neighbors
            neighbors = sorted(graph.predecessors(curr), key=lambda u: str(u))
            for dep in neighbors:
                if dep in visited:
                    # Distinguish true cycle from harmless diamond DAG convergence
                    if dep == changed_lineage_id or nx.has_path(graph, curr, dep):
                        cycle_detected = True
                    continue

                visited.add(dep)
                edge_data = graph.get_edge_data(dep, curr) or {}
                rel_type = str(edge_data.get("relation_type", RelationType.DEPENDS_ON.value))
                next_depth = depth + 1
                discovered.append((dep, next_depth, rel_type))
                queue.append((dep, next_depth))

        return discovered, cycle_detected

    def _select_relevant_slice(
        self,
        lineage_id: UUID,
        proposed_valid_from: datetime,
        proposed_valid_to: Optional[datetime],
    ) -> Optional[MemoryRecord]:
        """Pick the open-tx ACTIVE (or overlapping SUPERSEDED) slice for a dependent lineage."""
        open_slices = [
            m
            for m in self._repo.list_open_tx_memories(lineage_id)
            if m.status in (MemoryStatus.ACTIVE, MemoryStatus.SUPERSEDED)
        ]
        if not open_slices:
            return None

        overlapping = [
            m
            for m in open_slices
            if intervals_overlap(proposed_valid_from, proposed_valid_to, m.valid_from, m.valid_to)
        ]
        if overlapping:
            active_overlapping = [m for m in overlapping if m.status == MemoryStatus.ACTIVE]
            pool = active_overlapping if active_overlapping else overlapping
            return max(pool, key=lambda m: m.valid_from)

        # No overlap: return active slice so caller can report non-overlapping valid time
        active_any = [m for m in open_slices if m.status == MemoryStatus.ACTIVE]
        return max(active_any, key=lambda m: m.valid_from) if active_any else max(open_slices, key=lambda m: m.valid_from)

    @staticmethod
    def _is_partial_overlap(
        proposed_from: datetime,
        proposed_to: Optional[datetime],
        dep_from: datetime,
        dep_to: Optional[datetime],
    ) -> bool:
        """Return True when the upstream change covers only part of the dependent's valid interval."""
        if dep_from < proposed_from:
            return True
        if proposed_to is not None:
            if dep_to is None or dep_to > proposed_to:
                return True
        return False

    def simulate_change(
        self,
        target_lineage_id: UUID,
        proposed_object_value: str,
        proposed_valid_from: datetime,
        proposed_valid_to: Optional[datetime] = None,
        proposed_context: Optional[dict[str, list[str]]] = None,
        proposed_scope_mode: Optional[ScopeMode] = None,
        max_depth: int = 10,
    ) -> ImpactReport:
        """Read-only pre-commit simulation producing an ImpactReport without mutating state.

        Heuristic risk formula (deterministic engineering heuristic, NOT a probability):
            score = (
                3 * invalidated_count
                + 2 * direct_recheck_count
                + 1 * transitive_count
                + 2 * unknown_context_count
                + 1 * temporal_conflict_count
                + 1 * stale_query_count
                + (2 if target_high_criticality and impacted_memories else 0)
            )
        """
        v_from = ensure_utc(proposed_valid_from)
        v_to = ensure_utc(proposed_valid_to) if proposed_valid_to is not None else None
        if v_to is not None and v_from >= v_to:
            raise ImpactSimulatorError("proposed_valid_from must be strictly earlier than proposed_valid_to.")

        target_open = [
            m
            for m in self._repo.list_open_tx_memories(target_lineage_id)
            if m.status == MemoryStatus.ACTIVE
        ]
        target_mem = max(target_open, key=lambda m: m.valid_from) if target_open else None

        eff_context = (
            proposed_context
            if proposed_context is not None
            else (target_mem.context_json if target_mem else {})
        )
        eff_scope = (
            proposed_scope_mode
            if proposed_scope_mode is not None
            else (target_mem.scope_mode if target_mem else ScopeMode.UNSPECIFIED)
        )
        upstream_env = normalize_envelope(eff_context, eff_scope, taxonomy=self._taxonomy)
        old_upstream_value = target_mem.object_value if target_mem else None
        target_high_crit = (target_mem is not None and target_mem.criticality == "HIGH")

        discovered, cycle_detected = self.discover_dependents(target_lineage_id, max_depth=max_depth)

        impacted_nodes: list[ImpactedNode] = []
        unaffected_lineages: list[UUID] = []

        invalidated_count = 0
        direct_recheck_count = 0
        transitive_count = 0
        unknown_context_count = 0
        temporal_conflict_count = 0

        for dep_lineage_id, hop, rel_type in discovered:
            dep_mem = self._select_relevant_slice(dep_lineage_id, v_from, v_to)
            if dep_mem is None:
                unaffected_lineages.append(dep_lineage_id)
                continue

            # 1. Context compatibility via existing Context Engine
            dep_env = normalize_envelope(
                dep_mem.context_json, dep_mem.scope_mode, taxonomy=self._taxonomy
            )
            ctx_cmp = classify_context(upstream_env, dep_env, taxonomy=self._taxonomy)

            if ctx_cmp.relation == ContextRelation.DISJOINT:
                unaffected_lineages.append(dep_lineage_id)
                continue

            # 2. Temporal overlap check via existing Temporal Engine helper
            has_overlap = intervals_overlap(v_from, v_to, dep_mem.valid_from, dep_mem.valid_to)
            if not has_overlap:
                unaffected_lineages.append(dep_lineage_id)
                continue

            # 3. Classify impact without inventing replacement values
            base_type = ImpactClassification.DIRECT if hop == 1 else ImpactClassification.TRANSITIVE
            flags: list[ImpactClassification] = [base_type]
            reasons: list[str] = []

            is_partial = self._is_partial_overlap(v_from, v_to, dep_mem.valid_from, dep_mem.valid_to)
            if is_partial:
                flags.append(ImpactClassification.TEMPORAL_CONFLICT)
                temporal_conflict_count += 1
                overlap_start = max(v_from, dep_mem.valid_from).isoformat()
                overlap_end = (
                    min(x for x in (v_to, dep_mem.valid_to) if x is not None).isoformat()
                    if (v_to is not None or dep_mem.valid_to is not None)
                    else "unbounded"
                )
                reasons.append(f"Partial valid-time overlap [{overlap_start}, {overlap_end}).")

            if ctx_cmp.relation == ContextRelation.UNKNOWN:
                flags.append(ImpactClassification.CONTEXT_CONFLICT)
                flags.append(ImpactClassification.NEEDS_REVIEW)
                predicted_integrity = IntegrityState.NEEDS_RECHECK
                unknown_context_count += 1
                if hop == 1:
                    direct_recheck_count += 1
                else:
                    transitive_count += 1
                reasons.append(
                    f"Context compatibility is UNKNOWN ({ctx_cmp.detail}); cannot assume unaffected—manual review required."
                )
            elif (
                hop == 1
                and rel_type == RelationType.DERIVED_FROM.value
                and old_upstream_value is not None
                and old_upstream_value != proposed_object_value
            ):
                predicted_integrity = IntegrityState.INVALIDATED
                invalidated_count += 1
                reasons.append(
                    f"Directly derived from {target_mem.subject}.{target_mem.predicate} changing "
                    f"from '{old_upstream_value}' to '{proposed_object_value}'; existing derived claim is invalidated."
                )
            else:
                # DEPENDS_ON / VALIDATES / transitive hops require revalidation rather than assuming falsity
                flags.append(ImpactClassification.NEEDS_REVIEW)
                predicted_integrity = IntegrityState.NEEDS_RECHECK
                if hop == 1:
                    direct_recheck_count += 1
                    reasons.append(
                        f"Direct {rel_type} dependency on upstream change to '{proposed_object_value}'; "
                        f"upstream change does not automatically disprove '{dep_mem.object_value}', "
                        f"so manual revalidation is required."
                    )
                else:
                    transitive_count += 1
                    reasons.append(
                        f"Transitive ({hop}-hop) {rel_type} dependency; requires revalidation after direct dependents are verified."
                    )

            impacted_nodes.append(
                ImpactedNode(
                    lineage_id=dep_lineage_id,
                    memory_id=dep_mem.memory_id,
                    subject=dep_mem.subject,
                    predicate=dep_mem.predicate,
                    object_value=dep_mem.object_value,
                    hop_distance=hop,
                    relation_type=rel_type,
                    predicted_integrity=predicted_integrity,
                    impact_type=base_type,
                    impact_flags=flags,
                    reason=" ".join(reasons),
                )
            )

        # Deterministic sorting of outputs
        impacted_nodes.sort(
            key=lambda n: (n.hop_distance, n.subject.lower(), n.predicate.lower(), str(n.lineage_id))
        )
        unaffected_lineages.sort(key=lambda u: str(u))

        affected_lineage_set = {target_lineage_id} | {n.lineage_id for n in impacted_nodes}
        stale_query_ids = sorted(
            [
                snap.snapshot_id
                for snap in self._repo.list_query_snapshots()
                if any(lin in affected_lineage_set for lin in snap.cited_lineages)
            ],
            key=lambda u: str(u),
        )

        direct_count = sum(1 for n in impacted_nodes if n.hop_distance == 1)
        transitive_count_total = sum(1 for n in impacted_nodes if n.hop_distance >= 2)
        high_crit_impacted = sum(
            1
            for n in impacted_nodes
            if (self._repo.get_memory(n.memory_id) is not None and self._repo.get_memory(n.memory_id).criticality == "HIGH")  # type: ignore[union-attr]
        )

        heuristic_score = (
            3 * invalidated_count
            + 2 * direct_recheck_count
            + 1 * transitive_count
            + 2 * unknown_context_count
            + 1 * temporal_conflict_count
            + 1 * len(stale_query_ids)
            + (2 if (target_high_crit and impacted_nodes) else 0)
        )

        if cycle_detected or invalidated_count >= 1 or heuristic_score >= 6 or high_crit_impacted >= 1:
            risk_level: Literal["NONE", "LOW", "MEDIUM", "HIGH"] = "HIGH"
        elif heuristic_score >= 3:
            risk_level = "MEDIUM"
        elif heuristic_score >= 1:
            risk_level = "LOW"
        else:
            risk_level = "NONE"

        requires_confirmation = risk_level in ("MEDIUM", "HIGH")

        summary = (
            f"Blast radius (heuristic score={heuristic_score}, not a statistical probability): "
            f"{direct_count} direct, {transitive_count_total} transitive impacted; "
            f"{invalidated_count} invalidated, {direct_recheck_count + transitive_count} needing revalidation; "
            f"{len(unaffected_lineages)} unaffected; {len(stale_query_ids)} stale query snapshots."
        )
        if cycle_detected:
            summary += " WARNING: Cycle detected during traversal (protected via visited set)."

        return ImpactReport(
            risk_level=risk_level,
            requires_confirmation=requires_confirmation,
            cycle_detected=cycle_detected,
            direct_count=direct_count,
            transitive_count=transitive_count_total,
            heuristic_risk_score=heuristic_score,
            summary=summary,
            impacted_memories=impacted_nodes,
            unaffected_lineages=unaffected_lineages,
            stale_query_ids=stale_query_ids,
        )

