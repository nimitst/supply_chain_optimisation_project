"""CAP-D-002 / CAP-N-002: committed data, history, publications and run lineage survive a restart.

    python checks/restart_check.py snapshot            # before: fingerprint everything stored
    ... restart the app, the database server, or the whole machine ...
    python checks/restart_check.py compare "app restart"   # after: same fingerprint?

A fingerprint is, per table, the row count and a SHA-256 over the rows' identifying columns
(e.g. every record version's ID, content hash and superseded time; every run's ID, state and
cost). Each compare appends a section to capstone/docs/evidence/restart.md. Read-only.
"""
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from capstone.db.connection import connect  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "capstone/docs/evidence/restart_snapshot.json"
OUT = ROOT / "capstone/docs/evidence/restart.md"

# (what it is, query whose rows identify the stored state, ordered)
TABLES = [
    ("Master record versions (current and history)",
     "SELECT record_version_id, lineage_id, content_hash, superseded_at, actor_id, change_reason"
     " FROM master.record_version ORDER BY record_version_id"),
    ("Open drafts (uncommitted-to-a-version changes)",
     "SELECT record_version_id FROM master.record_version r WHERE superseded_at IS NULL AND NOT EXISTS"
     " (SELECT 1 FROM master.published_member m WHERE m.record_version_id = r.record_version_id)"
     " ORDER BY record_version_id"),
    ("Published dataset versions",
     "SELECT dataset_version_id, dataset_content_hash, withdrawn_at FROM master.published_version"
     " ORDER BY dataset_version_id"),
    ("Published version members",
     "SELECT dataset_version_id, record_version_id FROM master.published_member ORDER BY 1, 2"),
    ("Policy configurations",
     "SELECT policy_configuration_id, content_hash, withdrawn_at FROM governance.policy_configuration ORDER BY 1"),
    ("Role grants", "SELECT grant_id, actor_id, role, revoked_at FROM governance.role_grant ORDER BY grant_id"),
    ("Authority decisions", "SELECT event_id, actor_id, action, outcome FROM governance.authority_event ORDER BY event_id"),
    ("Solve runs",
     "SELECT run_id, dataset_version_id, policy_configuration_id, state, stage_2_value_cost, artifact_dir"
     " FROM solve.run ORDER BY run_id"),
    ("Run events", "SELECT event_id, run_id, to_state, occurred_at FROM solve.run_event ORDER BY event_id"),
    ("App users", "SELECT actor_id FROM governance.app_user ORDER BY actor_id"),
]


def fingerprint():
    out = {}
    with connect() as conn:
        server_start = conn.execute("SELECT pg_postmaster_start_time()").fetchone()[0]
        for name, sql in TABLES:
            rows = conn.execute(sql).fetchall()
            digest = hashlib.sha256(json.dumps(rows, default=str).encode()).hexdigest()
            out[name] = {"rows": len(rows), "sha256": digest}
        runs = conn.execute("SELECT state, count(*) FROM solve.run GROUP BY 1 ORDER BY 1").fetchall()
        versions = [r[0] for r in conn.execute("SELECT dataset_version_id FROM master.published_version"
                                               " ORDER BY published_at DESC LIMIT 5").fetchall()]
    return {"taken_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "database_server_started": server_start.isoformat(timespec="seconds"),
            "tables": out, "runs_by_state": dict(runs), "latest_versions": versions}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("snapshot", "compare"):
        sys.exit(__doc__)
    now = fingerprint()
    if sys.argv[1] == "snapshot":
        SNAPSHOT.write_text(json.dumps(now, indent=2) + "\n")
        print(f"snapshot of {len(now['tables'])} tables written to {SNAPSHOT}")
        return
    what = sys.argv[2] if len(sys.argv) > 2 else "restart"
    before = json.loads(SNAPSHOT.read_text())
    lines, ok = [], True
    for name, b in before["tables"].items():
        a = now["tables"][name]
        same = a == b
        ok &= same
        lines.append(f"| {name} | {b['rows']:,} | {a['rows']:,} | {'same' if same else '**DIFFERENT**'} |")
    db_restarted = now["database_server_started"] != before["database_server_started"]
    section = f"""
## {what}: {'PASS' if ok else 'FAIL'}

Snapshot {before['taken_at']}, compared {now['taken_at']} (UTC). Database server started
{before['database_server_started']} before, {now['database_server_started']} after
({'the database server was restarted in between' if db_restarted else 'the database server kept running'}).

| Stored state | Rows before | Rows after | Content |
|---|---:|---:|---|
{chr(10).join(lines)}

Runs by state: {', '.join(f'{k} {v}' for k, v in now['runs_by_state'].items())}.
Latest published versions: {', '.join(now['latest_versions'])}.
"""
    if not OUT.exists():
        OUT.write_text("# Data survives restarts (CAP-D-002, CAP-N-002)\n\n"
                       "Each section: `python checks/restart_check.py snapshot`, a restart, then "
                       "`python checks/restart_check.py compare`. A table is *same* when its row count and a "
                       "SHA-256 over every row's identifying columns are unchanged.\n")
    with OUT.open("a") as f:
        f.write(section)
    print(section)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
