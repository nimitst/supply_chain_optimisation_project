"""Authority model and versioned policy configurations
(CAP-N-003, CAP-D-008, CAP-F-014..F-017).

Database tests run in rolled-back transactions; model tests need no database.
"""
import copy
import json

import pytest

from capstone.model import network_model as nm
from capstone.paths import DATASETS
from capstone.tests.conftest import grant_test_roles

BASE = DATASETS / "BASE" / "data"


def exception(**overrides):
    e = {"exception_id": "EXC-001", "master": "material_flow_approvals", "business_key": "APR-00016",
         "field": "approval_status", "original_value": "APPROVED", "effective_value": "SUSPENDED",
         "reason": "quality hold on this supplier", "approved_by": "approver"}
    return {**e, **overrides}


def policy_with(**changes):
    p = copy.deepcopy(nm.default_policy())
    for path, value in changes.items():
        node = p
        *parents, leaf = path.split(".")
        for key in parents:
            node = node[key]
        node[leaf] = value
    return p


# =============================================================================
# The policy changes the model without code or data changes (no database needed)
# =============================================================================
def test_default_policy_is_valid():
    nm.check_policy(nm.default_policy())


def test_invalid_policy_is_rejected():
    with pytest.raises(nm.PolicyError):
        nm.check_policy(policy_with(**{"objective.stage_2_lock_relative": 0.5}))   # above the 5% ceiling
    with pytest.raises(nm.PolicyError):
        nm.check_policy(policy_with(**{"resilience.enforce_safety_stock": ["SOFT"]}))   # HARD can't be dropped


def test_shortage_weights_follow_the_policy():
    base = nm.load_data(BASE)
    doubled = nm.load_data(BASE, policy_with(**{"objective.shortage_weights.priority_class_override": {"CRITICAL": 12.0}}))
    critical = [k for k, w in base["weight"].items() if w == 6.0]
    assert critical and all(doubled["weight"][k] == 12.0 for k in critical)


def test_resilience_lever_adds_soft_safety_stock_floors():
    base = nm.load_data(BASE)
    resilient = nm.load_data(BASE, policy_with(**{"resilience.enforce_safety_stock": ["HARD", "SOFT"],
                                                  "resilience.soft_safety_stock_from_period": "P06"}))
    extra = set(resilient["safety_floor"]) - set(base["safety_floor"])
    assert extra and all(t >= "P06" for (_n, _k, t) in extra)


def test_exception_changes_eligibility_and_is_recorded():
    base = nm.load_data(BASE)
    suspended = nm.load_data(BASE, policy_with(exceptions=[exception()]))
    assert any(c == "CTR-00016" for (c, _l, _t) in base["ship_slots"])
    assert not any(c == "CTR-00016" for (c, _l, _t) in suspended["ship_slots"])
    assert suspended["exceptions_applied"][0]["dataset_value"] == "APPROVED"


def test_stale_exception_is_refused():
    # approved against a value the dataset no longer holds
    with pytest.raises(nm.PolicyError, match="stale"):
        nm.load_data(BASE, policy_with(exceptions=[exception(original_value="CONDITIONAL")]))


# =============================================================================
# Authority (database)
# =============================================================================
psycopg = pytest.importorskip("psycopg")
from capstone.db import authority  # noqa: E402
from capstone.db import masters as mr  # noqa: E402
from capstone.db import policy as pol  # noqa: E402
from capstone.db import publish as pb  # noqa: E402
from capstone.db.connection import connect  # noqa: E402
from capstone.db.migrate import migrate  # noqa: E402


@pytest.fixture(scope="module")
def setup_conn():
    try:
        c = connect()
    except (RuntimeError, psycopg.OperationalError) as e:
        pytest.skip(f"no database: {e}")
    migrate(c, log=lambda *a: None)
    yield c
    c.close()


@pytest.fixture()
def conn(setup_conn):
    with setup_conn.transaction(force_rollback=True):
        grant_test_roles(setup_conn, actors=["test:admin"], roles=["ADMIN"])
        yield setup_conn


def last_event(conn, actor):
    return conn.execute("SELECT action, outcome FROM governance.authority_event WHERE actor_id = %s"
                        " ORDER BY event_id DESC LIMIT 1", (actor,)).fetchone()


def contract(conn):
    return next(r for r in mr.current(conn, "BASE", "supply_contracts") if r["business_key"] == "CTR-00016")


def test_edit_without_a_role_is_denied_and_logged(conn):
    c = contract(conn)
    with pytest.raises(authority.NotAuthorised):
        mr.update(conn, c["record_version_id"], {**c["content"], "fixed_order_cost": 1.0}, "intruder", "try")
    assert last_event(conn, "intruder") == ("master.edit_commercial", "DENIED")
    assert contract(conn)["record_version_id"] == c["record_version_id"]       # nothing changed


