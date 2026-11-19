"""Versioned master records (CAP-D-003 .. CAP-D-008), stored in master.record_version.

Every change adds versions and never rewrites one:

  import_package  first version of every record of a raw package (one transaction)
  create          a new record
  update          a successor; with an effective date, the old content is closed at that
                  date and the new content starts there (both new versions point back)
  end_date        the record stops being valid at a date
  retire          the record is no longer active (kept in history, never erased)

Every write names the version it replaces. If that version is no longer current
(someone else changed it first), the write is rejected as stale (CAP-D-007).

Reads: current(), as_of(business date, recorded as of) and history().
"""
import csv
import hashlib
import io
import json
from datetime import date, datetime, timezone
from functools import lru_cache

import jsonschema
import pandas as pd
from psycopg.types.range import Range

from capstone.db import authority
from capstone.db.dictionary import raw_masters
from capstone.paths import REPO_ROOT

RAW_SCHEMAS = REPO_ROOT / "schemas" / "raw_data"


class StaleWrite(Exception):
    """The version a change was based on has already been replaced."""


class ValidationFailed(Exception):
    def __init__(self, errors):
        super().__init__("; ".join(errors[:5]) + (f" (+{len(errors) - 5} more)" if len(errors) > 5 else ""))
        self.errors = errors


# =============================================================================
# Content: typing, hashing, validation
# =============================================================================
@lru_cache
def row_schema(master):
    return json.loads((RAW_SCHEMAS / f"{master}.schema.json").read_text())["items"]


def typed_row(master, row):
    """A CSV row (all text) -> JSON-typed dict, using the pack's schema for the column types."""
    props = row_schema(master)["properties"]
    out = {}
    for col, text in row.items():
        types = props[col]["type"] if isinstance(props[col]["type"], list) else [props[col]["type"]]
        if text == "" and "null" in types:
            out[col] = None
        elif "boolean" in types:
            out[col] = {"true": True, "false": False}.get(text.lower(), text)
        elif "integer" in types:
            out[col] = int(text)
        elif "number" in types:
            out[col] = float(text)
        else:
            out[col] = text
    return out


def content_hash(content):
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def business_key(master, content):
    return "|".join(str(content[c]) for c in raw_masters()[master]["key"])


def schema_errors(master, content):
    validator = jsonschema.Draft202012Validator(row_schema(master))
    return [f"{master} {business_key(master, content) if all(c in content for c in raw_masters()[master]['key']) else '?'}: "
            f"{e.message[:100]}" for e in validator.iter_errors(content)]


def reference_errors(masters_content):
    """Every foreign key must point at an existing record. `masters_content` is
    {master: [content, ...]} for the whole lineage as it would be after the change."""
    keys = {}
    for master, rows in masters_content.items():
        for col in {tcol for m in raw_masters().values() for _c, tgt, tcol, _n in m["references"] if tgt == master}:
            keys[master, col] = {r.get(col) for r in rows}
    errors = []
    for master, rows in masters_content.items():
        for col, target, tcol, nullable in raw_masters()[master]["references"]:
            valid = keys.get((target, tcol), set())
            for r in rows:
                value = r.get(col)
                if value is None and nullable:
                    continue
                if value not in valid:
                    errors.append(f"{master} {business_key(master, r)}: {col}={value!r} has no {target}.{tcol}")
    return errors


# =============================================================================
# Import
# =============================================================================
def horizon_start(rows):
    """Business-valid start of an imported dataset: P01's week_start_date, 00:00 UTC."""
    first = min(rows, key=lambda r: r["period_number"])
    return datetime.combine(date.fromisoformat(first["week_start_date"]), datetime.min.time(), timezone.utc)


def import_package(conn, package_id, lineage_id=None, actor_id="system:import", reason=None):
    """First version of every record in a raw package. All 25 masters in one transaction.
    A different `lineage_id` starts a new, independent dataset from the same package."""
    lineage_id = lineage_id or package_id
    cur = conn.cursor()
    cur.execute("SELECT manifest FROM raw.source_package WHERE package_id = %s", (package_id,))
    found = cur.fetchone()
    if not found:
        raise KeyError(f"Package {package_id} is not in raw storage; run python -m capstone.db.raw first")
    # Read from the preserved original files, so values are exactly what was supplied
    cur.execute("SELECT file_name, content FROM raw.source_file WHERE package_id = %s", (package_id,))
    files = {name: bytes(content) for name, content in cur.fetchall()}
    return import_files(conn, files, lineage_id, package_id, found[0].get("schema_version", "unknown"), actor_id,
                        f"imported from source package {package_id}" + (f": {reason}" if reason else ""))


