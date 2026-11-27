"""The JSON API, driven the way the JavaScript front end uses it: sign in, read, edit into
the draft, publish, queue a solve, trace the graph; plus the refusals (401, 403, 409, 415).
Everything runs inside one rolled-back transaction. Skipped without a database."""
import pytest

from capstone.tests.conftest import grant_test_roles

psycopg = pytest.importorskip("psycopg")
from fastapi.testclient import TestClient  # noqa: E402

from capstone.app import main  # noqa: E402
from capstone.db import masters as mr  # noqa: E402
from capstone.db import policy as pol  # noqa: E402
from capstone.db import users  # noqa: E402
from capstone.db.connection import connect  # noqa: E402
from capstone.jobs import runs, worker  # noqa: E402
from capstone.model import network_model as nm  # noqa: E402
from capstone.paths import REPO_ROOT  # noqa: E402

PASSWORD = "correct horse battery"
CONTRACT = "/api/datasets/BASE/masters/supply_contracts/records/CTR-00016"
COMMITTED_RUN = REPO_ROOT / "capstone" / "artifacts" / "RUN-BASE-v1-20261020T101404Z"


@pytest.fixture()
def conn():
    try:
        c = connect()
    except (RuntimeError, psycopg.OperationalError) as e:
        pytest.skip(f"no database: {e}")
    with c.transaction(force_rollback=True):
        grant_test_roles(c, actors=["a"])
        users.set_password(c, "a", PASSWORD, "test")
        users.set_password(c, "visitor", PASSWORD, "test")          # an account with no roles
        yield c
    c.close()


