"""CAP-D-012 / CAP-N-009: export a published version and restore it into a clean database.

1. Export VERSION (default BASE@v1) from the working database: 25 CSVs, identity, lineage, hashes.
2. Start a brand-new PostgreSQL server in a temporary folder (initdb, its own port), create an
   empty database, apply the migrations, make a restoring user.
3. Restore the export there. restore() refuses unless the content hash matches.
4. Export again from the clean database and compare every file and every record's content hash.
5. Write capstone/docs/evidence/export_restore.md, then stop the temporary server and delete it.

The working database is only read. Needs the PostgreSQL server binaries (initdb, pg_ctl); set
PG_BIN if they aren't in /Library/PostgreSQL/18/bin or on PATH.
Run:  python checks/export_restore.py [VERSION]
"""
import argparse
import csv
import getpass
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from capstone.db import authority, publish as pb  # noqa: E402
from capstone.db.connection import database_url  # noqa: E402
from capstone.db.migrate import migrate  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "capstone/docs/evidence/export_restore.md"
CLEAN_DB = "cap001"
PORT = 55432
PG_BIN = Path(os.environ.get("PG_BIN", "/Library/PostgreSQL/18/bin"))


def pg(tool):
    found = PG_BIN / tool
    return str(found) if found.exists() else (shutil.which(tool) or sys.exit(f"{tool} not found; set PG_BIN"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def table(path):
    """A CSV as a set of rows, each a set of (column, text) pairs: same data, whatever the order."""
    with path.open() as f:
        return sorted(tuple(sorted(r.items())) for r in csv.DictReader(f))


def lineage(export_dir):
    with (export_dir / "record_versions.csv").open() as f:
        return {(r["master_name"], r["business_key"]): r["record_content_hash"] for r in csv.DictReader(f)}


def main(version):
    url = database_url()
    server = conninfo_to_dict(url)
    work = Path(tempfile.mkdtemp(prefix="cap001-export-"))
    first, second, cluster = work / "export", work / "re-export", work / "pgdata"
    log = []

    def say(msg):
        print(msg)
        log.append(msg)

    # 1. export from the working database (read only)
    t0 = time.time()
    with psycopg.connect(url) as src:
        pb.export_version(src, version, first)
        original = pb.get_version(src, version)
    say(f"exported {version} from {server.get('host', 'localhost')}:{server.get('port', 5432)}/{server.get('dbname')} "
        f"in {time.time() - t0:.1f}s: {len(list((first / 'data').glob('*.csv')))} tables, "
        f"content {original['dataset_content_hash'][:16]}…")

    # 2. a brand-new PostgreSQL server with an empty database
    run = lambda *cmd: subprocess.run(cmd, check=True, capture_output=True, text=True)  # noqa: E731
    run(pg("initdb"), "-D", str(cluster), "-A", "trust", "-U", getpass.getuser(), "-E", "UTF8")
    run(pg("pg_ctl"), "-D", str(cluster), "-o", f"-p {PORT} -k {work} -c listen_addresses=''",
        "-l", str(work / "server.log"), "-w", "start")
    version_line = run(pg("postgres"), "--version").stdout.strip()
    say(f"started a new, empty server ({version_line}) in {cluster} on port {PORT}")
    admin_url = make_conninfo(host=str(work), port=PORT, user=getpass.getuser(), dbname="postgres")
    clean_url = make_conninfo(admin_url, dbname=CLEAN_DB)
    try:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f"CREATE DATABASE {CLEAN_DB}")
        with psycopg.connect(clean_url, autocommit=True) as setup:
            # the one superuser step of the README's database setup (docker/postgres-init.sql)
            setup.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
        with psycopg.connect(clean_url) as dst:
            migrate(dst, log=lambda m: None)
            n = dst.execute("SELECT count(*) FROM public.schema_migration").fetchone()[0]
            before = dst.execute("SELECT count(*) FROM master.record_version").fetchone()[0]
            say(f"applied {n} migrations; record versions in the clean database: {before}")
            authority.bootstrap(dst, "restorer")
            for role in ("IMPORTER", "PUBLISHER"):
                authority.grant(dst, "restorer", role, "restorer", "export/restore check")
            dst.commit()

            # 3. restore (refuses unless the content hash matches)
            t0 = time.time()
            restored_id = pb.restore(dst, first, original["lineage_id"], "restorer")
            dst.commit()
            restored = pb.get_version(dst, restored_id)
            say(f"restored as {restored_id} in {time.time() - t0:.1f}s")

            # 4. export again from the clean database and compare
            pb.export_version(dst, restored_id, second)

        files = sorted(p.name for p in (first / "data").glob("*.csv"))
        same_files = [f for f in files if table(first / "data" / f) == table(second / "data" / f)]
        identical = [f for f in files if sha(first / "data" / f) == sha(second / "data" / f)]
        say(f"{len(identical)} of {len(files)} files are also byte-identical (column order: see the report)")
        a, b = lineage(first), lineage(second)
        same_records = sum(1 for k in a if b.get(k) == a[k])
        checks = [
            ("content hash", original["dataset_content_hash"], restored["dataset_content_hash"]),
            ("record versions", original["resolved_record_version_count"], restored["resolved_record_version_count"]),
            ("tables with the same columns and rows", f"{len(files)} tables", f"{len(same_files)} tables"),
            ("records with the same content hash", f"{len(a)} records", f"{same_records} records"),
            ("source package", original["source_package_id"], restored["source_package_id"]),
        ]
        ok = all(x == y for _, x, y in checks)
        for name, x, y in checks:
            say(f"{'PASS' if x == y else 'FAIL'}  {name}: {x} -> {y}")
    finally:
        subprocess.run([pg("pg_ctl"), "-D", str(cluster), "-m", "fast", "-w", "stop"], capture_output=True)
        say("stopped the temporary server")

    write_report(version, restored_id, original, restored, checks, ok, log, first)
    shutil.rmtree(work, ignore_errors=True)
    print(f"{'PASS' if ok else 'FAIL'}: wrote {OUT}")
    return ok


def write_report(version, restored_id, original, restored, checks, ok, log, first):
    manifest = json.loads((first / "dataset_manifest.json").read_text())
    size = sum(f["bytes"] for f in manifest["files"].values())
    rows = "\n".join(f"| {n} | {x} | {y} | {'pass' if x == y else '**FAIL**'} |" for n, x, y in checks)
    OUT.write_text(f"""# Export and restore of a published version (CAP-D-012, CAP-N-009)

Run on {datetime.now(timezone.utc):%d %b %Y %H:%M} UTC with `python checks/export_restore.py {version}`.
Result: **{'PASS' if ok else 'FAIL'}**.

**What was done.** `{version}` was exported from the working database: 25 table CSVs
({size / 1e6:.1f} MB), its identity (`published_dataset_version.json`), its lineage
(`record_versions.csv`, one row per record version) and file hashes (`dataset_manifest.json`).
A **brand-new PostgreSQL server** was then created in a temporary folder (`initdb`, its own port,
nothing shared with the working database), an empty database created, the migrations applied, and
the export restored there with `capstone.db.publish.restore()`. Restore refuses to finish unless
the restored content hash equals the exported one, and it all happens in one transaction. Finally
the restored version was exported again and compared with the first export.

| Check | Original `{version}` | Restored `{restored_id}` (clean database) | |
|---|---|---|---|
{rows}

The restored version has its own new record-version IDs (it is a new instance), but every record's
content hash, every table's columns and rows, and the dataset content hash are the same, so a solve
of the restored version uses exactly the same data.

Re-exported files list the columns in the schema's order rather than the supplied file's order: the
original order is copied from the raw package store, and a clean instance holding only the restored
version has no package store. The dataset content hash is computed from the records, not the file
layout, which is why it still matches.

## Log

```
{chr(10).join(log)}
```
""")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("version", nargs="?", default="BASE@v1")
    a = p.parse_args()
    sys.exit(0 if main(a.version) else 1)
