-- 004: background solve runs (CAP-D-011, CAP-F-018, CAP-F-025, CAP-N-005..N-007)
--
-- A run is pinned to a published dataset version, a policy version and method settings
-- when it is requested. A worker process claims QUEUED runs and solves them in the
-- background. "Stale" is not stored: it is derived in solve.run_status from whether the
-- run's inputs are still the current ones.

CREATE SCHEMA IF NOT EXISTS solve;

CREATE TABLE solve.run (
    run_id                   text PRIMARY KEY,
    dataset_version_id       text NOT NULL REFERENCES master.published_version,
    policy_configuration_id  text NOT NULL REFERENCES governance.policy_configuration,
    method                   jsonb NOT NULL,
    method_hash              text NOT NULL,
    purpose                  text NOT NULL,
    requested_by             text NOT NULL,
    requested_at             timestamptz NOT NULL DEFAULT clock_timestamp(),
    state                    text NOT NULL DEFAULT 'QUEUED'
                             CHECK (state IN ('QUEUED', 'RUNNING', 'SUCCEEDED', 'INFEASIBLE', 'FAILED',
                                              'INTERRUPTED', 'CANCELLED')),
    worker_id                text,
    started_at               timestamptz,
    heartbeat_at             timestamptz,
    finished_at              timestamptz,
    progress                 text,
    -- outcome (set once, when the run finishes)
    solver_status            text,           -- feasible_time_limited, best_found, infeasible, ...
    method_classification    text,           -- HEURISTIC
    stage_1_shortage         double precision,
    stage_2_value_cost       double precision,
    validation_pass          boolean,
    benchmark_pass           boolean,
    artifact_dir             text,
    message                  text
);
CREATE INDEX run_queue_idx ON solve.run (requested_at) WHERE state = 'QUEUED';

-- Every state change, with time and message (CAP-N-007). Append-only.
CREATE TABLE solve.run_event (
    event_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id       text NOT NULL REFERENCES solve.run,
    occurred_at  timestamptz NOT NULL DEFAULT clock_timestamp(),
    from_state   text,
    to_state     text NOT NULL,
    message      text NOT NULL
);

-- Only legal state changes; pinned inputs and finished outcomes never change.
CREATE FUNCTION solve.guard_run() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    allowed text[] := CASE OLD.state
        WHEN 'QUEUED'  THEN ARRAY['QUEUED', 'RUNNING', 'CANCELLED']
        WHEN 'RUNNING' THEN ARRAY['RUNNING', 'SUCCEEDED', 'INFEASIBLE', 'FAILED', 'INTERRUPTED']
        ELSE ARRAY[]::text[] END;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'solve runs are never deleted';
    END IF;
    IF NOT NEW.state = ANY (allowed) THEN
        RAISE EXCEPTION 'run %: % -> % is not allowed', OLD.run_id, OLD.state, NEW.state;
    END IF;
    IF (NEW.dataset_version_id, NEW.policy_configuration_id, NEW.method, NEW.method_hash, NEW.requested_by,
        NEW.requested_at, NEW.purpose)
       IS DISTINCT FROM
       (OLD.dataset_version_id, OLD.policy_configuration_id, OLD.method, OLD.method_hash, OLD.requested_by,
        OLD.requested_at, OLD.purpose) THEN
        RAISE EXCEPTION 'run %: pinned inputs never change', OLD.run_id;
    END IF;
    IF NEW.state IS DISTINCT FROM OLD.state THEN
        INSERT INTO solve.run_event (run_id, from_state, to_state, message)
        VALUES (NEW.run_id, OLD.state, NEW.state, coalesce(NEW.message, NEW.progress, ''));
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER run_state_guard BEFORE UPDATE OR DELETE ON solve.run
    FOR EACH ROW EXECUTE FUNCTION solve.guard_run();

CREATE FUNCTION solve.log_queued() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO solve.run_event (run_id, from_state, to_state, message)
    VALUES (NEW.run_id, NULL, NEW.state, 'requested by ' || NEW.requested_by);
    RETURN NEW;
END $$;

CREATE TRIGGER run_queued AFTER INSERT ON solve.run
    FOR EACH ROW EXECUTE FUNCTION solve.log_queued();

CREATE FUNCTION solve.protect_events() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'run events are append-only';
END $$;

CREATE TRIGGER run_event_append_only BEFORE UPDATE OR DELETE ON solve.run_event
    FOR EACH ROW EXECUTE FUNCTION solve.protect_events();

-- What a user sees (CAP-F-025, CAP-N-006): the state plus whether a finished run is
-- still current. A run is STALE when its dataset or policy version was withdrawn or a
-- newer version of either now exists.
CREATE VIEW solve.run_status AS
SELECT r.*,
       CASE
         WHEN r.state <> 'SUCCEEDED' THEN NULL
         WHEN dv.withdrawn_at IS NOT NULL THEN 'STALE: dataset version withdrawn'
         WHEN pc.withdrawn_at IS NOT NULL THEN 'STALE: policy configuration withdrawn'
         WHEN EXISTS (SELECT 1 FROM master.published_version n
                      WHERE n.lineage_id = dv.lineage_id AND n.version_number > dv.version_number
                        AND n.withdrawn_at IS NULL)
              THEN 'STALE: newer dataset version published'
         WHEN EXISTS (SELECT 1 FROM governance.policy_configuration n
                      WHERE n.name = pc.name AND n.version_number > pc.version_number AND n.withdrawn_at IS NULL)
              THEN 'STALE: newer policy version'
         ELSE 'CURRENT'
       END AS freshness
FROM solve.run r
JOIN master.published_version dv USING (dataset_version_id)
JOIN governance.policy_configuration pc USING (policy_configuration_id);
