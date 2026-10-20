"""Published dataset versions (CAP-D-009 .. CAP-D-012).

Each test runs inside a transaction that is rolled back afterwards, so nothing is
published for real. Skipped when no database is configured.
"""
import filecmp
import json
from datetime import datetime, timezone

import pytest

from capstone.paths import DATASETS, REPO_ROOT
from capstone.tests.conftest import grant_test_roles

psycopg = pytest.importorskip("psycopg")
import jsonschema  # noqa: E402

from capstone.db import masters as mr  # noqa: E402
from capstone.db import publish as pb  # noqa: E402
from capstone.db import raw  # noqa: E402
from capstone.db.connection import connect  # noqa: E402
from capstone.db.migrate import migrate  # noqa: E402
from capstone.model import network_model as nm  # noqa: E402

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


def contract(conn, key="CTR-00016"):
    return next(r for r in mr.current(conn, "BASE", "supply_contracts") if r["business_key"] == key)


# ---------------------------------------------------------------- publish
def test_publish_freezes_all_25_masters(conn):
    vid = pb.publish(conn, "BASE", "analyst:nimit", "BASE benchmark")
    v = pb.get_version(conn, vid)
    assert v["logical_master_count"] == 25
    assert v["resolved_record_version_count"] == 5564
    assert v["source_package_unchanged"] is True
    assert v["validation_state"] == "VALID"


def test_content_hash_depends_only_on_content(conn):
    v1 = pb.get_version(conn, pb.publish(conn, "BASE", "a", "first"))
    v2 = pb.get_version(conn, pb.publish(conn, "BASE", "a", "second, nothing changed"))
    assert v2["parent_dataset_version_id"] == v1["dataset_version_id"]
    assert v2["dataset_content_hash"] == v1["dataset_content_hash"]


def test_publish_needs_author_and_purpose(conn):
    with pytest.raises(mr.ValidationFailed):
        pb.publish(conn, "BASE", "a", " ")


# ---------------------------------------------------------------- a run never changes when masters change
def test_later_edit_does_not_change_a_published_version(conn):
    v1 = pb.publish(conn, "BASE", "a", "before the change")
    c = contract(conn)
    mr.update(conn, c["record_version_id"], {**c["content"], "minimum_order_quantity": 400.0}, "a", "MOQ raised")

    old = pb.PublishedVersion(v1, conn).read("supply_contracts").set_index("contract_id")
    assert old.loc["CTR-00016", "minimum_order_quantity"] == 300.0
    v2 = pb.publish(conn, "BASE", "a", "after the change")
    new = pb.PublishedVersion(v2, conn).read("supply_contracts").set_index("contract_id")
    assert new.loc["CTR-00016", "minimum_order_quantity"] == 400.0
    assert pb.get_version(conn, v2)["source_package_unchanged"] is False
    assert pb.get_version(conn, v2)["dataset_content_hash"] != pb.get_version(conn, v1)["dataset_content_hash"]


def test_model_inputs_from_published_version_match_csv(conn):
    vid = pb.publish(conn, "BASE", "a", "solve")
    from_csv = nm.load_data(DATASETS / "BASE" / "data")
    from_db = nm.load_data(pb.PublishedVersion(vid, conn))
    for key in ("ship_slots", "arrival", "duty", "price_eur", "activation_eur", "source", "prod", "groups",
                "exclusive", "pools", "max_storage", "holding", "hard_safety", "opening", "opening_value",
                "demand", "weight", "penalty"):
        assert from_db[key] == from_csv[key], key


# ---------------------------------------------------------------- atomic and immutable
def test_invalid_selection_publishes_nothing(conn):
    # a record with a broken reference, inserted behind the application's back
    count = "SELECT count(*) FROM master.published_version WHERE lineage_id = 'BASE'"
    before = conn.execute(count).fetchone()[0]
    c = contract(conn)
    bad = {**c["content"], "contract_id": "CTR-99999", "approval_id": "APR-99999"}
    conn.execute("INSERT INTO master.record_version (lineage_id, master_name, business_key, content, content_hash,"
                 " effective, actor_id, change_reason, source_schema_version, validation_state)"
                 " VALUES ('BASE', 'supply_contracts', 'CTR-99999', %s, 'x', %s, 'u', 'bypass', '0.4.0', 'VALID')",
                 (json.dumps(bad), c["effective"]))
    with pytest.raises(mr.ValidationFailed, match="APR-99999"):
        pb.publish(conn, "BASE", "a", "should fail")
    assert conn.execute(count).fetchone()[0] == before


def test_database_rejects_changing_a_published_version(conn):
    vid = pb.publish(conn, "BASE", "a", "frozen")
    for statement in ("UPDATE master.published_version SET purpose = 'edited' WHERE dataset_version_id = %s",
                      "DELETE FROM master.published_version WHERE dataset_version_id = %s",
                      "DELETE FROM master.published_member WHERE dataset_version_id = %s"):
        with pytest.raises(psycopg.errors.RaiseException):
            with conn.transaction():
                conn.execute(statement, (vid,))


# ---------------------------------------------------------------- withdraw (CAP-D-010)
def test_withdraw_blocks_new_solves_but_keeps_content(conn):
    v1 = pb.publish(conn, "BASE", "a", "first")
    v2 = pb.publish(conn, "BASE", "a", "second")
    pb.withdraw(conn, v2, "a", "published by mistake")
    with pytest.raises(mr.ValidationFailed, match="withdrawn"):
        pb.PublishedVersion(v2, conn)
    assert pb.latest(conn, "BASE") == v1
    assert len(pb.PublishedVersion(v2, conn, allow_withdrawn=True).read("supply_contracts")) == 138
    with pytest.raises(mr.ValidationFailed):
        pb.withdraw(conn, v2, "a", "again")


# ---------------------------------------------------------------- export and restore (CAP-D-012)
def test_export_is_byte_identical_to_the_supplied_package(conn, tmp_path):
    vid = pb.publish(conn, "BASE", "a", "export")
    pb.export_version(conn, vid, tmp_path)
    original = DATASETS / "BASE" / "data"
    differ = [f.name for f in original.glob("*.csv")
              if not filecmp.cmp(f, tmp_path / "data" / f.name, shallow=False)]
    assert differ == []


def test_restore_reproduces_the_same_content(conn, tmp_path):
    vid = pb.publish(conn, "BASE", "a", "export")
    pb.export_version(conn, vid, tmp_path)
    restored = pb.restore(conn, tmp_path, "RESTORE-TEST", "a")
    assert pb.get_version(conn, restored)["dataset_content_hash"] == pb.get_version(conn, vid)["dataset_content_hash"]


def test_evidence_matches_schema(conn, tmp_path):
    vid = pb.publish(conn, "BASE", "a", "evidence")
    pb.export_version(conn, vid, tmp_path)
    schema = json.loads((REPO_ROOT / "schemas/application_evidence/published_dataset_version.schema.json").read_text())
    jsonschema.validate(json.loads((tmp_path / "published_dataset_version.json").read_text()), schema,
                        format_checker=jsonschema.FormatChecker())
