"""Tier 4 -> Tier 3 of the miniature fixture as a Pyomo model.

Decides how much to ship on each boundary lane so every Tier 3 node receives
the input it needs, at the lowest landed cost. Then checks the receipt values
against the hand-built spreadsheet (258, 174, 182, 72, 172, 169).
"""
from pathlib import Path

import pandas as pd
import pyomo.environ as pyo

DATA = Path(__file__).parent / "data" / "miniature_fixture" / "inputs"
PERIOD = "P01"


def load(table):
    return pd.read_csv(DATA / f"{table}.csv")


# ---------------------------------------------------------------------------
# Step 1: load the tables we need
# ---------------------------------------------------------------------------
def load_arcs():
    nodes = load("network_nodes").set_index("node_id")
    materials = load("materials").set_index("material_id")
    incoterms = load("incoterm_rules").set_index("incoterm_code")
    approvals = load("material_flow_approvals")
    contracts = load("supply_contracts")
    lanes = load("shipping_lanes")
    prices = load("external_source_prices")
    duties = load("import_duty_rates")

    # ---------------------------------------------------------------------------
    # Step 2: join them into one row per lane (the same joins as your spreadsheet)
    # ---------------------------------------------------------------------------
    arcs = (
        lanes[["lane_id", "origin_node_id", "destination_node_id", "weekly_capacity",
            "variable_freight_cost_per_unit", "fixed_shipment_cost",
            "insurance_rate_pct_of_goods"]]
        # lane -> approval: same seller and buyer node pair
        .merge(approvals[["approval_id", "seller_node_id", "buyer_node_id",
                        "material_id", "maximum_approved_share"]],
            left_on=["origin_node_id", "destination_node_id"],
            right_on=["seller_node_id", "buyer_node_id"])
        # approval -> contract
        .merge(contracts[["contract_id", "approval_id", "incoterm_code",
                        "minimum_order_quantity", "order_multiple", "fixed_order_cost"]],
            on="approval_id")
    )

    # keep only lanes that start at a boundary (external-price) node
    arcs = arcs[arcs["origin_node_id"].map(nodes["external_boundary_flag"]).astype(bool)]

    # contract -> external price in this period
    p = prices[prices["period_id"] == PERIOD][["contract_id", "material_id", "unit_price"]]
    arcs = arcs.merge(p, on=["contract_id", "material_id"])

    # who pays what, from the Incoterm
    arcs["pays_freight"] = arcs["incoterm_code"].map(incoterms["buyer_pays_main_carriage"]).astype(bool)
    arcs["pays_insurance"] = arcs["incoterm_code"].map(incoterms["buyer_pays_insurance"]).astype(bool)
    arcs["pays_duty"] = arcs["incoterm_code"].map(incoterms["buyer_pays_import_duty"]).astype(bool)

    # duty rate: origin country + destination country + material family
    arcs["origin_country"] = arcs["origin_node_id"].map(nodes["country_code"])
    arcs["dest_country"] = arcs["destination_node_id"].map(nodes["country_code"])
    arcs["family"] = arcs["material_id"].map(materials["material_family"])
    arcs = arcs.merge(
        duties[["origin_country_code", "destination_country_code", "material_family", "duty_rate"]],
        left_on=["origin_country", "dest_country", "family"],
        right_on=["origin_country_code", "destination_country_code", "material_family"],
        how="left",
    )
    arcs["duty_rate"] = arcs["duty_rate"].fillna(0.0)

    arcs = arcs.set_index("lane_id").sort_index()
    return arcs


# How much each Tier 3 pool must receive: what its recipe consumes, minus
# opening stock (taken from your step 4 tab). Hard-coded for this first step;
# the full model will derive it from plant demand.
NEED = {
    ("NODE-0004", "MAT-0001"): 60,
    ("NODE-0005", "MAT-0001"): 40,
    ("NODE-0006", "MAT-0002"): 130,   # 150 wafers needed, 20 already in stock
    ("NODE-0007", "MAT-0002"): 40,
    ("NODE-0008", "MAT-0002"): 30,
}

EXPECTED = {"LANE-00001": 258, "LANE-00002": 174, "LANE-00003": 182,
            "LANE-00004": 72, "LANE-00005": 172, "LANE-00006": 169}

