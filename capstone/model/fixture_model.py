"""Full miniature fixture, quantities only (layer 1).

Chooses sourcing, shipments, production, stock and service for every node,
material and period, then checks the plan against the hand-built spreadsheet.
Values and unit costs come later (layer 2).
"""
import math

import pandas as pd
import pyomo.environ as pyo

from capstone.paths import FIXTURE_INPUTS

DATA = FIXTURE_INPUTS

# Quantities from the hand-built spreadsheet
EXPECTED_SHIP = {"LANE-00001": 60, "LANE-00002": 40, "LANE-00003": 80, "LANE-00004": 30,
                 "LANE-00005": 50, "LANE-00006": 50, "LANE-00007": 60, "LANE-00008": 40,
                 "LANE-00009": 120, "LANE-00010": 40, "LANE-00011": 30, "LANE-00012": 35,
                 "LANE-00013": 25, "LANE-00014": 15, "LANE-00015": 20}
EXPECTED_OUTPUT = {"RCP-00001": 60, "RCP-00002": 40, "RCP-00003": 120, "RCP-00004": 40,
                   "RCP-00005": 30, "RCP-00006": 60, "RCP-00007": 35}


def load(table):
    return pd.read_csv(DATA / f"{table}.csv")


def in_window(period, start, end):
    # Period IDs are P01..P12, so text comparison gives the right order
    return start <= period <= end


