"""The web application, driven like a browser (CAP-N-001, Day 14 milestone: a solve
launched from the app against a published dataset). Everything runs inside one
rolled-back transaction. Skipped without a database."""
import re

import pytest

from capstone.tests.conftest import grant_test_roles

psycopg = pytest.importorskip("psycopg")
from fastapi.testclient import TestClient  # noqa: E402

from capstone.app import main  # noqa: E402
from capstone.db import masters as mr  # noqa: E402
from capstone.db import policy as pol  # noqa: E402
from capstone.db import publish as pb  # noqa: E402
from capstone.db import users  # noqa: E402
from capstone.db.connection import connect  # noqa: E402
from capstone.model import network_model as nm  # noqa: E402

PASSWORD = "correct horse battery"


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


def login(client, who="a"):
    r = client.post("/login", data={"actor_id": who, "password": PASSWORD, "next": "/"}, follow_redirects=False)
    assert r.status_code == 303, r.text


def test_pages_need_login(client):
    r = client.get("/datasets", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_wrong_password_is_refused(client):
    r = client.post("/login", data={"actor_id": "a", "password": "nope", "next": "/"})
    assert r.status_code == 401 and "match an active account" in r.text


def test_datasets_and_record_history(client):
    login(client)
    assert "BASE" in client.get("/datasets").text
    page = client.get("/datasets/BASE/supply_contracts/CTR-00016").text
    assert "Save new version" in page and "imported from source package BASE" in page


def test_supply_graph_locates_and_traces(client):
    login(client)
    page = client.get("/graph", params={"q": "Dortmund", "material": "MAT-0029"}).text
    assert "NODE-0036 · Dortmund" in page and "Upstream (" in page and "where it comes from" in page
    assert "Nothing called" in client.get("/graph", params={"q": "no such site"}).text


def test_edit_becomes_draft_then_publish(client, conn):
    login(client)
    v = next(r for r in mr.current(conn, "BASE", "supply_contracts") if r["business_key"] == "CTR-00016")
    form = {f"f_{k}": pb._cell(val) for k, val in v["content"].items()}
    form.update({"f_minimum_order_quantity": "400.0", "expected_version_id": str(v["record_version_id"]),
                 "reason": "supplier raised MOQ", "effective_from": ""})
    r = client.post("/datasets/BASE/supply_contracts/CTR-00016/edit", data=form)
    assert "Saved as a new version" in r.text
    lineage = client.get("/datasets/BASE").text
    assert "supplier raised MOQ" in lineage and "Minimum order quantity" in lineage
    r = client.post("/datasets/BASE/publish", data={"purpose": "MOQ change"})
    published = re.search(r"Published (BASE@v\d+)", r.text).group(1)
    assert "No unpublished changes" in r.text and published in r.text


def test_stale_edit_is_explained(client, conn):
    login(client)
    v = next(r for r in mr.current(conn, "BASE", "supply_contracts") if r["business_key"] == "CTR-00016")
    form = {f"f_{k}": pb._cell(val) for k, val in v["content"].items()}
    form.update({"expected_version_id": str(v["record_version_id"]), "reason": "first", "effective_from": ""})
    client.post("/datasets/BASE/supply_contracts/CTR-00016/edit", data=form)
    r = client.post("/datasets/BASE/supply_contracts/CTR-00016/edit", data={**form, "reason": "second, stale"})
    assert "Someone changed this record" in r.text


def test_edit_without_authority_is_refused(client, conn):
    login(client, "visitor")
    v = next(r for r in mr.current(conn, "BASE", "supply_contracts") if r["business_key"] == "CTR-00016")
    form = {f"f_{k}": pb._cell(val) for k, val in v["content"].items()}
    form.update({"expected_version_id": str(v["record_version_id"]), "reason": "try", "effective_from": ""})
    r = client.post("/datasets/BASE/supply_contracts/CTR-00016/edit", data=form)
    assert "Not allowed" in r.text and "COMMERCIAL_DATA_OWNER" in r.text


def test_solve_launched_from_the_app(client, conn):
    """Day 14 milestone: pick a published dataset version and policy, queue the solve."""
    version = pb.publish(conn, "BASE", "a", "app test")
    policy = pol.create(conn, {**nm.default_policy(), "name": "APPTEST"}, "a", "app test")
    login(client)
    page = client.get("/runs").text
    assert version in page and policy in page
    r = client.post("/runs", data={"version_id": version, "policy_id": policy, "purpose": "launched from the app"})
    run_id = re.search(r"Queued (RUN-\S+)\.", r.text).group(1)
    assert "QUEUED" in client.get("/runs/table").text
    detail = client.get(f"/runs/{run_id}").text
    assert version in detail and "launched from the app" in detail


def test_every_page_has_the_same_main_menu(client):
    """Lead review: every tab is reachable from every page. Server pages and React screens share
    frontend/src/nav.json; React screens are linked under /app, never the old server versions."""
    import json
    import re
    from capstone.paths import REPO_ROOT
    items = json.loads((REPO_ROOT / "frontend" / "src" / "nav.json").read_text())["items"]
    assert {"Start here", "Datasets", "Incoterms", "Policies", "Supply graph", "Solve runs", "Compare", "Decision summary",
            "Glossary"} == {i["label"] for i in items}
    login(client)
    for url in ["/", "/datasets", "/datasets/BASE", "/datasets/BASE/materials", "/policies"]:
        menu = re.search(r'<nav aria-label="Main">(.*?)</nav>', client.get(url).text, re.S).group(1)
        links = re.findall(r'<a href="([^"]+)"[^>]*>([^<]+)</a>', menu)
        assert [label for _, label in links] == [i["label"] for i in items], url
        for (href, _), item in zip(links, items):
            assert href == (item["href"] if item.get("server") else "/app" + item["href"]), (url, href)
    app_src = (REPO_ROOT / "frontend" / "src" / "App.tsx").read_text()
    assert "nav.json" in app_src and "nav.items.map" in app_src
