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
from capstone.model import network_model as nm  # noqa: E402

PASSWORD = "correct horse battery"
CONTRACT = "/api/datasets/BASE/masters/supply_contracts/records/CTR-00016"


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
