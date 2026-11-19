"""CAP-F-005: a complete, schema-valid dataset the product was not built around goes through the
normal path: raw import with checksum checks, master records, publish, solve, independent
validation. Everything database-side is rolled back; only the run's evidence folder is kept.

    python checks/unseen_dataset.py [--time-limit 30]

The package ATLAS-2027 is made here from the supplied BASE files with a new ID and edits no
code knows about (nothing in capstone/ mentions it), and its manifest and checksums are
rebuilt so the importer's checks apply to it like any supplied package. Writes
capstone/docs/evidence/unseen_dataset.md."""
import argparse
import csv
import hashlib
import io
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from capstone import pipeline  # noqa: E402
from capstone.db import masters as mr  # noqa: E402
from capstone.db import publish as pb  # noqa: E402
from capstone.db import raw  # noqa: E402
from capstone.db.connection import connect  # noqa: E402
from capstone.tests.conftest import grant_test_roles  # noqa: E402

NEW_ID = "ATLAS-2027"
WHO = "checker:unseen-dataset"
OUT = ROOT / "capstone" / "docs" / "evidence"


def edit(path, change):
    rows = list(csv.DictReader(open(path, newline="")))
    fields = list(rows[0])
    n = sum(change(r) for r in rows)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    path.write_text(buf.getvalue())
    return n


def make_package(folder):
    shutil.copytree(ROOT / "data" / "datasets" / "BASE", folder)
    data = folder / "data"
    edits = []

    def demand(r):              # Birmingham demand up 12% from P05: a new customer programme
        if r["plant_id"] == "NODE-0035" and r["period_id"] >= "P05":
            r["demand_quantity"] = f"{float(r['demand_quantity']) * 1.12:.2f}"
            return 1
        return 0
    edits.append(("terminal_demand", "Birmingham (NODE-0035) demand +12% from P05", edit(data / "terminal_demand.csv", demand)))

    def freight(r):             # sea freight 20% dearer: a carrier surcharge
        if r["transport_mode"] == "SEA":
            r["variable_freight_cost_per_unit"] = f"{float(r['variable_freight_cost_per_unit']) * 1.2:.4f}"
            return 1
        return 0
    edits.append(("shipping_lanes", "sea freight per unit +20% on every sea lane", edit(data / "shipping_lanes.csv", freight)))

    def plant(r):               # Birmingham becomes the top-priority plant
        if r["plant_id"] == "NODE-0035":
            r["plant_priority_weight"] = "1.5"
            return 1
        return 0
    edits.append(("plants", "Birmingham priority weight 1.1 → 1.5", edit(data / "plants.csv", plant)))

    m = json.loads((folder / "dataset_manifest.json").read_text())
    hashes = {}
    for name in m["files"]:
        content = (data / name).read_bytes()
        hashes[name] = hashlib.sha256(content).hexdigest()
        m["files"][name] = {"bytes": len(content), "sha256": hashes[name]}
    m["dataset_id"] = NEW_ID
    m["source_package_id"] = NEW_ID
    m["dataset_sha256"] = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    (folder / "dataset_manifest.json").write_text(json.dumps(m, indent=2))
    return m, edits


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--time-limit", type=int, default=30)
    p.add_argument("--stage1-time-limit", type=int, default=120)
    a = p.parse_args()
    assert not any(NEW_ID in f.read_text(errors="ignore") for f in (ROOT / "capstone").rglob("*.py")
                   if f.name != Path(__file__).name), f"{NEW_ID} must not appear in the product code"

    lines, say = [], None
    lines.append(f"# A dataset the product wasn't built around (CAP-F-005)\n")
    say = lines.append
    conn = connect()
    with tempfile.TemporaryDirectory() as tmp, conn.transaction(force_rollback=True):
        grant_test_roles(conn, actors=[WHO])
        m, edits = make_package(Path(tmp) / NEW_ID)
        say(f"Package **{NEW_ID}**: the 25 BASE files with a new ID and these edits, which no code knows about")
        say("(the script checks that `capstone/` never mentions the ID), and a rebuilt manifest:\n")
        say("| Table | Edit | Rows changed |\n|---|---|---:|")
        for t, e, n in edits:
            say(f"| {t} | {e} | {n} |")

        steps = []

        def step(name, fn):
            t0 = time.perf_counter()
            result = fn()
            steps.append((name, result, time.perf_counter() - t0))
            print(f"{name}: {result}")
            return result

        # A tampered copy is refused before anything is written (checksum check)
        bad = Path(tmp) / "tampered"
        shutil.copytree(Path(tmp) / NEW_ID, bad)
        (bad / "data" / "plants.csv").write_text((bad / "data" / "plants.csv").read_text().replace("1.5", "9.9"))
        try:
            with conn.transaction():
                raw.load_package(conn, bad)
            refused = "NOT refused"
        except ValueError as e:
            refused = f"refused: {e}"
        step("Tampered copy (one file edited after the manifest)", lambda: refused)

        step("Raw import, every file checked against the manifest", lambda: raw.load_package(conn, Path(tmp) / NEW_ID)[1])
        step("Master records (schema, keys, references)", lambda: mr.import_package(conn, NEW_ID, NEW_ID, WHO)[1])
        version = step("Publish (all 25 masters validated together)", lambda: pb.publish(conn, NEW_ID, WHO, "unseen dataset check"))

        # The pipeline normally opens its own connection; here it shares this rolled-back one
        pipeline.connect = lambda *args, **kw: conn
        result = step(f"Solve with DEFAULT@v1 (step 5a up to {a.stage1_time_limit} s, 5b and 5c {a.time_limit} s) and validate independently",
                      lambda: pipeline.main(version=version, policy_id="DEFAULT@v1", actor=WHO,
                                            run_id=f"RUN-{NEW_ID}-CHECK", time_limit=a.time_limit,
                                            stage1_time_limit=a.stage1_time_limit, iterations=1,
                                            purpose="unseen dataset check", log=lambda *_: None))

    say("\n## What happened\n")
    say("| Step | Result | Seconds |\n|---|---|---:|")
    for name, res, secs in steps:
        text = (f"{res['status']}; stage 2 {res['stage_2_value_cost']:,.2f} EUR; validation "
                f"{'passed' if res['validation_pass'] else 'FAILED: ' + '; '.join(res['failures'][:3])}"
                if isinstance(res, dict) else str(res))
        say(f"| {name} | {text} | {secs:.1f} |")
    say("\nThe database work was one transaction, rolled back at the end, so nothing of ATLAS-2027 stays in the")
    say(f"database; the run's files are in `capstone/artifacts/RUN-{NEW_ID}-CHECK/`. The short time limit only")
    say("checks the path end to end; it says nothing about plan quality.")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "unseen_dataset.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
