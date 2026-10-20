"""Versioned master records (CAP-D-003 .. CAP-D-008).

Each test runs inside a transaction that is rolled back afterwards, so the real
master data is never changed. Skipped when no database is configured.
"""
import csv
import json
from datetime import datetime, timezone

import pytest

from capstone.paths import DATASETS, REPO_ROOT
from capstone.tests.conftest import grant_test_roles

psycopg = pytest.importorskip("psycopg")
import jsonschema  # noqa: E402

from capstone.db import masters as mr  # noqa: E402
from capstone.db import raw  # noqa: E402
from capstone.db.connection import connect  # noqa: E402
from capstone.db.migrate import migrate  # noqa: E402
from capstone.model import network_model as nm  # noqa: E402

FEB_1 = datetime(2027, 2, 1, tzinfo=timezone.utc)
FEB_8 = datetime(2027, 2, 8, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def setup_conn():
    try:
        c = connect()
    except (RuntimeError, psycopg.OperationalError) as e:
        pytest.skip(f"no database: {e}")
    migrate(c, log=lambda *a: None)
    raw.load_package(c, DATASETS / "BASE")
    mr.import_package(c, "BASE")
    yield c
    c.close()


@pytest.fixture()
def conn(setup_conn):
    with setup_conn.transaction(force_rollback=True):
        grant_test_roles(setup_conn)
        yield setup_conn


def one(conn, master, key, at=None):
    rows = [r for r in mr.current(conn, "BASE", master, at) if r["business_key"] == key]
    assert len(rows) == 1
    return rows[0]


# ---------------------------------------------------------------- import
def test_reimport_is_a_no_op(conn):
    assert mr.import_package(conn, "BASE")[1] == "already imported"


def test_model_reads_identical_inputs_from_master_records(conn):
    from_csv = nm.load_data(DATASETS / "BASE" / "data")
    from_db = nm.load_data(mr.MasterLineage("BASE", conn))
    for key in ("ship_slots", "arrival", "duty", "price_eur", "activation_eur", "source", "prod", "groups",
                "exclusive", "pools", "max_storage", "holding", "hard_safety", "opening", "opening_value",
                "demand", "weight", "penalty"):
        assert from_db[key] == from_csv[key], key


# ---------------------------------------------------------------- update by successor
def test_update_from_a_date_keeps_old_terms_before_it(conn):
    v1 = one(conn, "supply_contracts", "CTR-00016")
    new = {**v1["content"], "minimum_order_quantity": 400.0}
    mr.update(conn, v1["record_version_id"], new, "analyst:nimit", "supplier raised MOQ", effective_from=FEB_1)

    assert one(conn, "supply_contracts", "CTR-00016")["content"]["minimum_order_quantity"] == 300.0   # P01
    assert one(conn, "supply_contracts", "CTR-00016", FEB_8)["content"]["minimum_order_quantity"] == 400.0

    hist = mr.history(conn, "BASE", "supply_contracts", "CTR-00016")
    assert len(hist) == 3                                    # v1 kept, plus two successors
    assert hist[0]["superseded_at"] is not None
    assert all(h["predecessor_id"] == v1["record_version_id"] for h in hist[1:])
    assert all(h["actor_id"] == "analyst:nimit" and h["change_reason"] for h in hist[1:])


def test_stale_write_is_rejected(conn):
    v1 = one(conn, "supply_contracts", "CTR-00016")
    mr.update(conn, v1["record_version_id"], {**v1["content"], "fixed_order_cost": 300.0}, "user:a", "first edit")
    with pytest.raises(mr.StaleWrite):        # second user still holds v1
        mr.update(conn, v1["record_version_id"], {**v1["content"], "fixed_order_cost": 250.0}, "user:b", "late edit")


def test_bitemporal_read_shows_what_was_believed_before_the_change(conn):
    v1 = one(conn, "supply_contracts", "CTR-00016")
    before = conn.execute("SELECT clock_timestamp()").fetchone()[0]
    mr.update(conn, v1["record_version_id"], {**v1["content"], "fixed_order_cost": 300.0}, "user:a", "correction")
    start = mr.horizon(conn, "BASE")
    then = [r for r in mr.as_of(conn, "BASE", "supply_contracts", start, before) if r["business_key"] == "CTR-00016"]
    assert then[0]["content"]["fixed_order_cost"] == v1["content"]["fixed_order_cost"]
    assert one(conn, "supply_contracts", "CTR-00016")["content"]["fixed_order_cost"] == 300.0


# ---------------------------------------------------------------- validation at the boundary
def test_schema_violation_is_rejected(conn):
    v1 = one(conn, "supply_contracts", "CTR-00016")
    with pytest.raises(mr.ValidationFailed):
        mr.update(conn, v1["record_version_id"], {**v1["content"], "minimum_order_quantity": -5}, "u", "bad MOQ")


def test_broken_reference_is_rejected(conn):
    v1 = one(conn, "supply_contracts", "CTR-00016")
    with pytest.raises(mr.ValidationFailed, match="APR-99999"):
        mr.update(conn, v1["record_version_id"], {**v1["content"], "approval_id": "APR-99999"}, "u", "typo")


def test_change_needs_actor_and_reason(conn):
    v1 = one(conn, "supply_contracts", "CTR-00016")
    with pytest.raises(mr.ValidationFailed):
        mr.update(conn, v1["record_version_id"], v1["content"], "u", "  ")


# ---------------------------------------------------------------- delete = retire / end-date
def test_retire_keeps_history(conn):
    key = mr.current(conn, "BASE", "incident_history")[0]["business_key"]   # nothing refers to incidents
    v1 = one(conn, "incident_history", key)
    mr.retire(conn, v1["record_version_id"], "u", "duplicate incident")
    assert key not in {r["business_key"] for r in mr.current(conn, "BASE", "incident_history")}
    hist = mr.history(conn, "BASE", "incident_history", key)
    assert len(hist) == 2 and hist[1]["active_flag"] is False


def test_retiring_a_referenced_record_is_refused(conn):
    v1 = one(conn, "materials", "MAT-0005")
    with pytest.raises(mr.ValidationFailed, match="still referenced"):
        mr.retire(conn, v1["record_version_id"], "u", "obsolete")


def test_end_date(conn):
    v1 = one(conn, "supply_contracts", "CTR-00016")
    mr.end_date(conn, v1["record_version_id"], FEB_1, "u", "contract ends")
    assert one(conn, "supply_contracts", "CTR-00016")["business_key"] == "CTR-00016"           # valid in P01
    assert not [r for r in mr.current(conn, "BASE", "supply_contracts", FEB_8) if r["business_key"] == "CTR-00016"]


# ---------------------------------------------------------------- guarantees enforced by PostgreSQL itself
def test_database_rejects_overlapping_current_versions(conn):
    v1 = one(conn, "supply_contracts", "CTR-00016")
    with pytest.raises(psycopg.errors.ExclusionViolation):
        with conn.transaction():
            conn.execute("INSERT INTO master.record_version (lineage_id, master_name, business_key, content,"
                         " content_hash, effective, actor_id, change_reason, source_schema_version, validation_state)"
                         " VALUES ('BASE', 'supply_contracts', 'CTR-00016', %s, 'x', %s, 'u', 'sneaky', '0.4.0', 'VALID')",
                         (json.dumps(v1["content"]), v1["effective"]))


def test_database_rejects_editing_history(conn):
    v1 = one(conn, "supply_contracts", "CTR-00016")
    for statement in ("UPDATE master.record_version SET content = '{}' WHERE record_version_id = %s",
                      "DELETE FROM master.record_version WHERE record_version_id = %s"):
        with pytest.raises(psycopg.errors.RaiseException):
            with conn.transaction():
                conn.execute(statement, (v1["record_version_id"],))


# ---------------------------------------------------------------- evidence
def test_export_matches_evidence_schema(conn, tmp_path):
    v1 = one(conn, "supply_contracts", "CTR-00016")
    mr.update(conn, v1["record_version_id"], {**v1["content"], "fixed_order_cost": 300.0}, "user:a", "correction")
    path = tmp_path / "master_record_versions.csv"
    mr.export_versions(conn, "BASE", path)
    schema = json.loads((REPO_ROOT / "schemas/application_evidence/master_record_versions.schema.json").read_text())
    props = schema["items"]["properties"]

    def typed(col, val):
        types = props[col]["type"] if isinstance(props[col]["type"], list) else [props[col]["type"]]
        if val == "" and "null" in types:
            return None
        return (val == "true") if "boolean" in types else val

    with path.open() as f:
        rows = [{k: typed(k, v) for k, v in r.items()} for r in csv.DictReader(f)]
    jsonschema.validate(rows, schema)
    assert len(rows) == 5564 + 1      # imported versions + one successor (no effective date = whole interval)
