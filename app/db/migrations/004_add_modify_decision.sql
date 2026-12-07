-- MemoraX Migration 004: Support MODIFY decision and MEMORY_MODIFIED event type

DO $$
DECLARE
    con_name TEXT;
BEGIN
    SELECT c.conname INTO con_name
    FROM pg_constraint c
    JOIN pg_class t ON c.conrelid = t.oid
    WHERE t.relname = 'memory_events'
      AND c.contype = 'c'
      AND pg_get_constraintdef(c.oid) ILIKE '%decision%CREATE%UPDATE%';
    IF con_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE memory_events DROP CONSTRAINT %I', con_name);
    END IF;
END $$;

ALTER TABLE memory_events
    ADD CONSTRAINT memory_events_decision_check
    CHECK (decision IS NULL OR decision IN ('CREATE', 'UPDATE', 'MODIFY', 'COEXIST', 'REJECT'));

DO $$
DECLARE
    con_name TEXT;
BEGIN
    SELECT c.conname INTO con_name
    FROM pg_constraint c
    JOIN pg_class t ON c.conrelid = t.oid
    WHERE t.relname = 'memory_events'
      AND c.contype = 'c'
      AND pg_get_constraintdef(c.oid) ILIKE '%event_type%MEMORY_CREATED%';
    IF con_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE memory_events DROP CONSTRAINT %I', con_name);
    END IF;
END $$;

ALTER TABLE memory_events
    ADD CONSTRAINT memory_events_event_type_check
    CHECK (event_type IN (
        'MEMORY_CREATED',
        'MEMORY_UPDATED',
        'MEMORY_MODIFIED',
        'BRANCH_COEXISTED',
        'CLAIM_QUARANTINED',
        'EVENT_REVERTED',
        'QUARANTINE_PROMOTED',
        'QUARANTINE_DISMISSED'
    ));
