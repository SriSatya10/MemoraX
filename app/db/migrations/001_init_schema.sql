-- MemoraX Migration 001: Authoritative Bitemporal, Context, Trust, Dependency & Event Schema
-- PostgreSQL 18 (JSONB + SQL retrieval, half-open bitemporal intervals [start, end), NULL = unbounded)

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- 1. Configurable Source Trust Priors
CREATE TABLE IF NOT EXISTS sources (
    source_id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name                   TEXT UNIQUE NOT NULL,
    source_type            TEXT NOT NULL,
    reliability_prior      DOUBLE PRECISION NOT NULL CHECK (reliability_prior > 0 AND reliability_prior <= 1),
    is_illustrative_prior  BOOLEAN NOT NULL DEFAULT TRUE,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Immutable Bitemporal Memory Slices
CREATE TABLE IF NOT EXISTS memories (
    memory_id         UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    created_seq       BIGSERIAL UNIQUE NOT NULL,
    lineage_id        UUID NOT NULL,
    branch_group_id   UUID NOT NULL,
    subject           TEXT NOT NULL,
    predicate         TEXT NOT NULL,
    object_value      TEXT NOT NULL,
    raw_statement     TEXT NOT NULL,
    context_json      JSONB NOT NULL DEFAULT '{}'::jsonb,
    scope_mode        TEXT NOT NULL CHECK (scope_mode IN ('EXPLICIT', 'GLOBAL_WILDCARD', 'UNSPECIFIED')),
    criticality       TEXT NOT NULL DEFAULT 'NORMAL' CHECK (criticality IN ('NORMAL', 'HIGH')),

    -- Strictly separated lifecycle status vs. downstream integrity state
    status            TEXT NOT NULL CHECK (status IN ('ACTIVE', 'SUPERSEDED', 'QUARANTINED', 'REVERTED')),
    integrity_state   TEXT NOT NULL DEFAULT 'VALID' CHECK (integrity_state IN ('VALID', 'NEEDS_RECHECK', 'INVALIDATED')),
    confidence        DOUBLE PRECISION NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    rejection_reason  TEXT,

    -- Half-open bitemporal intervals [from, to); NULL upper bound = unbounded (+infinity)
    valid_from        TIMESTAMPTZ NOT NULL,
    valid_to          TIMESTAMPTZ NULL,
    tx_from           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    tx_to             TIMESTAMPTZ NULL,

    created_event_id  UUID,

    CHECK (valid_to IS NULL OR valid_from < valid_to),
    CHECK (tx_to IS NULL OR tx_from < tx_to)
);

CREATE INDEX IF NOT EXISTS idx_memories_subject_predicate_status
    ON memories (LOWER(subject), LOWER(predicate), status);
CREATE INDEX IF NOT EXISTS idx_memories_bitemporal
    ON memories (lineage_id, valid_from, valid_to, tx_from, tx_to);
CREATE INDEX IF NOT EXISTS idx_memories_open_tx
    ON memories (lineage_id) WHERE tx_to IS NULL;
CREATE INDEX IF NOT EXISTS idx_memories_branch_group
    ON memories (branch_group_id, status);
CREATE INDEX IF NOT EXISTS idx_memories_context_gin
    ON memories USING GIN (context_json);

-- 3. Evidence & Correlated Provenance Ledger
CREATE TABLE IF NOT EXISTS evidence_records (
    evidence_id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    ingested_seq         BIGSERIAL UNIQUE NOT NULL,
    lineage_id           UUID NOT NULL,
    memory_id            UUID REFERENCES memories(memory_id),
    source_name          TEXT NOT NULL REFERENCES sources(name),
    author_id            TEXT,
    origin_ref           TEXT NOT NULL,
    correlation_group_id TEXT NOT NULL,
    evidence_type        TEXT NOT NULL CHECK (evidence_type IN ('SIGNED_SPEC', 'DIRECT_LOG', 'DIRECT_ASSERTION', 'HEARSAY_RUMOR')),
    raw_text             TEXT NOT NULL,
    claim_fingerprint    TEXT NOT NULL,
    item_confidence      DOUBLE PRECISION NOT NULL CHECK (item_confidence >= 0 AND item_confidence <= 1),
    is_independent       BOOLEAN NOT NULL DEFAULT TRUE,
    ingested_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_evidence_lineage
    ON evidence_records (lineage_id, ingested_seq);
CREATE INDEX IF NOT EXISTS idx_evidence_fingerprint
    ON evidence_records (claim_fingerprint, correlation_group_id);

-- 4. Dependency Graph Edges (dependent -> dependency)
CREATE TABLE IF NOT EXISTS memory_edges (
    edge_id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    from_lineage_id  UUID NOT NULL,
    to_lineage_id    UUID NOT NULL,
    relation_type    TEXT NOT NULL CHECK (relation_type IN ('DEPENDS_ON', 'DERIVED_FROM', 'VALIDATES')),
    active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (from_lineage_id, to_lineage_id, relation_type)
);

CREATE INDEX IF NOT EXISTS idx_memory_edges_target
    ON memory_edges (to_lineage_id, active);
CREATE INDEX IF NOT EXISTS idx_memory_edges_source
    ON memory_edges (from_lineage_id, active);

-- 5. Strictly Append-Only Event Sourcing Log
CREATE TABLE IF NOT EXISTS memory_events (
    event_id           UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    seq_no             BIGSERIAL UNIQUE NOT NULL,
    decision           TEXT CHECK (decision IS NULL OR decision IN ('CREATE', 'UPDATE', 'COEXIST', 'REJECT')),
    event_type         TEXT NOT NULL CHECK (event_type IN (
                           'MEMORY_CREATED', 'MEMORY_UPDATED', 'BRANCH_COEXISTED',
                           'CLAIM_QUARANTINED', 'EVENT_REVERTED',
                           'QUARANTINE_PROMOTED', 'QUARANTINE_DISMISSED'
                       )),
    primary_lineage_id UUID NOT NULL,
    target_event_id    UUID REFERENCES memory_events(event_id),
    is_reverted        BOOLEAN NOT NULL DEFAULT FALSE,
    actor              TEXT,
    reason             TEXT NOT NULL DEFAULT '',
    explanation        JSONB NOT NULL,
    impact_snapshot    JSONB NOT NULL DEFAULT '[]'::jsonb,
    before_state       JSONB,
    after_state        JSONB,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_memory_events_lineage_seq
    ON memory_events (primary_lineage_id, seq_no);
CREATE INDEX IF NOT EXISTS idx_memory_events_target
    ON memory_events (target_event_id);

-- 6. Saved Query Snapshots (for Stale Answer Detection)
CREATE TABLE IF NOT EXISTS query_snapshots (
    snapshot_id      UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    question         TEXT NOT NULL,
    answer_summary   TEXT NOT NULL,
    cited_lineages   UUID[] NOT NULL,
    integrity_state  TEXT NOT NULL DEFAULT 'VALID' CHECK (integrity_state IN ('VALID', 'STALE_ANSWER')),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
