"""CAP-V-007: reports, exports and app views quote the same numbers at the same grain, and the
solver-status words match the run evidence.

For every succeeded run, the run's own evidence files (run_metadata.json, metrics.json) are the
source of truth. Checked against them:
  - the database row the app lists (stage 1, stage 2, solver status, status label);
  - the API the screens read (/api/runs/<id>, the weekly plan, the decision summary);
  - every committed comparison export (artifacts/comparisons/*/*.csv and summary.md);
  - the numbers quoted in the write-ups (docs/method_report.md, docs/formulation.md).

Read-only: the API is driven inside a rolled-back transaction with a temporary account.
Writes capstone/docs/evidence/consistency.md.   Run:  python checks/consistency.py
Re-run before submission, after adding the slides' numbers to QUOTES.
"""
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient  # noqa: E402

from capstone.app import main  # noqa: E402
from capstone.db import users  # noqa: E402
from capstone.db.connection import connect  # noqa: E402
from capstone.paths import REPO_ROOT  # noqa: E402
from capstone.tests.conftest import grant_test_roles  # noqa: E402

ART = REPO_ROOT / "capstone/artifacts"
DOCS = REPO_ROOT / "capstone/docs"
OUT = DOCS / "evidence/consistency.md"
BASE_RUN = "RUN-BASE-v1-20261106T120940Z-0e70ee"

results = []          # (area, subject, check, ok, detail)


def check(area, subject, name, ok, detail=""):
    results.append((area, subject, name, bool(ok), detail))


def close(a, b, tol):
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol


def load(run_dir, name):
    return json.loads((Path(run_dir) / "evaluation" / name).read_text())


# ---------------------------------------------------------------- runs, DB and API
def check_runs(conn, client):
    rows = conn.execute("SELECT run_id, stage_1_shortage, stage_2_value_cost, solver_status, stage_1_status,"
                        " artifact_dir FROM solve.run WHERE state = 'SUCCEEDED' ORDER BY run_id").fetchall()
    listed = {r["run_id"]: r for r in client.get("/api/runs?limit=200").json()["runs"]}
    for run_id, s1, s2, status, s1_status, art in rows:
        if not art or not (Path(art) / "evaluation/run_metadata.json").exists():
            label = listed.get(run_id, {}).get("label", "")
            check("status words", run_id, "evidence files gone, and the label says EVIDENCE MISSING",
                  "EVIDENCE MISSING" in label, f"label '{label}'")
            continue
        meta, met = load(art, "run_metadata.json"), load(art, "metrics.json")
        m_s2 = met["resilience_metrics"]["stage_2_value_cost_eur"]
        check("run", run_id, "stage 2: database = run_metadata = metrics",
              close(s2, meta["stage_2_value_cost"], 0.005) and close(s2, m_s2, 0.005),
              f"{s2:,.2f} / {meta['stage_2_value_cost']:,.2f} / {m_s2:,.2f}")
        check("run", run_id, "weighted shortage: database = run_metadata = metrics",
              close(s1, meta["stage_1_shortage"], 1e-6) and close(s1, met["weighted_shortage"], 1e-6),
              f"{s1:.6f} / {meta['stage_1_shortage']:.6f} / {met['weighted_shortage']:.6f}")
        check("run", run_id, "solver status: database = run_metadata", status == meta["status"], f"{status} / {meta['status']}")

        # status words: what the label says must follow from the evidence
        label = listed.get(run_id, {}).get("label", "")
        says_limited, is_limited = "TIME-LIMITED" in label, meta["status"] == "feasible_time_limited"
        says_unproven, is_unproven = "SHORTAGE NOT PROVEN MINIMAL" in label, s1_status not in (None, "optimal")
        check("status words", run_id, "TIME-LIMITED shown exactly when a stage stopped on its limit",
              says_limited == is_limited, f"label '{label}', status {meta['status']}")
        check("status words", run_id, "SHORTAGE NOT PROVEN MINIMAL shown exactly when stage 1 is unproven",
              says_unproven == is_unproven, f"label '{label}', stage 1 {s1_status}")
        check("status words", run_id, "HEURISTIC shown, as classified",
              ("HEURISTIC" in label) == (meta["formulation_classification"] == "HEURISTIC"), label)

        # what the run screen reads
        detail = client.get(f"/api/runs/{run_id}").json()
        check("app: run page", run_id, "metrics shown = metrics.json", detail["metrics"] == met)
        check("app: run page", run_id, "stage 2 shown = database",
              close(detail["run"]["stage_2_value_cost"], s2, 0.005))

        # weekly plan screen: totals add up to the run's metrics
        weekly = client.get(f"/api/runs/{run_id}/results/plan").json()["weekly"]
        n = len(weekly)
        for col, metric in (("demand", "demand_quantity"), ("served", "served_quantity"), ("short", "shortage_quantity")):
            total = sum(w[col] for w in weekly)
            check("app: plan by week", run_id, f"sum of weekly {col} = metrics {metric}",
                  close(total, met[metric], 0.005 * n + 1e-9), f"{total:,.2f} vs {met[metric]:,.2f}")
        last = weekly[-1]
        check("app: plan by week", run_id, "P12 closing stock = metrics",
              close(last["closing_stock"], met["closing_inventory_quantity"], 0.006),
              f"{last['closing_stock']:,.2f} vs {met['closing_inventory_quantity']:,.2f}")
        check("app: plan by week", run_id, "P12 closing value = metrics",
              close(last["closing_value_eur"], met["closing_inventory_value_eur"], 0.006),
              f"{last['closing_value_eur']:,.2f} vs {met['closing_inventory_value_eur']:,.2f}")

        # decision summary document quotes the run's own numbers
        dec = client.get(f"/api/runs/{run_id}/decision?baseline=none")
        if dec.status_code == 200:
            md = dec.json()["markdown"]
            check("decision summary", run_id, "quotes stage 2 to the cent", f"{m_s2:,.2f}" in md, f"{m_s2:,.2f}")
            check("decision summary", run_id, "quotes service rate", f"{met['service_rate']:.2%}" in md,
                  f"{met['service_rate']:.2%}")
        else:
            check("decision summary", run_id, "builds", False, dec.text[:200])


