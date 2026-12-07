"""Deterministic subject and predicate canonicalization for MemoraX."""

from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Any, Optional

from app.config import BASE_DIR
from app.services.predicate_registry import load_predicate_registry


DEFAULT_ENTITY_ALIASES_PATH = BASE_DIR / "config" / "entity_aliases.json"
_SEP_RE = re.compile(r"[-_\s]+")


def normalize_identifier(value: str) -> str:
    """Lowercase, trim, and collapse spaces/hyphens/underscores to single underscores."""
    cleaned = _SEP_RE.sub("_", value.strip().lower())
    return cleaned.strip("_")


@lru_cache(maxsize=4)
def _load_entity_alias_index(resolved_path: str) -> tuple[dict[str, str], set[str]]:
    path = Path(resolved_path)
    if not path.exists():
        return {}, set()
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {}, set()

    alias_to_canonical: dict[str, str] = {}
    canonical_keys: set[str] = set()
    for canonical, aliases in raw.items():
        canon_key = normalize_identifier(str(canonical))
        if not canon_key:
            continue
        canonical_keys.add(canon_key)
        alias_to_canonical[canon_key] = canon_key
        if isinstance(aliases, list):
            for alias in aliases:
                norm_alias = normalize_identifier(str(alias))
                if norm_alias:
                    alias_to_canonical[norm_alias] = canon_key
    return alias_to_canonical, canonical_keys


@lru_cache(maxsize=4)
def _build_predicate_alias_index(resolved_registry_path: str) -> tuple[dict[str, str], set[str]]:
    reg = load_predicate_registry(Path(resolved_registry_path))
    alias_to_canonical: dict[str, str] = {}
    canonical_keys: set[str] = set()
    for canonical, meta in reg.items():
        canon_key = normalize_identifier(str(canonical))
        if not canon_key:
            continue
        canonical_keys.add(canon_key)
        alias_to_canonical[canon_key] = canon_key
        aliases = meta.get("aliases", []) if isinstance(meta, dict) else []
        for alias in aliases:
            norm_alias = normalize_identifier(str(alias))
            if norm_alias:
                alias_to_canonical[norm_alias] = canon_key
    return alias_to_canonical, canonical_keys


def canonicalize_subject(
    subject: str,
    entity_aliases: Optional[dict[str, list[str]]] = None,
    aliases_path: Optional[Path] = None,
) -> str:
    """Normalize and apply configured subject aliases (pure function)."""
    norm = normalize_identifier(subject)
    if not norm:
        return norm

    if entity_aliases is not None:
        for canonical, aliases in entity_aliases.items():
            canon_key = normalize_identifier(canonical)
            if norm == canon_key or any(norm == normalize_identifier(a) for a in aliases):
                return canon_key
        return norm

    target = str((aliases_path or DEFAULT_ENTITY_ALIASES_PATH).resolve())
    alias_map, _ = _load_entity_alias_index(target)
    return alias_map.get(norm, norm)


def canonicalize_predicate(
    predicate: str,
    predicate_registry: Optional[dict[str, dict[str, Any]]] = None,
    registry_path: Optional[Path] = None,
) -> str:
    """Normalize and apply configured predicate aliases from predicate_registry.json."""
    norm = normalize_identifier(predicate)
    if not norm:
        return norm

    if predicate_registry is not None:
        for canonical, meta in predicate_registry.items():
            canon_key = normalize_identifier(canonical)
            aliases = meta.get("aliases", []) if isinstance(meta, dict) else []
            if norm == canon_key or any(norm == normalize_identifier(str(a)) for a in aliases):
                return canon_key
        return norm

    from app.services.predicate_registry import DEFAULT_REGISTRY_PATH

    target = str((registry_path or DEFAULT_REGISTRY_PATH).resolve())
    alias_map, _ = _build_predicate_alias_index(target)
    return alias_map.get(norm, norm)


def resolve_storage_subject(
    raw_subject: str,
    entity_aliases: Optional[dict[str, list[str]]] = None,
    aliases_path: Optional[Path] = None,
) -> str:
    """Return canonical subject ID when aliased or multi-word, preserving exact unaliased symbols."""
    canon = canonicalize_subject(raw_subject, entity_aliases=entity_aliases, aliases_path=aliases_path)
    target = str((aliases_path or DEFAULT_ENTITY_ALIASES_PATH).resolve())
    _, canonical_keys = _load_entity_alias_index(target)
    if canon in canonical_keys:
        return canon
    if any(ch in raw_subject.strip() for ch in (" ", "-", "_")):
        return canon
    return raw_subject.strip()


def resolve_storage_predicate(
    raw_predicate: str,
    predicate_registry: Optional[dict[str, dict[str, Any]]] = None,
    registry_path: Optional[Path] = None,
) -> str:
    """Return canonical predicate key."""
    return canonicalize_predicate(
        raw_predicate,
        predicate_registry=predicate_registry,
        registry_path=registry_path,
    )
