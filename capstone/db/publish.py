"""Published dataset versions (CAP-D-009 .. CAP-D-012).

  publish   freeze the current version of every record of all 25 masters in a lineage
            into an immutable, hashed dataset version ('BASE@v1'), in one transaction
  withdraw  stop a version being selected for new solves; content and lineage unchanged
  export    write a version back to 25 CSVs + its identity and lineage files
  restore   rebuild a version from an export (e.g. on a clean instance) and prove the
            content hash is identical

Solves read a published version through PublishedVersion, never the live masters, so
a later master-record change can't alter what a past run used (CAP-D-011).

Run:  python -m capstone.db.publish BASE --by nimit --purpose "BASE benchmark"
"""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

from psycopg import pq

from capstone.db import authority
from capstone.db import masters as mr
from capstone.db.dictionary import raw_masters


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def content_hash_of(members):
    """Dataset content hash: depends only on the records' contents, not on version IDs, so
    the same data restored on another instance hashes the same. members: [(master, key, content_hash)]"""
    return _sha("\n".join(f"{m}|{k}|{h}" for m, k, h in sorted(members)))


def versions_hash_of(version_ids):
    return _sha("\n".join(sorted(str(v) for v in version_ids)))


# =============================================================================
# Publish and withdraw
# =============================================================================
def publish(conn, lineage_id, published_by, purpose, business_time=None, parent=None):
    """Freeze the lineage's current records. Validates the complete set first; if anything
    fails, nothing is written. Returns the new dataset_version_id."""
    if not published_by or not purpose or not purpose.strip():
        raise mr.ValidationFailed(["publishing needs an author and a purpose"])
    authority.require(conn, published_by, "dataset.publish", lineage_id)
    own_transaction = conn.info.transaction_status == pq.TransactionStatus.IDLE
    with conn.transaction():
        cur = conn.cursor()
        if own_transaction:
            # one consistent snapshot of all 25 masters, even while others are editing
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        # one publisher per lineage at a time, so version numbers can't collide
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"publish:{lineage_id}",))
        at = business_time or mr.horizon(conn, lineage_id)

        selection = {m: mr.current(conn, lineage_id, m, at) for m in raw_masters()}
        contents = {m: [r["content"] for r in rows] for m, rows in selection.items()}
        errors = [e for m, rows in contents.items() for c in rows for e in mr.schema_errors(m, c)]
        errors += mr.reference_errors(contents)
        if not contents["planning_calendar"]:
            errors.append("planning_calendar is empty")
        if errors:
            raise mr.ValidationFailed(errors)

        members = [(m, r["business_key"], r["record_version_id"], r["content_hash"])
                   for m, rows in selection.items() for r in rows]
        all_rows = [r for rows in selection.values() for r in rows]
        packages = {r["source_package_id"] for r in all_rows}
        cur.execute("SELECT count(*) FROM master.record_version WHERE lineage_id = %s", (lineage_id,))
        unchanged = (len(packages) == 1 and None not in packages
                     and all(r["predecessor_id"] is None for r in all_rows)
                     and cur.fetchone()[0] == len(all_rows))

        cur.execute("SELECT coalesce(max(version_number), 0) + 1 FROM master.published_version WHERE lineage_id = %s",
                    (lineage_id,))
        number = cur.fetchone()[0]
        if parent is None:
            cur.execute("SELECT dataset_version_id FROM master.published_version WHERE lineage_id = %s"
                        " AND withdrawn_at IS NULL ORDER BY version_number DESC LIMIT 1", (lineage_id,))
            found = cur.fetchone()
            parent = found[0] if found else None
        version_id = f"{lineage_id}@v{number}"
        cur.execute(
            "INSERT INTO master.published_version (dataset_version_id, lineage_id, version_number,"
            " parent_dataset_version_id, source_package_id, source_package_unchanged, business_time, published_by,"
            " purpose, validation_state, logical_master_count, resolved_record_version_count,"
            " resolved_record_versions_hash, dataset_content_hash)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'VALID', %s, %s, %s, %s)",
            (version_id, lineage_id, number, parent, packages.pop() if len(packages) == 1 else None, unchanged, at,
             published_by, purpose, len(raw_masters()), len(members),
             versions_hash_of(v for _m, _k, v, _h in members),
             content_hash_of((m, k, h) for m, k, _v, h in members)))
        cur.executemany("INSERT INTO master.published_member (dataset_version_id, master_name, business_key,"
                        " record_version_id) VALUES (%s, %s, %s, %s)",
                        [(version_id, m, k, v) for m, k, v, _h in members])
    return version_id


