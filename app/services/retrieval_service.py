"""Context-aware, bitemporal, and explainable memory retrieval service."""

from datetime import datetime, timezone
import json
import re
from typing import Any, Callable, Optional
from uuid import UUID

from pydantic import BaseModel

from app.config import BASE_DIR, get_settings
from app.models.schemas import (
    ContextRelation,
    DependencyCounts,
    EvidenceRecord,
    MemoryRecord,
    MemoryStatus,
    ProvenanceSummary,
    RetrieveRequest,
    RetrieveResponse,
    RetrievedConflictItem,
    RetrievedMemoryItem,
    ScopeMode,
    ensure_utc,
)
from app.repositories.base import MemoryRepository
from app.services.canonicalizer import (
    DEFAULT_ENTITY_ALIASES_PATH,
    canonicalize_predicate,
    canonicalize_subject,
    normalize_identifier,
)
from app.services.context_engine import classify_context, normalize_envelope
from app.services.predicate_registry import DEFAULT_REGISTRY_PATH, load_predicate_registry
from app.services.temporal_engine import is_in_half_open


# Deterministic ranking weights documented for auditability:
# 1. Context specificity tier dominates (EXPLICIT=3 > GLOBAL_WILDCARD=2 > UNSPECIFIED=1)
# 2. Explicit overlapping context dimensions break ties within EXPLICIT matches
# 3. Confidence score (0..1) outranks recency within the same context tier
# 4. Recency (valid_from, tx_from) breaks remaining confidence ties deterministically
RANK_WEIGHT_CONTEXT_TIER = 1000.0
RANK_WEIGHT_DIM_MATCH = 50.0
RANK_WEIGHT_CONFIDENCE = 100.0
RANK_WEIGHT_RECENCY = 1.0

_TOKEN_RE = re.compile(r"[a-z0-9._-]+", re.IGNORECASE)
_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "did",
    "do",
    "does",
    "for",
    "from",
    "how",
    "in",
    "is",
    "it",
    "know",
    "of",
    "on",
    "or",
    "run",
    "runs",
    "still",
    "the",
    "this",
    "to",
    "use",
    "uses",
    "using",
    "what",
    "when",
    "where",
    "which",
    "who",
    "with",
}

_PREDICATE_KEYWORD_HINTS: dict[str, str] = {
    "python": "runtime",
    "version": "runtime",
    "runtime": "runtime",
    "cron": "supported_runtimes",
    "legacy": "supported_runtimes",
    "auth": "auth_mode",
    "authentication": "auth_mode",
    "signing": "auth_mode",
    "token": "token_ttl",
    "ttl": "token_ttl",
    "lifetime": "token_ttl",
    "region": "deployment_region",
    "datacenter": "deployment_region",
}

_CONTEXT_KEYWORD_HINTS: dict[str, tuple[str, str]] = {
    "prod": ("env", "prod"),
    "production": ("env", "prod"),
    "staging": ("env", "staging"),
    "stage": ("env", "staging"),
    "dev": ("env", "dev"),
    "development": ("env", "dev"),
    "eu": ("region", "eu-west"),
    "us": ("region", "us-east"),
}


class _GeminiParsedFilter(BaseModel):
    subject: Optional[str] = None
    predicate: Optional[str] = None
    env: Optional[str] = None


def _tokenize(text: str) -> set[str]:
    return {
        tok.lower()
        for tok in _TOKEN_RE.findall(text)
        if tok and tok.lower() not in _STOPWORDS and len(tok) > 1
    }


def _build_provenance_summary(records: list[EvidenceRecord]) -> ProvenanceSummary:
    if not records:
        return ProvenanceSummary()
    sources: list[str] = []
    seen_sources: set[str] = set()
    groups: set[str] = set()
    correlated_dup = False
    for rec in records:
        if rec.source_name not in seen_sources:
            seen_sources.add(rec.source_name)
            sources.append(rec.source_name)
        if rec.is_independent:
            groups.add(rec.correlation_group_id or rec.origin_ref)
        else:
            correlated_dup = True
    return ProvenanceSummary(
        source_names=sources,
        independent_groups_count=len(groups),
        total_evidence_count=len(records),
        correlated_duplicate_detected=correlated_dup,
    )