# ---------------------------------------------------------------- committed comparison exports
def check_comparisons(client):
    for folder in sorted((ART / "comparisons").iterdir()):
        files = sorted(folder.glob("*_comparison.csv"))
        if not files:
            continue
        with files[0].open() as f:
            rows = list(csv.DictReader(f))
        base, comp = rows[0]["base_run_id"], rows[0]["comparison_run_id"]
        live = client.get(f"/api/comparisons?base={base}&compare={comp}")
        if live.status_code != 200:
            check("comparison export", folder.name, "the app can rebuild it", False, live.text[:200])
            continue
        now = {r["metric_name"]: r for r in live.json()["metrics"]}
        bad = [r["metric_name"] for r in rows
               if r["metric_name"] in now
               and not (close(r["base_value"], now[r["metric_name"]]["base_value"], 1e-6 * max(1, abs(float(r["base_value"]))))
                        and close(r["comparison_value"], now[r["metric_name"]]["comparison_value"],
                                  1e-6 * max(1, abs(float(r["comparison_value"])))))]
        missing = [r["metric_name"] for r in rows if r["metric_name"] not in now]
        check("comparison export", folder.name, f"{len(rows)} exported metrics = what the Compare screen shows now",
              not bad and not missing, f"differ: {bad}; not on screen: {missing}" if bad or missing else "")
        b_met = load(ART / base, "metrics.json")["resilience_metrics"]["stage_2_value_cost_eur"]
        c_met = load(ART / comp, "metrics.json")["resilience_metrics"]["stage_2_value_cost_eur"]
        summary = (folder / "summary.md").read_text()
        check("comparison export", folder.name, "summary.md quotes both runs' stage 2",
              f"{b_met:,.2f}" in summary and f"{c_met:,.2f}" in summary, f"{b_met:,.2f} -> {c_met:,.2f}")


