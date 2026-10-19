"""PostgreSQL raw package storage: what goes in comes back out unchanged.

Skipped when no database is configured (CAP001_DATABASE_URL / .env).
"""
import pandas as pd
import pytest

from capstone.paths import DATASETS

psycopg = pytest.importorskip("psycopg")
from capstone.db import raw  # noqa: E402
from capstone.db.connection import connect  # noqa: E402
from capstone.model import network_model as nm  # noqa: E402


@pytest.fixture(scope="module")
def conn():
    try:
        c = connect()
    except (RuntimeError, psycopg.OperationalError) as e:
        pytest.skip(f"no database: {e}")
    raw.load_package(c, DATASETS / "BASE")        # no-op when already loaded
    yield c
    c.close()


def normalise(df):
    """Same comparison basis for CSV and database values: dates as ISO text, blanks as NaN."""
    out = df.copy()
    for col in out.columns:
        if out[col].map(lambda x: hasattr(x, "isoformat")).any():
            out[col] = pd.to_datetime(out[col].map(lambda x: x.isoformat() if hasattr(x, "isoformat") else x),
                                      utc=True)
        elif out[col].dtype == object or str(out[col].dtype) in ("str", "string"):
            out[col] = out[col].where(out[col].notna(), None)
    return out.fillna(pd.NA).sort_values(list(out.columns)[:3]).reset_index(drop=True)


def test_every_table_round_trips(conn):
    folder = DATASETS / "BASE" / "data"
    for path in sorted(folder.glob("*.csv")):
        table = path.stem
        csv = pd.read_csv(path)
        if any(c in csv.columns for c in ("week_start_date", "month", "start_date", "valuation_date")):
            date_cols = [c for c in csv.columns if "date" in c or c in ("month", "order_cutoff_timestamp")]
            csv[date_cols] = csv[date_cols].apply(lambda s: pd.to_datetime(s, utc=True))
        db = raw.read_table(conn, "BASE", table)
        assert list(db.columns) == list(csv.columns), table
        assert len(db) == len(csv), table
        pd.testing.assert_frame_equal(normalise(db), normalise(csv), check_dtype=False, obj=table)


def test_file_hashes_match_manifest(conn):
    manifest, hashes = raw.package_identity(conn, "BASE")
    assert {n: m["sha256"] for n, m in manifest["files"].items()} == hashes


def test_loading_twice_is_a_no_op(conn):
    assert raw.load_package(conn, DATASETS / "BASE")[1] == "already loaded"


def test_model_inputs_identical_from_either_source(conn):
    from_csv = nm.load_data(DATASETS / "BASE" / "data")
    from_db = nm.load_data(raw.RawPackage("BASE", conn))
    for key in ("ship_slots", "arrival", "duty", "price_eur", "activation_eur", "source", "prod", "groups",
                "exclusive", "pools", "max_storage", "holding", "hard_safety", "opening", "opening_value",
                "demand", "weight", "penalty"):
        assert from_db[key] == from_csv[key], key
