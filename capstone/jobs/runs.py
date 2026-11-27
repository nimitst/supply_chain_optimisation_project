"""Solve runs as background jobs (CAP-D-011, CAP-F-018, CAP-F-025, CAP-N-005, CAP-N-006).

  submit   pin a published dataset version + policy version + method settings, queue it
  cancel   withdraw a run that hasn't started
  claim    a worker takes the oldest queued run (FOR UPDATE SKIP LOCKED: never two workers)
  finish   record the outcome: SUCCEEDED, INFEASIBLE or FAILED
  sweep    a RUNNING run whose worker stopped sending heartbeats becomes INTERRUPTED
  status   state + freshness (CURRENT or STALE and why) from the solve.run_status view

Run:  python -m capstone.jobs.runs submit --version BASE@v1 --policy DEFAULT@v1 --actor nimit --purpose "..."
      python -m capstone.jobs.runs list
"""
import argparse
import hashlib
import json
from pathlib import Path
import uuid
from datetime import datetime, timedelta, timezone

from capstone.db import authority

MODEL_VERSION = "1.0.0"
DEFAULT_METHOD = {"iterations": 3, "time_limit_seconds": 120, "stage1_time_limit_seconds": 600, "mip_gap": 1e-4,
                  "solver": "HiGHS",
                  "model_version": MODEL_VERSION}
HEARTBEAT_TIMEOUT = timedelta(minutes=10)

STATUS_COLUMNS = ("run_id", "dataset_version_id", "policy_configuration_id", "method", "purpose", "requested_by",
                  "requested_at", "state", "worker_id", "started_at", "heartbeat_at", "finished_at", "progress",
                  "solver_status", "method_classification", "stage_1_status", "stage_1_shortage", "stage_2_value_cost",
                  "validation_pass", "benchmark_pass", "artifact_dir", "message", "freshness")


def method_hash(method):
    return hashlib.sha256(json.dumps(method, sort_keys=True).encode()).hexdigest()


def submit(conn, version_id, policy_id, actor_id, purpose, method=None):
    """Queue a run. Returns its run_id; an identical run already waiting or running is reused."""
    method = {**DEFAULT_METHOD, **(method or {})}
    authority.require(conn, actor_id, "solve.run", f"{version_id} with {policy_id}")
    if not purpose or not purpose.strip():
        raise ValueError("a run needs a purpose")
    cur = conn.cursor()
    cur.execute("SELECT withdrawn_at FROM master.published_version WHERE dataset_version_id = %s", (version_id,))
    found = cur.fetchone()
    if not found or found[0]:
        raise ValueError(f"{version_id} is not a selectable published dataset version")
    cur.execute("SELECT withdrawn_at FROM governance.policy_configuration WHERE policy_configuration_id = %s",
                (policy_id,))
    found = cur.fetchone()
    if not found or found[0]:
        raise ValueError(f"{policy_id} is not a selectable policy configuration")
    digest = method_hash(method)
    with conn.transaction():
        cur.execute("SELECT run_id FROM solve.run WHERE dataset_version_id = %s AND policy_configuration_id = %s"
                    " AND method_hash = %s AND state IN ('QUEUED', 'RUNNING') LIMIT 1", (version_id, policy_id, digest))
        existing = cur.fetchone()
        if existing:
            return existing[0]
        run_id = (f"RUN-{version_id.replace('@', '-')}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
                  f"-{uuid.uuid4().hex[:6]}")
        cur.execute("INSERT INTO solve.run (run_id, dataset_version_id, policy_configuration_id, method, method_hash,"
                    " purpose, requested_by) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (run_id, version_id, policy_id, json.dumps(method), digest, purpose, actor_id))
    return run_id


def cancel(conn, run_id, actor_id, reason):
    authority.require(conn, actor_id, "solve.run", f"cancel {run_id}")
    with conn.transaction():
        cur = conn.cursor()
        cur.execute("UPDATE solve.run SET state = 'CANCELLED', finished_at = clock_timestamp(), message = %s"
                    " WHERE run_id = %s AND state = 'QUEUED'", (f"cancelled by {actor_id}: {reason}", run_id))
        if cur.rowcount != 1:
            raise ValueError(f"{run_id} isn't waiting in the queue; only queued runs can be cancelled")


def claim(conn, worker_id, run_id=None):
    """Take the oldest queued run (or the named one), or None. Safe with several workers."""
    with conn.transaction():
        cur = conn.cursor()
        cur.execute("UPDATE solve.run SET state = 'RUNNING', worker_id = %s, started_at = clock_timestamp(),"
                    " heartbeat_at = clock_timestamp(), progress = 'started', message = %s"
                    " WHERE run_id = (SELECT run_id FROM solve.run WHERE state = 'QUEUED'"
                    "                 AND (%s::text IS NULL OR run_id = %s)"
                    "                 ORDER BY requested_at FOR UPDATE SKIP LOCKED LIMIT 1)"
                    " RETURNING run_id, dataset_version_id, policy_configuration_id, method, requested_by",
                    (worker_id, f"claimed by {worker_id}", run_id, run_id))
        found = cur.fetchone()
    if not found:
        return None
    return dict(zip(("run_id", "dataset_version_id", "policy_configuration_id", "method", "requested_by"), found))


def heartbeat(conn, run_id, progress):
    with conn.transaction():
        conn.execute("UPDATE solve.run SET heartbeat_at = clock_timestamp(), progress = %s"
                     " WHERE run_id = %s AND state = 'RUNNING'", (progress[:500], run_id))


def finish(conn, run_id, state, message, outcome=None):
    o = outcome or {}
    with conn.transaction():
        cur = conn.cursor()
        cur.execute("UPDATE solve.run SET state = %s, finished_at = clock_timestamp(), message = %s,"
                    " solver_status = %s, method_classification = %s, stage_1_status = %s,"
                    " stage_1_shortage = %s, stage_2_value_cost = %s,"
                    " validation_pass = %s, benchmark_pass = %s, artifact_dir = %s"
                    " WHERE run_id = %s AND state = 'RUNNING'",
                    (state, message[:2000], o.get("status"), o.get("method_classification"), o.get("stage_1_status"),
                     o.get("stage_1_shortage"), o.get("stage_2_value_cost"), o.get("validation_pass"),
                     o.get("benchmark_pass"), o.get("run_dir") and str(o["run_dir"]), run_id))
        if cur.rowcount != 1:
            raise ValueError(f"{run_id} is not running (it may have been marked interrupted)")


def sweep(conn, timeout=HEARTBEAT_TIMEOUT):
    """Runs whose worker went silent become INTERRUPTED, so the user can see it and retry."""
    with conn.transaction():
        cur = conn.cursor()
        cur.execute("UPDATE solve.run SET state = 'INTERRUPTED', finished_at = clock_timestamp(),"
                    " message = 'no heartbeat from ' || worker_id || ' since ' || heartbeat_at || '; resubmit to retry'"
                    " WHERE state = 'RUNNING' AND heartbeat_at < clock_timestamp() - %s RETURNING run_id", (timeout,))
        return [r[0] for r in cur.fetchall()]


def status(conn, run_id):
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join(STATUS_COLUMNS)} FROM solve.run_status WHERE run_id = %s", (run_id,))
    found = cur.fetchone()
    if not found:
        raise KeyError(f"No run {run_id}")
    return dict(zip(STATUS_COLUMNS, found))