def withdraw(conn, version_id, withdrawn_by, reason):
    if not withdrawn_by or not reason or not reason.strip():
        raise mr.ValidationFailed(["withdrawal needs an actor and a reason"])
    authority.require(conn, withdrawn_by, "dataset.withdraw", version_id)
    with conn.transaction():
        cur = conn.cursor()
        cur.execute("UPDATE master.published_version SET withdrawn_at = clock_timestamp(), withdrawn_by = %s,"
                    " withdrawal_reason = %s WHERE dataset_version_id = %s AND withdrawn_at IS NULL",
                    (withdrawn_by, reason, version_id))
        if cur.rowcount != 1:
            raise mr.ValidationFailed([f"{version_id} doesn't exist or is already withdrawn"])


VERSION_COLUMNS = ("dataset_version_id", "lineage_id", "version_number", "parent_dataset_version_id",
                   "source_package_id", "source_package_unchanged", "business_time", "published_at", "published_by",
                   "purpose", "validation_state", "logical_master_count", "resolved_record_version_count",
                   "resolved_record_versions_hash", "dataset_content_hash", "withdrawn_at", "withdrawn_by",
                   "withdrawal_reason")


def get_version(conn, version_id):
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join(VERSION_COLUMNS)} FROM master.published_version WHERE dataset_version_id = %s",
                (version_id,))
    found = cur.fetchone()
    if not found:
        raise KeyError(f"No published dataset version {version_id}")
    return dict(zip(VERSION_COLUMNS, found))


def latest(conn, lineage_id):
    """The newest version of a lineage that hasn't been withdrawn."""
    cur = conn.cursor()
    cur.execute("SELECT dataset_version_id FROM master.published_version WHERE lineage_id = %s"
                " AND withdrawn_at IS NULL ORDER BY version_number DESC LIMIT 1", (lineage_id,))
    found = cur.fetchone()
    if not found:
        raise KeyError(f"{lineage_id} has no selectable published version; publish one first")
    return found[0]


def member_contents(conn, version_id, master):
    cur = conn.cursor()
    cur.execute("SELECT r.content FROM master.published_member m"
                " JOIN master.record_version r USING (record_version_id)"
                " WHERE m.dataset_version_id = %s AND m.master_name = %s ORDER BY m.business_key",
                (version_id, master))
    return [row[0] for row in cur.fetchall()]


class PublishedVersion:
    """Model data source pinned to one published version.
    Usage: network_model.load_data(PublishedVersion("BASE@v1"))."""

    def __init__(self, version_id, conn=None, allow_withdrawn=False):
        from capstone.db.connection import connect
        self.conn = conn or connect()
        self.version = get_version(self.conn, version_id)
        if self.version["withdrawn_at"] and not allow_withdrawn:
            raise mr.ValidationFailed([f"{version_id} was withdrawn: {self.version['withdrawal_reason']}"])
        self.version_id = version_id

    def read(self, table):
        return mr.content_frame(table, member_contents(self.conn, self.version_id, table))

    def __repr__(self):
        return f"published dataset version {self.version_id}"


# =============================================================================
# Evidence, export and restore (CAP-D-012)
# =============================================================================
def evidence(version):
    """published_dataset_version.json (schemas/application_evidence)."""
    return {
        "dataset_version_id": version["dataset_version_id"],
        "parent_dataset_version_id": version["parent_dataset_version_id"],
        "source_package_id": version["source_package_id"],
        "published_at": version["published_at"].isoformat(),
        "published_by": version["published_by"],
        "purpose": version["purpose"],
        "validation_state": version["validation_state"],
        "logical_master_count": version["logical_master_count"],
        "resolved_record_version_count": version["resolved_record_version_count"],
        "resolved_record_versions_hash": version["resolved_record_versions_hash"],
        "dataset_content_hash": version["dataset_content_hash"],
    }


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value)
    return str(value)


