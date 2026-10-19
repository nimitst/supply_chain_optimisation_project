"""Raw package storage: the supplied CSVs, loaded unchanged into PostgreSQL.

Schema `raw`:
  raw.source_package   one row per loaded package: identity, hashes, manifest, who/when
  raw.source_file      one row per CSV: SHA-256, size, row count and the original bytes
  raw.<table>          one table per CSV (25), every row tagged with its package_id

Column types come from the pack's own schemas/raw_data/<table>.schema.json. A package
is loaded in one transaction, so it is either fully there or not at all. Loading the same
package again is a no-op; loading different content under an existing package_id is
refused, because these tables are source evidence and must never change.

These tables are the starting point, not the versioned master data (CAP-D-003..D-007),
which will be built on top of them.

Load:  python -m capstone.db.raw BASE SCN-01 ...     (no arguments: every dataset)
"""
import hashlib
import json
import sys

import pandas as pd
from psycopg import sql

from capstone.db.connection import connect
from capstone.paths import DATASETS, REPO_ROOT

RAW_SCHEMAS = REPO_ROOT / "schemas" / "raw_data"

PG_TYPE = {"string": "text", "number": "double precision", "integer": "bigint", "boolean": "boolean",
           "date": "date", "date-time": "timestamptz"}

CATALOGUE = """
CREATE SCHEMA IF NOT EXISTS raw;
CREATE TABLE IF NOT EXISTS raw.source_package (
    package_id      text PRIMARY KEY,
    dataset_sha256  text NOT NULL,
    schema_version  text,
    data_version    text,
    manifest        jsonb NOT NULL,
    loaded_at       timestamptz NOT NULL DEFAULT now(),
    loaded_by       text NOT NULL DEFAULT current_user
);
CREATE TABLE IF NOT EXISTS raw.source_file (
    package_id  text NOT NULL REFERENCES raw.source_package,
    file_name   text NOT NULL,
    sha256      text NOT NULL,
    bytes       bigint NOT NULL,
    row_count   bigint NOT NULL,
    content     bytea NOT NULL,
    PRIMARY KEY (package_id, file_name)
);
"""


def table_columns(table):
    """[(column, postgres type, nullable)] from the pack's JSON schema for this table."""
    schema = json.loads((RAW_SCHEMAS / f"{table}.schema.json").read_text())
    props = schema["items"]["properties"]
    cols = []
    for name, spec in props.items():
        types = spec["type"] if isinstance(spec["type"], list) else [spec["type"]]
        base = next(t for t in types if t != "null")
        pg = PG_TYPE[spec.get("format", base)] if base == "string" and spec.get("format") in PG_TYPE else PG_TYPE[base]
        cols.append((name, pg, "null" in types))
    return cols


def ensure_tables(cur, table):
    cur.execute(sql.SQL("CREATE TABLE IF NOT EXISTS raw.{} (package_id text NOT NULL REFERENCES raw.source_package, {})")
                .format(sql.Identifier(table),
                        sql.SQL(", ").join(sql.SQL("{} {}{}").format(sql.Identifier(c), sql.SQL(t),
                                                                       sql.SQL("" if null else " NOT NULL"))
                                           for c, t, null in table_columns(table))))
    cur.execute(sql.SQL("CREATE INDEX IF NOT EXISTS {} ON raw.{} (package_id)")
                .format(sql.Identifier(f"{table}_package_idx"), sql.Identifier(table)))