def load_data():
    """Read the fixture tables into plain Python dicts the model can use."""
    d = {}

    cal = load("planning_calendar").sort_values("period_number")
    d["periods"] = cal["period_id"].tolist()

    nodes = load("network_nodes").set_index("node_id")
    incoterms = load("incoterm_rules").set_index("incoterm_code")

    # One row per lane with its approval and contract (lane -> approval by node pair)
    arcs = (
        load("shipping_lanes")[["lane_id", "origin_node_id", "destination_node_id",
                                "weekly_capacity", "base_transit_days",
                                "variable_freight_cost_per_unit", "fixed_shipment_cost",
                                "insurance_rate_pct_of_goods"]]
        .merge(load("material_flow_approvals")[["approval_id", "seller_node_id", "buyer_node_id",
                                                "material_id", "approval_status",
                                                "valid_from_period", "valid_to_period",
                                                "maximum_approved_share"]],
               left_on=["origin_node_id", "destination_node_id"],
               right_on=["seller_node_id", "buyer_node_id"])
        .merge(load("supply_contracts")[["contract_id", "approval_id", "incoterm_code",
                                         "contract_handling_days", "minimum_order_quantity",
                                         "order_multiple", "fixed_order_cost", "horizon_activation_cost",
                                         "effective_from_period", "effective_to_period",
                                         "active_flag"]],
               on="approval_id")
        .set_index("lane_id")
    )
    # Assumption: lead time in weeks = round up (handling + transit days) / 7
    arcs["lead_weeks"] = [math.ceil((h + t) / 7)
                          for h, t in zip(arcs["contract_handling_days"], arcs["base_transit_days"])]
    arcs["pays_freight"] = arcs["incoterm_code"].map(incoterms["buyer_pays_main_carriage"]).astype(bool)
    arcs["pays_insurance"] = arcs["incoterm_code"].map(incoterms["buyer_pays_insurance"]).astype(bool)
    arcs["pays_duty"] = arcs["incoterm_code"].map(incoterms["buyer_pays_import_duty"]).astype(bool)

    # Duty rule: seller country + buyer country + material family
    # (the fixture's duty rules cover every period; BASE will need the period window too)
    materials = load("materials").set_index("material_id")
    duties = load("import_duty_rates")
    key = pd.DataFrame({
        "origin_country_code": arcs["origin_node_id"].map(nodes["country_code"]),
        "destination_country_code": arcs["destination_node_id"].map(nodes["country_code"]),
        "material_family": arcs["material_id"].map(materials["material_family"]),
    })
    rule = key.reset_index().merge(
        duties[["origin_country_code", "destination_country_code", "material_family",
                "duty_rate", "customs_value_basis"]],
        on=["origin_country_code", "destination_country_code", "material_family"], how="left",
    ).set_index("lane_id")
    arcs["duty_rate"] = rule["duty_rate"].fillna(0.0)
    arcs["customs_value_basis"] = rule["customs_value_basis"].fillna("GOODS")
    d["arcs"] = arcs

    # (lane, dispatch period) pairs where shipping is allowed and arrives inside the horizon
    periods = d["periods"]
    d["ship_slots"] = [
        (lane, t)
        for lane, a in arcs.iterrows()
        for i, t in enumerate(periods)
        if a.approval_status != "SUSPENDED" and bool(a.active_flag)
        and in_window(t, a.valid_from_period, a.valid_to_period)
        and in_window(t, a.effective_from_period, a.effective_to_period)
        and i + a.lead_weeks < len(periods)
    ]

    prices = load("external_source_prices")
    d["price"] = {(r.contract_id, r.period_id): r.unit_price for r in prices.itertuples()}

    recipes = load("transformation_recipes").set_index("recipe_id")
    d["recipes"] = recipes
    d["inputs"] = {}
    for r in load("transformation_inputs").itertuples():
        d["inputs"].setdefault(r.recipe_id, []).append((r.input_material_id, r.quantity_per_output))

    cap = load("transformation_capacity")
    d["recipe_cap"] = {
        (r.recipe_id, r.period_id):
            (r.regular_output_capacity + r.surge_output_capacity) * (1 - r.planned_downtime_fraction)
        for r in cap.itertuples()
    }
    d["prod_slots"] = [
        (rid, t) for (rid, t), c in d["recipe_cap"].items()
        if c > 0 and in_window(t, recipes.loc[rid, "effective_from_period"],
                               recipes.loc[rid, "effective_to_period"])
    ]
    conv = load("conversion_costs")
    d["conv"] = {(r.recipe_id, r.period_id): r for r in conv.itertuples()}

    src = load("source_capacity")
    d["source_cap"] = {
        (r.node_id, r.material_id, r.period_id):
            ((r.regular_capacity + r.surge_capacity) * (1 - r.planned_downtime_fraction),
             r.minimum_supply_quantity)
        for r in src.itertuples()
    }
    d["source_slots"] = [k for k, (c, _) in d["source_cap"].items() if c > 0]

    pol = load("inventory_policies")
    d["pools"] = list(zip(pol["node_id"], pol["material_id"]))
    d["max_storage"] = {
        (r.node_id, r.material_id): (r.maximum_storage_quantity if bool(r.allow_inventory_flag) else 0.0)
        for r in pol.itertuples()
    }
    d["holding_cost"] = {(r.node_id, r.material_id): r.holding_cost_eur_per_unit_week for r in pol.itertuples()}

    opening = load("opening_inventory")
    d["opening"] = {(r.node_id, r.material_id): r.usable_quantity for r in opening.itertuples()}
    d["opening_value"] = {(r.node_id, r.material_id): r.opening_total_value_eur for r in opening.itertuples()}

    dem = load("terminal_demand")
    dem = dem[dem["demand_quantity"] > 0]
    d["demand"] = {(r.plant_id, r.material_id, r.period_id): r.demand_quantity for r in dem.itertuples()}
    d["weight"] = {(r.plant_id, r.material_id, r.period_id): r.service_weight for r in dem.itertuples()}
    d["shortage_penalty"] = {(r.plant_id, r.material_id, r.period_id): r.shortage_penalty_eur_per_unit
                             for r in dem.itertuples()}

    return d