@pytest.fixture()
def client(conn):
    main.app.dependency_overrides[main.get_conn] = lambda: conn
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def sign_in(client, who="a"):
    r = client.post("/api/session", json={"actor_id": who, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()


def test_needs_sign_in(client):
    assert client.get("/api/datasets").status_code == 401
    r = client.post("/api/session", json={"actor_id": "a", "password": "nope"})
    assert r.status_code == 401 and "match an active account" in r.json()["detail"]


def test_session_reports_roles_and_signs_out(client):
    assert "PUBLISHER" in sign_in(client)["roles"]
    assert client.get("/api/session").json()["actor"] == "a"
    assert client.delete("/api/session").status_code == 204
    assert client.get("/api/session").status_code == 401


def test_changes_must_be_json(client):
    """CSRF defence: a cross-site form post (not JSON) is refused before anything happens."""
    sign_in(client)
    r = client.post("/api/datasets/BASE/versions", data={"purpose": "forged"})
    assert r.status_code == 415


def test_datasets_records_and_history(client):
    sign_in(client)
    assert any(d["lineage_id"] == "BASE" for d in client.get("/api/datasets").json())
    base = client.get("/api/datasets/BASE").json()
    counts = {m["name"]: m["current_records"] for m in base["masters"]}
    assert base["versions"] and len(counts) == 25 and counts["supply_contracts"] > 0
    listing = client.get("/api/datasets/BASE/masters/supply_contracts", params={"q": "CTR-0001"}).json()
    assert listing["total"] >= 1 and all("CTR-0001" in r["business_key"] for r in listing["records"])
    rec = client.get(CONTRACT).json()
    assert rec["current"]["business_key"] == "CTR-00016" and rec["history"]
    assert client.get("/api/datasets/BASE/masters/nope").status_code == 404


def test_records_carry_plain_names_and_search_by_name(client):
    """Lead review: screens show names, not IDs. A site is found by its name, and the IDs a
    contract refers to come back with their names."""
    sign_in(client)
    node = client.get("/api/datasets/BASE/masters/network_nodes", params={"limit": 1}).json()["records"][0]
    assert node["name"] == node["content"]["node_name"]
    found = client.get("/api/datasets/BASE/masters/network_nodes", params={"q": node["name"]}).json()
    assert node["business_key"] in [r["business_key"] for r in found["records"]]
    rec = client.get(CONTRACT).json()
    assert rec["name"].startswith("contract for ")
    ids = [v for v in rec["current"]["content"].values() if isinstance(v, str) and v in rec["names"]]
    assert ids, "the contract's references should be named"
    assert all("names" in p for p in client.get("/api/policies").json())


def test_start_a_new_dataset_from_a_package(client, conn):
    """CAP-F-030: a user starts their own dataset from a supplied package, in the app. It is
    independent of BASE, its name can't be reused, and it needs the IMPORTER role."""
    sign_in(client, "visitor")
    body = {"lineage_id": "TEST-NEW", "package_id": "BASE", "reason": "my own data reality"}
    assert client.post("/api/datasets", json=body).status_code == 403
    sign_in(client)
    assert "BASE" in [p["package_id"] for p in client.get("/api/packages").json()]
    r = client.post("/api/datasets", json=body)
    assert r.status_code == 201, r.text
    new = client.get("/api/datasets/TEST-NEW").json()
    assert new["versions"] == [] and sum(m["current_records"] for m in new["masters"]) > 0
    rec = client.get("/api/datasets/TEST-NEW/masters/supply_contracts/records/CTR-00016").json()
    assert "my own data reality" in rec["current"]["change_reason"]
    assert client.post("/api/datasets", json=body).status_code == 409
    assert client.post("/api/datasets", json={**body, "lineage_id": "bad name"}).status_code == 422
    assert client.post("/api/datasets", json={**body, "lineage_id": "TEST-X", "package_id": "NOPE"}).status_code == 404


def test_edit_draft_publish(client, conn):
    sign_in(client)
    current = client.get(CONTRACT).json()["current"]
    r = client.post(f"{CONTRACT}/versions", json={
        "expected_version_id": str(current["record_version_id"]),
        "content": {**current["content"], "minimum_order_quantity": 400.0}, "reason": "supplier raised MOQ"})
    assert r.status_code == 201, r.text
    assert r.json()["content"]["minimum_order_quantity"] == 400.0
    draft = client.get("/api/datasets/BASE").json()["draft"]
    assert any(c["field_name"] == "minimum_order_quantity" for c in draft["changes"])
    assert all(c["record_name"].startswith("contract for ") for c in draft["changes"] if c["business_key"] == "CTR-00016")

    # the same edit again, from the version the user had open, is stale
    r = client.post(f"{CONTRACT}/versions", json={
        "expected_version_id": str(current["record_version_id"]), "content": current["content"], "reason": "again"})
    assert r.status_code == 409 and "Reload" in r.json()["detail"]

    r = client.post("/api/datasets/BASE/versions", json={"purpose": "MOQ change"})
    assert r.status_code == 201 and r.json()["dataset_version_id"].startswith("BASE@v")
    assert client.get("/api/datasets/BASE").json()["draft"]["changes"] == []


def test_edit_without_the_role_is_refused(client, conn):
    sign_in(client, "visitor")
    current = client.get(CONTRACT).json()["current"]
    r = client.post(f"{CONTRACT}/versions", json={
        "expected_version_id": str(current["record_version_id"]), "content": current["content"], "reason": "try"})
    assert r.status_code == 403 and "COMMERCIAL_DATA_OWNER" in r.json()["detail"]


def test_queue_and_cancel_a_solve(client, conn):
    sign_in(client)
    version = client.post("/api/datasets/BASE/versions", json={"purpose": "api test"}).json()["dataset_version_id"]
    policy = pol.create(conn, {**nm.default_policy(), "name": "APITEST"}, "a", "api test")
    options = client.get("/api/runs").json()["can_solve"]
    assert version in options["dataset_versions"] and policy in options["policies"]
    r = client.post("/api/runs", json={"version_id": version, "policy_id": policy, "purpose": "from the API"})
    assert r.status_code == 202 and r.json()["state"] == "QUEUED"
    run_id = r.json()["run_id"]
    detail = client.get(f"/api/runs/{run_id}").json()
    assert detail["run"]["label"] == "QUEUED" and detail["events"][0]["to_state"] == "QUEUED"
    assert client.post(f"/api/runs/{run_id}/cancel", json={"reason": "not needed"}).json()["state"] == "CANCELLED"
    assert client.get("/api/runs/RUN-NOPE").status_code == 404


def solved(conn, version, policy):
    """A SUCCEEDED run of version + policy whose evidence is the committed BASE run."""
    run_id = runs.submit(conn, version, policy, "a", "comparison test")
    worker.process(conn, runs.claim(conn, "w", run_id), heartbeat=False, runner=lambda job, log: {
        "run_dir": COMMITTED_RUN, "status": "best_found", "method_classification": "HEURISTIC",
        "stage_1_status": "optimal", "stage_1_shortage": 0.0, "stage_2_value_cost": 4416877.52,
        "validation_pass": True, "benchmark_pass": True, "failures": [], "schema_errors": {}})
    return run_id


@pytest.mark.skipif(not COMMITTED_RUN.exists(), reason="committed BASE@v1 run not present")
def test_compare_two_policies_and_the_benchmark(client, conn):
    sign_in(client)
    version = client.post("/api/datasets/BASE/versions", json={"purpose": "api test"}).json()["dataset_version_id"]
    a = solved(conn, version, pol.create(conn, {**nm.default_policy(), "name": "CMPA"}, "a", "test"))
    b = solved(conn, version, pol.create(conn, {**nm.default_policy(), "name": "CMPB"}, "a", "test"))
    r = client.get("/api/comparisons", params={"base": a, "compare": b})
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["kind"] == "configuration" and c["effect"] == "policy effect"
    assert {m["metric_name"] for m in c["metrics"]} >= {"service_rate", "stage_2_value_cost_eur"}
    assert all(m["business_interpretation"].startswith("No change") for m in c["metrics"])
    # lanes say where they go, not just their ID (lead review)
    assert all("→" not in lane["origin"] and "(NODE-" in lane["origin"] and "(NODE-" in lane["destination"]
               for lane in c["lanes"])

    # the run screen explains the three stages, from the run's own metadata
    stages = client.get(f"/api/runs/{a}").json()["solve"]["stages"]
    assert [st["key"] for st in stages] == ["WEIGHTED_SHORTAGE", "REALISED_COST_PROXY", "SURPLUS_AND_ACTIVATION_TIEBREAK"]

    # one planning week of the run's flows, with every lane's weekly detail
    g = client.get("/api/graph", params={"run": a, "period": "P02"}).json()
    assert g["period"] == "P02" and len(g["view"]["periods"]) == 12
    assert all(len(lane["weeks"]) == 12 for arc in g["view"]["arcs"] for lane in arc["lanes"])

    same = client.get("/api/comparisons", params={"base": a, "compare": a})
    assert same.status_code == 400 and "differ in the dataset or in the policy" in same.json()["detail"]
    assert client.get("/api/comparisons", params={"base": a, "compare": "RUN-NOPE"}).status_code == 404

    bench = client.get(f"/api/runs/{a}/benchmark").json()
    assert bench["reproduction_pass"] and bench["benchmark_id"] == "CAP-001-BASE-REFERENCE-001"
    assert {r["grain"] for r in bench["rows"]} == {"service", "objective", "plan", "cost"}


def test_graph_trace(client):
    sign_in(client)
    g = client.get("/api/graph", params={"q": "Dortmund", "material": "MAT-0029"}).json()
    assert g["found"] == {"kind": "node", "id": "NODE-0036"}
    assert len(g["view"]["nodes"]) == len(g["node_names"]) and g["view"]["upstream"]
    assert g["facts"]["plant"]["plant_name"] == "Dortmund"
    assert client.get("/api/graph", params={"source": "NOPE@v1"}).status_code == 404


def test_docs_list_only_the_api(client):
    paths = client.get("/api/openapi.json").json()["paths"]
    assert paths and all(p.startswith("/api/") for p in paths)


def test_react_shortage_tolerance_matches_the_validator():
    """The React app shows a weighted shortage within the validator's quantity tolerance as 0,
    like the server pages; the constant in format.ts must not drift from validate_run.TOL."""
    import re
    from capstone.validation.validate_run import TOL
    source = (REPO_ROOT / "frontend" / "src" / "format.ts").read_text()
    assert float(re.search(r"QUANTITY_TOL = ([0-9.e-]+)", source).group(1)) == TOL["quantity"][0]


@pytest.mark.skipif(not COMMITTED_RUN.exists(), reason="committed BASE@v1 run not present")
def test_decision_summary_links_versions_tradeoff_authority_and_limits(client, conn):
    sign_in(client)
    version = client.post("/api/datasets/BASE/versions", json={"purpose": "decision test"}).json()["dataset_version_id"]
    a = solved(conn, version, pol.create(conn, {**nm.default_policy(), "name": "DECA"}, "a", "test"))
    b = solved(conn, version, pol.create(conn, {**nm.default_policy(), "name": "DECB"}, "a", "test"))
    s = client.get(f"/api/runs/{b}/decision", params={"baseline": a}).json()
    assert s["versions"]["dataset"]["dataset_version_id"] == version
    assert s["comparison"]["kind"] == "configuration" and s["comparison"]["base"]["run_id"] == a
    assert s["recommendation"]["verdict"] in ("ACT", "ACT WITH CAUTION", "DO NOT ACT")
    assert isinstance(s["recommendation"]["why"], list)
    assert {x["role"] for x in s["authority"]["needed"]} >= {"POLICY_OWNER", "PLANNER"}
    assert s["limitations"] and s["validation"]["validation_pass"] is True
    assert s["markdown"].startswith("# Decision summary") and "## Limitations" in s["markdown"]
    assert a in [x["run_id"] for x in s["baselines"]]

    alone = client.get(f"/api/runs/{b}/decision", params={"baseline": "none"}).json()
    assert alone["comparison"] is None
    assert client.get("/api/runs/RUN-NOPE/decision").status_code == 404


@pytest.mark.skipif(not COMMITTED_RUN.exists(), reason="committed BASE@v1 run not present")
def test_results_plan_constraints_and_trace(client, conn):
    sign_in(client)
    version = client.post("/api/datasets/BASE/versions", json={"purpose": "results test"}).json()["dataset_version_id"]
    run = solved(conn, version, pol.create(conn, {**nm.default_policy(), "name": "RESA"}, "a", "test"))
    plan = client.get(f"/api/runs/{run}/results/plan").json()
    assert len(plan["weekly"]) == 12 and plan["shipments"] and plan["inventory"]
    cons = client.get(f"/api/runs/{run}/results/constraints").json()
    assert cons["families"] and all(b["week"] for b in cons["bottlenecks"])
    starts = client.get(f"/api/runs/{run}/results/trace").json()
    s = starts["served"][0]
    tr = client.get(f"/api/runs/{run}/results/trace", params={k: s[k] for k in ("node", "material", "period")}).json()
    assert tr["parts"] and abs(tr["residual_eur"]) < 1e-3 and tr["lineage"]
    assert client.get(f"/api/runs/{run}/results/trace", params={"node": "NODE-9999", "material": "X", "period": "P01"}).status_code == 404
