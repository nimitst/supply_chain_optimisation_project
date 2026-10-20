-- 002: published dataset versions (CAP-D-009 .. CAP-D-011)
--
-- A published version is an immutable, complete selection of one record version for
-- every record of all 25 masters in a lineage, at one business time. Solves are pinned
-- to it, so a later master-record change can never alter what a past run used.

CREATE TABLE master.published_version (
    dataset_version_id            text PRIMARY KEY,           -- 'BASE@v1'
    lineage_id                    text NOT NULL,
    version_number                integer NOT NULL CHECK (version_number > 0),
    parent_dataset_version_id     text REFERENCES master.published_version,
    source_package_id             text,
    source_package_unchanged      boolean NOT NULL,           -- every member is an unedited import
    business_time                 timestamptz NOT NULL,       -- the as-of time the selection used
    published_at                  timestamptz NOT NULL DEFAULT clock_timestamp(),
    published_by                  text NOT NULL,
    purpose                       text NOT NULL CHECK (btrim(purpose) <> ''),
    validation_state              text NOT NULL CHECK (validation_state = 'VALID'),
    logical_master_count          integer NOT NULL CHECK (logical_master_count = 25),
    resolved_record_version_count integer NOT NULL CHECK (resolved_record_version_count > 0),
    resolved_record_versions_hash text NOT NULL,              -- SHA-256 of the member version IDs
    dataset_content_hash          text NOT NULL,              -- SHA-256 of the member contents
    withdrawn_at                  timestamptz,
    withdrawn_by                  text,
    withdrawal_reason             text,
    UNIQUE (lineage_id, version_number),
    CHECK ((withdrawn_at IS NULL) = (withdrawn_by IS NULL) AND (withdrawn_at IS NULL) = (withdrawal_reason IS NULL))
);

CREATE TABLE master.published_member (
    dataset_version_id  text NOT NULL REFERENCES master.published_version,
    master_name         text NOT NULL,
    business_key        text NOT NULL,
    record_version_id   uuid NOT NULL REFERENCES master.record_version,
    PRIMARY KEY (dataset_version_id, master_name, business_key)
);

-- Members can never change once written.
CREATE FUNCTION master.protect_published_member() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'published dataset versions are immutable';
END $$;

CREATE TRIGGER published_member_immutable
    BEFORE UPDATE OR DELETE ON master.published_member
    FOR EACH ROW EXECUTE FUNCTION master.protect_published_member();

-- A published version can't be deleted or edited. The one permitted change is
-- withdrawing it (CAP-D-010): stamping the three withdrawn_* fields, once.
CREATE FUNCTION master.protect_published_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'published dataset versions are never deleted; withdraw instead';
    END IF;
    IF OLD.withdrawn_at IS NOT NULL THEN
        RAISE EXCEPTION 'version % is already withdrawn', OLD.dataset_version_id;
    END IF;
    IF (to_jsonb(NEW) - 'withdrawn_at' - 'withdrawn_by' - 'withdrawal_reason')
       <> (to_jsonb(OLD) - 'withdrawn_at' - 'withdrawn_by' - 'withdrawal_reason') THEN
        RAISE EXCEPTION 'published dataset versions are immutable; only withdrawal is permitted';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER published_version_immutable
    BEFORE UPDATE OR DELETE ON master.published_version
    FOR EACH ROW EXECUTE FUNCTION master.protect_published_version();