def import_files(conn, files, lineage_id, package_id, schema_version, actor_id, reason):
    """First version of every record from 25 CSV files ({file_name: bytes}), in one transaction.
    Used for supplied packages and for restoring an exported published version."""
    if conn.execute("SELECT 1 FROM master.record_version WHERE lineage_id = %s LIMIT 1", (lineage_id,)).fetchone():
        return lineage_id, "already imported"
    authority.require(conn, actor_id, "master.import", lineage_id)
    with conn.transaction():
        cur = conn.cursor()
        masters = {}
        for name, content in files.items():
            master = name.removesuffix(".csv")
            reader = csv.DictReader(io.StringIO(content.decode("utf-8")))
            masters[master] = [typed_row(master, r) for r in reader]
        if set(masters) != set(raw_masters()):
            raise ValidationFailed([f"package is missing masters: {sorted(set(raw_masters()) - set(masters))}"])

        errors = [e for m, rows in masters.items() for r in rows for e in schema_errors(m, r)]
        errors += reference_errors(masters)
        for master, rows in masters.items():
            seen = {}
            for r in rows:
                seen[business_key(master, r)] = seen.get(business_key(master, r), 0) + 1
            errors += [f"{master} {k}: duplicate business key" for k, n in seen.items() if n > 1]
        if errors:
            raise ValidationFailed(errors)

        start = horizon_start(masters["planning_calendar"])
        rows = [(lineage_id, master, business_key(master, r), json.dumps(r), content_hash(r), Range(start, None),
                 actor_id, reason, package_id, schema_version)
                for master, recs in sorted(masters.items()) for r in recs]
        cur.executemany(
            "INSERT INTO master.record_version (lineage_id, master_name, business_key, content, content_hash,"
            " effective, actor_id, change_reason, source_package_id, source_schema_version, validation_state)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'VALID')", rows)
    return lineage_id, f"imported {len(rows)} records"


# =============================================================================
# Reads
# =============================================================================
COLUMNS = ("record_version_id", "lineage_id", "master_name", "business_key", "content", "content_hash",
           "effective", "recorded_at", "superseded_at", "active_flag", "predecessor_id", "actor_id",
           "change_reason", "source_package_id", "source_schema_version", "validation_state")


def _rows(cur):
    return [dict(zip(COLUMNS, r)) for r in cur.fetchall()]


def horizon(conn, lineage_id):
    """Default business time of a lineage: the start of its planning horizon (P01).
    The data describes 2027 planning weeks, so "today" would fall before every record."""
    cur = conn.cursor()
    cur.execute("SELECT min(lower(effective)) FROM master.record_version"
                " WHERE lineage_id = %s AND master_name = 'planning_calendar' AND superseded_at IS NULL", (lineage_id,))
    found = cur.fetchone()[0]
    if found is None:
        raise KeyError(f"Lineage {lineage_id} has no master records")
    return found


def current(conn, lineage_id, master, at=None):
    """Active versions valid at business time `at` (default: horizon start), as currently recorded."""
    at = at or horizon(conn, lineage_id)
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join(COLUMNS)} FROM master.record_version"
                " WHERE lineage_id = %s AND master_name = %s AND superseded_at IS NULL AND active_flag"
                " AND effective @> %s::timestamptz ORDER BY business_key",
                (lineage_id, master, at))
    return _rows(cur)


def as_of(conn, lineage_id, master, business_time, recorded_time):
    """Bitemporal read: what was believed at `recorded_time` about validity at `business_time`."""
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join(COLUMNS)} FROM master.record_version"
                " WHERE lineage_id = %s AND master_name = %s AND active_flag"
                " AND recorded_at <= %s AND (superseded_at IS NULL OR superseded_at > %s)"
                " AND effective @> %s::timestamptz ORDER BY business_key",
                (lineage_id, master, recorded_time, recorded_time, business_time))
    return _rows(cur)


def history(conn, lineage_id, master, key):
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join(COLUMNS)} FROM master.record_version"
                " WHERE lineage_id = %s AND master_name = %s AND business_key = %s ORDER BY recorded_at, lower(effective)",
                (lineage_id, master, key))
    return _rows(cur)


def frame(conn, lineage_id, master, at=None):
    """Current records of one master as a DataFrame shaped like the original CSV."""
    return content_frame(master, [r["content"] for r in current(conn, lineage_id, master, at)])


