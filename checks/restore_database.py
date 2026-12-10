"""Restore the submitted database (datasets, versions, policies, runs) into an EMPTY database.
Works on Windows, macOS and Linux.

    1. Create the role, database and btree_gist extension (START_HERE.md step 2).
    2. Set CAP001_DATABASE_URL in .env (START_HERE.md step 3).
    3. python checks/restore_database.py
    4. python -m capstone.db.users set-password nimit

Login accounts are not in the dump (they hold password hashes), hence step 4. Runs store the
absolute path of their evidence folder; this rewrites it to this copy's capstone/artifacts.
pg_restore is looked for in PG_BIN, then on PATH, then in the default PostgreSQL 18 install folders.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from capstone.db.connection import connect, database_url  # noqa: E402

DUMP = REPO / "submission" / "cap001_database.dump"
DEFAULT_BINS = [r"C:\Program Files\PostgreSQL\18\bin", "/Library/PostgreSQL/18/bin",
                "/opt/homebrew/opt/postgresql@18/bin", "/usr/lib/postgresql/18/bin"]


def pg_restore():
    exe = "pg_restore.exe" if os.name == "nt" else "pg_restore"
    for folder in [os.environ.get("PG_BIN")] + [None] + DEFAULT_BINS:
        found = shutil.which(exe) if folder is None else (Path(folder) / exe if folder and (Path(folder) / exe).is_file() else None)
        if found:
            return str(found)
    sys.exit("pg_restore not found: set PG_BIN to PostgreSQL 18's bin folder, e.g. "
             r'set PG_BIN=C:\Program Files\PostgreSQL\18\bin')


def main():
    if not DUMP.is_file():
        sys.exit(f"Missing {DUMP}")
    url = database_url()
    with connect() as conn:
        if conn.execute("SELECT count(*) FROM pg_namespace WHERE nspname IN ('master', 'solve')").fetchone()[0]:
            sys.exit("The database isn't empty (it already has the CAP-001 tables). Restore into a new, empty database.")
        if not conn.execute("SELECT 1 FROM pg_extension WHERE extname = 'btree_gist'").fetchone():
            sys.exit("Run CREATE EXTENSION btree_gist; in the cap001 database first (START_HERE.md step 2).")

    subprocess.run([pg_restore(), "--no-owner", "--no-privileges", "--exit-on-error", "-d", url, str(DUMP)], check=True)

    old = (REPO / "submission" / "artifacts_root.txt").read_text().strip()
    new = str(REPO / "capstone" / "artifacts")
    with connect() as conn:
        with conn.transaction():
            # run_state_guard only lets a run's state move forward, so it refuses this
            # state-preserving path change: off for this one statement, then back on.
            conn.execute("ALTER TABLE solve.run DISABLE TRIGGER run_state_guard")
            # Join the run folder name onto this copy's path, with this system's separator
            rows = conn.execute("SELECT run_id, artifact_dir FROM solve.run WHERE artifact_dir LIKE %s",
                                (old + "%",)).fetchall()
            for run_id, path in rows:
                conn.execute("UPDATE solve.run SET artifact_dir = %s WHERE run_id = %s",
                             (str(Path(new, Path(path.replace("\\", "/")).name)), run_id))
            conn.execute("ALTER TABLE solve.run ENABLE TRIGGER run_state_guard")
        versions, runs, policies = conn.execute(
            "SELECT (SELECT count(*) FROM master.published_version), (SELECT count(*) FROM solve.run),"
            " (SELECT count(*) FROM governance.policy_configuration)").fetchone()
        missing = sum(1 for (d,) in conn.execute(
            "SELECT artifact_dir FROM solve.run WHERE state = 'SUCCEEDED' AND artifact_dir IS NOT NULL").fetchall()
            if not Path(d, "evaluation", "metrics.json").is_file())
    print(f"Restored: {versions} published versions, {runs} runs ({len(rows)} pointed at {new}), {policies} policies.")
    if missing:
        print(f"{missing} succeeded runs have no evidence files; the app labels them 'Evidence files missing'.")
    print("Next: python -m capstone.db.users set-password nimit")


if __name__ == "__main__":
    main()
