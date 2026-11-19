"""CAP-N-007: one solve run traced back through everything recorded about it, read-only.

    python checks/trace_run.py RUN_ID [--log app.log]

Follows: the run (who, when, pinned inputs, outcome) → its state changes (solve.run_event) →
the dataset version it used (who published it, why, its parent) → every field change between
that version and its parent, with the record version's actor, time and reason → the matching
authority decisions (publish, the solve request, the edits) → the run's evidence files → worker
log lines carrying the run ID (if a log file is given). Writes capstone/docs/evidence/trace_<run>.md."""
import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.db import drafts  # noqa: E402
from capstone.db import publish as pb  # noqa: E402
from capstone.db.connection import connect  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "capstone" / "docs" / "evidence"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run_id")
    p.add_argument("--log", help="app/worker output to search for the run ID")
    a = p.parse_args()
    c = connect()
    lines = []
    say = lines.append

    cols = ["run_id", "dataset_version_id", "policy_configuration_id", "method", "purpose", "requested_by",
            "requested_at", "state", "worker_id", "started_at", "finished_at", "method_classification",
            "validation_pass", "artifact_dir", "message"]
    row = c.execute(f"SELECT {', '.join(cols)} FROM solve.run WHERE run_id = %s", (a.run_id,)).fetchone()
    if not row:
        sys.exit(f"No run {a.run_id}")
    run = dict(zip(cols, row))
    say(f"# Trace of {run['run_id']} (CAP-N-007)\n")
    say("Every step below was read from the database and the run's files; each one names the actor, the")
    say("time and the inputs, and they connect through the run ID and the version IDs.\n")

    say("## 1. The run")
    say(f"- Requested by **{run['requested_by']}** at {run['requested_at']:%Y-%m-%d %H:%M:%S}, purpose: “{run['purpose']}”")
    say(f"- Inputs, fixed when queued: dataset **{run['dataset_version_id']}**, policy **{run['policy_configuration_id']}**, method {run['method']}")
    say(f"- Solved by worker `{run['worker_id']}`; outcome **{run['state']}** ({run['method_classification']}), "
        f"independent validation {'passed' if run['validation_pass'] else 'did not pass'}")
    say(f"- Message: {run['message']}\n")

    say("## 2. State changes (`solve.run_event`)")
    say("| When | From | To | Message |\n|---|---|---|---|")
    for t, f, to, m in c.execute("SELECT occurred_at, from_state, to_state, message FROM solve.run_event"
                                 " WHERE run_id = %s ORDER BY occurred_at", (a.run_id,)):
        say(f"| {t:%Y-%m-%d %H:%M:%S} | {f or '—'} | {to} | {(m or '').replace('|', '/')[:120]} |")

    v = pb.get_version(c, run["dataset_version_id"])
    say(f"\n## 3. The dataset version ({v['dataset_version_id']})")
    say(f"- Published by **{v['published_by']}** at {v['published_at']:%Y-%m-%d %H:%M:%S}, purpose: “{v['purpose']}”")
    say(f"- Parent: {v['parent_dataset_version_id'] or 'none (first version)'}; fingerprint `{v['dataset_content_hash'][:16]}…`\n")

    edits, keys = [], []
    if v["parent_dataset_version_id"]:
        changes = drafts.change_set(c, v["parent_dataset_version_id"], v["dataset_version_id"])
        say(f"## 4. What changed from {v['parent_dataset_version_id']} ({len(changes)} field change{'s' if len(changes) != 1 else ''})")
        say("| Table | Record | Field | Was | Now | Reason |\n|---|---|---|---|---|---|")
        for ch in changes:
            say(f"| {ch['master_name']} | {ch['business_key']} | {ch['field_name'] or '—'} | {ch['old_value'] or '—'} | "
                f"{ch['new_value'] or '—'} | {ch['change_reason']} |")
        keys = sorted({(ch["master_name"], ch["business_key"]) for ch in changes})
        say("\nThe record versions behind them (`master.record_version`):\n")
        say("| Recorded | By | Table | Record | Reason |\n|---|---|---|---|---|")
        for m, k in keys:
            for t, who, why in c.execute(
                    "SELECT recorded_at, actor_id, change_reason FROM master.record_version WHERE lineage_id = %s"
                    " AND master_name = %s AND business_key = %s AND recorded_at > %s AND recorded_at <= %s"
                    " ORDER BY recorded_at", (v["lineage_id"], m, k, _published_at(c, v["parent_dataset_version_id"]),
                                              v["published_at"])):
                edits.append(t)
                say(f"| {t:%Y-%m-%d %H:%M:%S} | {who} | {m} | {k} | {why} |")
    else:
        say("## 4. What changed\nFirst version of its dataset: no parent to compare with.")

    say("\n## 5. Authority decisions (`governance.authority_event`)")
    say("The edits to the changed records, the publish of this version, and the solve request, which is recorded as "
        "“<version> with <policy>” (matched to the run by actor, inputs and the same second).\n")
    say("| When | Actor | Action | Target | Outcome |\n|---|---|---|---|---|")
    targets = [f"{m} {k}" for m, k in keys] if v["parent_dataset_version_id"] else []
    events = c.execute(
        "SELECT occurred_at, actor_id, action, target, outcome FROM governance.authority_event"
        " WHERE (action LIKE 'master.edit%%' AND target = ANY(%s) AND occurred_at BETWEEN %s AND %s)"
        "    OR (action = 'dataset.publish' AND target = %s AND occurred_at BETWEEN %s AND %s)"
        "    OR (action = 'solve.run' AND actor_id = %s AND target = %s AND occurred_at BETWEEN %s AND %s)"
        " ORDER BY occurred_at",
        (targets, min(edits + [v["published_at"]]) - timedelta(seconds=5), v["published_at"],
         v["lineage_id"], v["published_at"] - timedelta(seconds=5), v["published_at"] + timedelta(seconds=5),
         run["requested_by"], f"{run['dataset_version_id']} with {run['policy_configuration_id']}",
         run["requested_at"] - timedelta(seconds=5), run["requested_at"] + timedelta(seconds=5))).fetchall()
    for t, who, act, tgt, out in events:
        say(f"| {t:%Y-%m-%d %H:%M:%S} | {who} | {act} | {tgt} | {out} |")

    say("\n## 6. Evidence files")
    d = Path(run["artifact_dir"] or "")
    meta = d / "evaluation" / "run_metadata.json"
    if meta.exists():
        m = json.loads(meta.read_text())
        say(f"- `{d.name}/`: run_metadata.json names run `{m.get('run_id')}`, dataset `{m.get('dataset_version_id')}`, "
            f"policy `{m.get('policy_configuration_id')}`; termination: {m.get('termination_message')}")
    else:
        say("- No evidence folder (the run did not succeed).")

    say("\n## 7. Worker log lines with this run ID")
    if a.log and Path(a.log).exists():
        hits = [ln.rstrip() for ln in Path(a.log).read_text(errors="replace").splitlines() if a.run_id in ln]
        say("```\n" + ("\n".join(hits) if hits else "(none in this log)") + "\n```")
    else:
        say("No log file given. The worker prints every progress line as `[<run ID>] message`, so "
            "`grep <run ID> <log>` finds them; run with `--log` to include them.")

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"trace_{a.run_id}.md"
    path.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nwritten to {path}")


def _published_at(c, version_id):
    return pb.get_version(c, version_id)["published_at"]


if __name__ == "__main__":
    main()
