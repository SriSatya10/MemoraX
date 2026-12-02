-- MemoraX Migration 003: Strictly Append-Only Protection on memory_events

CREATE OR REPLACE FUNCTION prevent_memory_events_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'memory_events is strictly append-only; % operations are forbidden. Append a compensating event instead.', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_memory_events_append_only ON memory_events;

CREATE TRIGGER trg_memory_events_append_only
BEFORE UPDATE OR DELETE ON memory_events
FOR EACH ROW
EXECUTE FUNCTION prevent_memory_events_mutation();

