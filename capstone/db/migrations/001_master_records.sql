-- 001: versioned master records (CAP-D-002 .. CAP-D-007)
--
-- One table holds every version of every record of all 25 logical masters.
-- A record's business fields are in `content` (JSONB), validated in the application
-- against schemas/raw_data before insert (CAP-D-008).
--
-- Two kinds of time (CAP-D-005):
--   effective              business-valid time, [from, to); NULL upper bound = open-ended
--   recorded_at/superseded_at  audit time: when this version was believed
-- A version is "current" while superseded_at IS NULL.

CREATE SCHEMA IF NOT EXISTS master;

CREATE TABLE master.record_version (
    record_version_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    lineage_id          text NOT NULL,          -- which dataset reality, e.g. 'BASE', 'SCN-01'
    master_name         text NOT NULL,          -- 'supply_contracts', ...
    business_key        text NOT NULL,          -- primary-key value(s), '|'-joined: 'CTR-00016'
    content             jsonb NOT NULL,
    content_hash        text NOT NULL,          -- SHA-256 of the canonical JSON content
    effective           tstzrange NOT NULL CHECK (NOT isempty(effective)),
    recorded_at         timestamptz NOT NULL DEFAULT clock_timestamp(),
    superseded_at       timestamptz,
    active_flag         boolean NOT NULL DEFAULT true,   -- false = retired
    predecessor_id      uuid REFERENCES master.record_version,
    actor_id            text NOT NULL,
    change_reason       text NOT NULL,
    source_package_id   text,
    source_schema_version text NOT NULL,
    validation_state    text NOT NULL CHECK (validation_state IN ('VALID', 'INVALID')),
    CHECK (superseded_at IS NULL OR superseded_at >= recorded_at),

    -- The current view never holds two overlapping versions of one record.
    -- Enforced by PostgreSQL itself (needs btree_gist), not just by application code.
    CONSTRAINT no_overlapping_current_versions EXCLUDE USING gist (
        lineage_id WITH =, master_name WITH =, business_key WITH =, effective WITH &&
    ) WHERE (superseded_at IS NULL)
);

CREATE INDEX record_version_current_idx
    ON master.record_version (lineage_id, master_name) WHERE superseded_at IS NULL;
CREATE INDEX record_version_key_idx
    ON master.record_version (lineage_id, master_name, business_key);

-- History is append-only: a version can never be edited or deleted. The one permitted
-- change is stamping superseded_at, once, when a successor replaces it.
CREATE FUNCTION master.protect_history() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'master.record_version is append-only: retire or end-date a record instead of deleting it';
    END IF;
    IF OLD.superseded_at IS NOT NULL THEN
        RAISE EXCEPTION 'version % is already superseded and can no longer change', OLD.record_version_id;
    END IF;
    IF (to_jsonb(NEW) - 'superseded_at') <> (to_jsonb(OLD) - 'superseded_at') THEN
        RAISE EXCEPTION 'only superseded_at may be set on an existing version';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER record_version_append_only
    BEFORE UPDATE OR DELETE ON master.record_version
    FOR EACH ROW EXECUTE FUNCTION master.protect_history();
