"""Drafts and dataset change sets (CAP-F-002, dataset_change_set.csv). Rolled back; needs a database."""
import pytest

from capstone.tests.conftest import grant_test_roles

psycopg = pytest.importorskip("psycopg")
from capstone.db import drafts  # noqa: E402
from capstone.db import masters as mr  # noqa: E402
from capstone.db import publish as pb  # noqa: E402
from capstone.db.connection import connect  # noqa: E402


@pytest.fixture()
def conn():
    try:
        c = connect()
    except (RuntimeError, psycopg.OperationalError) as e:
        pytest.skip(f"no database: {e}")
    with c.transaction(force_rollback=True):
        grant_test_roles(c)
        yield c
    c.close()


def record(conn, master, key):
    return next(r for r in mr.current(conn, "BASE", master) if r["business_key"] == key)


def test_draft_is_empty_right_after_publishing(conn):
    pb.publish(conn, "BASE", "a", "baseline")
    assert drafts.pending(conn, "BASE")["changes"] == []


def test_draft_lists_field_changes_then_publish_clears_it(conn, tmp_path):
    v1 = pb.publish(conn, "BASE", "a", "baseline")
    c = record(conn, "supply_contracts", "CTR-00016")
    mr.update(conn, c["record_version_id"], {**c["content"], "minimum_order_quantity": 400.0}, "a", "supplier raised MOQ")
    i = record(conn, "incoterm_rules", "CIP")          # no contract uses CIP in BASE
    mr.update(conn, i["record_version_id"], {**i["content"], "active_flag": False}, "a", "CIP no longer offered")

    d = drafts.pending(conn, "BASE")
    assert d["parent"] == v1 and d["changed_records"] == 2
    by_key = {(r["business_key"], r["field_name"]): r for r in d["changes"]}
    moq = by_key["CTR-00016", "minimum_order_quantity"]
    assert (moq["change_type"], moq["old_value"], moq["new_value"]) == ("REVISE", "300.0", "400.0")
    assert moq["affected_periods"] == "P01-P12" and moq["change_reason"] == "supplier raised MOQ"
    assert by_key["CIP", "active_flag"]["change_type"] == "DEACTIVATE"

    v2 = pb.publish(conn, "BASE", "a", "MOQ and Incoterm changes")
    assert drafts.pending(conn, "BASE")["changes"] == []
    rows = drafts.change_set(conn, v1, v2)
    assert {r["successor_dataset_version_id"] for r in rows} == {v2}
    drafts.export(rows, tmp_path / "dataset_change_set.csv")          # validates against the evidence schema


def test_create_and_retire(conn):
    v1 = pb.publish(conn, "BASE", "a", "baseline")
    incident = record(conn, "incident_history", mr.current(conn, "BASE", "incident_history")[0]["business_key"])
    mr.retire(conn, incident["record_version_id"], "a", "duplicate incident")
    new = {**incident["content"], "incident_id": "INC-99999"}
    mr.create(conn, "BASE", "incident_history", new, incident["effective"].lower, "a", "newly reported incident")
    rows = drafts.change_set(conn, v1, lineage_id="BASE")
    kinds = {(r["business_key"], r["change_type"]) for r in rows}
    assert (incident["business_key"], "RETIRE") in kinds and ("INC-99999", "CREATE") in kinds
    retire = next(r for r in rows if r["change_type"] == "RETIRE")
    assert retire["change_reason"] == "duplicate incident" and retire["new_value"] is None


def test_incoterm_in_use_cant_be_deactivated(conn):
    """CAP-F-010: four active contracts use CPT, so it can't silently become inactive."""
    i = record(conn, "incoterm_rules", "CPT")
    with pytest.raises(mr.ValidationFailed, match="still used by active contracts"):
        mr.update(conn, i["record_version_id"], {**i["content"], "active_flag": False}, "a", "retire CPT")


def test_contract_cant_move_to_an_inactive_incoterm(conn):
    i = record(conn, "incoterm_rules", "CIP")
    mr.update(conn, i["record_version_id"], {**i["content"], "active_flag": False}, "a", "CIP no longer offered")
    c = record(conn, "supply_contracts", "CTR-00016")
    with pytest.raises(mr.ValidationFailed, match="not active"):
        mr.update(conn, c["record_version_id"], {**c["content"], "incoterm_code": "CIP"}, "a", "switch to CIP")