def recent(conn, limit=20):
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join(STATUS_COLUMNS)} FROM solve.run_status ORDER BY requested_at DESC LIMIT %s",
                (limit,))
    return [dict(zip(STATUS_COLUMNS, r)) for r in cur.fetchall()]


def label(run):
    """One honest word for a run (CAP-F-025): never shows a stale or failed run as current."""
    if run["state"] != "SUCCEEDED":
        return run["state"]
    tags = [run["freshness"].split(":")[0]]
    # A result whose evidence files are gone can't be checked or traced, so it says so (CAP-V-007)
    if run.get("artifact_dir") is not None and not Path(run["artifact_dir"], "evaluation", "metrics.json").exists():
        tags.append("EVIDENCE MISSING")
    if run["stage_1_status"] and run["stage_1_status"] != "optimal":
        tags.append("SHORTAGE NOT PROVEN MINIMAL")
    if run["solver_status"] == "feasible_time_limited":
        tags.append("TIME-LIMITED")
    if run["method_classification"] == "HEURISTIC":
        tags.append("HEURISTIC")
    return " / ".join(tags)


if __name__ == "__main__":
    from capstone.db.connection import connect
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("submit")
    s.add_argument("--version", required=True)
    s.add_argument("--policy", required=True)
    s.add_argument("--actor", required=True)
    s.add_argument("--purpose", required=True)
    s.add_argument("--time-limit", type=float)
    s.add_argument("--iterations", type=int)
    c = sub.add_parser("cancel")
    c.add_argument("run_id")
    c.add_argument("--actor", required=True)
    c.add_argument("--reason", required=True)
    st = sub.add_parser("status")
    st.add_argument("run_id")
    sub.add_parser("list")
    a = p.parse_args()
    with connect() as conn:
        if a.cmd == "submit":
            method = {k: v for k, v in {"time_limit_seconds": a.time_limit, "iterations": a.iterations}.items() if v}
            print(submit(conn, a.version, a.policy, a.actor, a.purpose, method))
        elif a.cmd == "cancel":
            cancel(conn, a.run_id, a.actor, a.reason)
            print(f"{a.run_id} cancelled")
        elif a.cmd == "status":
            r = status(conn, a.run_id)
            print(json.dumps({**{k: str(v) for k, v in r.items()}, "label": label(r)}, indent=2))
        else:
            for r in recent(conn):
                stage2 = f"{r['stage_2_value_cost']:,.2f}" if r["stage_2_value_cost"] is not None else "-"
                print(f"{r['run_id']:<45} {label(r):<38} {r['dataset_version_id']:<10} "
                      f"{r['policy_configuration_id']:<12} stage2 {stage2:>14}  {r['progress'] or ''}")
