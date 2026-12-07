"""Predicate cardinality registry and deterministic MODIFY classification helpers."""

from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Any, Literal, Optional

from app.config import BASE_DIR


PredicateCardinality = Literal["ONE", "MANY"]
ModifySubtype = Literal["REFINEMENT", "ADDITIVE"]

DEFAULT_REGISTRY_PATH = BASE_DIR / "config" / "predicate_registry.json"
_REFINEMENT_SEPARATORS = (".", "-", "/", ":")


@lru_cache(maxsize=4)
def _load_registry_cached(resolved_path: str) -> dict[str, dict[str, Any]]:
    path = Path(resolved_path)
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return raw if isinstance(raw, dict) else {}


def load_predicate_registry(path: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    """Load the predicate cardinality and alias registry."""
    target = (path or DEFAULT_REGISTRY_PATH).resolve()
    return _load_registry_cached(str(target))


def get_predicate_cardinality(
    predicate: str,
    registry: Optional[dict[str, dict[str, Any]]] = None,
) -> PredicateCardinality:
    """Return configured cardinality ('ONE' or 'MANY'), defaulting to 'ONE' for unknown predicates."""
    reg = registry if registry is not None else load_predicate_registry()
    norm = predicate.strip().lower()
    if norm in reg:
        card = str(reg[norm].get("cardinality", "ONE")).upper()
        return "MANY" if card == "MANY" else "ONE"

    for entry in reg.values():
        aliases = [str(a).strip().lower() for a in entry.get("aliases", [])]
        if norm in aliases:
            card = str(entry.get("cardinality", "ONE")).upper()
            return "MANY" if card == "MANY" else "ONE"

    return "ONE"


def _normalize_value(value: str) -> str:
    return " ".join(value.strip().lower().split())


def is_strict_refinement(existing_value: str, incoming_value: str) -> bool:
    """Return True if incoming_value is strictly more specific than existing_value.

    Examples:
        "3.12" -> "3.12.4" (True)
        "eu" -> "eu-west-1" (True)
        "3.10" -> "3.12" (False)
        "3.12" -> "3.12" (False)
    """
    ext = _normalize_value(existing_value)
    inc = _normalize_value(incoming_value)
    if not ext or not inc or ext == inc:
        return False

    for sep in _REFINEMENT_SEPARATORS:
        if inc.startswith(ext + sep) and len(inc) > len(ext) + len(sep):
            return True
    return False


def split_many_values(raw_value: str) -> list[str]:
    """Split a serialized MANY-predicate value into ordered, stripped tokens."""
    parts = [part.strip() for part in re.split(r"[,;]+", raw_value)]
    return [part for part in parts if part]


def compute_additive_union(
    existing_value: str,
    incoming_value: str,
) -> tuple[bool, str, list[str]]:
    """Compute union for cardinality-MANY predicates.

    Returns:
        (has_new_items, merged_value, added_items)
    """
    existing_items = split_many_values(existing_value)
    incoming_items = split_many_values(incoming_value)
    if not incoming_items:
        return False, existing_value.strip(), []

    seen = {_normalize_value(item) for item in existing_items}
    added: list[str] = []
    merged = list(existing_items)
    for item in incoming_items:
        key = _normalize_value(item)
        if key not in seen:
            seen.add(key)
            merged.append(item)
            added.append(item)

    if not added:
        return False, existing_value.strip(), []
    return True, ", ".join(merged), added


def classify_modification(
    existing_value: str,
    incoming_value: str,
    cardinality: PredicateCardinality,
) -> Optional[tuple[ModifySubtype, str, str]]:
    """Return (subtype, new_slice_value, explanation_reason) if MODIFY applies, else None."""
    if is_strict_refinement(existing_value, incoming_value):
        refined = incoming_value.strip()
        reason = (
            f"REFINEMENT: existing value '{existing_value}' narrowed to more specific "
            f"value '{refined}' while preserving the same lineage."
        )
        return "REFINEMENT", refined, reason

    if cardinality == "MANY":
        has_new, merged, added = compute_additive_union(existing_value, incoming_value)
        if has_new:
            reason = (
                f"ADDITIVE: appended {', '.join(repr(a) for a in added)} to existing "
                f"multi-value predicate set ('{existing_value}') -> '{merged}'."
            )
            return "ADDITIVE", merged, reason

    return None