def _layout(conn, version, master):
    """Column order and row order of the original file when the version came from a package,
    else the schema's column order and business-key order. Returns (header, {key: position})."""
    # A restored instance has no raw package store (raw tables are made by the importer)
    has_raw = conn.execute("SELECT to_regclass('raw.source_file') IS NOT NULL").fetchone()[0]
    if version["source_package_id"] and has_raw:
        cur = conn.cursor()
        cur.execute("SELECT content FROM raw.source_file WHERE package_id = %s AND file_name = %s",
                    (version["source_package_id"], f"{master}.csv"))
        found = cur.fetchone()
        if found:
            reader = csv.DictReader(io.StringIO(bytes(found[0]).decode("utf-8")))
            order = {mr.business_key(master, mr.typed_row(master, r)): i for i, r in enumerate(reader)}
            return reader.fieldnames, order
    return list(mr.row_schema(master)["properties"]), {}


def export_version(conn, version_id, out_dir):
    """Write a published version to out_dir/data/*.csv plus published_dataset_version.json
    (identity), record_versions.csv (lineage) and dataset_manifest.json (file hashes)."""
    out_dir = Path(out_dir)
    data = out_dir / "data"
    data.mkdir(parents=True, exist_ok=True)
    version = get_version(conn, version_id)
    files = {}
    for master in sorted(raw_masters()):
        header, order = _layout(conn, version, master)
        contents = member_contents(conn, version_id, master)
        # supplied rows in their original order, then any records added later by key
        contents.sort(key=lambda c: (order.get(mr.business_key(master, c), len(order)), mr.business_key(master, c)))
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(header)
        for content in contents:
            w.writerow([_cell(content[c]) for c in header])
        (data / f"{master}.csv").write_text(buf.getvalue())
        files[f"{master}.csv"] = {"sha256": _sha(buf.getvalue()), "bytes": len(buf.getvalue().encode())}

    cur = conn.cursor()
    cur.execute("SELECT m.master_name, m.business_key, m.record_version_id, r.content_hash, r.source_package_id"
                " FROM master.published_member m JOIN master.record_version r USING (record_version_id)"
                " WHERE m.dataset_version_id = %s ORDER BY 1, 2", (version_id,))
    with (out_dir / "record_versions.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["master_name", "business_key", "record_version_id", "record_content_hash", "source_package_id"])
        w.writerows(cur.fetchall())
    (out_dir / "published_dataset_version.json").write_text(json.dumps(evidence(version), indent=2) + "\n")
    (out_dir / "dataset_manifest.json").write_text(json.dumps(
        {"dataset_id": version_id, "dataset_sha256": version["dataset_content_hash"],
         "source_package_id": version["source_package_id"], "files": files}, indent=2) + "\n")
    return out_dir


def restore(conn, export_dir, lineage_id, actor_id):
    """Rebuild an exported version as a new lineage and publish it. Fails unless the restored
    content hash equals the exported one."""
    export_dir = Path(export_dir)
    ident = json.loads((export_dir / "published_dataset_version.json").read_text())
    files = {p.name: p.read_bytes() for p in sorted((export_dir / "data").glob("*.csv"))}
    with conn.transaction():
        mr.import_files(conn, files, lineage_id, ident["source_package_id"], "restored",
                        actor_id, f"restored from export of {ident['dataset_version_id']}")
        version_id = publish(conn, lineage_id, actor_id, f"restore of {ident['dataset_version_id']}")
        restored = get_version(conn, version_id)
        if restored["dataset_content_hash"] != ident["dataset_content_hash"]:
            raise mr.ValidationFailed([f"restored content hash differs from {ident['dataset_version_id']}"])
    return version_id


if __name__ == "__main__":
    from capstone.db.connection import connect
    p = argparse.ArgumentParser()
    p.add_argument("lineage")
    p.add_argument("--by", required=True, help="who is publishing")
    p.add_argument("--purpose", required=True)
    a = p.parse_args()
    with connect() as c:
        vid = publish(c, a.lineage, a.by, a.purpose)
        v = get_version(c, vid)
        print(f"published {vid}: {v['resolved_record_version_count']} record versions, "
              f"content {v['dataset_content_hash'][:12]}, unchanged from package: {v['source_package_unchanged']}")
