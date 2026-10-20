-- 003: authority model and versioned policy configurations
--   (CAP-N-003, CAP-D-008 authority, CAP-F-014..F-017, CAP-N-007)

CREATE SCHEMA IF NOT EXISTS governance;

-- Who may do what. Grants are never deleted: revoking stamps revoked_at.
CREATE TABLE governance.role_grant (
    grant_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id     text NOT NULL,
    role         text NOT NULL CHECK (role IN ('ADMIN', 'IMPORTER', 'DATA_EDITOR', 'COMMERCIAL_DATA_OWNER',
                                               'PUBLISHER', 'POLICY_OWNER', 'EXCEPTION_APPROVER', 'PLANNER')),
    granted_by   text NOT NULL,
    granted_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
    reason       text NOT NULL,
    revoked_by   text,
    revoked_at   timestamptz
);
CREATE UNIQUE INDEX role_grant_one_live ON governance.role_grant (actor_id, role) WHERE revoked_at IS NULL;

-- Every authority decision, allowed or denied (CAP-N-007).
CREATE TABLE governance.authority_event (
    event_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at  timestamptz NOT NULL DEFAULT clock_timestamp(),
    actor_id     text NOT NULL,
    action       text NOT NULL,
    target       text NOT NULL,
    outcome      text NOT NULL CHECK (outcome IN ('ALLOWED', 'DENIED')),
    detail       text NOT NULL
);

-- Versioned, immutable policy configurations ('DEFAULT@v1'), selectable independently
-- of the dataset version (CAP-F-014).
CREATE TABLE governance.policy_configuration (
    policy_configuration_id  text PRIMARY KEY,
    name                     text NOT NULL,
    version_number           integer NOT NULL CHECK (version_number > 0),
    parent_id                text REFERENCES governance.policy_configuration,
    content                  jsonb NOT NULL,
    content_hash             text NOT NULL,
    created_by               text NOT NULL,
    created_at               timestamptz NOT NULL DEFAULT clock_timestamp(),
    reason                   text NOT NULL CHECK (btrim(reason) <> ''),
    withdrawn_at             timestamptz,
    withdrawn_by             text,
    withdrawal_reason        text,
    UNIQUE (name, version_number),
    CHECK ((withdrawn_at IS NULL) = (withdrawn_by IS NULL) AND (withdrawn_at IS NULL) = (withdrawal_reason IS NULL))
);

CREATE FUNCTION governance.protect_policy() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'policy configurations are never deleted; withdraw instead';
    END IF;
    IF OLD.withdrawn_at IS NOT NULL THEN
        RAISE EXCEPTION 'policy % is already withdrawn', OLD.policy_configuration_id;
    END IF;
    IF (to_jsonb(NEW) - 'withdrawn_at' - 'withdrawn_by' - 'withdrawal_reason')
       <> (to_jsonb(OLD) - 'withdrawn_at' - 'withdrawn_by' - 'withdrawal_reason') THEN
        RAISE EXCEPTION 'policy configurations are immutable; create a new version';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER policy_configuration_immutable
    BEFORE UPDATE OR DELETE ON governance.policy_configuration
    FOR EACH ROW EXECUTE FUNCTION governance.protect_policy();

-- The audit log is append-only too.
CREATE FUNCTION governance.protect_log() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'the authority log is append-only';
END $$;

CREATE TRIGGER authority_event_append_only
    BEFORE UPDATE OR DELETE ON governance.authority_event
    FOR EACH ROW EXECUTE FUNCTION governance.protect_log();

-- The importer is a system actor; people get roles through grant().
INSERT INTO governance.role_grant (actor_id, role, granted_by, reason)
VALUES ('system:import', 'IMPORTER', 'migration:003', 'supplied packages are imported by the system');
