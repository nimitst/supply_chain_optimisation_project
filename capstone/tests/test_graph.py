"""Supply graph (CAP-F-011..F-013) on the supplied BASE files: locate, trace, facts, solved
flows and draft changes. No database needed."""
from pathlib import Path

import pandas as pd
import pytest

from capstone.app.graph import SupplyGraph
from capstone.paths import REPO_ROOT

BASE = REPO_ROOT / "data" / "datasets" / "BASE" / "data"
RUN = REPO_ROOT / "capstone" / "artifacts" / "RUN-BASE-v1-20261020T101404Z"
DORTMUND, MOTOR_CONTROLLER = "NODE-0036", "MAT-0029"


class Csv:
    def read(self, table):
        return pd.read_csv(BASE / f"{table}.csv")


@pytest.fixture(scope="module")
def g():
    return SupplyGraph(Csv())


def test_every_site_is_laid_out_in_its_tier_column(g):
    coords, _ = g.layout()
    assert set(coords) == set(g.nodes)
    x_of_tier = {}
    for n, (x, _y) in coords.items():
        x_of_tier.setdefault(g.nodes[n]["node_tier"], set()).add(x)
    assert all(len(xs) == 1 for xs in x_of_tier.values())
    assert sorted(x_of_tier, key=lambda t: x_of_tier[t].pop()) == ["TIER_4", "TIER_3", "TIER_2", "TIER_1", "PLANT"]


def test_locate_by_id_name_or_search_label(g):
    assert g.resolve("dortmund") == ("node", DORTMUND)
    assert g.resolve(f"{DORTMUND} Dortmund (Plants)") == ("node", DORTMUND)
    assert g.resolve("SUP-0003") == ("supplier", "SUP-0003")
    assert g.resolve(MOTOR_CONTROLLER) == ("material", MOTOR_CONTROLLER)
    assert g.resolve("no such thing") is None


def test_material_trace_follows_recipes_back_to_tier_4(g):
    up, up_arcs, _down, _ = g.trace({DORTMUND}, MOTOR_CONTROLLER)
    assert {g.nodes[n]["node_tier"] for n in up} == {"TIER_1", "TIER_2", "TIER_3", "TIER_4"}
    # every arc on the trace ends at the plant or at a site already on the trace
    assert all(b in up | {DORTMUND} and s in up for s, b in up_arcs)
    # following one material is narrower than following every connection
    assert up < g.trace({DORTMUND})[0]


def test_tier_4_site_reaches_a_plant_downstream(g):
    site = next(n for n, r in g.nodes.items() if r["node_tier"] == "TIER_4" and g.flows_out[n])
    _up, _, down, _ = g.trace({site})
    assert any(g.nodes[n]["node_tier"] == "PLANT" for n in down)


def test_plant_facts_include_its_demand(g):
    facts = g.node_facts(DORTMUND)
    assert facts["plant"]["plant_name"] == "Dortmund"
    assert MOTOR_CONTROLLER in {m for m, _name, _qty in facts["demand"]}
    assert facts["buys"] and not facts["sells"]


@pytest.mark.skipif(not (RUN / "solution" / "shipments.csv").exists(), reason="committed BASE run not present")
def test_solved_flows_are_summed_per_arc(g):
    flows = g.flows(RUN)
    shipped = pd.read_csv(RUN / "solution" / "shipments.csv")
    assert sum(f["quantity"] for f in flows.values()) == pytest.approx(shipped.loc[shipped.quantity > 0, "quantity"].sum())
    assert set(flows) <= set(g.arcs)
    assert g.flows(Path("/nonexistent")) is None


def test_draft_changes_map_to_sites_and_arcs(g):
    lane = next(iter(g.lanes.values()))
    contract, approval = next(iter(g.contracts.items()))
    nodes, arcs = g.affected([
        {"business_key": lane["lane_id"], "field_name": "weekly_capacity", "old_value": "10", "new_value": "5"},
        {"business_key": contract, "field_name": "minimum_order_quantity", "old_value": "1", "new_value": "2"},
    ])
    a = g.approvals[approval]
    assert (lane["origin_node_id"], lane["destination_node_id"]) in arcs
    assert (a["seller_node_id"], a["buyer_node_id"]) in arcs
    assert {lane["origin_node_id"], a["buyer_node_id"]} <= nodes


SCN_02 = REPO_ROOT / "data" / "datasets" / "SCN-02" / "data"


def test_lane_label_says_where_it_goes(g):
    lane = g.lanes["LANE-00007"]
    label = g.lane_label("LANE-00007")
    assert g.nodes[lane["origin_node_id"]]["node_name"] in label
    assert g.nodes[lane["destination_node_id"]]["node_name"] in label
    assert label.index(lane["origin_node_id"]) < label.index("→") < label.index(lane["destination_node_id"])


def test_lane_weeks_apply_the_disruption_impacts():
    class Scn:
        def read(self, table):
            return pd.read_csv(SCN_02 / f"{table}.csv")
    scn = SupplyGraph(Scn())
    hit = next(r for r in scn.impacts.rows if r["type"] == "LANE")
    weeks = {w["period"]: w for w in scn.lane_weeks(hit["target"])}
    assert len(weeks) == 12
    assert all(weeks[t]["disrupted"] for t in hit["periods"])
    assert not any(w["disrupted"] for t, w in weeks.items() if t not in hit["periods"])
    assert scn.lane_impacts[hit["target"]]


def test_base_lanes_are_never_disrupted(g):
    assert not any(w["disrupted"] for lane in g.lanes for w in g.lane_weeks(lane))


@pytest.mark.skipif(not (RUN / "solution" / "shipments.csv").exists(), reason="committed BASE run not present")
def test_one_week_shows_only_what_is_dispatched_that_week(g):
    shipped = pd.read_csv(RUN / "solution" / "shipments.csv")
    shipped = shipped[shipped.quantity > 0]
    week = shipped["dispatch_period_id"].iloc[0]
    flows = g.flows(RUN, week)
    assert sum(f["quantity"] for f in flows.values()) == pytest.approx(
        shipped.loc[shipped.dispatch_period_id == week, "quantity"].sum())
    # every week stays in the lane detail, so its weekly pattern can be shown
    assert sum(q for f in flows.values() for lane in f["lanes"].values() for q in lane.values()) == pytest.approx(
        shipped["quantity"].sum())
    view = g.view(flows=flows, period=week)
    assert view["period"] == week and len(view["periods"]) == 12
    arc = next(a for a in view["arcs"] if a["quantity"])
    assert sum(w["shipped"] for ln in arc["lanes"] for w in ln["weeks"] if w["period"] == week) == pytest.approx(arc["quantity"])