# ---------------------------------------------------------------- numbers quoted in the write-ups
def quotes():
    meta = load(ART / BASE_RUN, "run_metadata.json")
    bench = load(ART / BASE_RUN, "base_benchmark_reproduction.json")
    rec = load(ART / BASE_RUN, "reconciliation_summary.json")
    met = load(ART / BASE_RUN, "metrics.json")
    ref = bench["candidate_stage_2_value_cost_eur"] - float(
        bench["material_difference_explanation"].split("by ")[1].split(" EUR")[0].replace(",", ""))
    checks_total = rec["quantity_checks"] + rec["value_checks"] + rec["unit_cost_checks"]
    s2 = lambda run: load(ART / run, "metrics.json")["resilience_metrics"]["stage_2_value_cost_eur"]  # noqa: E731
    atlas = load(ART / "RUN-ATLAS-2027-CHECK", "reconciliation_summary.json")
    atlas_checks = atlas["quantity_checks"] + atlas["value_checks"] + atlas["unit_cost_checks"]
    return [
        # (document, the text it must contain, where that number comes from)
        ("method_report.md", f"{meta['stage_2_value_cost']:,.2f}", f"{BASE_RUN} run_metadata stage 2"),
        ("method_report.md", f"{ref:,.2f}", "BASE reference stage 2 (benchmark file)"),
        ("method_report.md", f"{bench['published_reproduction_ceiling_eur']:,.2f}", "benchmark ceiling"),
        ("method_report.md", f"{meta['stage_3_tiebreak']:,.2f}", "stage 3 tie-break"),
        ("method_report.md", f"{meta['best_bound']:,.2f}", "stage 3 bound"),
        ("method_report.md", f"{meta['relative_gap'] * 100:.1f} %", "stage 3 relative gap"),
        ("method_report.md", f"{checks_total:,}", "validator checks (reconciliation_summary)"),
        ("method_report.md", f"{rec['quantity_checks']:,} quantity", "quantity checks"),
        ("method_report.md", f"{met['demand_quantity']:,.1f}", "BASE demand"),
        ("method_report.md", f"{met['closing_inventory_quantity']:,.1f} units", "units left at P12"),
        ("method_report.md", f"{round(meta['runtime_seconds'])} s", "run time"),
        ("validation_report.md", f"{checks_total:,} checks", "validator checks"),
        ("validation_report.md", f"{meta['stage_2_value_cost']:,.2f}", "BASE stage 2"),
        ("validation_report.md", f"{ref:,.2f}", "BASE reference"),
        ("validation_report.md", f"{bench['published_reproduction_ceiling_eur']:,.2f}", "benchmark ceiling"),
        *[("validation_report.md", f"{s2(r):,.2f}", r) for r in (
            "RUN-SCN-02-v1-20261022T091739Z-982151", "RUN-SCN-05-v1-20261022T091740Z-a28a67",
            "RUN-BASE-v1-20261105T114909Z-10c5e2", "RUN-ATLAS-2027-CHECK")],
        ("validation_report.md", f"{atlas_checks:,} checks", "ATLAS-2027 validator checks"),
    ]


def check_quotes():
    for doc, text, source in quotes():
        found = text in (DOCS / doc).read_text()
        check("write-ups", doc, f"quotes {text}", found, source)


def write():
    ok = all(r[3] for r in results)
    areas = {}
    for area, *_ , good, _d in results:
        areas.setdefault(area, [0, 0])
        areas[area][0 if good else 1] += 1
    summary = "\n".join(f"| {a} | {p} | {f} |" for a, (p, f) in areas.items())
    failures = [r for r in results if not r[3]]
    fail_rows = "\n".join(f"| {a} | {s} | {n} | {d} |" for a, s, n, _ok, d in failures) or "| | | none | |"
    detail = "\n".join(f"| {a} | {s} | {n} | {'pass' if g else '**FAIL**'} | {d} |" for a, s, n, g, d in results)
    OUT.write_text(f"""# Consistency of reports, exports and app views (CAP-V-007)

Run on {datetime.now(timezone.utc):%d %b %Y %H:%M} UTC with `python checks/consistency.py`.
Result: **{'PASS' if ok else 'FAIL'}**, {len(results) - len(failures)} of {len(results)} checks.

Each run's own evidence files (`run_metadata.json`, `metrics.json`) are the source of truth. The
check compares them with the database row the app lists, the API the screens read (run page, plan
by week, decision summary), every committed comparison export, and the numbers quoted in the
write-ups. Status words are checked against the evidence: a run is labelled TIME-LIMITED exactly
when a stage stopped on its limit, and SHORTAGE NOT PROVEN MINIMAL exactly when stage 1 did.

Not yet covered: the slides, which don't exist yet. Add their numbers to `QUOTES` and re-run
before submission.

| Area | Pass | Fail |
|---|---:|---:|
{summary}

## Failures

| Area | Subject | Check | Detail |
|---|---|---|---|
{fail_rows}

<details><summary>Every check</summary>

| Area | Subject | Check | Result | Detail |
|---|---|---|---|---|
{detail}

</details>
""")
    print(f"{'PASS' if ok else 'FAIL'}: {len(results) - len(failures)}/{len(results)} checks; wrote {OUT}")
    for f in failures:
        print("FAIL", *f[:3], f[4])
    return ok


def main_():
    conn = connect()
    with conn.transaction(force_rollback=True):
        grant_test_roles(conn, actors=["checker"])
        users.set_password(conn, "checker", "checker-password-123", "consistency check")
        main.app.dependency_overrides[main.get_conn] = lambda: conn
        client = TestClient(main.app)
        client.post("/api/session", json={"actor_id": "checker", "password": "checker-password-123"})
        check_runs(conn, client)
        check_comparisons(client)
    conn.close()
    check_quotes()
    return write()


if __name__ == "__main__":
    sys.exit(0 if main_() else 1)