def content_frame(master, contents):
    """Record contents as a DataFrame shaped like pd.read_csv of the original file."""
    columns = list(row_schema(master)["properties"])
    df = pd.DataFrame(contents, columns=columns)
    for col in df.columns:
        if df[col].isna().all():
            df[col] = df[col].astype(float)
        elif df[col].dtype == object:
            df[col] = df[col].where(df[col].notna(), float("nan"))
    return df


class MasterLineage:
    """Model data source: the current master records of one lineage.
    Usage: network_model.load_data(MasterLineage("BASE"))."""

    def __init__(self, lineage_id, conn=None, at=None):
        from capstone.db.connection import connect
        self.lineage_id, self.conn, self.at = lineage_id, conn or connect(), at

    def read(self, table):
        return frame(self.conn, self.lineage_id, table, self.at)


# =============================================================================
# Writes
# =============================================================================
def _lineage_content(conn, lineage_id, at, replace=None, add=None):
    """{master: [content]} as the lineage would be after a change, for reference checks."""
    out = {}
    for master in raw_masters():
        rows = current(conn, lineage_id, master, at)
        out[master] = [r["content"] for r in rows if not (replace and (master, r["business_key"]) == replace)]
    if add:
        out[add[0]].append(add[1])
    return out


def _check(conn, lineage_id, master, content, at, replacing_key=None):
    errors = schema_errors(master, content)
    if not errors:
        after = _lineage_content(conn, lineage_id, at, (master, replacing_key) if replacing_key else None,
                                 (master, content))
        # only report reference errors that this change introduces
        errors = [e for e in reference_errors(after)
                  if e.startswith(f"{master} {business_key(master, content)}:") or replacing_key]
        errors += incoterm_errors(after, master, content)
    if errors:
        raise ValidationFailed(errors)


def incoterm_errors(after, master, content):
    """CAP-F-010: a contract must never be left, silently, on an inactive Incoterm rule."""
    active_rules = {r["incoterm_code"] for r in after["incoterm_rules"] if r["active_flag"]}
    if master == "incoterm_rules" and not content["active_flag"]:
        users = sorted(c["contract_id"] for c in after["supply_contracts"]
                       if c["active_flag"] and c["incoterm_code"] == content["incoterm_code"])
        if users:
            return [f"incoterm_rules {content['incoterm_code']}: still used by active contracts {', '.join(users)}; "
                    "move them to another Incoterm (or deactivate them) first"]
    if master == "supply_contracts" and content["active_flag"] and content["incoterm_code"] not in active_rules:
        return [f"supply_contracts {content['contract_id']}: Incoterm {content['incoterm_code']} is not active"]
    return []


def _supersede(cur, version_id):
    """Atomically mark `version_id` replaced. Fails if it isn't current any more (stale write)."""
    cur.execute("UPDATE master.record_version SET superseded_at = clock_timestamp()"
                " WHERE record_version_id = %s AND superseded_at IS NULL RETURNING " + ", ".join(COLUMNS),
                (version_id,))
    found = cur.fetchone()
    if not found:
        raise StaleWrite(f"version {version_id} is no longer current; re-read the record and try again")
    return dict(zip(COLUMNS, found))


def _insert(cur, old, master, key, content, effective, actor_id, reason, active=True, lineage_id=None,
            schema_version=None):
    cur.execute(
        "INSERT INTO master.record_version (lineage_id, master_name, business_key, content, content_hash, effective,"
        " active_flag, predecessor_id, actor_id, change_reason, source_package_id, source_schema_version,"
        " validation_state) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'VALID')"
        " RETURNING record_version_id",
        (old["lineage_id"] if old else lineage_id, master, key, json.dumps(content), content_hash(content), effective,
         active, old["record_version_id"] if old else None, actor_id, reason,
         old["source_package_id"] if old else None,
         old["source_schema_version"] if old else schema_version))
    return cur.fetchone()[0]


def _require(actor_id, reason):
    if not actor_id or not reason or not reason.strip():
        raise ValidationFailed(["every change needs an actor and a reason"])


def _authorise(conn, actor_id, master, target):
    """Checked before the write transaction opens, so a denial stays on the authority log."""
    authority.require(conn, actor_id, authority.edit_action(master), f"{master} {target}")


def _master_of(conn, version_id):
    found = conn.execute("SELECT master_name, business_key FROM master.record_version WHERE record_version_id = %s",
                         (version_id,)).fetchone()
    if not found:
        raise KeyError(f"No record version {version_id}")
    return found