def load_package(conn, package_dir):
    """Load one dataset folder (the one holding dataset_manifest.json and data/)."""
    manifest = json.loads((package_dir / "dataset_manifest.json").read_text())
    package_id = manifest["dataset_id"]
    data = package_dir / "data"

    # Every file must match the manifest before anything is written (CAP-D-001)
    files = {}
    for name, meta in manifest["files"].items():
        content = (data / name).read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if digest != meta["sha256"]:
            raise ValueError(f"{package_id}/{name}: SHA-256 differs from the manifest")
        files[name] = (content, digest)

    with conn.transaction():
        cur = conn.cursor()
        cur.execute(CATALOGUE)
        cur.execute("SELECT dataset_sha256 FROM raw.source_package WHERE package_id = %s", (package_id,))
        existing = cur.fetchone()
        if existing:
            if existing[0] == manifest["dataset_sha256"]:
                return package_id, "already loaded"
            raise ValueError(f"{package_id} is already loaded with different content; raw evidence is never replaced")
        cur.execute("INSERT INTO raw.source_package (package_id, dataset_sha256, schema_version, data_version, manifest)"
                    " VALUES (%s, %s, %s, %s, %s)",
                    (package_id, manifest["dataset_sha256"], manifest.get("schema_version"),
                     manifest.get("data_version"), json.dumps(manifest)))
        for name, (content, digest) in sorted(files.items()):
            table = name.removesuffix(".csv")
            ensure_tables(cur, table)
            header = content.decode("utf-8").splitlines()[0].split(",")
            expected = [c for c, _t, _n in table_columns(table)]
            if sorted(header) != sorted(expected):
                raise ValueError(f"{package_id}/{name}: columns differ from schema: {sorted(set(header) ^ set(expected))}")
            # package_id isn't in the file, so COPY into a temp table first, then tag the rows.
            # In CSV format an unquoted empty field becomes NULL.
            cur.execute(sql.SQL("CREATE TEMP TABLE staging (LIKE raw.{}) ON COMMIT DROP").format(sql.Identifier(table)))
            cur.execute("ALTER TABLE staging ALTER COLUMN package_id DROP NOT NULL")
            copy = sql.SQL("COPY staging ({}) FROM STDIN WITH (FORMAT csv, HEADER true)").format(
                sql.SQL(", ").join(sql.Identifier(c) for c in header))
            with cur.copy(copy) as cp:
                cp.write(content)
            cur.execute(sql.SQL("INSERT INTO raw.{t} (package_id, {cols}) SELECT %s, {cols} FROM staging")
                        .format(t=sql.Identifier(table), cols=sql.SQL(", ").join(sql.Identifier(c) for c in header)),
                        (package_id,))
            rows = cur.rowcount
            cur.execute("DROP TABLE staging")
            cur.execute("INSERT INTO raw.source_file (package_id, file_name, sha256, bytes, row_count, content)"
                        " VALUES (%s, %s, %s, %s, %s, %s)", (package_id, name, digest, len(content), rows, content))
    return package_id, f"loaded {len(files)} files"


def read_table(conn, package_id, table):
    """One raw table for one package, as a DataFrame with the same columns and order as the CSV."""
    cur = conn.cursor()
    cur.execute("SELECT content FROM raw.source_file WHERE package_id = %s AND file_name = %s",
                (package_id, f"{table}.csv"))
    found = cur.fetchone()
    if not found:
        raise KeyError(f"{package_id} has no {table}.csv loaded")
    header = bytes(found[0]).decode("utf-8").splitlines()[0].split(",")
    cur.execute(sql.SQL("SELECT {} FROM raw.{} WHERE package_id = %s").format(
        sql.SQL(", ").join(sql.Identifier(c) for c in header), sql.Identifier(table)), (package_id,))
    df = pd.DataFrame(cur.fetchall(), columns=header)
    # Match pd.read_csv: NULL -> NaN, and a column that is entirely NULL is float
    for col in df.columns:
        if df[col].isna().all():
            df[col] = df[col].astype(float)
        elif df[col].dtype == object:
            df[col] = df[col].where(df[col].notna(), float("nan"))
    return df


def package_identity(conn, package_id):
    """Manifest and per-file hashes of a loaded package."""
    cur = conn.cursor()
    cur.execute("SELECT manifest FROM raw.source_package WHERE package_id = %s", (package_id,))
    found = cur.fetchone()
    if not found:
        raise KeyError(f"Package {package_id} is not loaded")
    cur.execute("SELECT file_name, sha256 FROM raw.source_file WHERE package_id = %s", (package_id,))
    return found[0], dict(cur.fetchall())


class RawPackage:
    """A model data source backed by raw.* in PostgreSQL. Usage: load_data(RawPackage("BASE"))."""

    def __init__(self, package_id, conn=None):
        self.package_id = package_id
        self.conn = conn or connect()

    def read(self, table):
        return read_table(self.conn, self.package_id, table)

    def __repr__(self):
        return f"postgresql raw package {self.package_id}"


if __name__ == "__main__":
    names = sys.argv[1:] or sorted(p.name for p in DATASETS.iterdir() if (p / "dataset_manifest.json").exists())
    with connect() as conn:
        for name in names:
            package_id, outcome = load_package(conn, DATASETS / name)
            print(f"{package_id}: {outcome}")
