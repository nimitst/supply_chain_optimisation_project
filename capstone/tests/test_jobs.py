"""Background solve runs: queue, worker outcomes, staleness and state guards
(CAP-F-018, CAP-F-025, CAP-N-005, CAP-N-006).

A stand-in runner replaces the 15-minute solve, so these test the run lifecycle, not
the model. Each test runs in a rolled-back transaction. Skipped without a database.
"""
import tempfile
from pathlib import Path
import pytest

from capstone.model import network_model as nm
from capstone.tests.conftest import grant_test_roles

psycopg = pytest.importorskip("psycopg")
from capstone.db import authority  # noqa: E402
from capstone.db import policy as pol  # noqa: E402
from capstone.db import publish as pb  # noqa: E402
from capstone.db.connection import connect  # noqa: E402
from capstone.db.migrate import migrate  # noqa: E402
from capstone.jobs import runs, worker  # noqa: E402


@pytest.fixture(scope="module")
def setup_conn():
    try:
        c = connect()
    except (RuntimeError, psycopg.OperationalError) as e:
        pytest.skip(f"no database: {e}")
    migrate(c, log=lambda *a: None)
    yield c
    c.close()


@pytest.fixture()
def conn(setup_conn):
    with setup_conn.transaction(force_rollback=True):
        grant_test_roles(setup_conn)
        yield setup_conn


@pytest.fixture()
def pins(conn):
    """A published dataset version and a policy version for the run to pin."""
    version = pb.publish(conn, "BASE", "a", "jobs test")
    policy = pol.create(conn, {**nm.default_policy(), "name": "JOBTEST"}, "a", "jobs test")
    return version, policy


def ok_runner(job, log):
    log("iteration 1: stage 2 4,418,743.85")
    run_dir = Path(tempfile.mkdtemp()) / job["run_id"]           # a run whose evidence exists
    (run_dir / "evaluation").mkdir(parents=True)
    (run_dir / "evaluation" / "metrics.json").write_text("{}")
    return {"run_dir": str(run_dir), "status": "feasible_time_limited", "method_classification": "HEURISTIC",
            "stage_1_status": "optimal",
            "stage_1_shortage": 0.0, "stage_2_value_cost": 4418743.85, "validation_pass": True,
            "benchmark_pass": True, "failures": [], "schema_errors": {}}


def queued_and_claimed(conn, pins):
    run_id = runs.submit(conn, *pins, "a", "test")
    job = runs.claim(conn, "test-worker", run_id)    # the test's own run, not a real queued one
    assert job["run_id"] == run_id
    return job


# ---------------------------------------------------------------- submit
def test_submit_needs_planner(conn, pins):
    with pytest.raises(authority.NotAuthorised):
        runs.submit(conn, *pins, "nobody", "try")


def test_submit_queues_and_reuses_an_identical_waiting_run(conn, pins):
    run_id = runs.submit(conn, *pins, "a", "first")
    assert runs.status(conn, run_id)["state"] == "QUEUED"
    assert runs.submit(conn, *pins, "a", "same again") == run_id
    events = conn.execute("SELECT to_state FROM solve.run_event WHERE run_id = %s", (run_id,)).fetchall()
    assert events == [("QUEUED",)]


def test_withdrawn_inputs_cant_be_queued(conn, pins):
    pb.withdraw(conn, pins[0], "a", "mistake")
    with pytest.raises(ValueError, match="not a selectable"):
        runs.submit(conn, *pins, "a", "try")


# ---------------------------------------------------------------- worker outcomes
def test_claim_takes_each_run_once(conn, pins):
    job = queued_and_claimed(conn, pins)
    assert runs.claim(conn, "second-worker", job["run_id"]) is None


def test_success_is_current_and_honestly_labelled(conn, pins):
    job = queued_and_claimed(conn, pins)
    r = worker.process(conn, job, runner=ok_runner, heartbeat=False)
    assert (r["state"], r["freshness"]) == ("SUCCEEDED", "CURRENT")
    assert runs.label(r) == "CURRENT / TIME-LIMITED / HEURISTIC"
    assert r["stage_2_value_cost"] == 4418743.85


def test_time_limited_stage_1_is_flagged(conn, pins):
    job = queued_and_claimed(conn, pins)
    unproven = lambda job, log: {**ok_runner(job, log), "stage_1_status": "feasible_time_limited"}
    r = worker.process(conn, job, runner=unproven, heartbeat=False)
    assert "SHORTAGE NOT PROVEN MINIMAL" in runs.label(r)


