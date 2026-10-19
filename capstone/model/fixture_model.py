"""Full miniature fixture model: quantities (layer 1) and values (layer 2).

Layer 1 decides how much to buy, ship, make, hold and serve in every period.
Layer 2 takes that plan as fixed and works out what everything is worth,
following the five accounting rules (buy, receive, pool, make, leave).
Running this file solves both layers and compares the results with the
hand-built spreadsheet.

Run from the repository root:  python -m capstone.model.fixture_model
"""
import math

import pandas as pd
import pyomo.environ as pyo

from capstone.paths import FIXTURE_INPUTS

DATA = FIXTURE_INPUTS     # folder holding the fixture's 25 CSV files

# Quantities from the hand-built spreadsheet. Only used to print ✓/✗ after
# solving; the model never reads them, so it can't "cheat" with the answer.
EXPECTED_SHIP = {"LANE-00001": 60, "LANE-00002": 40, "LANE-00003": 80, "LANE-00004": 30,
                 "LANE-00005": 50, "LANE-00006": 50, "LANE-00007": 60, "LANE-00008": 40,
                 "LANE-00009": 120, "LANE-00010": 40, "LANE-00011": 30, "LANE-00012": 35,
                 "LANE-00013": 25, "LANE-00014": 15, "LANE-00015": 20}
EXPECTED_OUTPUT = {"RCP-00001": 60, "RCP-00002": 40, "RCP-00003": 120, "RCP-00004": 40,
                   "RCP-00005": 30, "RCP-00006": 60, "RCP-00007": 35}


def load(table):
    """Read one CSV, e.g. load("shipping_lanes") -> a pandas table (DataFrame)."""
    return pd.read_csv(DATA / f"{table}.csv")


def in_window(period, start, end):
    """True if `period` is between `start` and `end`, inclusive.

    Period IDs are P01..P12, so comparing them as text gives the right order
    ("P03" < "P10" works because both have two digits).
    """
    return start <= period <= end