def build_model(d):
    arcs, periods, recipes = d["arcs"], d["periods"], d["recipes"]
    prev = {t: (periods[i - 1] if i > 0 else None) for i, t in enumerate(periods)}
    index = {t: i for i, t in enumerate(periods)}

    m = pyo.ConcreteModel("Fixture quantities")
    m.T = pyo.Set(initialize=periods, ordered=True)
    m.POOLS = pyo.Set(initialize=d["pools"], dimen=2)
    m.SHIP = pyo.Set(initialize=d["ship_slots"], dimen=2)
    m.PROD = pyo.Set(initialize=d["prod_slots"], dimen=2)
    m.SRC = pyo.Set(initialize=d["source_slots"], dimen=3)
    m.DEM = pyo.Set(initialize=list(d["demand"]), dimen=3)

    # ---------------- decision variables (all bounded) ----------------
    m.lots = pyo.Var(m.SHIP, domain=pyo.NonNegativeIntegers,
                     bounds=lambda m, l, t: (0, arcs.loc[l, "weekly_capacity"] // arcs.loc[l, "order_multiple"]))
    m.use = pyo.Var(m.SHIP, domain=pyo.Binary)
    m.out = pyo.Var(m.PROD, domain=pyo.NonNegativeReals,
                    bounds=lambda m, r, t: (0, d["recipe_cap"][r, t]))
    m.run = pyo.Var(m.PROD, domain=pyo.Binary)
    m.src = pyo.Var(m.SRC, domain=pyo.NonNegativeReals,
                    bounds=lambda m, n, k, t: (0, d["source_cap"][n, k, t][0]))
    m.src_on = pyo.Var(m.SRC, domain=pyo.Binary)
    m.inv = pyo.Var(m.POOLS, m.T, domain=pyo.NonNegativeReals,
                    bounds=lambda m, n, k, t: (0, d["max_storage"][n, k]))
    m.serve = pyo.Var(m.DEM, domain=pyo.NonNegativeReals,
                      bounds=lambda m, n, k, t: (0, d["demand"][n, k, t]))

    @m.Expression(m.SHIP)
    def qty(m, l, t):
        return arcs.loc[l, "order_multiple"] * m.lots[l, t]

    # ---------------- shipping, production and sourcing limits ----------------
    @m.Constraint(m.SHIP)
    def min_order(m, l, t):
        return m.qty[l, t] >= arcs.loc[l, "minimum_order_quantity"] * m.use[l, t]

    @m.Constraint(m.SHIP)
    def lane_capacity(m, l, t):
        return m.qty[l, t] <= arcs.loc[l, "weekly_capacity"] * m.use[l, t]

    @m.Constraint(m.PROD)
    def recipe_capacity(m, r, t):
        return m.out[r, t] <= d["recipe_cap"][r, t] * m.run[r, t]

    @m.Constraint(m.PROD)
    def min_run(m, r, t):
        return m.out[r, t] >= recipes.loc[r, "minimum_run_quantity"] * m.run[r, t]

    @m.Constraint(m.SRC)
    def source_capacity(m, n, k, t):
        return m.src[n, k, t] <= d["source_cap"][n, k, t][0] * m.src_on[n, k, t]

    @m.Constraint(m.SRC)
    def min_supply(m, n, k, t):
        return m.src[n, k, t] >= d["source_cap"][n, k, t][1] * m.src_on[n, k, t]

    # ---------------- the terms of the inventory balance ----------------
    # Each one is a quantity for pool (n, k) in period t. Zero where it doesn't apply.
    @m.Expression(m.POOLS, m.T)
    def arrive(m, n, k, t):
        # shipped earlier on a lane into n, arriving now
        return sum(m.qty[l, s] for (l, s) in m.SHIP
                   if arcs.loc[l, "destination_node_id"] == n and arcs.loc[l, "material_id"] == k
                   and index[s] + arcs.loc[l, "lead_weeks"] == index[t])

    @m.Expression(m.POOLS, m.T)
    def ship(m, n, k, t):
        # dispatched from n this period
        return sum(m.qty[l, s] for (l, s) in m.SHIP
                   if s == t and arcs.loc[l, "origin_node_id"] == n and arcs.loc[l, "material_id"] == k)

    @m.Expression(m.POOLS, m.T)
    def produce(m, n, k, t):
        return sum(m.out[r, s] for (r, s) in m.PROD
                   if s == t and recipes.loc[r, "node_id"] == n and recipes.loc[r, "output_material_id"] == k)

    @m.Expression(m.POOLS, m.T)
    def consume(m, n, k, t):
        # input used by recipes at n: output x quantity_per_output / yield
        return sum(m.out[r, s] * qpo / recipes.loc[r, "yield_rate"]
                   for (r, s) in m.PROD if s == t and recipes.loc[r, "node_id"] == n
                   for (mat, qpo) in d["inputs"][r] if mat == k)

    @m.Expression(m.POOLS, m.T)
    def source(m, n, k, t):
        # material entering the network at a boundary node
        return m.src[n, k, t] if (n, k, t) in m.SRC else 0

    @m.Expression(m.POOLS, m.T)
    def serve_out(m, n, k, t):
        return m.serve[n, k, t] if (n, k, t) in m.DEM else 0

    # ---------------- the inventory balance: YOUR TURN ----------------
    @m.Constraint(m.POOLS, m.T)
    def balance(m, n, k, t):
        # TODO: write the inventory balance (see "Inventory balance" in your Notion notes)
        #
        #   closing stock = opening stock + arrive + produce + source - ship - consume - serve
        #
        # You have:
        #   m.inv[n, k, t]             closing stock this period (a variable)
        #   prev[t]                    the period before t, or None if t is the first period
        #   d["opening"].get((n, k), 0)  opening stock before the first period
        #   m.arrive[n, k, t], m.produce[n, k, t], m.source[n, k, t],
        #   m.ship[n, k, t], m.consume[n, k, t], m.serve_out[n, k, t]
        #
        # Steps:
        #   1. Work out the opening stock for this period: last period's closing
        #      stock, or the opening inventory if there is no last period.
        #   2. Return one equation with == between closing stock and everything else.

        opening = m.inv[n, k, prev[t]] if prev[t] else d["opening"].get((n, k), 0)
        return m.inv[n, k, t] == (opening
                                  + m.arrive[n, k, t] + m.produce[n, k, t] + m.source[n, k, t]
                                  - m.ship[n, k, t] - m.consume[n, k, t] - m.serve_out[n, k, t])


        

    # Approval share cap: a lane may carry at most this share of what the buyer receives
    @m.Constraint(m.SHIP)
    def max_share(m, l, t):
        share = arcs.loc[l, "maximum_approved_share"]
        if pd.isna(share):
            return pyo.Constraint.Skip
        n, k = arcs.loc[l, "destination_node_id"], arcs.loc[l, "material_id"]
        arrival = periods[index[t] + arcs.loc[l, "lead_weeks"]]
        return m.qty[l, t] <= share * m.arrive[n, k, arrival]

    # ---------------- objective: lexicographic ----------------
    # Stage 1: weighted shortage
    @m.Expression()
    def weighted_shortage(m):
        return sum(d["weight"][i] * (d["demand"][i] - m.serve[i]) for i in m.DEM)

    # Stage 2 (layer 1 only): leg-local costs that don't depend on pool values
    @m.Expression()
    def local_cost(m):
        cost = 0
        for (l, t) in m.SHIP:
            a = arcs.loc[l]
            cost += d["price"].get((a.contract_id, t), 0) * m.qty[l, t]           # external purchase
            cost += a.pays_freight * a.variable_freight_cost_per_unit * m.qty[l, t]
            cost += a.pays_freight * a.fixed_shipment_cost * m.use[l, t]
            cost += a.fixed_order_cost * m.use[l, t]
        for (r, t) in m.PROD:
            c = d["conv"][r, t]
            cost += (c.variable_conversion_cost_per_output + c.eligible_overhead_variable) * m.out[r, t]
            cost += (c.fixed_setup_cost + c.eligible_overhead_fixed) * m.run[r, t]
        return cost

    m.stage1 = pyo.Objective(expr=m.weighted_shortage, sense=pyo.minimize)
    m.stage2 = pyo.Objective(expr=m.local_cost, sense=pyo.minimize)
    m.stage2.deactivate()
    return m


def solve(m):
    """Lexicographic solve: minimise shortage, lock it, then minimise cost."""
    solver = pyo.SolverFactory("appsi_highs")

    result = solver.solve(m, load_solutions=False)
    status = result.solver.termination_condition
    if status != pyo.TerminationCondition.optimal:
        return status
    m.solutions.load_from(result)
    best_shortage = pyo.value(m.weighted_shortage)

    m.stage1.deactivate()
    m.lock_stage1 = pyo.Constraint(expr=m.weighted_shortage <= best_shortage + 1e-5)
    m.stage2.activate()

    result = solver.solve(m, load_solutions=False)
    status = result.solver.termination_condition
    if status == pyo.TerminationCondition.optimal:
        m.solutions.load_from(result)
    return status


# =============================================================================
# Layer 2: values. Quantities are fixed from layer 1, so every equation is linear.
# =============================================================================
VALUE_BOUND = 1e7   # EUR; every value variable needs a finite bound (CAP-M-005)


def fixed_quantities(d, m):
    """Read the layer 1 plan out of the solved model into plain numbers."""
    q = {}
    q["ship"] = {(l, t): pyo.value(m.qty[l, t]) for (l, t) in m.SHIP if pyo.value(m.qty[l, t]) > 1e-9}
    q["out"] = {(r, t): pyo.value(m.out[r, t]) for (r, t) in m.PROD if pyo.value(m.out[r, t]) > 1e-9}
    q["serve"] = {i: pyo.value(m.serve[i]) for i in m.DEM}
    q["inv"] = {(n, k, t): pyo.value(m.inv[n, k, t]) for (n, k) in m.POOLS for t in m.T}
    # Pool quantity = everything in the bucket before anything leaves:
    # opening + arrive + produce + source
    q["pool"] = {}
    for (n, k) in m.POOLS:
        for i, t in enumerate(d["periods"]):
            opening = q["inv"][n, k, d["periods"][i - 1]] if i > 0 else d["opening"].get((n, k), 0)
            q["pool"][n, k, t] = opening + pyo.value(m.arrive[n, k, t] + m.produce[n, k, t] + m.source[n, k, t])
    return q


def build_value_model(d, q):
    arcs, periods, recipes = d["arcs"], d["periods"], d["recipes"]
    prev = {t: (periods[i - 1] if i > 0 else None) for i, t in enumerate(periods)}
    index = {t: i for i, t in enumerate(periods)}

    v = pyo.ConcreteModel("Fixture values")
    v.T = pyo.Set(initialize=periods, ordered=True)
    v.POOLS = pyo.Set(initialize=d["pools"], dimen=2)
    v.SHIP = pyo.Set(initialize=list(q["ship"]), dimen=2)    # only shipments that happen
    v.PROD = pyo.Set(initialize=list(q["out"]), dimen=2)     # only recipe runs that happen

    v.unit_cost = pyo.Var(v.POOLS, v.T, bounds=(0, VALUE_BOUND))
    v.pool_value = pyo.Var(v.POOLS, v.T, bounds=(0, VALUE_BOUND))
    v.closing_value = pyo.Var(v.POOLS, v.T, bounds=(0, VALUE_BOUND))
    v.receipt_value = pyo.Var(v.SHIP, bounds=(0, VALUE_BOUND))
    v.output_value = pyo.Var(v.PROD, bounds=(0, VALUE_BOUND))

    # ---------------- Rule 1 + 2: buy and receive ----------------
    def is_boundary(l):
        # only boundary contracts have external prices
        return any((arcs.loc[l, "contract_id"], t) in d["price"] for t in periods)

    @v.Expression(v.SHIP)
    def goods(v, l, t):
        qty = q["ship"][l, t]
        if is_boundary(l):
            return qty * d["price"][arcs.loc[l, "contract_id"], t]     # external purchase
        return qty * v.unit_cost[arcs.loc[l, "origin_node_id"], arcs.loc[l, "material_id"], t]

    # One expression per cost component, so the ledger can total each one (cost policy table)
    @v.Expression(v.SHIP)
    def purchase(v, l, t):
        # EXTERNAL_PURCHASE: only at a boundary, where goods value is the external price
        return v.goods[l, t] if is_boundary(l) else 0

    @v.Expression(v.SHIP)
    def freight(v, l, t):
        a = arcs.loc[l]
        return a.pays_freight * a.variable_freight_cost_per_unit * q["ship"][l, t]

    @v.Expression(v.SHIP)
    def insurance(v, l, t):
        a = arcs.loc[l]
        return a.pays_insurance * a.insurance_rate_pct_of_goods * v.goods[l, t]

    @v.Expression(v.SHIP)
    def duty(v, l, t):
        a = arcs.loc[l]
        customs_base = v.goods[l, t] + (v.freight[l, t] if a.customs_value_basis == "GOODS_PLUS_FREIGHT" else 0)
        return a.pays_duty * a.duty_rate * customs_base

    @v.Expression(v.SHIP)
    def fixed_shipment(v, l, t):
        a = arcs.loc[l]
        return a.pays_freight * a.fixed_shipment_cost

    @v.Expression(v.SHIP)
    def fixed_order(v, l, t):
        return arcs.loc[l, "fixed_order_cost"]

    @v.Constraint(v.SHIP)
    def receipt(v, l, t):
        return v.receipt_value[l, t] == (v.goods[l, t] + v.freight[l, t] + v.insurance[l, t]
                                         + v.duty[l, t] + v.fixed_shipment[l, t] + v.fixed_order[l, t])

    # Value entering at a boundary node: the external price of what it ships out
    source_value = {}
    for (l, t), qty in q["ship"].items():
        if is_boundary(l):
            key = (arcs.loc[l, "origin_node_id"], arcs.loc[l, "material_id"], t)
            source_value[key] = source_value.get(key, 0) + qty * d["price"][arcs.loc[l, "contract_id"], t]

    # ---------------- Rule 4: make ----------------
    @v.Expression(v.PROD)
    def input_value(v, r, t):
        out, node = q["out"][r, t], recipes.loc[r, "node_id"]
        return sum(v.unit_cost[node, mat, t] * out * qpo / recipes.loc[r, "yield_rate"]
                   for (mat, qpo) in d["inputs"][r])

    @v.Expression(v.PROD)
    def conversion(v, r, t):
        return d["conv"][r, t].variable_conversion_cost_per_output * q["out"][r, t]

    @v.Expression(v.PROD)
    def setup(v, r, t):
        return d["conv"][r, t].fixed_setup_cost      # the recipe runs, so setup applies

    @v.Expression(v.PROD)
    def overhead(v, r, t):
        c = d["conv"][r, t]
        return c.eligible_overhead_fixed + c.eligible_overhead_variable * q["out"][r, t]

    @v.Expression(v.PROD)
    def markup(v, r, t):
        # applied once, to input value + conversion + setup + overhead
        base = v.input_value[r, t] + v.conversion[r, t] + v.setup[r, t] + v.overhead[r, t]
        return d["conv"][r, t].markup_rate * base

    @v.Constraint(v.PROD)
    def transformation(v, r, t):
        return v.output_value[r, t] == (v.input_value[r, t] + v.conversion[r, t] + v.setup[r, t]
                                        + v.overhead[r, t] + v.markup[r, t])

    # ---------------- the terms of the pool value balance ----------------
    @v.Expression(v.POOLS, v.T)
    def arrive_value(v, n, k, t):
        return sum(v.receipt_value[l, s] for (l, s) in v.SHIP
                   if arcs.loc[l, "destination_node_id"] == n and arcs.loc[l, "material_id"] == k
                   and index[s] + arcs.loc[l, "lead_weeks"] == index[t])

    @v.Expression(v.POOLS, v.T)
    def produce_value(v, n, k, t):
        return sum(v.output_value[r, s] for (r, s) in v.PROD
                   if s == t and recipes.loc[r, "node_id"] == n and recipes.loc[r, "output_material_id"] == k)

    @v.Expression(v.POOLS, v.T)
    def source_value_in(v, n, k, t):
        return source_value.get((n, k, t), 0)

    # ---------------- Rule 3: the pool value balance: YOUR TURN ----------------
    @v.Constraint(v.POOLS, v.T)
    def pool_value_balance(v, n, k, t):
        # TODO: the value in the bucket = value carried over + value of everything that came in
        #
        #   pool_value = opening value + arrive_value + produce_value + source_value_in
        #
        # You have:
        #   v.pool_value[n, k, t]                 value in the bucket this period (a variable)
        #   v.closing_value[n, k, prev[t]]        last period's closing value (if there is a last period)
        #   d["opening_value"].get((n, k), 0)     book value of the opening stock (first period only)
        #   v.arrive_value[n, k, t], v.produce_value[n, k, t], v.source_value_in[n, k, t]
        #
        # It is the same shape as your quantity balance in layer 1, but only the "in" side:
        # nothing has left the bucket yet. What leaves is valued by the unit cost below.
        opening = v.closing_value[n, k, prev[t]] if prev[t] else d["opening_value"].get((n, k), 0)
        return v.pool_value[n, k, t] == (opening
                + v.arrive_value[n, k, t] + v.produce_value[n, k, t] + v.source_value_in[n, k,t])

    # Weighted-average unit cost: pool_value = unit_cost x pool quantity.
    # Quantity is a fixed number now, so this is linear. An empty pool has unit cost 0.
    @v.Constraint(v.POOLS, v.T)
    def average_cost(v, n, k, t):
        qty = q["pool"][n, k, t]
        if qty < 1e-9:
            return v.unit_cost[n, k, t] == 0
        return v.pool_value[n, k, t] == v.unit_cost[n, k, t] * qty

    # ---------------- Rule 5: leave ----------------
    # Everything leaving uses the pool's one unit cost (common-outflow-cost rule)
    @v.Constraint(v.POOLS, v.T)
    def closing(v, n, k, t):
        return v.closing_value[n, k, t] == v.unit_cost[n, k, t] * q["inv"][n, k, t]

    @v.Expression()
    def served_value(v):
        return sum(v.unit_cost[n, k, t] * qty for (n, k, t), qty in q["serve"].items())

    @v.Expression()
    def terminal_closing_value(v):
        return sum(v.closing_value[n, k, periods[-1]] for (n, k) in v.POOLS)

    # Every value is pinned by an equation, so any objective gives the same answer
    v.obj = pyo.Objective(expr=0)
    return v


def solve_values(v):
    result = pyo.SolverFactory("appsi_highs").solve(v, load_solutions=False)
    status = result.solver.termination_condition
    if status == pyo.TerminationCondition.optimal:
        v.solutions.load_from(result)
    return status


EXPECTED_RECEIPT = {"LANE-00001": 258, "LANE-00002": 174, "LANE-00003": 182, "LANE-00004": 72,
                    "LANE-00005": 172, "LANE-00006": 169, "LANE-00007": 342, "LANE-00008": 256,
                    "LANE-00009": 564, "LANE-00010": 214, "LANE-00011": 148, "LANE-00012": 658.5,
                    "LANE-00013": 491.5, "LANE-00014": 335.5, "LANE-00015": 442}
EXPECTED_OUTPUT_VALUE = {"RCP-00001": 330, "RCP-00002": 242, "RCP-00003": 540, "RCP-00004": 198,
                         "RCP-00005": 132, "RCP-00006": 1122, "RCP-00007": 731.5}


CAPITALISED = ["EXTERNAL_PURCHASE", "FREIGHT", "DUTY", "INSURANCE", "FIXED_ORDER", "FIXED_SHIPMENT",
               "CONVERSION", "SETUP", "OVERHEAD", "SURGE", "MARKUP"]
NON_CAPITALISED = ["HOLDING", "ACTIVATION", "SHORTAGE"]


def cost_ledger(d, q, v):
    """Total EUR per cost component, each realised cost counted exactly once.

    Capitalised components come from the value model's own expressions, so the
    ledger can't drift from the valuation. Non-capitalised ones never enter pool
    value; they are totalled from the fixed plan.
    """
    def total(expr):
        return sum(pyo.value(e) for e in expr.values())

    used_contracts = {d["arcs"].loc[l, "contract_id"] for (l, _) in v.SHIP}
    activation = sum(d["arcs"].drop_duplicates("contract_id").set_index("contract_id")
                     .loc[c, "horizon_activation_cost"] for c in used_contracts)
    holding = sum(qty * d["holding_cost"][n, k] for (n, k, _), qty in q["inv"].items())
    shortage = sum((d["demand"][i] - q["serve"][i]) * (d["shortage_penalty"][i] or 0)
                   for i in q["serve"])

    return {
        "EXTERNAL_PURCHASE": total(v.purchase),
        "FREIGHT": total(v.freight),
        "DUTY": total(v.duty),
        "INSURANCE": total(v.insurance),
        "FIXED_ORDER": total(v.fixed_order),
        "FIXED_SHIPMENT": total(v.fixed_shipment),
        "CONVERSION": total(v.conversion),
        "SETUP": total(v.setup),
        "OVERHEAD": total(v.overhead),
        "SURGE": 0.0,          # not modelled yet: the fixture has no surge capacity
        "MARKUP": total(v.markup),
        "HOLDING": holding,
        "ACTIVATION": activation,
        "SHORTAGE": shortage,
    }


def report_values(d, q, v):
    def mark(x, y):
        return "✓" if abs(x - y) <= 1e-3 else "✗"

    print(f"\n{'lane':<11} {'receipt':>9} {'expected':>9}  ok")
    for (l, t) in v.SHIP:
        x = pyo.value(v.receipt_value[l, t])
        print(f"{l:<11} {x:>9.2f} {EXPECTED_RECEIPT[l]:>9.2f}  {mark(x, EXPECTED_RECEIPT[l])}")

    print(f"\n{'recipe':<10} {'output €':>9} {'expected':>9}  ok")
    for (r, t) in v.PROD:
        x = pyo.value(v.output_value[r, t])
        print(f"{r:<10} {x:>9.2f} {EXPECTED_OUTPUT_VALUE[r]:>9.2f}  {mark(x, EXPECTED_OUTPUT_VALUE[r])}")

    served = pyo.value(v.served_value)
    closing = pyo.value(v.terminal_closing_value)
    opening = sum(d["opening_value"].values())
    added = sum(cost_ledger(d, q, v)[c] for c in CAPITALISED)

    print(f"\nServed value:          {served:>9.2f}  (expected 2073.00)  {mark(served, 2073)}")
    print(f"Closing stock value:   {closing:>9.2f}  (expected  166.30)  {mark(closing, 166.3)}")
    print(f"Money in  (costs + opening): {added + opening:>9.2f}")
    print(f"Money out (served + closing): {served + closing:>9.2f}")
    print(f"Conservation: {'PASS' if abs(added + opening - served - closing) <= 1e-3 else 'FAIL'}")


if __name__ == "__main__":
    d = load_data()
    m = build_model(d)
    status = solve(m)
    print(f"Solver status: {status}")
    if status != pyo.TerminationCondition.optimal:
        raise SystemExit("No optimal solution - check the data and constraints")

    print(f"\nWeighted shortage: {pyo.value(m.weighted_shortage):.4f}  (expected 0)")

    print(f"\n{'lane':<11} {'period':<7} {'qty':>5} {'expected':>9}  ok")
    for (l, t) in m.SHIP:
        q = pyo.value(m.qty[l, t])
        if q > 1e-6:
            ok = abs(q - EXPECTED_SHIP[l]) < 1e-6
            print(f"{l:<11} {t:<7} {q:>5.0f} {EXPECTED_SHIP[l]:>9}  {'✓' if ok else '✗'}")

    print(f"\n{'recipe':<10} {'period':<7} {'output':>7} {'expected':>9}  ok")
    for (r, t) in m.PROD:
        q = pyo.value(m.out[r, t])
        if q > 1e-6:
            ok = abs(q - EXPECTED_OUTPUT[r]) < 1e-6
            print(f"{r:<10} {t:<7} {q:>7.1f} {EXPECTED_OUTPUT[r]:>9}  {'✓' if ok else '✗'}")

    last = d["periods"][-1]
    print(f"\nClosing stock at {last} (expected NODE-0007 wafers 10, NODE-0010 busbars 5, NODE-0011 modules 5):")
    for (n, k) in m.POOLS:
        stock = pyo.value(m.inv[n, k, last])
        if stock > 1e-6:
            print(f"  {n} {k}: {stock:.1f}")

    # ---------------- layer 2: values ----------------
    print("\n=== Layer 2: values ===")
    q = fixed_quantities(d, m)
    v = build_value_model(d, q)
    status = solve_values(v)
    print(f"Solver status: {status}")
    if status != pyo.TerminationCondition.optimal:
        raise SystemExit("Value equations have no solution - check the value rules")
    report_values(d, q, v)
