"""Results screens (CAP-F-021..F-023) on the committed BASE run: the weekly plan agrees with
the run's files, constraints are named and graded, and every pool's value traces back exactly
to its parts. No database needed."""
import pandas as pd
import pytest

from capstone.analysis.results import RunResults
from capstone.paths import REPO_ROOT

RUN = REPO_ROOT / "capstone" / "artifacts" / "RUN-BASE-v1-20261020T101404Z"
pytestmark = pytest.mark.skipif(not (RUN / "solution" / "cost_lineage.csv").exists(), reason="committed BASE run not present")


@pytest.fixture(scope="module")
def r():
    return RunResults(RUN)


def test_weekly_plan_adds_up_to_the_run_files(r):
    p = r.plan()
    assert [w["period"] for w in p["weekly"]] == r.periods and len(r.periods) == 12
    service = pd.read_csv(RUN / "solution" / "demand_service.csv")
    assert sum(w["demand"] for w in p["weekly"]) == pytest.approx(service["demand_quantity"].sum(), abs=0.1)
    assert sum(s["quantity"] for s in p["shipments"]) == pytest.approx(sum(w["shipped"] for w in p["weekly"]), abs=0.1)
    # shipments and orders name their sites, not just IDs
    assert all("(NODE-" in s["from"] and "(NODE-" in s["to"] for s in p["shipments"])
    assert len(p["service"]) == len(service)


def test_constraints_are_named_and_graded(r):
    c = r.constraints()
    assert {f["family"] for f in c["families"]} >= {"LANE_CAPACITY", "APPROVAL_SHARE", "SAFETY_STOCK_SOFT"}
    assert all(b["use"] >= c["near"] for b in c["bottlenecks"])
    assert all(b["week"] for b in c["bottlenecks"])            # horizon-wide caps say so, never blank
    lane = next(f for f in c["busiest"] if f["family"] == "LANE_CAPACITY")
    assert "→" in lane["label"]
    assert c["demand_at_risk"] == [] and "MILP" in c["duals"]


def test_every_pool_traces_back_exactly(r):
    for (n, m, t), row in r.pools.iterrows():
        if row.pool_value_eur > 1e-6:
            tr = r.trace(n, m, t)
            assert abs(tr["residual_eur"]) < 1e-3, (n, m, t, tr["residual_eur"])


def test_trace_steps_back_to_an_external_source(r):
    """Following the largest part from a served demand ends at opening book value or a purchase."""
    start = r.trace_starts()["served"][0]
    node, material, period = start["node"], start["material"], start["period"]
    for _ in range(200):
        tr = r.trace(node, material, period)
        biggest = max(tr["parts"], key=lambda x: x["value"])
        if biggest["kind"] in ("OPENING_BOOK", "PURCHASE"):
            return
        link = biggest["link"] or max(biggest["inputs"], key=lambda x: x["value"])["link"]
        node, material, period = link["node"], link["material"], link["period"]
    pytest.fail("trace never reached an external source")


def test_unknown_pool_is_refused(r):
    with pytest.raises(KeyError):
        r.trace("NODE-9999", "MAT-0001", "P01")