# =============================================================================
# Data: read the CSV tables once into plain Python dictionaries.
# The model only ever reads from the dictionary `d` this function returns.
# =============================================================================
def load_data():
    """Read the fixture tables into plain Python dicts the model can use."""
    d = {}

    # The planning periods in order: ["P01", "P02", ..., "P05"]
    cal = load("planning_calendar").sort_values("period_number")
    d["periods"] = cal["period_id"].tolist()

    # Lookup tables indexed by their ID, so we can write nodes.loc["NODE-0001", "country_code"]
    nodes = load("network_nodes").set_index("node_id")
    incoterms = load("incoterm_rules").set_index("incoterm_code")

    # ---- Lanes: one row per lane, with its approval and contract attached ----
    # Same joins as spreadsheet columns E-G:
    #   lane -> approval:  lane's origin/destination = approval's seller/buyer (no ID links them)
    #   approval -> contract:  contract.approval_id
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
        .set_index("lane_id")   # rows are now labelled by lane: arcs.loc["LANE-00001", ...]
    )

    # Lead time in weeks. ASSUMPTION (not stated in the pack): round up (handling + transit days) / 7.
    # Fixture: 2 handling + 3 transit = 5 days -> 1 week. The fixture's storage limits only
    # work this way (copper can't be stored at NODE-0004, so it must arrive the week it's used).
    arcs["lead_weeks"] = [math.ceil((h + t) / 7)
                          for h, t in zip(arcs["contract_handling_days"], arcs["base_transit_days"])]

    # Incoterm switches: True if the BUYER pays that cost. FCA -> all True; DDP -> all False.
    # .map() looks each lane's incoterm_code up in the incoterm_rules table.
    arcs["pays_freight"] = arcs["incoterm_code"].map(incoterms["buyer_pays_main_carriage"]).astype(bool)
    arcs["pays_insurance"] = arcs["incoterm_code"].map(incoterms["buyer_pays_insurance"]).astype(bool)
    arcs["pays_duty"] = arcs["incoterm_code"].map(incoterms["buyer_pays_import_duty"]).astype(bool)

    # ---- Duty rate per lane: seller country + buyer country + material family ----
    # (the fixture's duty rules cover every period; BASE will need the period window too)
    materials = load("materials").set_index("material_id")
    duties = load("import_duty_rates")
    # Build the three lookup keys for every lane, e.g. LANE-00005 -> (GB, NL, ELECTRONICS)
    key = pd.DataFrame({
        "origin_country_code": arcs["origin_node_id"].map(nodes["country_code"]),
        "destination_country_code": arcs["destination_node_id"].map(nodes["country_code"]),
        "material_family": arcs["material_id"].map(materials["material_family"]),
    })
    # Match on all three; how="left" keeps lanes that have no duty rule
    rule = key.reset_index().merge(
        duties[["origin_country_code", "destination_country_code", "material_family",
                "duty_rate", "customs_value_basis"]],
        on=["origin_country_code", "destination_country_code", "material_family"], how="left",
    ).set_index("lane_id")
    arcs["duty_rate"] = rule["duty_rate"].fillna(0.0)                       # no rule -> no duty
    arcs["customs_value_basis"] = rule["customs_value_basis"].fillna("GOODS")
    d["arcs"] = arcs

    # ---- When each lane may ship ----
    # A (lane, dispatch period) pair is allowed only if:
    #   - the approval isn't suspended and the contract is active,
    #   - the period is inside both the approval's and the contract's validity window,
    #   - the goods would arrive before the horizon ends (i + lead time is still a real period).
    periods = d["periods"]
    d["ship_slots"] = [
        (lane, t)
        for lane, a in arcs.iterrows()          # a = one lane's row
        for i, t in enumerate(periods)          # i = 0, 1, 2 ...; t = "P01", "P02", ...
        if a.approval_status != "SUSPENDED" and bool(a.active_flag)
        and in_window(t, a.valid_from_period, a.valid_to_period)
        and in_window(t, a.effective_from_period, a.effective_to_period)
        and i + a.lead_weeks < len(periods)
    ]

    # External price per (contract, period). Only boundary contracts have rows here.
    prices = load("external_source_prices")
    d["price"] = {(r.contract_id, r.period_id): r.unit_price for r in prices.itertuples()}

    # ---- Recipes ----
    recipes = load("transformation_recipes").set_index("recipe_id")
    d["recipes"] = recipes
    # Bill of materials: recipe -> list of (input material, quantity per unit of output)
    # e.g. "RCP-00006": [("MAT-0003", 1.0), ("MAT-0004", 2.0)]  (1 busbar + 2 dies -> 1 module)
    d["inputs"] = {}
    for r in load("transformation_inputs").itertuples():
        d["inputs"].setdefault(r.recipe_id, []).append((r.input_material_id, r.quantity_per_output))

    # Output capacity per (recipe, period): (regular + surge) reduced by planned downtime
    cap = load("transformation_capacity")
    d["recipe_cap"] = {
        (r.recipe_id, r.period_id):
            (r.regular_output_capacity + r.surge_output_capacity) * (1 - r.planned_downtime_fraction)
        for r in cap.itertuples()
    }
    # (recipe, period) pairs that can actually run: capacity > 0 and the recipe is in effect
    d["prod_slots"] = [
        (rid, t) for (rid, t), c in d["recipe_cap"].items()
        if c > 0 and in_window(t, recipes.loc[rid, "effective_from_period"],
                               recipes.loc[rid, "effective_to_period"])
    ]
    # Conversion, setup, overhead and markup per (recipe, period); each entry is a whole CSV row
    conv = load("conversion_costs")
    d["conv"] = {(r.recipe_id, r.period_id): r for r in conv.itertuples()}

    # ---- Boundary sources: how much each can supply, and its minimum ----
    # (node, material, period) -> (capacity, minimum supply)
    src = load("source_capacity")
    d["source_cap"] = {
        (r.node_id, r.material_id, r.period_id):
            ((r.regular_capacity + r.surge_capacity) * (1 - r.planned_downtime_fraction),
             r.minimum_supply_quantity)
        for r in src.itertuples()
    }
    d["source_slots"] = [k for k, (c, _) in d["source_cap"].items() if c > 0]

    # ---- Pools (buckets): every (node, material) with an inventory policy ----
    pol = load("inventory_policies")
    d["pools"] = list(zip(pol["node_id"], pol["material_id"]))
    # Max closing stock: the storage limit, or 0 if the pool isn't allowed to hold stock
    d["max_storage"] = {
        (r.node_id, r.material_id): (r.maximum_storage_quantity if bool(r.allow_inventory_flag) else 0.0)
        for r in pol.itertuples()
    }
    d["holding_cost"] = {(r.node_id, r.material_id): r.holding_cost_eur_per_unit_week for r in pol.itertuples()}

    # ---- Opening stock before P01: usable quantity (on hand minus reserved) and its book value ----
    opening = load("opening_inventory")
    d["opening"] = {(r.node_id, r.material_id): r.usable_quantity for r in opening.itertuples()}
    d["opening_value"] = {(r.node_id, r.material_id): r.opening_total_value_eur for r in opening.itertuples()}

    # ---- Plant demand (rows with zero demand are dropped) ----
    dem = load("terminal_demand")
    dem = dem[dem["demand_quantity"] > 0]
    d["demand"] = {(r.plant_id, r.material_id, r.period_id): r.demand_quantity for r in dem.itertuples()}
    d["weight"] = {(r.plant_id, r.material_id, r.period_id): r.service_weight for r in dem.itertuples()}
    d["shortage_penalty"] = {(r.plant_id, r.material_id, r.period_id): r.shortage_penalty_eur_per_unit
                             for r in dem.itertuples()}

    return d


