"""CAP-N-005: every non-solver call a screen makes, timed against a running app.

    python checks/timings.py [--base http://127.0.0.1:8001] [--repeat 10]

Signs in as the temporary 'checker' account of checks/serve_rollback.py (or set CHECK_USER /
CHECK_PASSWORD), calls each endpoint `repeat` times and writes median, 95th percentile and
maximum server response times to capstone/docs/evidence/response_times.{csv,md}. The target is
2 seconds; solves are excluded because they run in the background with progress."""
import argparse
import csv
import os
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

RUN = "RUN-BASE-v1-20261106T120940Z-0e70ee"
RUN2 = "RUN-BASE-v1-20261105T114909Z-10c5e2"
CALLS = [
    ("Datasets", "GET", "/api/datasets", None),
    ("One dataset: draft and versions", "GET", "/api/datasets/BASE", None),
    ("Table search by name", "GET", "/api/datasets/BASE/masters/supply_contracts?q=Clearwater&limit=500", None),
    ("Largest table (first 500)", "GET", "/api/datasets/BASE/masters/terminal_demand?limit=500", None),
    ("Record and history", "GET", "/api/datasets/BASE/masters/supply_contracts/records/CTR-00066", None),
    ("Policies", "GET", "/api/policies", None),
    ("Incoterms", "GET", "/api/datasets/BASE/incoterms", None),
    ("One Incoterm with effects", "GET", "/api/datasets/BASE/incoterms/FCA", None),
    ("Incoterm impact preview", "POST", "/api/datasets/BASE/incoterms/FCA/impact", "impact"),
    ("Supply graph", "GET", "/api/graph?source=BASE@v1", None),
    ("Solve runs", "GET", "/api/runs?limit=50", None),
    ("One run", "GET", f"/api/runs/{RUN}", None),
    ("Results: plan by week", "GET", f"/api/runs/{RUN}/results/plan", None),
    ("Results: constraints and risk", "GET", f"/api/runs/{RUN}/results/constraints", None),
    ("Results: value trace", "GET", f"/api/runs/{RUN}/results/trace", None),
    ("Comparison of two runs", "GET", f"/api/comparisons?base={RUN}&compare={RUN2}", None),
    ("Benchmark reproduction", "GET", f"/api/runs/{RUN}/benchmark", None),
    ("Decision summary", "GET", f"/api/runs/{RUN2}/decision?baseline={RUN}", None),
    ("Glossary", "GET", "/api/glossary", None),
]
OUT = Path(__file__).resolve().parents[1] / "capstone" / "docs" / "evidence"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://127.0.0.1:8001")
    p.add_argument("--repeat", type=int, default=10)
    a = p.parse_args()
    c = httpx.Client(base_url=a.base, timeout=30)
    r = c.post("/api/session", json={"actor_id": os.environ.get("CHECK_USER", "checker"),
                                     "password": os.environ.get("CHECK_PASSWORD", "checker-password-123")})
    r.raise_for_status()
    impact = {"content": c.get("/api/datasets/BASE/incoterms/FCA").json()["current"]["content"]}

    rows = []
    for name, method, path, body in CALLS:
        times, status = [], None
        for _ in range(a.repeat):
            t0 = time.perf_counter()
            resp = c.request(method, path, json=impact if body == "impact" else None)
            times.append(time.perf_counter() - t0)
            status = resp.status_code
        times.sort()
        rows.append({"screen call": name, "request": f"{method} {path}", "status": status,
                     "median_s": round(statistics.median(times), 3),
                     "p95_s": round(times[max(0, round(0.95 * len(times)) - 1)], 3),
                     "max_s": round(times[-1], 3), "within_2s": times[-1] <= 2.0})
        print(f"{'ok ' if rows[-1]['within_2s'] and status < 400 else 'NO '} {name:34} {status} "
              f"median {rows[-1]['median_s']:.3f}s  max {rows[-1]['max_s']:.3f}s")

    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "response_times.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    ok = all(r["within_2s"] and r["status"] < 400 for r in rows)
    lines = [f"# Response times (CAP-N-005)\n",
             f"Measured {stamp} against {a.base}, {a.repeat} calls each, from the same machine, on the full",
             "BASE data. Times are the server's answer to each call a screen makes; solves are not included",
             "because they run in the background and the screen shows their progress.\n",
             f"**Result: {'every call answered within 2 seconds' if ok else 'NOT every call within 2 seconds'}"
             f" (slowest single call {max(r['max_s'] for r in rows):.2f} s).**\n",
             "| Screen call | Median (s) | 95th pct (s) | Max (s) |", "|---|---:|---:|---:|"]
    lines += [f"| {r['screen call']} | {r['median_s']:.3f} | {r['p95_s']:.3f} | {r['max_s']:.3f} |" for r in rows]
    lines += ["", "Rerun: start `checks/serve_rollback.py`, then `python checks/timings.py`."]
    (OUT / "response_times.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