def test_commercial_masters_need_the_commercial_owner(conn):
    authority.grant(conn, "editor", "DATA_EDITOR", "test:admin", "operational data")
    c = contract(conn)
    with pytest.raises(authority.NotAuthorised):
        mr.update(conn, c["record_version_id"], {**c["content"], "fixed_order_cost": 1.0}, "editor", "try")
    m = next(r for r in mr.current(conn, "BASE", "materials") if r["business_key"] == "MAT-0005")
    mr.update(conn, m["record_version_id"], {**m["content"], "material_name": "Renamed"}, "editor", "rename")
    authority.grant(conn, "editor", "COMMERCIAL_DATA_OWNER", "test:admin", "now owns contracts")
    mr.update(conn, c["record_version_id"], {**c["content"], "fixed_order_cost": 1.0}, "editor", "allowed now")


def test_publish_needs_publisher(conn):
    with pytest.raises(authority.NotAuthorised):
        pb.publish(conn, "BASE", "editor", "not allowed")
    assert last_event(conn, "editor") == ("dataset.publish", "DENIED")


def test_only_admin_grants_and_revoke_takes_effect(conn):
    with pytest.raises(authority.NotAuthorised):
        authority.grant(conn, "someone", "ADMIN", "someone", "self-promotion")
    authority.grant(conn, "planner", "PLANNER", "test:admin", "runs solves")
    assert "PLANNER" in authority.roles_of(conn, "planner")
    authority.revoke(conn, "planner", "PLANNER", "test:admin", "left the team")
    assert authority.roles_of(conn, "planner") == set()


def test_authority_log_is_append_only(conn):
    with pytest.raises(authority.NotAuthorised):
        authority.require(conn, "nobody", "solve.run", "BASE@v1")
    with pytest.raises(psycopg.errors.RaiseException):
        with conn.transaction():
            conn.execute("DELETE FROM governance.authority_event WHERE actor_id = 'nobody'")


# =============================================================================
# Policy versions and exceptions (database)
# =============================================================================
def test_policy_versions_are_immutable(conn):
    authority.grant(conn, "owner", "POLICY_OWNER", "test:admin", "owns policy")
    content = policy_with(name="TESTPOLICY")
    v1 = pol.create(conn, content, "owner", "first")
    v2 = pol.create(conn, policy_with(name="TESTPOLICY", **{"objective.stage_2_lock_relative": 0.01}), "owner",
                    "allow 1% cost slack for fewer activations")
    assert (v1, v2) == ("TESTPOLICY@v1", "TESTPOLICY@v2")
    assert pol.get(conn, v2)["parent_id"] == v1
    with pytest.raises(psycopg.errors.RaiseException):
        with conn.transaction():
            conn.execute("UPDATE governance.policy_configuration SET content = '{}' WHERE policy_configuration_id = %s",
                         (v1,))


def test_unauthorised_exception_is_rejected(conn):
    authority.grant(conn, "owner", "POLICY_OWNER", "test:admin", "owns policy")
    # the approver named in the exception doesn't hold EXCEPTION_APPROVER
    with pytest.raises(authority.NotAuthorised):
        pol.create(conn, policy_with(name="TESTPOLICY", exceptions=[exception(approved_by="colleague")]), "owner", "x")
    assert last_event(conn, "colleague") == ("policy.approve_exception", "DENIED")
    # nor may the author approve their own exception
    authority.grant(conn, "owner", "EXCEPTION_APPROVER", "test:admin", "also approves")
    with pytest.raises(authority.NotAuthorised, match="own exception"):
        pol.create(conn, policy_with(name="TESTPOLICY", exceptions=[exception(approved_by="owner")]), "owner", "x")
    # an independent approver with the role: accepted
    authority.grant(conn, "approver", "EXCEPTION_APPROVER", "test:admin", "risk owner")
    pid = pol.create(conn, policy_with(name="TESTPOLICY", exceptions=[exception()]), "owner", "quality hold")
    assert pol.get(conn, pid)["content"]["exceptions"][0]["approved_by"] == "approver"


def test_withdrawn_policy_cant_be_solved(conn):
    authority.grant(conn, "owner", "POLICY_OWNER", "test:admin", "owns policy")
    pid = pol.create(conn, policy_with(name="TESTPOLICY"), "owner", "first")
    pol.withdraw(conn, pid, "owner", "superseded")
    with pytest.raises(ValueError, match="withdrawn"):
        pol.for_solve(conn, pid)
    assert json.dumps(pol.get(conn, pid)["content"])        # content still readable


def test_exception_on_a_blank_field():
    # APR-00002 has no share cap in BASE (blank in the CSV = JSON null)
    p = policy_with(exceptions=[exception(business_key="APR-00002", field="maximum_approved_share",
                                          original_value=None, effective_value=0.5)])
    d = nm.load_data(BASE, p)
    assert d["exceptions_applied"][0]["dataset_value"] is None