# =============================================================================
# Layer 1: quantities (MILP). Decides what to buy, ship, make, hold and serve.
# No values here, which keeps every equation linear.
# =============================================================================
def build_model(d):
    arcs, periods, recipes = d["arcs"], d["periods"], d["recipes"]
    # prev["P02"] = "P01"; prev["P01"] = None (there's no period before the first)
    prev = {t: (periods[i - 1] if i > 0 else None) for i, t in enumerate(periods)}
    # index["P01"] = 0, index["P02"] = 1, ... used to add lead times to periods
    index = {t: i for i, t in enumerate(periods)}

    m = pyo.ConcreteModel("Fixture quantities")

    # ---------------- sets: what we index over ----------------
    # Only combinations that can exist are created ("sparse sets"), so an invalid
    # flow, like shipping on a lane outside its approval window, can't even be expressed.
    m.T = pyo.Set(initialize=periods, ordered=True)                 # periods
    m.POOLS = pyo.Set(initialize=d["pools"], dimen=2)               # (node, material)
    m.SHIP = pyo.Set(initialize=d["ship_slots"], dimen=2)           # (lane, dispatch period)
    m.PROD = pyo.Set(initialize=d["prod_slots"], dimen=2)           # (recipe, period)
    m.SRC = pyo.Set(initialize=d["source_slots"], dimen=3)          # (node, material, period)
    m.DEM = pyo.Set(initialize=list(d["demand"]), dimen=3)          # (plant, material, period)

    # ---------------- decision variables (all bounded, CAP-M-005) ----------------
    # Each bounds function returns (lower, upper) for ONE index. Pyomo calls it
    # once per index when it creates the variable. The first argument is always
    # the model, even when the function doesn't need it.
    def lots_bounds(m, l, t):
        max_lots = arcs.loc[l, "weekly_capacity"] // arcs.loc[l, "order_multiple"]  # whole lots that fit
        return (0, max_lots)

    def out_bounds(m, r, t):
        return (0, d["recipe_cap"][r, t])

    def src_bounds(m, n, k, t):
        capacity, _minimum = d["source_cap"][n, k, t]
        return (0, capacity)

    def inv_bounds(m, n, k, t):
        return (0, d["max_storage"][n, k])      # (0, 0) for pools that can't hold stock

    def serve_bounds(m, n, k, t):
        return (0, d["demand"][n, k, t])        # can't serve more than is demanded

    m.lots = pyo.Var(m.SHIP, domain=pyo.NonNegativeIntegers, bounds=lots_bounds)  # lots ordered per lane+period
    m.use = pyo.Var(m.SHIP, domain=pyo.Binary)                                     # 1 = lane used
    m.out = pyo.Var(m.PROD, domain=pyo.NonNegativeReals, bounds=out_bounds)        # recipe output
    m.run = pyo.Var(m.PROD, domain=pyo.Binary)                                     # 1 = recipe runs
    m.src = pyo.Var(m.SRC, domain=pyo.NonNegativeReals, bounds=src_bounds)         # bought at a boundary
    m.src_on = pyo.Var(m.SRC, domain=pyo.Binary)                                   # 1 = source used
    m.inv = pyo.Var(m.POOLS, m.T, domain=pyo.NonNegativeReals, bounds=inv_bounds)  # closing stock
    m.serve = pyo.Var(m.DEM, domain=pyo.NonNegativeReals, bounds=serve_bounds)     # demand met

    # Shipped quantity = lot size x number of lots, so it's always a whole number of lots.
    # An Expression is a named formula, not a new variable.
    @m.Expression(m.SHIP)
    def qty(m, l, t):
        return arcs.loc[l, "order_multiple"] * m.lots[l, t]

    # ---------------- shipping, production and sourcing limits ----------------
    # Every rule below is half of the same pattern: "either zero, or between a minimum
    # and a maximum". The 0/1 switch (use / run / src_on) decides which:
    #   switch = 0  ->  maximum x 0 = 0, so nothing happens
    #   switch = 1  ->  must be at least the minimum and at most the maximum

    @m.Constraint(m.SHIP)
    def min_order(m, l, t):
        # if the lane is used, ship at least the contract's minimum order quantity
        return m.qty[l, t] >= arcs.loc[l, "minimum_order_quantity"] * m.use[l, t]

    @m.Constraint(m.SHIP)
    def lane_capacity(m, l, t):
        # never more than the lane's weekly capacity; nothing at all if the lane isn't used
        return m.qty[l, t] <= arcs.loc[l, "weekly_capacity"] * m.use[l, t]

    @m.Constraint(m.PROD)
    def recipe_capacity(m, r, t):
        return m.out[r, t] <= d["recipe_cap"][r, t] * m.run[r, t]

    @m.Constraint(m.PROD)
    def min_run(m, r, t):
        # if the recipe runs, make at least its minimum run quantity
        return m.out[r, t] >= recipes.loc[r, "minimum_run_quantity"] * m.run[r, t]

    @m.Constraint(m.SRC)
    def source_capacity(m, n, k, t):
        return m.src[n, k, t] <= d["source_cap"][n, k, t][0] * m.src_on[n, k, t]

    @m.Constraint(m.SRC)
    def min_supply(m, n, k, t):
        # if the source is used, take at least its minimum supply (NODE-0001: 100 in P01)
        return m.src[n, k, t] >= d["source_cap"][n, k, t][1] * m.src_on[n, k, t]

    # ---------------- the terms of the inventory balance ----------------
    # Six quantities per pool (n, k) and period t: three in, three out.
    # Each is a sum that's 0 when nothing applies (e.g. only plants have `serve_out`).

    @m.Expression(m.POOLS, m.T)
    def arrive(m, n, k, t):
        # IN: shipped earlier on a lane into n, arriving now.
        # A shipment dispatched in period s arrives in period s + lead_weeks.
        return sum(m.qty[l, s] for (l, s) in m.SHIP
                   if arcs.loc[l, "destination_node_id"] == n and arcs.loc[l, "material_id"] == k
                   and index[s] + arcs.loc[l, "lead_weeks"] == index[t])

    @m.Expression(m.POOLS, m.T)
    def ship(m, n, k, t):
        # OUT: dispatched from n this period, on any lane carrying material k
        return sum(m.qty[l, s] for (l, s) in m.SHIP
                   if s == t and arcs.loc[l, "origin_node_id"] == n and arcs.loc[l, "material_id"] == k)

    @m.Expression(m.POOLS, m.T)
    def produce(m, n, k, t):
        # IN: output of every recipe at n that makes material k this period
        return sum(m.out[r, s] for (r, s) in m.PROD
                   if s == t and recipes.loc[r, "node_id"] == n and recipes.loc[r, "output_material_id"] == k)

    @m.Expression(m.POOLS, m.T)
    def consume(m, n, k, t):
        # OUT: input used by recipes at n = output x quantity_per_output / yield.
        # RCP-00003 makes 120 dies at 80% yield, so it uses 120 x 1 / 0.8 = 150 wafers.
        # Two loops: every recipe at n this period, then every input of that recipe that is k.
        return sum(m.out[r, s] * qpo / recipes.loc[r, "yield_rate"]
                   for (r, s) in m.PROD if s == t and recipes.loc[r, "node_id"] == n
                   for (mat, qpo) in d["inputs"][r] if mat == k)

    @m.Expression(m.POOLS, m.T)
    def source(m, n, k, t):
        # IN: material entering the network at a boundary node (the external purchase)
        return m.src[n, k, t] if (n, k, t) in m.SRC else 0

    @m.Expression(m.POOLS, m.T)
    def serve_out(m, n, k, t):
        # OUT: demand served at a plant (0 for every other pool)
        return m.serve[n, k, t] if (n, k, t) in m.DEM else 0

    # ---------------- the inventory balance (written by me) ----------------
    # For every pool and period:
    #   closing stock = opening stock + arrive + produce + source - ship - consume - serve
    # "Opening stock" is last period's closing stock, or the opening inventory in P01.
    # This one constraint links every period to the next: stock left at the end of P01
    # is what P02 starts with.
    @m.Constraint(m.POOLS, m.T)
    def balance(m, n, k, t):
        opening = m.inv[n, k, prev[t]] if prev[t] else d["opening"].get((n, k), 0)
        return m.inv[n, k, t] == (opening
                                  + m.arrive[n, k, t] + m.produce[n, k, t] + m.source[n, k, t]
                                  - m.ship[n, k, t] - m.consume[n, k, t] - m.serve_out[n, k, t])

    # ---------------- approval share cap ----------------
    # A lane may carry at most this share of everything the buyer receives in the arrival
    # period. APR-00005 (UK -> NODE-0006): at most 60% of NODE-0006's wafer arrivals.
    # Pyomo's Constraint.Skip means "no constraint for this index" (most lanes have no cap).
    @m.Constraint(m.SHIP)
    def max_share(m, l, t):
        share = arcs.loc[l, "maximum_approved_share"]
        if pd.isna(share):
            return pyo.Constraint.Skip
        n, k = arcs.loc[l, "destination_node_id"], arcs.loc[l, "material_id"]
        arrival = periods[index[t] + arcs.loc[l, "lead_weeks"]]
        return m.qty[l, t] <= share * m.arrive[n, k, arrival]

    # ---------------- objective: lexicographic (CAP-M-004) ----------------
    # Service first, cost second. Stage 1 is solved and locked before stage 2 is looked at,
    # so the model never accepts extra shortage to save money.

    # Stage 1: demand not served, weighted by service priority (critical demand weighs more)
    @m.Expression()
    def weighted_shortage(m):
        return sum(d["weight"][i] * (d["demand"][i] - m.serve[i]) for i in m.DEM)

    # Stage 2 for layer 1: leg-local costs that don't depend on pool values
    # (purchases, freight, fees, conversion, setup, overhead). True values come in layer 2.
    @m.Expression()
    def local_cost(m):
        cost = 0
        for (l, t) in m.SHIP:
            a = arcs.loc[l]
            cost += d["price"].get((a.contract_id, t), 0) * m.qty[l, t]           # external purchase (0 if not boundary)
            cost += a.pays_freight * a.variable_freight_cost_per_unit * m.qty[l, t]  # freight, if buyer pays
            cost += a.pays_freight * a.fixed_shipment_cost * m.use[l, t]          # fixed shipment, if buyer pays
            cost += a.fixed_order_cost * m.use[l, t]                              # fixed order fee
        for (r, t) in m.PROD:
            c = d["conv"][r, t]
            cost += (c.variable_conversion_cost_per_output + c.eligible_overhead_variable) * m.out[r, t]
            cost += (c.fixed_setup_cost + c.eligible_overhead_fixed) * m.run[r, t]
        return cost

    m.stage1 = pyo.Objective(expr=m.weighted_shortage, sense=pyo.minimize)
    m.stage2 = pyo.Objective(expr=m.local_cost, sense=pyo.minimize)
    m.stage2.deactivate()       # a model can only have one active objective; start with stage 1
    return m