# ---------------------------------------------------------------------------
# Step 3: the model
# ---------------------------------------------------------------------------
def build_model(arcs, need):
    m = pyo.ConcreteModel("Fixture Tier 4 to Tier 3")
    m.LANES = pyo.Set(initialize=arcs.index.tolist())
    m.POOLS = pyo.Set(initialize=list(need), dimen=2)


    # Decision variables. We choose a whole number of lots, so quantity is always
    # a multiple of order_multiple. Bounds come from lane capacity.
    m.lots = pyo.Var(
        m.LANES, domain=pyo.NonNegativeIntegers,
        bounds=lambda m, l: (0, int(arcs.loc[l, "weekly_capacity"] // arcs.loc[l, "order_multiple"])),
    )
    m.use = pyo.Var(m.LANES, domain=pyo.Binary)   # 1 if we order on this lane at all


    @m.Expression(m.LANES)
    def qty(m, l):
        return arcs.loc[l, "order_multiple"] * m.lots[l]


    # Either ship nothing, or at least the minimum order quantity
    @m.Constraint(m.LANES)
    def min_order(m, l):
        return m.qty[l] >= arcs.loc[l, "minimum_order_quantity"] * m.use[l]


    @m.Constraint(m.LANES)
    def lane_capacity(m, l):
        return m.qty[l] <= arcs.loc[l, "weekly_capacity"] * m.use[l]


    # Total received into each Tier 3 pool
    @m.Expression(m.POOLS)
    def received(m, node, mat):
        return sum(m.qty[l] for l in m.LANES
                if arcs.loc[l, "destination_node_id"] == node and arcs.loc[l, "material_id"] == mat)


    # Every pool gets at least what it needs
    @m.Constraint(m.POOLS)
    def meet_need(m, node, mat):
        return m.received[node, mat] >= need[node, mat]


    # An approval may cap its share of what the buyer receives (APR-00005: 60%)
    @m.Constraint(m.LANES)
    def max_share(m, l):
        share = arcs.loc[l, "maximum_approved_share"]
        if pd.isna(share):
            return pyo.Constraint.Skip
        pool = (arcs.loc[l, "destination_node_id"], arcs.loc[l, "material_id"])
        return m.qty[l] <= share * m.received[pool]


    # Receipt value per lane: goods + the costs the buyer pays (Rule 2)
    @m.Expression(m.LANES)
    def goods(m, l):
        return arcs.loc[l, "unit_price"] * m.qty[l]


    @m.Expression(m.LANES)
    def receipt_value(m, l):
        a = arcs.loc[l]
        freight = a.pays_freight * a.variable_freight_cost_per_unit * m.qty[l]
        insurance = a.pays_insurance * a.insurance_rate_pct_of_goods * m.goods[l]
        duty = a.pays_duty * a.duty_rate * m.goods[l]
        fixed_shipment = a.pays_freight * a.fixed_shipment_cost * m.use[l]
        fixed_order = a.fixed_order_cost * m.use[l]
        return m.goods[l] + freight + insurance + duty + fixed_shipment + fixed_order


    @m.Objective(sense=pyo.minimize)
    def landed_cost(m):
        return sum(m.receipt_value[l] for l in m.LANES)
    return m


# ---------------------------------------------------------------------------
# Step 4: solve and check against the spreadsheet
# ---------------------------------------------------------------------------
def solve(m):
    result = pyo.SolverFactory("appsi_highs").solve(m, load_solutions=False)
    status = result.solver.termination_condition
    if status == pyo.TerminationCondition.optimal:
        m.solutions.load_from(result)
    return status


if __name__ == "__main__":
    arcs = load_arcs()
    m = build_model(arcs, NEED)
    status = solve(m)
    print(f"Solver status: {status}")
    if status != pyo.TerminationCondition.optimal:
        raise SystemExit("No optimal solution - check the data and constraints")

    print(f"\n{'lane':<11} {'route':<22} {'qty':>5} {'receipt':>9} {'expected':>9}  ok")
    for l in m.LANES:
        route = f"{arcs.loc[l, 'origin_node_id']} -> {arcs.loc[l, 'destination_node_id']}"
        rv = pyo.value(m.receipt_value[l])
        ok = abs(rv - EXPECTED[l]) <= 1e-3
        print(f"{l:<11} {route:<22} {pyo.value(m.qty[l]):>5.0f} {rv:>9.2f} {EXPECTED[l]:>9.2f}  {'✓' if ok else '✗'}")

    print(f"\nTotal landed cost: {pyo.value(m.landed_cost):.2f}  (expected 1027.00)")