def test_failed_validation_is_never_a_valid_result(conn, pins):
    job = queued_and_claimed(conn, pins)
    bad = lambda job, log: {**ok_runner(job, log), "validation_pass": False, "failures": ["bound: LANE_CAPACITY"]}
    r = worker.process(conn, job, runner=bad, heartbeat=False)
    assert r["state"] == "FAILED" and "not a valid recommendation" in r["message"]


def test_infeasible_is_explained(conn, pins):
    job = queued_and_claimed(conn, pins)

    def infeasible(job, log):
        raise RuntimeError("No feasible plan: [('WEIGHTED_SHORTAGE', 'infeasible')]")
    r = worker.process(conn, job, runner=infeasible, heartbeat=False)
    assert r["state"] == "INFEASIBLE" and "hard constraints" in r["message"]


def test_crash_is_recorded_as_failed(conn, pins):
    job = queued_and_claimed(conn, pins)
    r = worker.process(conn, job, runner=lambda job, log: 1 / 0, heartbeat=False)
    assert r["state"] == "FAILED" and "ZeroDivisionError" in r["message"]


# ---------------------------------------------------------------- stale, interrupted, cancelled
def test_newer_dataset_version_makes_a_result_stale(conn, pins):
    job = queued_and_claimed(conn, pins)
    worker.process(conn, job, runner=ok_runner, heartbeat=False)
    pb.publish(conn, "BASE", "a", "newer data")
    r = runs.status(conn, job["run_id"])
    assert r["freshness"] == "STALE: newer dataset version published"
    assert runs.label(r).startswith("STALE")


def test_newer_policy_makes_a_result_stale(conn, pins):
    job = queued_and_claimed(conn, pins)
    worker.process(conn, job, runner=ok_runner, heartbeat=False)
    pol.create(conn, {**nm.default_policy(), "name": "JOBTEST"}, "a", "revised")
    assert runs.status(conn, job["run_id"])["freshness"] == "STALE: newer policy version"


def test_silent_worker_becomes_interrupted(conn, pins):
    job = queued_and_claimed(conn, pins)
    conn.execute("UPDATE solve.run SET heartbeat_at = now() - interval '1 hour' WHERE run_id = %s", (job["run_id"],))
    assert job["run_id"] in runs.sweep(conn)
    r = runs.status(conn, job["run_id"])
    assert r["state"] == "INTERRUPTED" and "resubmit" in r["message"]


def test_only_queued_runs_can_be_cancelled(conn, pins):
    run_id = runs.submit(conn, *pins, "a", "cancel me")
    runs.cancel(conn, run_id, "a", "wrong policy")
    assert runs.status(conn, run_id)["state"] == "CANCELLED"
    job = queued_and_claimed(conn, pins)
    with pytest.raises(ValueError):
        runs.cancel(conn, job["run_id"], "a", "too late")


# ---------------------------------------------------------------- guarded by PostgreSQL
def test_database_blocks_illegal_changes(conn, pins):
    job = queued_and_claimed(conn, pins)
    worker.process(conn, job, runner=ok_runner, heartbeat=False)
    for statement in ("UPDATE solve.run SET state = 'RUNNING' WHERE run_id = %s",           # finished is final
                      "UPDATE solve.run SET dataset_version_id = 'BASE@v1' WHERE run_id = %s",  # pins never change
                      "DELETE FROM solve.run WHERE run_id = %s"):
        with pytest.raises(psycopg.errors.RaiseException):
            with conn.transaction():
                conn.execute(statement, (job["run_id"],))
    states = [s for (s,) in conn.execute("SELECT to_state FROM solve.run_event WHERE run_id = %s ORDER BY event_id",
                                         (job["run_id"],)).fetchall()]
    assert states == ["QUEUED", "RUNNING", "SUCCEEDED"]



def test_worker_connection_commits_each_step(monkeypatch):
    """Regression: the worker's claims and outcomes were invisible to everyone else. Its first
    plain read opened a transaction that never closed, turning every later claim/finish into
    an uncommitted savepoint. The worker must use an autocommit connection."""
    seen = {}

    def fake_connect(autocommit=False):
        seen["autocommit"] = autocommit
        raise SystemExit
    monkeypatch.setattr(worker, "connect", fake_connect)
    with pytest.raises(SystemExit):
        worker.main(once=True)
    assert seen["autocommit"] is True


def test_success_without_its_evidence_files_says_so(conn, pins, tmp_path):
    # CAP-V-007: a cost with nothing behind it must not look like a usable result
    job = queued_and_claimed(conn, pins)
    gone = lambda job, log: {**ok_runner(job, log), "run_dir": tmp_path / "deleted"}
    r = worker.process(conn, job, runner=gone, heartbeat=False)
    assert r["state"] == "SUCCEEDED" and "EVIDENCE MISSING" in runs.label(r)