def solve(m):
    """Lexicographic solve: minimise shortage, lock it, then minimise cost.

    Returns the solver's termination condition (optimal, infeasible, ...) instead of
    raising, so callers can report a failed run as a normal outcome.
    """
    solver = pyo.SolverFactory("appsi_highs")

    # Stage 1. load_solutions=False: don't copy an answer into the model yet,
    # because if there isn't one (infeasible), Pyomo would raise an error.
    result = solver.solve(m, load_solutions=False)
    status = result.solver.termination_condition
    if status != pyo.TerminationCondition.optimal:
        return status
    m.solutions.load_from(result)            # safe now: we know there's an answer
    best_shortage = pyo.value(m.weighted_shortage)

    # Lock stage 1: shortage may not get worse than the best found.
    # The 1e-5 allows for solver rounding (matches the benchmark's stage 1 ceiling).
    m.stage1.deactivate()
    m.lock_stage1 = pyo.Constraint(expr=m.weighted_shortage <= best_shortage + 1e-5)
    m.stage2.activate()

    # Stage 2: cheapest plan among those with that level of service
    result = solver.solve(m, load_solutions=False)
    status = result.solver.termination_condition
    if status == pyo.TerminationCondition.optimal:
        m.solutions.load_from(result)
    return status


# =============================================================================
# Layer 2: values. Quantities are fixed from layer 1, so `unit_cost x quantity`
# has only one unknown and every equation is linear.
# =============================================================================
VALUE_BOUND = 1e7   # EUR; every value variable needs a finite bound (CAP-M-005)


