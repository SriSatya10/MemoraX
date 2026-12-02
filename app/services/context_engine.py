"""Deterministic three-way context reasoning engine for MemoraX.

Classifies any pair of ContextEnvelopes into exactly one of:
- DISJOINT: Proven to apply to non-overlapping scopes (safe COEXIST).
- OVERLAPPING: Proven to intersect on scope (conflict resolution required).
- UNKNOWN: Missing/unmatched context keys prevent proving either disjointness or overlap.
"""

import json
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Mapping, Optional

from app.config import get_settings
from app.models.schemas import (
    ContextComparisonResult,
    ContextEnvelope,
    ContextRelation,
    ScopeMode,
)


@lru_cache(maxsize=4)
def load_taxonomy(taxonomy_path: Optional[Path] = None) -> dict:
    """Load context aliases and hierarchy definitions from JSON config."""
    path = taxonomy_path or get_settings().context_taxonomy_path
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def normalize_envelope(
    raw_context: Mapping[str, Iterable[str] | str],
    scope_mode: ScopeMode = ScopeMode.UNSPECIFIED,
    taxonomy: Optional[dict] = None,
) -> ContextEnvelope:
    """Normalize context keys, aliases, and multi-value lists deterministically."""
    tax = taxonomy if taxonomy is not None else load_taxonomy()
    key_aliases: dict[str, str] = tax.get("key_aliases", {})
    value_aliases: dict[str, dict[str, str]] = tax.get("value_aliases", {})

    normalized: dict[str, set[str]] = {}
    for raw_key, raw_vals in raw_context.items():
        clean_key = str(raw_key).strip().lower()
        canonical_key = key_aliases.get(clean_key, clean_key)

        val_iter = [raw_vals] if isinstance(raw_vals, str) else raw_vals
        alias_map = value_aliases.get(canonical_key, {})

        bucket = normalized.setdefault(canonical_key, set())
        for val in val_iter:
            clean_val = str(val).strip().lower()
            if clean_val:
                bucket.add(alias_map.get(clean_val, clean_val))

    cleaned_attrs = {k: sorted(v) for k, v in normalized.items() if v}

    effective_mode = scope_mode
    if scope_mode == ScopeMode.UNSPECIFIED and cleaned_attrs:
        effective_mode = ScopeMode.EXPLICIT
    if any("*" in vals for vals in cleaned_attrs.values()) and len(cleaned_attrs) == 1:
        effective_mode = ScopeMode.GLOBAL_WILDCARD

    return ContextEnvelope(attrs=cleaned_attrs, scope_mode=effective_mode)


def _get_ancestors(value: str, key_hierarchy: Mapping[str, list[str]]) -> set[str]:
    """Return the value itself plus all ancestor nodes in a dimension hierarchy."""
    ancestors = {value}
    parent_map: dict[str, str] = {}
    for parent, children in key_hierarchy.items():
        for child in children:
            parent_map[child.lower()] = parent.lower()

    curr = value
    visited = {curr}
    while curr in parent_map:
        parent = parent_map[curr]
        if parent in visited:
            break
        ancestors.add(parent)
        visited.add(parent)
        curr = parent
    return ancestors


def values_intersect(v1: str, v2: str, key_hierarchy: Optional[Mapping[str, list[str]]] = None) -> bool:
    """Return True if two normalized values are equal, wildcard, or ancestor-descendant."""
    if v1 == "*" or v2 == "*" or v1 == v2:
        return True
    if not key_hierarchy:
        return False

    anc1 = _get_ancestors(v1, key_hierarchy)
    anc2 = _get_ancestors(v2, key_hierarchy)
    # One is an ancestor of the other iff v1 in anc2 or v2 in anc1
    return (v1 in anc2) or (v2 in anc1)


def classify_context(
    c1: ContextEnvelope,
    c2: ContextEnvelope,
    taxonomy: Optional[dict] = None,
) -> ContextComparisonResult:
    """Compare two normalized ContextEnvelopes into DISJOINT, OVERLAPPING, or UNKNOWN."""
    tax = taxonomy if taxonomy is not None else load_taxonomy()
    hierarchies: dict[str, dict[str, list[str]]] = tax.get("hierarchies", {})

    keys1 = set(c1.attrs.keys())
    keys2 = set(c2.attrs.keys())
    shared_keys = sorted(keys1 & keys2)
    diff_keys = sorted(keys1 ^ keys2)

    # 1. Explicit disjointness check on shared keys.
    # If any shared dimension proves empty intersection, the contexts cannot co-occur.
    hierarchical_hit = False
    multi_value_partial = False

    for key in shared_keys:
        vals1 = c1.attrs[key]
        vals2 = c2.attrs[key]
        key_hier = hierarchies.get(key, {})

        pair_intersects = any(
            values_intersect(v1, v2, key_hier) for v1 in vals1 for v2 in vals2
        )
        if not pair_intersects:
            return ContextComparisonResult(
                relation=ContextRelation.DISJOINT,
                sub_relation="DISJOINT_DIMENSION",
                detail=f"Disjoint on key '{key}': {vals1} vs {vals2}",
            )

        if set(vals1) != set(vals2):
            if any(v1 != v2 and values_intersect(v1, v2, key_hier) for v1 in vals1 for v2 in vals2):
                hierarchical_hit = True
            if len(vals1) > 1 or len(vals2) > 1:
                multi_value_partial = True

    # 2. Missing / unmatched keys check (do NOT assume missing context means disjointness).
    if diff_keys:
        if c1.scope_mode == ScopeMode.GLOBAL_WILDCARD or c2.scope_mode == ScopeMode.GLOBAL_WILDCARD:
            return ContextComparisonResult(
                relation=ContextRelation.OVERLAPPING,
                sub_relation="GLOBAL_VS_SPECIFIC",
                detail=f"Explicit global wildcard overlaps specific keys {diff_keys}",
            )
        return ContextComparisonResult(
            relation=ContextRelation.UNKNOWN,
            sub_relation="AMBIGUOUS_MISSING_KEYS",
            detail=f"Cannot prove disjointness or exact overlap; unmatched context keys: {diff_keys}",
        )

    # 3. Both are explicitly global (empty attrs with GLOBAL_WILDCARD)
    if not shared_keys:
        if c1.scope_mode == ScopeMode.GLOBAL_WILDCARD and c2.scope_mode == ScopeMode.GLOBAL_WILDCARD:
            return ContextComparisonResult(
                relation=ContextRelation.OVERLAPPING,
                sub_relation="EXACT_GLOBAL_OVERLAP",
                detail="Both memories apply to explicit global wildcard scope.",
            )
        return ContextComparisonResult(
            relation=ContextRelation.UNKNOWN,
            sub_relation="UNSPECIFIED_CONTEXT",
            detail="One or both memories have unspecified context scope.",
        )

    # 4. Shared keys intersect with no unmatched keys
    if hierarchical_hit:
        sub_rel = "HIERARCHICAL_OVERLAP"
    elif multi_value_partial:
        sub_rel = "PARTIAL_MULTI_VALUE_OVERLAP"
    else:
        sub_rel = "EXACT_OVERLAP"

    return ContextComparisonResult(
        relation=ContextRelation.OVERLAPPING,
        sub_relation=sub_rel,
        detail=f"Contexts overlap on shared keys {shared_keys}.",
    )

