"""Background solve worker (CAP-N-005: long work never blocks the user).

Loop: mark silent runs INTERRUPTED, claim the oldest queued run, solve it with the
pipeline while a heartbeat thread reports progress, then record the outcome:

  SUCCEEDED   a plan that passed independent validation
  INFEASIBLE  no plan satisfies the hard constraints (with the solver's explanation)
  FAILED      anything else, including a plan that failed validation: never shown as valid

Run:  python -m capstone.jobs.worker            keep polling
      python -m capstone.jobs.worker --once     process at most one run, then exit
"""
import argparse
import os
import socket
import threading
import time
import traceback

from capstone.db.connection import connect
from capstone.jobs import runs

HEARTBEAT_SECONDS = 15


def pipeline_runner(job, log):
    """Solve one claimed run with the full pipeline (model, evidence files, validator)."""
    from capstone import pipeline
    m = job["method"]
    return pipeline.main(version=job["dataset_version_id"], policy_id=job["policy_configuration_id"],
                         actor=job["requested_by"], run_id=job["run_id"], time_limit=m["time_limit_seconds"],
                         stage1_time_limit=m.get("stage1_time_limit_seconds", m["time_limit_seconds"]),
                         iterations=m["iterations"], mip_gap=m["mip_gap"], purpose=f"queued run {job['run_id']}",
                         log=log)


class Heartbeat(threading.Thread):
    """Reports progress on its own connection while the solve runs."""

    def __init__(self, run_id):
        super().__init__(daemon=True)
        self.run_id, self.progress, self.stop = run_id, "started", threading.Event()

    def run(self):
        with connect(autocommit=True) as conn:
            while not self.stop.wait(HEARTBEAT_SECONDS):
                runs.heartbeat(conn, self.run_id, self.progress)


def process(conn, job, runner=pipeline_runner, heartbeat=True):
    """Run one claimed job to a final state. Never raises: every outcome is recorded."""
    beat = Heartbeat(job["run_id"]) if heartbeat else None
    if beat:
        beat.start()

    def log(message):
        print(f"[{job['run_id']}] {message}", flush=True)
        if beat:
            beat.progress = str(message)

    try:
        result = runner(job, log)
        if result["validation_pass"]:
            state = "SUCCEEDED"
            message = f"{result['status']}; stage 2 {result['stage_2_value_cost']:,.2f} EUR; validation passed"
        else:
            state = "FAILED"
            message = ("plan failed independent validation, so it is not a valid recommendation: "
                       + "; ".join((result["failures"] or [])[:3] + [str(e) for e in result["schema_errors"].items()][:2]))
        runs.finish(conn, job["run_id"], state, message, result)
    except Exception as e:          # the outcome is recorded whatever happened
        text = str(e)
        infeasible = "infeasible" in text.lower() or "no feasible plan" in text.lower()
        detail = text if infeasible else f"{type(e).__name__}: {text}\n{traceback.format_exc(limit=3)}"
        runs.finish(conn, job["run_id"], "INFEASIBLE" if infeasible else "FAILED",
                    ("no plan satisfies the hard constraints: " if infeasible else "") + detail)
    finally:
        if beat:
            beat.stop.set()
    return runs.status(conn, job["run_id"])


def main(once=False, poll_seconds=5):
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    # Autocommit: without it, the first plain read opens a transaction that never closes,
    # and every later claim/finish becomes an uncommitted savepoint inside it.
    with connect(autocommit=True) as conn:
        print(f"worker {worker_id} waiting for runs", flush=True)
        while True:
            for run_id in runs.sweep(conn):
                print(f"marked {run_id} INTERRUPTED (no heartbeat)", flush=True)
            job = runs.claim(conn, worker_id)
            if job:
                result = process(conn, job)
                print(f"{job['run_id']}: {runs.label(result)} - {result['message']}", flush=True)
            if once:
                return
            if not job:
                time.sleep(poll_seconds)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--once", action="store_true")
    main(once=p.parse_args().once)