def fixed_quantities(d, m):
    """Read the layer 1 plan out of the solved model into plain numbers.

    After this, quantities are constants, not variables. Tiny values (below 1e-9)
    are treated as zero so they don't create empty shipments or recipe runs.
    """
    q = {}
    q["ship"] = {(l, t): pyo.value(m.qty[l, t]) for (l, t) in m.SHIP if pyo.value(m.qty[l, t]) > 1e-9}
    q["out"] = {(r, t): pyo.value(m.out[r, t]) for (r, t) in m.PROD if pyo.value(m.out[r, t]) > 1e-9}
    q["serve"] = {i: pyo.value(m.serve[i]) for i in m.DEM}
    q["inv"] = {(n, k, t): pyo.value(m.inv[n, k, t]) for (n, k) in m.POOLS for t in m.T}

    # Pool quantity = everything in the bucket BEFORE anything leaves:
    #   opening + arrive + produce + source
    # This is what the unit cost divides by. NODE-0006 wafers in P02: 20 + 130 = 150.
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

    # The unknowns: what everything is worth (EUR)
    v.unit_cost = pyo.Var(v.POOLS, v.T, bounds=(0, VALUE_BOUND))      # EUR per unit in a bucket
    v.pool_value = pyo.Var(v.POOLS, v.T, bounds=(0, VALUE_BOUND))     # total value in a bucket
    v.closing_value = pyo.Var(v.POOLS, v.T, bounds=(0, VALUE_BOUND))  # value of what's left at period end
    v.receipt_value = pyo.Var(v.SHIP, bounds=(0, VALUE_BOUND))        # value of a shipment on arrival
    v.output_value = pyo.Var(v.PROD, bounds=(0, VALUE_BOUND))         # value of a recipe's output

    # ---------------- Rule 1 + 2: buy and receive ----------------
    def is_boundary(l):
        # A lane starts at a boundary if its contract has an external price
        # (only boundary contracts have rows in external_source_prices)
        return any((arcs.loc[l, "contract_id"], t) in d["price"] for t in periods)

    @v.Expression(v.SHIP)
    def goods(v, l, t):
        # Value of the goods themselves when they leave the seller.
        qty = q["ship"][l, t]
        if is_boundary(l):
            return qty * d["price"][arcs.loc[l, "contract_id"], t]     # bought in: external price
        # Otherwise they leave the seller's bucket at its unit cost. THIS is the link
        # that carries value from one tier to the next (the "recursive" part).
        return qty * v.unit_cost[arcs.loc[l, "origin_node_id"], arcs.loc[l, "material_id"], t]

    # One named expression per cost component, so cost_ledger() can total each one.
    # Each transport cost is multiplied by its Incoterm switch: True counts as 1, False as 0.

    @v.Expression(v.SHIP)
    def purchase(v, l, t):
        # EXTERNAL_PURCHASE: only at a boundary, where goods value is the external price
        return v.goods[l, t] if is_boundary(l) else 0

    @v.Expression(v.SHIP)
    def freight(v, l, t):
        # FREIGHT: per unit, if the buyer pays main carriage
        a = arcs.loc[l]
        return a.pays_freight * a.variable_freight_cost_per_unit * q["ship"][l, t]

    @v.Expression(v.SHIP)
    def insurance(v, l, t):
        # INSURANCE: a percentage of goods value, if the buyer pays insurance
        a = arcs.loc[l]
        return a.pays_insurance * a.insurance_rate_pct_of_goods * v.goods[l, t]

    @v.Expression(v.SHIP)
    def duty(v, l, t):
        # DUTY: a percentage of the customs value, if the buyer pays import duty.
        # Customs value is goods only, or goods + freight, depending on the duty rule.
        a = arcs.loc[l]
        customs_base = v.goods[l, t] + (v.freight[l, t] if a.customs_value_basis == "GOODS_PLUS_FREIGHT" else 0)
        return a.pays_duty * a.duty_rate * customs_base

    @v.Expression(v.SHIP)
    def fixed_shipment(v, l, t):
        # FIXED_SHIPMENT: flat lane charge, if the buyer pays transport.
        # Lane 12 is DDP, so its 25 EUR is excluded here.
        a = arcs.loc[l]
        return a.pays_freight * a.fixed_shipment_cost

    @v.Expression(v.SHIP)
    def fixed_order(v, l, t):
        # FIXED_ORDER: the contract's fee per order. Part of the buyer's contract,
        # not transport, so the Incoterm doesn't remove it (it stays under DDP).
        return arcs.loc[l, "fixed_order_cost"]

    @v.Constraint(v.SHIP)
    def receipt(v, l, t):
        # Rule 2: receipt value = goods + the costs the buyer pays.  Lane 1: 240 + 12 + 6 = 258
        return v.receipt_value[l, t] == (v.goods[l, t] + v.freight[l, t] + v.insurance[l, t]
                                         + v.duty[l, t] + v.fixed_shipment[l, t] + v.fixed_order[l, t])

    # Value entering at a boundary node: the external price of what it ships out.
    # Plain numbers (prices x fixed quantities), so no Pyomo variable is needed.
    # NODE-0001 in P01: 60 x 4 + 40 x 4 = 400
    source_value = {}
    for (l, t), qty in q["ship"].items():
        if is_boundary(l):
            key = (arcs.loc[l, "origin_node_id"], arcs.loc[l, "material_id"], t)
            source_value[key] = source_value.get(key, 0) + qty * d["price"][arcs.loc[l, "contract_id"], t]

    # ---------------- Rule 4: make ----------------
    # output value = (input value + conversion + setup + overhead) x (1 + markup rate)

    @v.Expression(v.PROD)
    def input_value(v, r, t):
        # Each input leaves its bucket at that bucket's unit cost.
        # RCP-00006: 60 busbars x 5.70 + 120 dies x 4.70 = 906
        out, node = q["out"][r, t], recipes.loc[r, "node_id"]
        return sum(v.unit_cost[node, mat, t] * out * qpo / recipes.loc[r, "yield_rate"]
                   for (mat, qpo) in d["inputs"][r])

    @v.Expression(v.PROD)
    def conversion(v, r, t):
        # CONVERSION: per unit of output
        return d["conv"][r, t].variable_conversion_cost_per_output * q["out"][r, t]

    @v.Expression(v.PROD)
    def setup(v, r, t):
        # SETUP: flat cost per run (every run in v.PROD happens, so setup always applies)
        return d["conv"][r, t].fixed_setup_cost

    @v.Expression(v.PROD)
    def overhead(v, r, t):
        # OVERHEAD: a fixed part plus a per-unit part
        c = d["conv"][r, t]
        return c.eligible_overhead_fixed + c.eligible_overhead_variable * q["out"][r, t]

    @v.Expression(v.PROD)
    def markup(v, r, t):
        # MARKUP: applied ONCE, to input value + conversion + setup + overhead.
        # Freight is only in this base indirectly, as part of input value, never as its own item.
        base = v.input_value[r, t] + v.conversion[r, t] + v.setup[r, t] + v.overhead[r, t]
        return d["conv"][r, t].markup_rate * base

    @v.Constraint(v.PROD)
    def transformation(v, r, t):
        # RCP-00001: 258 + 18 + 12 + 12 = 300 base, + 30 markup = 330
        return v.output_value[r, t] == (v.input_value[r, t] + v.conversion[r, t] + v.setup[r, t]
                                        + v.overhead[r, t] + v.markup[r, t])

    # ---------------- the terms of the pool value balance ----------------
    # Same idea as layer 1's arrive / produce / source, but in EUR instead of units.

    @v.Expression(v.POOLS, v.T)
    def arrive_value(v, n, k, t):
        # value of shipments arriving in this bucket now (dispatched lead_weeks earlier)
        return sum(v.receipt_value[l, s] for (l, s) in v.SHIP
                   if arcs.loc[l, "destination_node_id"] == n and arcs.loc[l, "material_id"] == k
                   and index[s] + arcs.loc[l, "lead_weeks"] == index[t])

    @v.Expression(v.POOLS, v.T)
    def produce_value(v, n, k, t):
        # value of recipe output made into this bucket now
        return sum(v.output_value[r, s] for (r, s) in v.PROD
                   if s == t and recipes.loc[r, "node_id"] == n and recipes.loc[r, "output_material_id"] == k)

    @v.Expression(v.POOLS, v.T)
    def source_value_in(v, n, k, t):
        # value bought in at a boundary node (0 everywhere else)
        return source_value.get((n, k, t), 0)

    # ---------------- Rule 3: the pool value balance (written by me) ----------------
    # value in the bucket = value carried over + value of everything that came in.
    # Same shape as layer 1's inventory balance, but only the "in" side: what leaves can't
    # be subtracted here, because its value depends on the unit cost, which depends on this
    # pool value. Outflows are priced afterwards at the unit cost (Rule 5).
    # NODE-0006 wafers in P02: 48 carried over + 182 + 172 arriving = 402
    @v.Constraint(v.POOLS, v.T)
    def pool_value_balance(v, n, k, t):
        opening = v.closing_value[n, k, prev[t]] if prev[t] else d["opening_value"].get((n, k), 0)
        return v.pool_value[n, k, t] == (opening
                                         + v.arrive_value[n, k, t] + v.produce_value[n, k, t]
                                         + v.source_value_in[n, k, t])

    # Weighted-average unit cost: pool_value = unit_cost x pool quantity.
    # Quantity is a fixed number now, so this is linear. An empty pool has unit cost 0
    # (rule 4.5 in the walkthrough), never "undefined".
    # NODE-0006 wafers in P02: 402 = unit_cost x 150, so unit_cost = 2.68
    @v.Constraint(v.POOLS, v.T)
    def average_cost(v, n, k, t):
        qty = q["pool"][n, k, t]
        if qty < 1e-9:
            return v.unit_cost[n, k, t] == 0
        return v.pool_value[n, k, t] == v.unit_cost[n, k, t] * qty

    # ---------------- Rule 5: leave ----------------
    # Everything leaving a bucket uses its ONE unit cost (the common-outflow-cost rule):
    # closing stock (here), served demand (below), and shipments (via `goods` above).

    @v.Constraint(v.POOLS, v.T)
    def closing(v, n, k, t):
        # Dortmund P05: 5 modules left x 20.10 = 100.50
        return v.closing_value[n, k, t] == v.unit_cost[n, k, t] * q["inv"][n, k, t]

    @v.Expression()
    def served_value(v):
        # total value of demand served at the plants (fixture: 2,073)
        return sum(v.unit_cost[n, k, t] * qty for (n, k, t), qty in q["serve"].items())

    @v.Expression()
    def terminal_closing_value(v):
        # value of stock left at every node at the end of the last period (fixture: 166.30)
        return sum(v.closing_value[n, k, periods[-1]] for (n, k) in v.POOLS)

    # Every value is pinned down by an equation, so there's nothing to choose: any objective
    # gives the same answer. If the equations contradict each other the solver reports
    # "infeasible", which means an equation is wrong, not that the business problem is impossible.
    v.obj = pyo.Objective(expr=0)
    return v