class RetrievalService:
    """Context-aware bitemporal retrieval engine with deterministic explainable ranking."""

    def __init__(
        self,
        repo: MemoryRepository,
        taxonomy: Optional[dict] = None,
        query_parser: Optional[Callable[[str], Optional[dict[str, Any]]]] = None,
    ) -> None:
        self._repo = repo
        self._taxonomy = taxonomy
        self._query_parser = query_parser

    @staticmethod
    def _load_entity_phrases() -> list[tuple[str, str]]:
        if not DEFAULT_ENTITY_ALIASES_PATH.exists():
            return []
        raw = json.loads(DEFAULT_ENTITY_ALIASES_PATH.read_text(encoding="utf-8"))
        phrases: list[tuple[str, str]] = []
        if isinstance(raw, dict):
            for canonical, aliases in raw.items():
                phrases.append((normalize_identifier(canonical), canonical))
                if isinstance(aliases, list):
                    for alias in aliases:
                        phrases.append((normalize_identifier(str(alias)), canonical))
        # Match longest alias phrases first
        phrases.sort(key=lambda item: len(item[0]), reverse=True)
        return phrases

    @staticmethod
    def _load_predicate_phrases() -> list[tuple[str, str]]:
        reg = load_predicate_registry(DEFAULT_REGISTRY_PATH)
        phrases: list[tuple[str, str]] = []
        for canonical, meta in reg.items():
            phrases.append((normalize_identifier(canonical), canonical))
            if isinstance(meta, dict):
                for alias in meta.get("aliases", []):
                    phrases.append((normalize_identifier(str(alias)), canonical))
        phrases.sort(key=lambda item: len(item[0]), reverse=True)
        return phrases

    def _try_gemini_parse(self, query_text: str) -> Optional[dict[str, Any]]:
        if self._query_parser is not None:
            try:
                return self._query_parser(query_text)
            except Exception:
                return None

        settings = get_settings()
        api_key = settings.gemini_api_key
        if not api_key or not api_key.strip():
            return None

        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            resp = client.models.generate_content(
                model=settings.gemini_model,
                contents=(
                    "Parse this search query into optional subject, predicate, and env filter only. "
                    f"Query: {query_text}"
                ),
                config=types.GenerateContentConfig(
                    temperature=0.0,
                    response_mime_type="application/json",
                    response_schema=_GeminiParsedFilter,
                    http_options=types.HttpOptions(timeout=5000),
                ),
            )
            parsed = _GeminiParsedFilter.model_validate_json(resp.text)
            return parsed.model_dump()
        except Exception:
            return None

    def _resolve_query_filters(
        self,
        req: RetrieveRequest,
        all_memories: list[MemoryRecord],
    ) -> tuple[Optional[str], Optional[str], Optional[dict[str, list[str]]], set[str]]:
        canon_subj = canonicalize_subject(req.subject) if req.subject else None
        canon_pred = canonicalize_predicate(req.predicate) if req.predicate else None
        eff_ctx = dict(req.context) if req.context else None
        query_tokens: set[str] = set()

        if req.query:
            q_norm = normalize_identifier(req.query)
            query_tokens = _tokenize(req.query)

            # 1. Deterministic context hints when context wasn't supplied
            if eff_ctx is None:
                extracted_ctx: dict[str, list[str]] = {}
                for tok in query_tokens:
                    if tok in _CONTEXT_KEYWORD_HINTS:
                        dim, val = _CONTEXT_KEYWORD_HINTS[tok]
                        extracted_ctx.setdefault(dim, [])
                        if val not in extracted_ctx[dim]:
                            extracted_ctx[dim].append(val)
                if extracted_ctx:
                    eff_ctx = extracted_ctx

            # 2. Match subject against configured aliases and stored subjects
            if canon_subj is None:
                entity_phrases = self._load_entity_phrases()
                for phrase, target in entity_phrases:
                    if phrase and re.search(rf"(^|_){re.escape(phrase)}(_|$)", q_norm):
                        canon_subj = target
                        break
                if canon_subj is None:
                    stored_subjects = sorted(
                        {canonicalize_subject(m.subject) for m in all_memories},
                        key=len,
                        reverse=True,
                    )
                    for subj in stored_subjects:
                        if subj and re.search(rf"(^|_){re.escape(subj)}(_|$)", q_norm):
                            canon_subj = subj
                            break

            # 3. Match predicate against predicate registry and keyword hints
            if canon_pred is None:
                pred_phrases = self._load_predicate_phrases()
                for phrase, target in pred_phrases:
                    if phrase and re.search(rf"(^|_){re.escape(phrase)}(_|$)", q_norm):
                        canon_pred = target
                        break
                if canon_pred is None:
                    for tok in query_tokens:
                        if tok in _PREDICATE_KEYWORD_HINTS:
                            canon_pred = _PREDICATE_KEYWORD_HINTS[tok]
                            break

            # 4. Optional read-only Gemini query parse ONLY if both remain unresolved
            if canon_subj is None and canon_pred is None:
                parsed = self._try_gemini_parse(req.query)
                if isinstance(parsed, dict):
                    if parsed.get("subject"):
                        canon_subj = canonicalize_subject(str(parsed["subject"]))
                    if parsed.get("predicate"):
                        canon_pred = canonicalize_predicate(str(parsed["predicate"]))
                    if eff_ctx is None and parsed.get("env"):
                        eff_ctx = {"env": [str(parsed["env"])]}

        return canon_subj, canon_pred, eff_ctx, query_tokens

    def _matches_topic_or_text(
        self,
        mem: MemoryRecord,
        canon_subj: Optional[str],
        canon_pred: Optional[str],
        query_tokens: set[str],
        raw_query: Optional[str],
    ) -> bool:
        if canon_subj is not None and canonicalize_subject(mem.subject) != canon_subj:
            return False
        if canon_pred is not None and canonicalize_predicate(mem.predicate) != canon_pred:
            return False
        if canon_subj is None and canon_pred is None and raw_query:
            searchable = (
                f"{mem.subject} {canonicalize_subject(mem.subject)} "
                f"{mem.predicate} {canonicalize_predicate(mem.predicate)} "
                f"{mem.object_value} {mem.raw_statement}"
            )
            mem_tokens = _tokenize(searchable)
            if query_tokens:
                return bool(query_tokens & mem_tokens)
            return raw_query.strip().lower() in searchable.lower()
        return True

    def _score_and_explain(
        self,
        mem: MemoryRecord,
        filter_env,
    ) -> tuple[tuple[int, int, float, float, float, str], str]:
        mem_env = normalize_envelope(mem.context_json, mem.scope_mode, taxonomy=self._taxonomy)

        if mem_env.scope_mode == ScopeMode.EXPLICIT:
            tier = 3
            tier_label = "explicit context match"
        elif mem_env.scope_mode == ScopeMode.GLOBAL_WILDCARD:
            tier = 2
            tier_label = "global wildcard fallback"
        else:
            tier = 1
            tier_label = "unspecified context"

        matched_dims = 0
        if filter_env is not None and mem_env.scope_mode == ScopeMode.EXPLICIT:
            for k, vals in filter_env.attrs.items():
                mem_vals = set(mem_env.attrs.get(k, []))
                if mem_vals & set(vals):
                    matched_dims += 1

        ctx_desc = (
            ", ".join(f"{k}={','.join(v)}" for k, v in sorted(mem.context_json.items()))
            if mem.context_json
            else mem.scope_mode.value.lower()
        )
        why = (
            f"Ranked by {tier_label} ({ctx_desc}, tier={tier}), "
            f"confidence={mem.confidence:.2f}, valid_from={mem.valid_from.strftime('%Y-%m-%d')}."
        )
        sort_key = (
            -tier,
            -matched_dims,
            -float(mem.confidence),
            -mem.valid_from.timestamp(),
            -mem.tx_from.timestamp(),
            str(mem.memory_id),
        )
        return sort_key, why

    def _dependency_counts(self, lineage_id: UUID) -> DependencyCounts:
        outgoing = self._repo.get_outgoing_edges(lineage_id, active_only=True)
        incoming = self._repo.get_incoming_edges(lineage_id, active_only=True)
        return DependencyCounts(depends_on_count=len(outgoing), dependents_count=len(incoming))

    def _stale_warning_for(self, mem: MemoryRecord) -> tuple[bool, Optional[str]]:
        if mem.needs_review or mem.integrity_state.value != "VALID":
            return (
                True,
                f"stale_dependency: Upstream dependency changed ({mem.integrity_state.value}); review recommended.",
            )
        return False, None

    def retrieve(self, req: RetrieveRequest) -> RetrieveResponse:
        """Retrieve ranked current answers, optional history, and unresolved conflicts."""
        as_of = ensure_utc(req.as_of) if req.as_of is not None else datetime.now(timezone.utc)
        k_time = (
            ensure_utc(req.knowledge_time)
            if req.knowledge_time is not None
            else datetime.now(timezone.utc)
        )

        all_memories = self._repo.list_all_memories()
        canon_subj, canon_pred, eff_ctx, query_tokens = self._resolve_query_filters(req, all_memories)

        filter_env = (
            normalize_envelope(eff_ctx, ScopeMode.EXPLICIT, taxonomy=self._taxonomy)
            if eff_ctx
            else None
        )

        # 1. Current answers visible at (as_of, knowledge_time)
        scored_answers: list[tuple[tuple, RetrievedMemoryItem]] = []
        answer_ids: set[UUID] = set()
        matched_lineages: set[UUID] = set()

        for mem in all_memories:
            if mem.status in (MemoryStatus.QUARANTINED, MemoryStatus.REVERTED):
                continue
            if not self._matches_topic_or_text(mem, canon_subj, canon_pred, query_tokens, req.query):
                continue
            if not is_in_half_open(k_time, mem.tx_from, mem.tx_to):
                continue

            if filter_env is not None:
                mem_env = normalize_envelope(
                    mem.context_json, mem.scope_mode, taxonomy=self._taxonomy
                )
                cmp_res = classify_context(filter_env, mem_env, taxonomy=self._taxonomy)
                if cmp_res.relation != ContextRelation.OVERLAPPING:
                    continue

            matched_lineages.add(mem.lineage_id)
            if not is_in_half_open(as_of, mem.valid_from, mem.valid_to):
                continue

            sort_key, why = self._score_and_explain(mem, filter_env)
            prov = _build_provenance_summary(self._repo.list_evidence_for_lineage(mem.lineage_id))
            deps = self._dependency_counts(mem.lineage_id)
            needs_review, stale_warn = self._stale_warning_for(mem)

            item = RetrievedMemoryItem(
                memory_id=mem.memory_id,
                lineage_id=mem.lineage_id,
                subject=mem.subject,
                predicate=mem.predicate,
                value=mem.object_value,
                raw_statement=mem.raw_statement,
                confidence=mem.confidence,
                valid_from=mem.valid_from,
                valid_to=mem.valid_to,
                tx_from=mem.tx_from,
                tx_to=mem.tx_to,
                context=mem.context_json,
                scope_mode=mem.scope_mode,
                status=mem.status,
                integrity_state=mem.integrity_state,
                needs_review=needs_review,
                stale_dependency=stale_warn,
                provenance=prov,
                dependency_counts=deps,
                why_ranked=why,
            )
            scored_answers.append((sort_key, item))
            answer_ids.add(mem.memory_id)

        scored_answers.sort(key=lambda pair: pair[0])
        answers = [item for _, item in scored_answers[: req.top_k]]

        # 2. Historical slices (only when include_historical=True)
        historical: list[RetrievedMemoryItem] = []
        if req.include_historical:
            hist_candidates: list[MemoryRecord] = []
            for mem in all_memories:
                if mem.memory_id in answer_ids:
                    continue
                if mem.status in (MemoryStatus.QUARANTINED, MemoryStatus.REVERTED):
                    continue
                if not is_in_half_open(k_time, mem.tx_from, mem.tx_to):
                    continue
                if not self._matches_topic_or_text(mem, canon_subj, canon_pred, query_tokens, req.query):
                    continue
                if filter_env is not None:
                    mem_env = normalize_envelope(
                        mem.context_json, mem.scope_mode, taxonomy=self._taxonomy
                    )
                    if classify_context(filter_env, mem_env, taxonomy=self._taxonomy).relation != ContextRelation.OVERLAPPING:
                        continue
                if mem.status == MemoryStatus.SUPERSEDED or (
                    mem.valid_to is not None and mem.valid_to <= as_of
                ):
                    hist_candidates.append(mem)

            hist_candidates.sort(key=lambda m: (m.valid_from, m.tx_from), reverse=True)
            for mem in hist_candidates[: req.top_k]:
                prov = _build_provenance_summary(self._repo.list_evidence_for_lineage(mem.lineage_id))
                deps = self._dependency_counts(mem.lineage_id)
                needs_review, stale_warn = self._stale_warning_for(mem)
                historical.append(
                    RetrievedMemoryItem(
                        memory_id=mem.memory_id,
                        lineage_id=mem.lineage_id,
                        subject=mem.subject,
                        predicate=mem.predicate,
                        value=mem.object_value,
                        raw_statement=mem.raw_statement,
                        confidence=mem.confidence,
                        valid_from=mem.valid_from,
                        valid_to=mem.valid_to,
                        tx_from=mem.tx_from,
                        tx_to=mem.tx_to,
                        context=mem.context_json,
                        scope_mode=mem.scope_mode,
                        status=mem.status,
                        integrity_state=mem.integrity_state,
                        needs_review=needs_review,
                        stale_dependency=stale_warn,
                        provenance=prov,
                        dependency_counts=deps,
                        why_ranked=(
                            f"Historical slice valid [{mem.valid_from.strftime('%Y-%m-%d')} .. "
                            f"{mem.valid_to.strftime('%Y-%m-%d') if mem.valid_to else 'now'})."
                        ),
                    )
                )

        # 3. Conflicts / quarantined claims on the same canonical subject+predicate (or matching text)
        conflicts: list[RetrievedConflictItem] = []
        if req.include_conflicts:
            conflict_rows: list[MemoryRecord] = []
            for mem in all_memories:
                if mem.status != MemoryStatus.QUARANTINED:
                    continue
                if mem.tx_from > k_time:
                    continue
                if not self._matches_topic_or_text(mem, canon_subj, canon_pred, query_tokens, req.query):
                    continue
                if filter_env is not None:
                    mem_env = normalize_envelope(
                        mem.context_json, mem.scope_mode, taxonomy=self._taxonomy
                    )
                    rel = classify_context(filter_env, mem_env, taxonomy=self._taxonomy).relation
                    if rel == ContextRelation.DISJOINT:
                        continue
                conflict_rows.append(mem)

            conflict_rows.sort(key=lambda m: (m.tx_from, str(m.memory_id)), reverse=True)
            for mem in conflict_rows[: req.top_k]:
                prov = _build_provenance_summary(self._repo.list_evidence_for_lineage(mem.lineage_id))
                deps = self._dependency_counts(mem.lineage_id)
                conflicts.append(
                    RetrievedConflictItem(
                        memory_id=mem.memory_id,
                        lineage_id=mem.lineage_id,
                        subject=mem.subject,
                        predicate=mem.predicate,
                        value=mem.object_value,
                        raw_statement=mem.raw_statement,
                        confidence=mem.confidence,
                        valid_from=mem.valid_from,
                        valid_to=mem.valid_to,
                        context=mem.context_json,
                        scope_mode=mem.scope_mode,
                        status=mem.status,
                        rejection_reason=mem.rejection_reason,
                        provenance=prov,
                        dependency_counts=deps,
                        why_ranked=(
                            f"Quarantined conflict ({mem.rejection_reason or 'REJECTED'}), "
                            f"confidence={mem.confidence:.2f}."
                        ),
                    )
                )

        return RetrieveResponse(
            as_of=as_of,
            knowledge_time=k_time,
            resolved_subject=canon_subj,
            resolved_predicate=canon_pred,
            resolved_context=eff_ctx,
            answers=answers,
            historical=historical,
            conflicts=conflicts,
        )
