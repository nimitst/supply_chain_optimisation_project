"""Drafts and change sets (CAP-F-002, CAP-D-007, dataset_change_set.csv evidence).

A lineage's DRAFT is everything changed since its latest published version: master
records created, revised, activated/deactivated or retired by version-preserving edits
that haven't been published yet. Publishing the lineage turns the draft into its next
version (publish.publish), and the draft is then empty again.

change_set() compares two selections field by field:
  CREATE      a record that didn't exist in the parent
  REVISE      a field whose value changed
  ACTIVATE    an active_flag field that went false -> true
  DEACTIVATE  an active_flag field that went true -> false
  RETIRE      a record that is no longer in the selection

Run:  python -m capstone.db.drafts pending BASE
      python -m capstone.db.drafts export BASE@v1 BASE@v2 out.csv
"""
import argparse
import csv
import json

import jsonschema

from capstone.db import masters as mr
from capstone.db import publish as pb
from capstone.db.dictionary import raw_masters
from capstone.paths import REPO_ROOT

SCHEMA = REPO_ROOT / "schemas" / "application_evidence" / "dataset_change_set.schema.json"
COLUMNS = ["parent_dataset_version_id", "successor_dataset_version_id", "master_name", "business_key", "change_type",
           "field_name", "old_value", "new_value", "affected_periods", "change_reason"]
RECORD = "(record)"          # field_name for whole-record CREATE / RETIRE rows


def _published(conn, version_id):
    cur = conn.cursor()
    cur.execute("SELECT m.master_name, m.business_key, r.content, r.content_hash, r.change_reason"
                " FROM master.published_member m JOIN master.record_version r USING (record_version_id)"
                " WHERE m.dataset_version_id = %s", (version_id,))
    return {(m, k): {"content": c, "content_hash": h, "change_reason": why} for m, k, c, h, why in cur.fetchall()}


def _current(conn, lineage_id, at=None):
    """The selection a publish would freeze now (same business time as publish)."""
    at = at or mr.horizon(conn, lineage_id)
    return {(m, r["business_key"]): r for m in raw_masters() for r in mr.current(conn, lineage_id, m, at)}


def _text(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    return value if isinstance(value, str) else json.dumps(value)


def _periods(content, horizon):
    """Which planning periods a change touches, from the record's own period fields."""
    if content.get("period_id"):
        return content["period_id"]
    for lo, hi in (("effective_from_period", "effective_to_period"), ("valid_from_period", "valid_to_period"),
                   ("start_period_id", "end_period_id")):
        if content.get(lo) and content.get(hi):
            return f"{content[lo]}-{content[hi]}"
    return horizon


def _retire_reason(conn, lineage_id, master, key):
    hist = mr.history(conn, lineage_id, master, key)
    return hist[-1]["change_reason"] if hist else "retired"


def change_set(conn, parent_id, successor_id=None, lineage_id=None):
    """Field-level rows from parent (a published version) to successor (a published version,
    or, if omitted, the lineage's current draft)."""
    parent = _published(conn, parent_id)
    lineage_id = lineage_id or pb.get_version(conn, parent_id)["lineage_id"]
    successor = _published(conn, successor_id) if successor_id else _current(conn, lineage_id)
    label = successor_id or f"{lineage_id}:DRAFT"
    cal = sorted(c["content"]["period_id"] for (m, _k), c in parent.items() if m == "planning_calendar")
    horizon = f"{cal[0]}-{cal[-1]}" if cal else "ALL"

    rows = []

    def row(master, key, kind, field, old, new, periods, reason):
        rows.append(dict(zip(COLUMNS, [parent_id, label, master, key, kind, field, _text(old), _text(new), periods,
                                       reason])))

    for (master, key) in sorted(set(parent) | set(successor)):
        before, after = parent.get((master, key)), successor.get((master, key))
        if before and after and before["content_hash"] == after["content_hash"]:
            continue
        if not before:
            row(master, key, "CREATE", RECORD, None, after["content"], _periods(after["content"], horizon),
                after["change_reason"])
        elif not after:
            row(master, key, "RETIRE", RECORD, before["content"], None, _periods(before["content"], horizon),
                _retire_reason(conn, lineage_id, master, key) if not successor_id else "retired before publication")
        else:
            old, new = before["content"], after["content"]
            for field in sorted(set(old) | set(new)):
                if old.get(field) == new.get(field):
                    continue
                kind = "REVISE"
                if field == "active_flag" and isinstance(new.get(field), bool):
                    kind = "ACTIVATE" if new[field] else "DEACTIVATE"
                row(master, key, kind, field, old.get(field), new.get(field), _periods(new, horizon),
                    after["change_reason"])
    return rows


def pending(conn, lineage_id):
    """The lineage's draft: what publishing now would change, against its latest version."""
    try:
        parent = pb.latest(conn, lineage_id)
    except KeyError:
        return {"lineage_id": lineage_id, "parent": None, "changes": [], "note": "nothing published yet"}
    rows = change_set(conn, parent, lineage_id=lineage_id)
    records = {(r["master_name"], r["business_key"]) for r in rows}
    return {"lineage_id": lineage_id, "parent": parent, "changed_records": len(records), "changes": rows}


def export(rows, path):
    jsonschema.validate(rows, json.loads(SCHEMA.read_text()))
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows({k: ("" if v is None else v) for k, v in r.items()} for r in rows)
    return path


if __name__ == "__main__":
    from capstone.db.connection import connect
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("pending")
    s.add_argument("lineage")
    e = sub.add_parser("export")
    e.add_argument("parent")
    e.add_argument("successor", help="published version id, or a lineage id for its current draft")
    e.add_argument("path")
    a = p.parse_args()
    with connect() as c:
        if a.cmd == "pending":
            d = pending(c, a.lineage)
            print(f"{a.lineage}: draft against {d['parent']}: {d.get('changed_records', 0)} records changed")
            for r in d["changes"][:20]:
                print(f"  {r['change_type']:<10} {r['master_name']} {r['business_key']} {r['field_name']}: "
                      f"{r['old_value']} -> {r['new_value']}  ({r['change_reason']})")
        else:
            is_version = "@" in a.successor
            rows = change_set(c, a.parent, a.successor if is_version else None, None if is_version else a.successor)
            print(f"wrote {export(rows, a.path)}: {len(rows)} changes")