def solve_values(v):
    """Solve layer 2. Same pattern as solve(): check the status before loading the answer."""
    result = pyo.SolverFactory("appsi_highs").solve(v, load_solutions=False)
    status = result.solver.termination_condition
    if status == pyo.TerminationCondition.optimal:
        v.solutions.load_from(result)
    return status


# Values from the hand-built spreadsheet, only used to print ✓/✗
EXPECTED_RECEIPT = {"LANE-00001": 258, "LANE-00002": 174, "LANE-00003": 182, "LANE-00004": 72,
                    "LANE-00005": 172, "LANE-00006": 169, "LANE-00007": 342, "LANE-00008": 256,
                    "LANE-00009": 564, "LANE-00010": 214, "LANE-00011": 148, "LANE-00012": 658.5,
                    "LANE-00013": 491.5, "LANE-00014": 335.5, "LANE-00015": 442}
EXPECTED_OUTPUT_VALUE = {"RCP-00001": 330, "RCP-00002": 242, "RCP-00003": 540, "RCP-00004": 198,
                         "RCP-00005": 132, "RCP-00006": 1122, "RCP-00007": 731.5}


# =============================================================================
# Cost ledger: each realised cost counted exactly once (the single-ledger rule)
# =============================================================================
# The 14 cost components from COST_POLICY.md, split the way the policy splits them:
#   capitalised     -> enter the value of the goods and flow through the pools
#   non-capitalised -> reported separately; never added to goods value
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
        # add up an indexed expression over every lane or recipe run, e.g. all 15 freight charges
        return sum(pyo.value(e) for e in expr.values())

    # ACTIVATION: a one-off fee for every contract used at least once in the horizon
    used_contracts = {d["arcs"].loc[l, "contract_id"] for (l, _) in v.SHIP}
    activation = sum(d["arcs"].drop_duplicates("contract_id").set_index("contract_id")
                     .loc[c, "horizon_activation_cost"] for c in used_contracts)
    # HOLDING: closing stock x holding cost per unit per week, every pool and period
    holding = sum(qty * d["holding_cost"][n, k] for (n, k, _), qty in q["inv"].items())
    # SHORTAGE: unmet demand x penalty. Reporting only: shortage is decided in stage 1
    # and must not be counted again as a stage 2 cost (cost policy).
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
    """Print layer 2 results against the spreadsheet, then the conservation check."""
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

    # Value conservation: everything put in must equal everything that comes out.
    #   money in  = every capitalised cost added anywhere + value of the opening stock
    #   money out = value of demand served + value of stock left at the end
    # Fixture: 1,945.30 + 294 = 2,073 + 166.30 = 2,239.30. If they differ, a cost was lost
    # or counted twice. (A consistent mistake, like markup on the wrong base, still passes:
    # that's why check_control_totals.py also compares against the published values.)
    served = pyo.value(v.served_value)
    closing = pyo.value(v.terminal_closing_value)
    opening = sum(d["opening_value"].values())
    added = sum(cost_ledger(d, q, v)[c] for c in CAPITALISED)

    print(f"\nServed value:          {served:>9.2f}  (expected 2073.00)  {mark(served, 2073)}")
    print(f"Closing stock value:   {closing:>9.2f}  (expected  166.30)  {mark(closing, 166.3)}")
    print(f"Money in  (costs + opening): {added + opening:>9.2f}")
    print(f"Money out (served + closing): {served + closing:>9.2f}")
    print(f"Conservation: {'PASS' if abs(added + opening - served - closing) <= 1e-3 else 'FAIL'}")


