"""Unit tests for the MemoraX three-way context reasoning engine."""

from app.models.schemas import ContextRelation, ScopeMode
from app.services.context_engine import classify_context, normalize_envelope


def test_disjoint_environments_via_aliases() -> None:
    c1 = normalize_envelope({"environment": ["production"]}, ScopeMode.EXPLICIT)
    c2 = normalize_envelope({"stage": "staging"}, ScopeMode.EXPLICIT)

    assert c1.attrs == {"env": ["prod"]}
    assert c2.attrs == {"env": ["staging"]}

    res = classify_context(c1, c2)
    assert res.relation == ContextRelation.DISJOINT


def test_disjoint_sibling_leaves_in_hierarchy() -> None:
    c1 = normalize_envelope({"env": ["prod-eu"]}, ScopeMode.EXPLICIT)
    c2 = normalize_envelope({"env": ["prod-us"]}, ScopeMode.EXPLICIT)

    res = classify_context(c1, c2)
    assert res.relation == ContextRelation.DISJOINT


def test_hierarchical_ancestor_descendant_overlap_single_and_multi_hop() -> None:
    c_prod = normalize_envelope({"env": ["prod"]}, ScopeMode.EXPLICIT)
    c_eu = normalize_envelope({"env": ["prod-eu"]}, ScopeMode.EXPLICIT)
    c_all = normalize_envelope({"env": ["all_envs"]}, ScopeMode.EXPLICIT)

    res1 = classify_context(c_prod, c_eu)
    assert res1.relation == ContextRelation.OVERLAPPING
    assert res1.sub_relation == "HIERARCHICAL_OVERLAP"

    res2 = classify_context(c_all, c_eu)
    assert res2.relation == ContextRelation.OVERLAPPING
    assert res2.sub_relation == "HIERARCHICAL_OVERLAP"


def test_multi_value_partial_overlap_and_disjoint() -> None:
    c1 = normalize_envelope({"env": ["prod", "staging"]}, ScopeMode.EXPLICIT)
    c2 = normalize_envelope({"env": ["staging", "dev"]}, ScopeMode.EXPLICIT)
    c3 = normalize_envelope({"env": ["dev"]}, ScopeMode.EXPLICIT)

    overlap_res = classify_context(c1, c2)
    assert overlap_res.relation == ContextRelation.OVERLAPPING
    assert overlap_res.sub_relation == "PARTIAL_MULTI_VALUE_OVERLAP"

    disjoint_res = classify_context(c1, c3)
    assert disjoint_res.relation == ContextRelation.DISJOINT


def test_multi_dimensional_one_overlapping_one_disjoint_is_disjoint() -> None:
    c1 = normalize_envelope({"env": ["prod", "staging"], "region": ["eu-west"]}, ScopeMode.EXPLICIT)
    c2 = normalize_envelope({"env": ["staging"], "region": ["us-east"]}, ScopeMode.EXPLICIT)

    res = classify_context(c1, c2)
    assert res.relation == ContextRelation.DISJOINT


def test_missing_context_is_unknown_never_disjoint() -> None:
    c1 = normalize_envelope({"env": ["prod"]}, ScopeMode.EXPLICIT)
    c2 = normalize_envelope({}, ScopeMode.UNSPECIFIED)

    res = classify_context(c1, c2)
    assert res.relation == ContextRelation.UNKNOWN


def test_orthogonal_missing_keys_are_unknown() -> None:
    c1 = normalize_envelope({"env": ["prod"]}, ScopeMode.EXPLICIT)
    c2 = normalize_envelope({"region": ["eu-west"]}, ScopeMode.EXPLICIT)

    res = classify_context(c1, c2)
    assert res.relation == ContextRelation.UNKNOWN


def test_partial_overlap_plus_missing_key_is_unknown() -> None:
    c1 = normalize_envelope({"env": ["prod"], "region": ["eu-west"]}, ScopeMode.EXPLICIT)
    c2 = normalize_envelope({"env": ["prod"]}, ScopeMode.EXPLICIT)

    res = classify_context(c1, c2)
    assert res.relation == ContextRelation.UNKNOWN


def test_disjoint_shared_key_wins_even_if_another_key_missing() -> None:
    c1 = normalize_envelope({"env": ["prod"], "region": ["eu-west"]}, ScopeMode.EXPLICIT)
    c2 = normalize_envelope({"env": ["staging"]}, ScopeMode.EXPLICIT)

    res = classify_context(c1, c2)
    assert res.relation == ContextRelation.DISJOINT


def test_explicit_global_wildcard_vs_specific_scope() -> None:
    c_global = normalize_envelope({}, ScopeMode.GLOBAL_WILDCARD)
    c_star = normalize_envelope({"env": ["*"]}, ScopeMode.UNSPECIFIED)
    c_specific = normalize_envelope({"env": ["staging"], "region": ["eu-west"]}, ScopeMode.EXPLICIT)

    res1 = classify_context(c_global, c_specific)
    assert res1.relation == ContextRelation.OVERLAPPING
    assert res1.sub_relation == "GLOBAL_VS_SPECIFIC"

    res2 = classify_context(c_star, c_specific)
    assert res2.relation == ContextRelation.OVERLAPPING
    assert res2.sub_relation == "GLOBAL_VS_SPECIFIC"


def test_both_unspecified_is_unknown() -> None:
    c1 = normalize_envelope({}, ScopeMode.UNSPECIFIED)
    c2 = normalize_envelope({}, ScopeMode.UNSPECIFIED)

    res = classify_context(c1, c2)
    assert res.relation == ContextRelation.UNKNOWN