def create(conn, lineage_id, master, content, effective_from, actor_id, reason, schema_version="0.4.0"):
    _require(actor_id, reason)
    _authorise(conn, actor_id, master, business_key(master, content))
    key = business_key(master, content)
    with conn.transaction():
        _check(conn, lineage_id, master, content, effective_from)
        return _insert(conn.cursor(), None, master, key, content, Range(effective_from, None), actor_id, reason,
                       lineage_id=lineage_id, schema_version=schema_version)


def update(conn, expected_version_id, content, actor_id, reason, effective_from=None):
    """Successor of `expected_version_id`. With `effective_from` inside its interval, the old
    content stays valid before that date and the new content applies from it."""
    _require(actor_id, reason)
    _authorise(conn, actor_id, *_master_of(conn, expected_version_id))
    with conn.transaction():
        cur = conn.cursor()
        old = _supersede(cur, expected_version_id)
        master, key = old["master_name"], old["business_key"]
        if business_key(master, content) != key:
            raise ValidationFailed([f"the business key can't change ({key} -> {business_key(master, content)})"])
        lo, hi = old["effective"].lower, old["effective"].upper
        start = effective_from or lo
        if start < lo or (hi is not None and start >= hi):
            raise ValidationFailed([f"effective_from {start} is outside the version's interval [{lo}, {hi})"])
        _check(conn, old["lineage_id"], master, content, start, replacing_key=key)
        ids = []
        if start > lo:      # the old content still applies up to the change date
            ids.append(_insert(cur, old, master, key, old["content"], Range(lo, start), actor_id, reason))
        ids.append(_insert(cur, old, master, key, content, Range(start, hi), actor_id, reason))
        return ids


def end_date(conn, expected_version_id, effective_to, actor_id, reason):
    """The record stops being valid at `effective_to` (exclusive)."""
    _require(actor_id, reason)
    _authorise(conn, actor_id, *_master_of(conn, expected_version_id))
    with conn.transaction():
        cur = conn.cursor()
        old = _supersede(cur, expected_version_id)
        lo = old["effective"].lower
        if effective_to <= lo:
            raise ValidationFailed(["effective_to must be after the version's start; use retire() instead"])
        return _insert(cur, old, old["master_name"], old["business_key"], old["content"], Range(lo, effective_to),
                       actor_id, reason)


def retire(conn, expected_version_id, actor_id, reason):
    """The record is withdrawn: kept in history, gone from current reads. Refused while
    another current record still refers to it."""
    _require(actor_id, reason)
    _authorise(conn, actor_id, *_master_of(conn, expected_version_id))
    with conn.transaction():
        cur = conn.cursor()
        old = _supersede(cur, expected_version_id)
        master, key = old["master_name"], old["business_key"]
        after = _lineage_content(conn, old["lineage_id"], old["effective"].lower, replace=(master, key))
        dangling = [e for e in reference_errors(after)]
        if dangling:
            raise ValidationFailed([f"{master} {key} is still referenced: " + dangling[0]] + dangling[1:])
        return _insert(cur, old, master, key, old["content"], old["effective"], actor_id, reason, active=False)


# =============================================================================
# Evidence export (schemas/application_evidence/master_record_versions.schema.json)
# =============================================================================
def export_versions(conn, lineage_id, path):
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join(COLUMNS)} FROM master.record_version WHERE lineage_id = %s"
                " ORDER BY master_name, business_key, recorded_at", (lineage_id,))
    iso = lambda t: t.isoformat() if t else ""
    cols = ["master_name", "business_key", "record_version_id", "predecessor_record_version_id", "effective_from",
            "effective_to", "recorded_at", "superseded_at", "active_flag", "actor_id", "change_reason",
            "source_package_id", "source_schema_version", "record_content_hash", "validation_state"]
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in _rows(cur):
            w.writerow([r["master_name"], r["business_key"], r["record_version_id"], r["predecessor_id"] or "",
                        iso(r["effective"].lower), iso(r["effective"].upper), iso(r["recorded_at"]),
                        iso(r["superseded_at"]), str(r["active_flag"]).lower(), r["actor_id"], r["change_reason"],
                        r["source_package_id"] or "", r["source_schema_version"], r["content_hash"],
                        r["validation_state"]])


if __name__ == "__main__":
    import sys
    from capstone.db.connection import connect
    with connect() as c:
        cur = c.cursor()
        cur.execute("SELECT package_id FROM raw.source_package ORDER BY 1")
        for pkg in sys.argv[1:] or [r[0] for r in cur.fetchall()]:
            print(*import_package(c, pkg), sep=": ")