# =============================================================================
# Run both layers. This block only runs when the file is run directly, not when
# another file (like a test) imports it.
# =============================================================================
if __name__ == "__main__":
    # ---------------- layer 1: quantities ----------------
    d = load_data()
    m = build_model(d)
    status = solve(m)
    print(f"Solver status: {status}")
    if status != pyo.TerminationCondition.optimal:
        raise SystemExit("No optimal solution - check the data and constraints")

    print(f"\nWeighted shortage: {pyo.value(m.weighted_shortage):.4f}  (expected 0)")

    # Only lanes and recipes that are actually used (quantity above zero) are printed
    print(f"\n{'lane':<11} {'period':<7} {'qty':>5} {'expected':>9}  ok")
    for (l, t) in m.SHIP:
        shipped = pyo.value(m.qty[l, t])
        if shipped > 1e-6:
            ok = abs(shipped - EXPECTED_SHIP[l]) < 1e-6
            print(f"{l:<11} {t:<7} {shipped:>5.0f} {EXPECTED_SHIP[l]:>9}  {'✓' if ok else '✗'}")

    print(f"\n{'recipe':<10} {'period':<7} {'output':>7} {'expected':>9}  ok")
    for (r, t) in m.PROD:
        made = pyo.value(m.out[r, t])
        if made > 1e-6:
            ok = abs(made - EXPECTED_OUTPUT[r]) < 1e-6
            print(f"{r:<10} {t:<7} {made:>7.1f} {EXPECTED_OUTPUT[r]:>9}  {'✓' if ok else '✗'}")

    last = d["periods"][-1]
    print(f"\nClosing stock at {last} (expected NODE-0007 wafers 10, NODE-0010 busbars 5, NODE-0011 modules 5):")
    for (n, k) in m.POOLS:
        stock = pyo.value(m.inv[n, k, last])
        if stock > 1e-6:
            print(f"  {n} {k}: {stock:.1f}")

    # ---------------- layer 2: values ----------------
    print("\n=== Layer 2: values ===")
    q = fixed_quantities(d, m)          # freeze the plan as plain numbers
    v = build_value_model(d, q)
    status = solve_values(v)
    print(f"Solver status: {status}")
    if status != pyo.TerminationCondition.optimal:
        raise SystemExit("Value equations have no solution - check the value rules")
    report_values(d, q, v)
