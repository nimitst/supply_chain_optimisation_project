"""General network model: any complete 25-table dataset (BASE, SCN-01..05, user-authored).

Same two layers as fixture_model.py, scaled up to everything BASE contains:

  Layer 1 (MILP, quantities): how much to buy, ship, make, hold and serve.
  Layer 2 (LP, values):       with the plan fixed, the recursive weighted-average values.

What BASE adds over the fixture
-------------------------------
- Routes: a shipment is a (contract, lane, dispatch period). One lane can carry several
  approved materials, so lane capacity is shared across its routes.
- FX: every non-EUR amount is converted at its period's eur_per_currency_unit
  (dispatch period for shipments, production period for conversion costs).
- Activation: a contract's horizon_activation_cost is paid once if the contract is used
  at all (binary `active`), converted at the P01 rate (ASSUMPTION, see README).
- Surge: recipe output and boundary supply are split into regular + surge, the surge part
  pays a capitalised, non-markup-eligible premium.
- Shared capacity groups: recipes at one node draw on one budget, weighted by
  shared_capacity_coefficient.
- EXCLUSIVE recipe groups: at most one alternative recipe runs per period.
- HARD safety stock is a constraint; SOFT and REPORT_ONLY are reported, not enforced.
- Approval share caps apply over the horizon (contract receipts <= share x pool receipts).
- Setup cost applies only to recipes with setup_required_flag=true.

The objective (CAP-M-004), lexicographic
----------------------------------------
  Stage 1  weighted shortage                   sum w * (demand - served)
  Stage 2  served value + closing value + non-capitalised cost (activation + holding)
  Stage 3  tie-break: surplus terminal stock + number of activations

Stage 2 is nonlinear in the exact MINLP: values are unit_cost x quantity, and unit cost
depends on the plan. But value is conserved through every pool, so

  served value + closing value = opening book value + every capitalised cost added

and opening book value is a constant. Stage 2 is therefore "total realised cost". Every
capitalised cost is linear in the plan EXCEPT the three charged on a goods value that the
plan itself determines (insurance, duty, markup). Those are priced with an estimated unit
value per pool, the plan is solved, layer 2 computes the true values, the estimates are
updated, and the loop repeats (successive linearisation). Every candidate plan is scored
with the EXACT stage 2 from layer 2, and the best one is kept. This is a declared
heuristic: no global optimality is claimed (CAP-M-006/007).

Run from the repository root:  python -m capstone.model.network_model [DATASET]
"""
import json
import math
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import jsonschema

import pandas as pd
import pyomo.environ as pyo

from capstone.model.impacts import Impacts
from pyomo.contrib.appsi.base import TerminationCondition as TC
from pyomo.contrib.appsi.solvers import Highs

from capstone.paths import DATASETS

POLICY_FILE = Path(__file__).resolve().parents[1] / "config" / "policy_configuration.json"
POLICY_SCHEMA = POLICY_FILE.with_name("policy.schema.json")

EPS = 1e-9            # anything smaller is treated as zero
VALUE_BOUND = 1e9     # EUR; finite bound on every value variable (CAP-M-005)


def in_window(t, start, end):
    """Period IDs are P01..P12, so text comparison gives the right order."""
    return start <= t <= end


# =============================================================================
# Policy configuration (CAP-F-014..F-017)
# =============================================================================
class PolicyError(ValueError):
    pass


def default_policy():
    return json.loads(POLICY_FILE.read_text())


def check_policy(policy):
    errors = [f"{list(e.path)}: {e.message}" for e in
              jsonschema.Draft202012Validator(json.loads(POLICY_SCHEMA.read_text())).iter_errors(policy)]
    if errors:
        raise PolicyError("; ".join(errors))
    return policy


def apply_exceptions(policy, contracts, approvals):
    """Overlay the policy's approved eligibility exceptions on the dataset (CAP-F-017).

    Each exception names the field's original value. If the dataset no longer holds that
    value, the exception was approved against different facts, so the run is refused
    rather than silently applying it. Returns the overlaid tables and what was applied.
    """
    tables = {"supply_contracts": (contracts.set_index("contract_id", drop=False), "contract_id"),
              "material_flow_approvals": (approvals.set_index("approval_id", drop=False), "approval_id")}
    applied = []
    for e in policy["exceptions"]:
        df, _key = tables[e["master"]]
        if e["business_key"] not in df.index or e["field"] not in df.columns:
            raise PolicyError(f"{e['exception_id']}: {e['master']} {e['business_key']}.{e['field']} doesn't exist")
        current = df.at[e["business_key"], e["field"]]
        current = current.item() if hasattr(current, "item") else current
        current = None if pd.isna(current) else current          # a blank field is JSON null
        if current != e["original_value"]:
            raise PolicyError(f"{e['exception_id']}: {e['business_key']}.{e['field']} is {current!r} in this dataset, "
                              f"not the approved original {e['original_value']!r}; the exception is stale")
        df.at[e["business_key"], e["field"]] = e["effective_value"]
        applied.append({**e, "dataset_value": current})
    return (tables["supply_contracts"][0].reset_index(drop=True),
            tables["material_flow_approvals"][0].reset_index(drop=True), applied)


# =============================================================================
# Data
# =============================================================================
def load_data(source, policy=None):
    """Read one complete dataset into plain Python dicts, under a policy configuration.

    `source` is either a folder of the 25 CSVs, or anything with a .read(table) method
    returning a DataFrame, e.g. capstone.db.publish.PublishedVersion("BASE@v1").
    `policy` defaults to capstone/config/policy_configuration.json.
    """
    policy = check_policy(policy or default_policy())
    def load(table):
        if hasattr(source, "read"):
            return source.read(table)
        return pd.read_csv(source / f"{table}.csv")

    d = {"source": source, "policy_config": policy}
    cal = load("planning_calendar").sort_values("period_number")
    periods = cal["period_id"].tolist()
    d["periods"] = periods
    index = {t: i for i, t in enumerate(periods)}

    nodes = load("network_nodes").set_index("node_id")
    materials = load("materials").set_index("material_id")
    incoterms = load("incoterm_rules").set_index("incoterm_code")

    # Disruption impacts of the dataset's scenario (none for BASE): they change capacity,
    # lanes, costs and demand per period. Applied below, where each table is read.
    impacts = Impacts(load("disruption_impacts"), load("disruption_scenarios"), nodes,
                      load("supplier_organisations").set_index("supplier_id"), periods)
    d["impacts"] = impacts.summary()

    # ---- FX: EUR per unit of currency, per period (EUR is always 1) ----
    fx = {(r.currency, r.period_id): r.eur_per_currency_unit for r in load("fx_rates").itertuples()}
    for t in periods:
        fx.setdefault(("EUR", t), 1.0)
    d["fx"] = fx

    # ---- Routes: contract -> approval -> every active lane between seller and buyer ----
    contracts, approvals, d["exceptions_applied"] = apply_exceptions(
        policy, load("supply_contracts"), load("material_flow_approvals"))
    lanes = load("shipping_lanes")
    contracts = contracts[contracts["active_flag"].astype(bool)
                          & contracts["incoterm_code"].map(incoterms["active_flag"]).fillna(False).astype(bool)]
    approvals = approvals[approvals["approval_status"] != "SUSPENDED"]
    lanes = lanes[lanes["active_flag"].astype(bool)]
    routes = (contracts.merge(approvals, on="approval_id")
              .merge(lanes, left_on=["seller_node_id", "buyer_node_id"],
                     right_on=["origin_node_id", "destination_node_id"]))
    # Indexed by (contract, lane): routes.loc[("CTR-00016", "LANE-00013"), "lead_weeks"]
    routes = routes.set_index(["contract_id", "lane_id"], drop=False)
    # Lane capacity, transit and freight per dispatch period, after impacts
    d["lane_period"] = {}
    for ln in lanes.itertuples():
        for t in periods:
            cap_f, transit_f, cost_f = impacts.lane(ln.lane_id, t)
            d["lane_period"][ln.lane_id, t] = {
                "capacity": ln.weekly_capacity * cap_f, "transit_days": ln.base_transit_days * transit_f,
                "freight": ln.variable_freight_cost_per_unit * cost_f["FREIGHT"],
                "fixed": ln.fixed_shipment_cost * cost_f["FIXED_SHIPMENT"]}

    def lead_weeks(c, l, t):
        # whole weeks: ceil((handling + transit days) / 7). Assumption from the fixture, confirmed:
        # it reproduces every BASE reference pool balance with zero residual.
        return math.ceil((routes.loc[(c, l), "contract_handling_days"] + d["lane_period"][l, t]["transit_days"]) / 7)
    for flag, col in [("pays_freight", "buyer_pays_main_carriage"), ("pays_insurance", "buyer_pays_insurance"),
                      ("pays_duty", "buyer_pays_import_duty")]:
        routes[flag] = routes["incoterm_code"].map(incoterms[col]).astype(bool)
    routes["boundary"] = routes["seller_node_id"].map(nodes["external_boundary_flag"]).astype(bool)
    routes["origin_country"] = routes["seller_node_id"].map(nodes["country_code"])
    routes["dest_country"] = routes["buyer_node_id"].map(nodes["country_code"])
    routes["family"] = routes["material_id"].map(materials["material_family"])
    d["routes"] = routes

    # Route slots: (contract, lane, dispatch period) inside every validity window and
    # arriving before the horizon ends.
    d["ship_slots"] = [
        (c, l, t) for (c, l), a in routes.iterrows() for i, t in enumerate(periods)
        if in_window(t, a.valid_from_period, a.valid_to_period)
        and in_window(t, a.effective_from_period, a.effective_to_period)
        and d["lane_period"][l, t]["capacity"] > 0
        and i + lead_weeks(c, l, t) < len(periods)
    ]
    d["arrival"] = {(c, l, t): periods[index[t] + lead_weeks(c, l, t)] for (c, l, t) in d["ship_slots"]}

    # Duty rate and basis per (route, dispatch period): origin country + destination
    # country + material family, with the rule's period window.
    duties = load("import_duty_rates")
    duty_lookup = {}
    for r in duties.itertuples():
        for t in periods:
            if in_window(t, r.effective_from_period, r.effective_to_period):
                key = (r.origin_country_code, r.destination_country_code, r.material_family, t)
                if key in duty_lookup:
                    raise ValueError(f"Two duty rules match {key}")
                duty_lookup[key] = (r.duty_rate, r.customs_value_basis)
    d["duty"] = {(c, l, t): duty_lookup.get((routes.loc[(c, l), "origin_country"],
                                             routes.loc[(c, l), "dest_country"],
                                             routes.loc[(c, l), "family"], t), (0.0, "GOODS"))
                 for (c, l, t) in d["ship_slots"]}

    # External prices in EUR per (contract, period), converted with the price's own currency.
    prices = load("external_source_prices")
    seller_of = dict(zip(routes["contract_id"], routes["seller_node_id"]))
    price_local = {(r.contract_id, r.period_id):
                   (r.unit_price * impacts.price(r.contract_id, seller_of.get(r.contract_id), r.material_id,
                                                 r.period_id, bool(r.scenario_sensitive_flag)), r.currency)
                   for r in prices.itertuples()}
    d["price_local"] = price_local
    d["price_eur"] = {k: price * fx[cur, k[1]] for k, (price, cur) in price_local.items()}

    # Activation cost per contract in EUR at the P01 rate (ASSUMPTION: the relationship is
    # committed at P01, when the whole horizon is known).
    contract_rows = routes.drop_duplicates("contract_id").set_index("contract_id")
    d["contracts"] = contract_rows
    d["activation_eur"] = {c: r.horizon_activation_cost * fx[r.currency, periods[0]]
                           for c, r in contract_rows.iterrows()}

    # ---- Boundary sources ----
    # The source pool (node, material) is valued at the mean EUR price of the active boundary
    # contracts selling it in that period (calibrated: reproduces the BASE reference
    # EXTERNAL_PURCHASE exactly). A source with no price can't be valued, so it can't supply.
    sellers = {}
    for c, r in contract_rows.iterrows():
        if r.boundary:
            sellers.setdefault((r.seller_node_id, r.material_id), []).append(c)
    d["source"] = {}
    for r in load("source_capacity").itertuples():
        key = (r.node_id, r.material_id)
        quotes = [d["price_eur"][c, r.period_id] for c in sellers.get(key, []) if (c, r.period_id) in d["price_eur"]]
        up = (1 - r.planned_downtime_fraction) * impacts.source_capacity(r.node_id, r.material_id, r.period_id)
        if quotes and (r.regular_capacity + r.surge_capacity) * up > 0:
            d["source"][r.node_id, r.material_id, r.period_id] = {
                "regular": r.regular_capacity * up, "surge": r.surge_capacity * up,
                "premium": r.surge_unit_premium,          # ASSUMPTION: EUR (the table has no currency)
                "minimum": r.minimum_supply_quantity, "unit_value": sum(quotes) / len(quotes)}

    # ---- Recipes ----
    recipes = load("transformation_recipes")
    recipes = recipes[recipes["active_flag"].astype(bool)].set_index("recipe_id")
    d["recipes"] = recipes
    d["inputs"] = {}
    for r in load("transformation_inputs").itertuples():
        d["inputs"].setdefault(r.recipe_id, []).append((r.input_material_id, r.quantity_per_output))

    conv = {(r.recipe_id, r.period_id): r for r in load("conversion_costs").itertuples()}
    d["prod"] = {}
    d["groups"] = {}          # (group, period) -> {"regular", "surge", "members": {recipe: coefficient}}
    for r in load("transformation_capacity").itertuples():
        rid, t = r.recipe_id, r.period_id
        if rid not in recipes.index or (rid, t) not in conv:
            continue
        rec = recipes.loc[rid]
        if not in_window(t, rec.effective_from_period, rec.effective_to_period):
            continue
        impact = impacts.recipe_capacity(rid, rec.node_id, rec.output_material_id, t)
        up = (1 - r.planned_downtime_fraction) * impact
        c = conv[rid, t]
        rate = fx[c.currency, t]
        sensitive = bool(c.scenario_sensitive_flag)
        cost_f = {comp: impacts.conversion(rid, rec.node_id, t, comp, sensitive)
                  for comp in ("CONVERSION", "SETUP", "OVERHEAD", "SURGE")}
        grouped = isinstance(r.shared_capacity_group_id, str)
        d["prod"][rid, t] = {
            "regular": r.regular_output_capacity * up, "surge": r.surge_output_capacity * up,
            "group": r.shared_capacity_group_id if grouped else None,
            "coefficient": r.shared_capacity_coefficient if grouped else 1.0,
            "conversion": c.variable_conversion_cost_per_output * rate * cost_f["CONVERSION"],
            # Setup only exists when the recipe needs activation (setup_required_flag)
            "setup": c.fixed_setup_cost * rate * cost_f["SETUP"] if bool(rec.setup_required_flag) else 0.0,
            "overhead_fixed": c.eligible_overhead_fixed * rate * cost_f["OVERHEAD"],
            "overhead_variable": c.eligible_overhead_variable * rate * cost_f["OVERHEAD"],
            "markup": c.markup_rate,
            "surge_premium": r.surge_conversion_premium * rate * cost_f["SURGE"],   # ASSUMPTION: conversion currency
            "currency": c.currency,
        }
        if grouped:
            # the shared budget scales with impacts on the whole node (not material-specific ones)
            group_up = (1 - r.planned_downtime_fraction) * impacts.recipe_capacity(rid, rec.node_id, None, t)
            g = d["groups"].setdefault((r.shared_capacity_group_id, t),
                                       {"regular": r.regular_output_capacity * group_up,
                                        "surge": r.surge_output_capacity * group_up, "members": {}})
            g["members"][rid] = r.shared_capacity_coefficient
    # A recipe whose own capacity (or whose group's) is zero can't run
    d["prod"] = {k: p for k, p in d["prod"].items()
                 if (p["regular"] + p["surge"]) > 0}
    d["exclusive"] = {}
    for rid, rec in recipes.iterrows():
        if rec.activation_mode == "EXCLUSIVE" and isinstance(rec.recipe_group_id, str):
            d["exclusive"].setdefault(rec.recipe_group_id, []).append(rid)

    d["cost_rules"] = load("cost_allocation_rules")

    # ---- Pools ----
    pol = load("inventory_policies").set_index(["node_id", "material_id"])
    d["policy"] = pol
    d["pools"] = list(pol.index)
    d["max_storage"] = {k: (r.maximum_storage_quantity if bool(r.allow_inventory_flag) else 0.0)
                        for k, r in pol.iterrows()}
    d["holding"] = pol["holding_cost_eur_per_unit_week"].to_dict()
    d["hard_safety"] = {k: r.safety_stock_quantity for k, r in pol.iterrows()
                        if r.safety_stock_treatment == "HARD" and r.safety_stock_quantity > 0}
    # Safety-stock floor per (node, material, period). HARD applies from P01 (it's in the
    # data); SOFT only when the policy's resilience lever enforces it, from its start period,
    # and only at the pools it lists (all SOFT pools when it lists none).
    res = policy["resilience"]
    soft_pools = {tuple(p.split("/")) for p in res.get("soft_safety_stock_pools", [])}
    unknown = soft_pools - {(n, k) for (n, k), r in pol.iterrows() if r.safety_stock_treatment == "SOFT"}
    if unknown:
        raise PolicyError(f"soft_safety_stock_pools lists {', '.join('/'.join(p) for p in sorted(unknown))}, "
                          "which has no SOFT safety stock in this dataset")
    d["safety_floor"] = {}
    for (n, k), r in pol.iterrows():
        if r.safety_stock_treatment == "SOFT" and soft_pools and (n, k) not in soft_pools:
            continue
        if r.safety_stock_treatment in res["enforce_safety_stock"] and r.safety_stock_quantity > 0:
            start = periods[0] if r.safety_stock_treatment == "HARD" else res["soft_safety_stock_from_period"]
            for t in periods:
                if t >= start:
                    d["safety_floor"][n, k, t] = r.safety_stock_quantity * (
                        1.0 if r.safety_stock_treatment == "HARD" else res["safety_stock_multiplier"])

    opening = load("opening_inventory")
    d["opening"] = {(r.node_id, r.material_id): r.usable_quantity for r in opening.itertuples()}
    d["opening_value"] = {(r.node_id, r.material_id): r.opening_total_value_eur for r in opening.itertuples()}
    d["opening_unit_cost"] = {(r.node_id, r.material_id): r.opening_unit_cost_eur for r in opening.itertuples()}

    # ---- Demand ----
    dem = load("terminal_demand")
    dem = dem[dem["demand_quantity"] > 0]
    d["demand"] = {(r.plant_id, r.material_id, r.period_id):
                   r.demand_quantity * impacts.demand(r.plant_id, r.material_id, r.period_id) for r in dem.itertuples()}
    # Stage-1 shortage weights under the policy
    sw = policy["objective"]["shortage_weights"]
    plant_weight = load("plants").set_index("plant_id")["plant_priority_weight"].to_dict()
    override = sw.get("priority_class_override", {})
    d["weight"] = {(r.plant_id, r.material_id, r.period_id):
                   override.get(r.priority_class, r.service_weight)
                   * (plant_weight[r.plant_id] if sw["basis"] == "SERVICE_WEIGHT_X_PLANT_PRIORITY" else 1.0)
                   for r in dem.itertuples()}
    d["penalty"] = {(r.plant_id, r.material_id, r.period_id): (r.shortage_penalty_eur_per_unit
                    if pd.notna(r.shortage_penalty_eur_per_unit) else 0.0) for r in dem.itertuples()}

    _check_pools_exist(d)
    _index_flows(d)
    return d


def _check_pools_exist(d):
    """Every flow must start and end in a pool, or the balances silently drop it."""
    pools = set(d["pools"])
    missing = set()
    for (c, l) in d["routes"].index:
        r = d["routes"].loc[(c, l)]
        missing |= {(r.seller_node_id, r.material_id), (r.buyer_node_id, r.material_id)} - pools
    for (rid, _t) in d["prod"]:
        node = d["recipes"].loc[rid, "node_id"]
        missing |= {(node, d["recipes"].loc[rid, "output_material_id"])} - pools
        missing |= {(node, m) for m, _ in d["inputs"][rid]} - pools
    missing |= {(n, k) for (n, k, _t) in d["demand"]} - pools
    missing |= {(n, k) for (n, k, _t) in d["source"]} - pools
    if missing:
        raise ValueError(f"Flows touch pools with no inventory policy: {sorted(missing)[:5]}")


def _index_flows(d):
    """Pre-group flows by (pool, period) so balances are built in one pass, not by scanning."""
    flows = {"arrive": {}, "ship": {}, "produce": {}, "consume": {}}
    routes = d["routes"]
    for (c, l, t) in d["ship_slots"]:
        r = routes.loc[(c, l)]
        flows["ship"].setdefault((r.seller_node_id, r.material_id, t), []).append((c, l, t))
        flows["arrive"].setdefault((r.buyer_node_id, r.material_id, d["arrival"][c, l, t]), []).append((c, l, t))
    for (rid, t) in d["prod"]:
        rec = d["recipes"].loc[rid]
        flows["produce"].setdefault((rec.node_id, rec.output_material_id, t), []).append((rid, t))
        for mat, qpo in d["inputs"][rid]:
            # input used per unit of output = quantity_per_output / yield
            flows["consume"].setdefault((rec.node_id, mat, t), []).append((rid, t, qpo / rec.yield_rate))
    d["flows"] = flows


# =============================================================================
# Layer 1: quantities (MILP)
# =============================================================================
def build_model(d, unit_value_estimate):
    """Build the quantity MILP. `unit_value_estimate[(node, mat)]` prices the goods-value
    based costs (insurance, duty, markup) that the plan itself determines."""
    routes, periods, flows = d["routes"], d["periods"], d["flows"]
    prev = {t: (periods[i - 1] if i > 0 else None) for i, t in enumerate(periods)}
    m = pyo.ConcreteModel("Network quantities")

    m.T = pyo.Set(initialize=periods, ordered=True)
    m.POOLS = pyo.Set(initialize=d["pools"], dimen=2)
    m.SHIP = pyo.Set(initialize=d["ship_slots"], dimen=3)
    m.CONTRACTS = pyo.Set(initialize=sorted({c for (c, _l, _t) in d["ship_slots"]}))
    m.PROD = pyo.Set(initialize=list(d["prod"]), dimen=2)
    m.SRC = pyo.Set(initialize=list(d["source"]), dimen=3)
    m.DEM = pyo.Set(initialize=list(d["demand"]), dimen=3)

    def multiple(c, l):
        return routes.loc[(c, l), "order_multiple"]

    # ---------------- variables (all bounded, CAP-M-005) ----------------
    m.lots = pyo.Var(m.SHIP, domain=pyo.NonNegativeIntegers,
                     bounds=lambda m, c, l, t: (0, d["lane_period"][l, t]["capacity"] // multiple(c, l)))
    m.use = pyo.Var(m.SHIP, domain=pyo.Binary)
    m.contract_on = pyo.Var(m.CONTRACTS, domain=pyo.Binary)
    m.reg = pyo.Var(m.PROD, bounds=lambda m, r, t: (0, d["prod"][r, t]["regular"]))
    m.sur = pyo.Var(m.PROD, bounds=lambda m, r, t: (0, d["prod"][r, t]["surge"]))
    m.run = pyo.Var(m.PROD, domain=pyo.Binary)
    m.sreg = pyo.Var(m.SRC, bounds=lambda m, n, k, t: (0, d["source"][n, k, t]["regular"]))
    m.ssur = pyo.Var(m.SRC, bounds=lambda m, n, k, t: (0, d["source"][n, k, t]["surge"]))
    m.son = pyo.Var(m.SRC, domain=pyo.Binary)
    m.inv = pyo.Var(m.POOLS, m.T, bounds=lambda m, n, k, t: (d["safety_floor"].get((n, k, t), 0),
                                                             max(d["max_storage"][n, k], d["safety_floor"].get((n, k, t), 0))))
    m.serve = pyo.Var(m.DEM, bounds=lambda m, n, k, t: (0, d["demand"][n, k, t]))

    @m.Expression(m.SHIP)
    def qty(m, c, l, t):
        return multiple(c, l) * m.lots[c, l, t]

    @m.Expression(m.PROD)
    def out(m, r, t):
        return m.reg[r, t] + m.sur[r, t]

    @m.Expression(m.SRC)
    def src(m, n, k, t):
        return m.sreg[n, k, t] + m.ssur[n, k, t]

    # ---------------- shipping ----------------
    @m.Constraint(m.SHIP)
    def min_order(m, c, l, t):
        return m.qty[c, l, t] >= routes.loc[(c, l), "minimum_order_quantity"] * m.use[c, l, t]

    @m.Constraint(m.SHIP)
    def order_switch(m, c, l, t):
        return m.qty[c, l, t] <= d["lane_period"][l, t]["capacity"] * m.use[c, l, t]

    @m.Constraint(m.SHIP)
    def contract_activation(m, c, l, t):
        # an order can only be placed on a contract that has been activated for the horizon
        return m.use[c, l, t] <= m.contract_on[c]

    lane_period = {}
    for (c, l, t) in d["ship_slots"]:
        lane_period.setdefault((l, t), []).append((c, l, t))

    @m.Constraint(list(lane_period))
    def lane_capacity(m, l, t):
        # weekly lane capacity is shared by every contract/material using the lane
        if len(lane_period[l, t]) == 1:
            return pyo.Constraint.Skip       # already enforced by order_switch
        cap = d["lane_period"][l, t]["capacity"]
        return sum(m.qty[s] for s in lane_period[l, t]) <= cap

    # Approval share cap over the horizon: this contract's receipts <= share x every
    # receipt into the same buyer pool.
    into_pool = {}
    for s in d["ship_slots"]:
        r = routes.loc[s[:2]]
        into_pool.setdefault((r.buyer_node_id, r.material_id), []).append(s)
    capped = [c for c in m.CONTRACTS if pd.notna(d["contracts"].loc[c, "maximum_approved_share"])]

    @m.Constraint(capped)
    def approval_share(m, c):
        r = d["contracts"].loc[c]
        own = sum(m.qty[s] for s in d["ship_slots"] if s[0] == c)
        return own <= r.maximum_approved_share * sum(m.qty[s] for s in into_pool[r.buyer_node_id, r.material_id])

    # ---------------- production ----------------
    @m.Constraint(m.PROD)
    def run_switch(m, r, t):
        p = d["prod"][r, t]
        return m.out[r, t] <= (p["regular"] + p["surge"]) * m.run[r, t]

    @m.Constraint(m.PROD)
    def min_run(m, r, t):
        return m.out[r, t] >= d["recipes"].loc[r, "minimum_run_quantity"] * m.run[r, t]

    @m.Constraint(list(d["groups"]))
    def shared_regular(m, g, t):
        members = [(r, coef) for r, coef in d["groups"][g, t]["members"].items() if (r, t) in d["prod"]]
        if not members:
            return pyo.Constraint.Skip
        return sum(coef * m.reg[r, t] for r, coef in members) <= d["groups"][g, t]["regular"]

    @m.Constraint(list(d["groups"]))
    def shared_surge(m, g, t):
        members = [(r, coef) for r, coef in d["groups"][g, t]["members"].items() if (r, t) in d["prod"]]
        if not members:
            return pyo.Constraint.Skip
        return sum(coef * m.sur[r, t] for r, coef in members) <= d["groups"][g, t]["surge"]

    excl = [(g, t) for g in d["exclusive"] for t in periods]

    @m.Constraint(excl)
    def exclusive(m, g, t):
        runs = [m.run[r, t] for r in d["exclusive"][g] if (r, t) in d["prod"]]
        return sum(runs) <= 1 if len(runs) > 1 else pyo.Constraint.Skip

    # ---------------- boundary sources ----------------
    @m.Constraint(m.SRC)
    def source_switch(m, n, k, t):
        s = d["source"][n, k, t]
        return m.src[n, k, t] <= (s["regular"] + s["surge"]) * m.son[n, k, t]

    @m.Constraint(m.SRC)
    def min_supply(m, n, k, t):
        return m.src[n, k, t] >= d["source"][n, k, t]["minimum"] * m.son[n, k, t]

    # ---------------- inventory balance ----------------
    @m.Expression(m.POOLS, m.T)
    def inflow(m, n, k, t):
        key = (n, k, t)
        return (sum(m.qty[s] for s in flows["arrive"].get(key, []))
                + sum(m.out[p] for p in flows["produce"].get(key, []))
                + (m.src[key] if key in d["source"] else 0))

    @m.Expression(m.POOLS, m.T)
    def outflow(m, n, k, t):
        key = (n, k, t)
        return (sum(m.qty[s] for s in flows["ship"].get(key, []))
                + sum(m.out[r, s] * per for (r, s, per) in flows["consume"].get(key, []))
                + (m.serve[key] if key in d["demand"] else 0))

    @m.Constraint(m.POOLS, m.T)
    def balance(m, n, k, t):
        opening = m.inv[n, k, prev[t]] if prev[t] else d["opening"].get((n, k), 0)
        return m.inv[n, k, t] == opening + m.inflow[n, k, t] - m.outflow[n, k, t]

    # ---------------- objectives ----------------
    @m.Expression()
    def weighted_shortage(m):
        return sum(d["weight"][i] * (d["demand"][i] - m.serve[i]) for i in m.DEM)

    est = unit_value_estimate

    @m.Expression()
    def realised_cost(m):
        """Linear stage-2 proxy: every capitalised and non-capitalised cost the plan causes.
        Exact except insurance, duty and markup, which use the estimated unit values."""
        fx, cost = d["fx"], 0
        for (n, k, t) in m.SRC:
            s = d["source"][n, k, t]
            cost += s["unit_value"] * m.src[n, k, t] + s["premium"] * m.ssur[n, k, t]
        for (c, l, t) in m.SHIP:
            r = routes.loc[(c, l)]
            q = m.qty[c, l, t]
            rate = fx[r.freight_currency, t]
            freight = r.pays_freight * d["lane_period"][l, t]["freight"] * rate * q
            goods = est.get((r.seller_node_id, r.material_id), 0.0) * q
            duty_rate, basis = d["duty"][c, l, t]
            cost += freight
            cost += r.pays_freight * d["lane_period"][l, t]["fixed"] * rate * m.use[c, l, t]
            cost += r.fixed_order_cost * fx[r.currency, t] * m.use[c, l, t]
            cost += r.pays_insurance * r.insurance_rate_pct_of_goods * goods
            cost += r.pays_duty * duty_rate * (goods + (freight if basis == "GOODS_PLUS_FREIGHT" else 0))
        for (rid, t) in m.PROD:
            p = d["prod"][rid, t]
            node = d["recipes"].loc[rid, "node_id"]
            yld = d["recipes"].loc[rid, "yield_rate"]
            inputs = sum(est.get((node, mat), 0.0) * qpo / yld for mat, qpo in d["inputs"][rid]) * m.out[rid, t]
            base_add = ((p["conversion"] + p["overhead_variable"]) * m.out[rid, t]
                        + (p["setup"] + p["overhead_fixed"]) * m.run[rid, t])
            cost += base_add + p["surge_premium"] * m.sur[rid, t] + p["markup"] * (inputs + base_add)
        cost += sum(d["activation_eur"][c] * m.contract_on[c] for c in m.CONTRACTS)
        cost += sum(d["holding"][n, k] * m.inv[n, k, t] for (n, k) in m.POOLS for t in m.T)
        return cost

    @m.Expression()
    def tiebreak(m):
        # Surplus terminal stock plus every activation that isn't needed
        last = periods[-1]
        w = d["policy_config"]["objective"]["tiebreak_weights"]
        return (w["terminal_surplus_per_unit"] * sum(m.inv[n, k, last] for (n, k) in m.POOLS)
                + w["per_activation"] * (sum(m.use.values()) + sum(m.run.values()) + sum(m.son.values())
                                         + sum(m.contract_on.values())))

    m.stage1 = pyo.Objective(expr=m.weighted_shortage)
    m.stage2 = pyo.Objective(expr=m.realised_cost)
    m.stage3 = pyo.Objective(expr=m.tiebreak)
    m.stage2.deactivate()
    m.stage3.deactivate()
    return m


@dataclass
class StageResult:
    name: str
    status: str               # optimal / feasible_time_limited / infeasible / solver_failed
    raw: str
    objective: float = None
    bound: float = None
    seconds: float = 0.0

    @property
    def gap(self):
        if self.objective is None or self.bound is None:
            return None
        return abs(self.objective - self.bound) / max(1.0, abs(self.objective))


def _solve(m, time_limit, mip_gap, warmstart=False):
    opt = Highs()
    opt.config.warmstart = warmstart      # start from the values already in the model
    opt.config.time_limit = time_limit
    opt.config.mip_gap = mip_gap
    opt.config.load_solution = False
    start = time.time()
    res = opt.solve(m)
    seconds = time.time() - start
    tc = res.termination_condition
    has_solution = res.best_feasible_objective is not None
    if tc == TC.optimal:
        status = "optimal"
    elif has_solution and tc in (TC.maxTimeLimit, TC.maxIterations, TC.interrupted):
        status = "feasible_time_limited"
    elif tc == TC.infeasible:
        status = "infeasible"
    else:
        status = "solver_failed"
    if has_solution:
        res.solution_loader.load_vars()
    return status, str(tc), res.best_feasible_objective, res.best_objective_bound, seconds


def solve_lexicographic(m, time_limit=120, mip_gap=1e-4, stage1_lock=1e-5, stage2_rel_lock=1e-7,
                        stage3=True, stage1_time_limit=None, known_stage1=None):
    """Stage 1, lock it; stage 2, lock it; stage 3. Returns a StageResult per stage.

    A stage that hits the time limit with an incumbent is kept and labelled
    feasible_time_limited, never presented as optimal. Stage 1 (service) can have its own,
    longer time limit; `known_stage1` (a StageResult from an earlier solve of the same
    data) skips re-solving it, since the best shortage doesn't depend on cost estimates.
    """
    results = []
    if known_stage1 is not None:
        results.append(StageResult(known_stage1.name, known_stage1.status, known_stage1.raw,
                                   known_stage1.objective, known_stage1.bound, 0.0))
        best_shortage = known_stage1.objective
        m.stage1.deactivate()
        m.lock_stage1 = pyo.Constraint(expr=m.weighted_shortage <= best_shortage + stage1_lock)
        m.stage2.activate()
        return _solve_stages_2_3(m, results, time_limit, mip_gap, stage2_rel_lock, stage3)
    status, raw, obj, bound, sec = _solve(m, stage1_time_limit or time_limit, mip_gap)
    results.append(StageResult("WEIGHTED_SHORTAGE", status, raw, obj, bound, sec))
    if status in ("infeasible", "solver_failed"):
        return results
    best_shortage = pyo.value(m.weighted_shortage)
    m.stage1.deactivate()
    m.lock_stage1 = pyo.Constraint(expr=m.weighted_shortage <= best_shortage + stage1_lock)

    m.stage2.activate()
    return _solve_stages_2_3(m, results, time_limit, mip_gap, stage2_rel_lock, stage3)


def _solve_stages_2_3(m, results, time_limit, mip_gap, stage2_rel_lock, stage3):
    status, raw, obj, bound, sec = _solve(m, time_limit, mip_gap)
    results.append(StageResult("REALISED_COST_PROXY", status, raw, obj, bound, sec))
    if status in ("infeasible", "solver_failed"):
        return results
    if not stage3:
        return results
    best_cost = pyo.value(m.realised_cost)
    m.stage2.deactivate()
    m.lock_stage2 = pyo.Constraint(expr=m.realised_cost <= best_cost + max(1e-3, stage2_rel_lock * abs(best_cost)))

    # Keep the stage-2 plan: if stage 3 finds nothing in time, fall back to it.
    saved = [(v, v.value) for v in m.component_data_objects(pyo.Var)]
    m.stage3.activate()
    status, raw, obj, bound, sec = _solve(m, time_limit, mip_gap, warmstart=True)
    if status in ("infeasible", "solver_failed"):
        for v, val in saved:
            v.set_value(val, skip_validation=True)
        status, obj = "skipped_kept_stage_2", pyo.value(m.tiebreak)
    results.append(StageResult("SURPLUS_AND_ACTIVATION_TIEBREAK", status, raw, obj, bound, sec))
    return results


def polish(m, stage2_rel_lock=1e-7):
    """Fix every integer/binary at its rounded value and re-solve the continuous LP.

    The MILP solver accepts integers within ~1e-6 of a whole number. Rounding them
    afterwards (2.9999999 lots -> 3) would move quantities and could leave a pool a few
    thousandths of a unit negative. Re-solving the three stages as an LP with the
    integers fixed makes every continuous quantity exactly consistent with them.
    """
    for var in m.component_data_objects(pyo.Var):
        if var.is_integer() or var.is_binary():
            var.fix(round(var.value or 0))
    for name in ("lock_stage1", "lock_stage2"):
        if hasattr(m, name):
            m.del_component(name)
    m.stage1.activate()
    m.stage2.deactivate()
    m.stage3.deactivate()
    return solve_lexicographic(m, time_limit=600, mip_gap=0, stage1_lock=1e-8, stage2_rel_lock=stage2_rel_lock)


def fixed_plan(d, m):
    """Read the solved plan into plain numbers (integers rounded, tiny values zeroed)."""
    def clean(x):
        return 0.0 if abs(x) < 1e-7 else x

    q = {"ship": {}, "lots": {}, "reg": {}, "sur": {}, "sreg": {}, "ssur": {}}
    for s in m.SHIP:
        lots = round(pyo.value(m.lots[s]))
        if lots > 0:
            q["lots"][s] = lots
            q["ship"][s] = lots * d["routes"].loc[s[:2], "order_multiple"]
    for p in m.PROD:
        reg, sur = clean(pyo.value(m.reg[p])), clean(pyo.value(m.sur[p]))
        if reg + sur > 0:
            q["reg"][p], q["sur"][p] = reg, sur
    q["out"] = {p: q["reg"][p] + q["sur"][p] for p in q["reg"]}
    for s in m.SRC:
        reg, sur = clean(pyo.value(m.sreg[s])), clean(pyo.value(m.ssur[s]))
        if reg + sur > 0:
            q["sreg"][s], q["ssur"][s] = reg, sur
    q["src"] = {s: q["sreg"][s] + q["ssur"][s] for s in q["sreg"]}
    # served can exceed demand by solver round-off (~1e-12); clip so shortage is never negative
    q["serve"] = {i: min(d["demand"][i], clean(pyo.value(m.serve[i]))) for i in m.DEM}
    q["active"] = sorted({c for (c, _l, _t) in q["ship"]})
    return recompute_quantities(d, q)


def recompute_quantities(d, q):
    """Roll pool quantities forward from the plan's flows (not from solver inventory values,
    so rounding the integers can't leave a hidden imbalance)."""
    flows, periods = d["flows"], d["periods"]
    q["pool"], q["inv"], q["out_flow"] = {}, {}, {}
    for (n, k) in d["pools"]:
        closing = d["opening"].get((n, k), 0.0)
        for t in periods:
            key = (n, k, t)
            inflow = (sum(q["ship"].get(s, 0) for s in flows["arrive"].get(key, []))
                      + sum(q["out"].get(p, 0) for p in flows["produce"].get(key, []))
                      + q["src"].get(key, 0))
            outflow = (sum(q["ship"].get(s, 0) for s in flows["ship"].get(key, []))
                       + sum(q["out"].get((r, s), 0) * per for (r, s, per) in flows["consume"].get(key, []))
                       + q["serve"].get(key, 0))
            q["pool"][key] = closing + inflow
            q["out_flow"][key] = outflow
            closing = closing + inflow - outflow
            if abs(closing) < 1e-7:      # LP round-off after polishing is ~1e-9
                closing = 0.0
            q["inv"][key] = closing
    return q


# =============================================================================
# Layer 2: values (LP; quantities are constants so every equation is linear)
# =============================================================================
def build_value_model(d, q):
    routes, periods, recipes, fx = d["routes"], d["periods"], d["recipes"], d["fx"]
    prev = {t: (periods[i - 1] if i > 0 else None) for i, t in enumerate(periods)}
    v = pyo.ConcreteModel("Network values")
    v.POOLS = pyo.Set(initialize=d["pools"], dimen=2)
    v.T = pyo.Set(initialize=periods, ordered=True)
    v.SHIP = pyo.Set(initialize=list(q["ship"]), dimen=3)
    v.PROD = pyo.Set(initialize=list(q["out"]), dimen=2)

    v.unit_cost = pyo.Var(v.POOLS, v.T, bounds=(0, VALUE_BOUND))
    v.pool_value = pyo.Var(v.POOLS, v.T, bounds=(0, VALUE_BOUND))
    v.closing_value = pyo.Var(v.POOLS, v.T, bounds=(0, VALUE_BOUND))
    v.receipt_value = pyo.Var(v.SHIP, bounds=(0, VALUE_BOUND))
    v.output_value = pyo.Var(v.PROD, bounds=(0, VALUE_BOUND))

    # ---- Rule 1: source (EXTERNAL_PURCHASE and source-stage SURGE) ----
    v.purchase = {s: d["source"][s]["unit_value"] * qty for s, qty in q["src"].items()}
    v.source_surge = {s: d["source"][s]["premium"] * q["ssur"][s] for s in q["src"]}

    # ---- Rule 2: receive ----
    @v.Expression(v.SHIP)
    def goods(v, c, l, t):
        # Every shipment leaves its seller's pool at that pool's ONE unit cost, boundary
        # pools included (the external price entered the pool at source).
        r = routes.loc[(c, l)]
        return q["ship"][c, l, t] * v.unit_cost[r.seller_node_id, r.material_id, t]

    @v.Expression(v.SHIP)
    def freight(v, c, l, t):
        r = routes.loc[(c, l)]
        return r.pays_freight * d["lane_period"][l, t]["freight"] * fx[r.freight_currency, t] * q["ship"][c, l, t]

    @v.Expression(v.SHIP)
    def insurance(v, c, l, t):
        r = routes.loc[(c, l)]
        return r.pays_insurance * r.insurance_rate_pct_of_goods * v.goods[c, l, t]

    @v.Expression(v.SHIP)
    def duty(v, c, l, t):
        r = routes.loc[(c, l)]
        rate, basis = d["duty"][c, l, t]
        return r.pays_duty * rate * (v.goods[c, l, t] + (v.freight[c, l, t] if basis == "GOODS_PLUS_FREIGHT" else 0))

    @v.Expression(v.SHIP)
    def fixed_shipment(v, c, l, t):
        r = routes.loc[(c, l)]
        return r.pays_freight * d["lane_period"][l, t]["fixed"] * fx[r.freight_currency, t]

    @v.Expression(v.SHIP)
    def fixed_order(v, c, l, t):
        r = routes.loc[(c, l)]
        return r.fixed_order_cost * fx[r.currency, t]

    @v.Constraint(v.SHIP)
    def receipt(v, c, l, t):
        return v.receipt_value[c, l, t] == (v.goods[c, l, t] + v.freight[c, l, t] + v.insurance[c, l, t]
                                            + v.duty[c, l, t] + v.fixed_shipment[c, l, t] + v.fixed_order[c, l, t])

    # ---- Rule 4: make ----
    @v.Expression(v.PROD)
    def input_value(v, r, t):
        rec = recipes.loc[r]
        return sum(v.unit_cost[rec.node_id, mat, t] * q["out"][r, t] * qpo / rec.yield_rate
                   for mat, qpo in d["inputs"][r])

    @v.Expression(v.PROD)
    def conversion(v, r, t):
        return d["prod"][r, t]["conversion"] * q["out"][r, t]

    @v.Expression(v.PROD)
    def setup(v, r, t):
        return d["prod"][r, t]["setup"]

    @v.Expression(v.PROD)
    def overhead(v, r, t):
        p = d["prod"][r, t]
        return p["overhead_fixed"] + p["overhead_variable"] * q["out"][r, t]

    @v.Expression(v.PROD)
    def markup(v, r, t):
        # applied once, to input + conversion + setup + overhead; never to surge
        return d["prod"][r, t]["markup"] * (v.input_value[r, t] + v.conversion[r, t] + v.setup[r, t] + v.overhead[r, t])

    @v.Expression(v.PROD)
    def surge(v, r, t):
        return d["prod"][r, t]["surge_premium"] * q["sur"][r, t]

    @v.Constraint(v.PROD)
    def transformation(v, r, t):
        return v.output_value[r, t] == (v.input_value[r, t] + v.conversion[r, t] + v.setup[r, t]
                                        + v.overhead[r, t] + v.markup[r, t] + v.surge[r, t])

    # ---- Rule 3: pool ----
    flows = d["flows"]

    @v.Constraint(v.POOLS, v.T)
    def pool_value_balance(v, n, k, t):
        key = (n, k, t)
        opening = v.closing_value[n, k, prev[t]] if prev[t] else d["opening_value"].get((n, k), 0)
        return v.pool_value[key] == (opening
                                     + sum(v.receipt_value[s] for s in flows["arrive"].get(key, []) if s in q["ship"])
                                     + sum(v.output_value[p] for p in flows["produce"].get(key, []) if p in q["out"])
                                     + v.purchase.get(key, 0) + v.source_surge.get(key, 0))

    @v.Constraint(v.POOLS, v.T)
    def average_cost(v, n, k, t):
        qty = q["pool"][n, k, t]
        if qty < EPS:
            return v.unit_cost[n, k, t] == 0
        return v.pool_value[n, k, t] == v.unit_cost[n, k, t] * qty

    # ---- Rule 5: leave ----
    @v.Constraint(v.POOLS, v.T)
    def closing(v, n, k, t):
        return v.closing_value[n, k, t] == v.unit_cost[n, k, t] * q["inv"][n, k, t]

    @v.Expression()
    def served_value(v):
        return sum(v.unit_cost[i] * qty for i, qty in q["serve"].items())

    @v.Expression()
    def terminal_closing_value(v):
        return sum(v.closing_value[n, k, periods[-1]] for (n, k) in v.POOLS)

    v.obj = pyo.Objective(expr=0)
    return v


def solve_values(v):
    opt = Highs()
    opt.config.load_solution = False
    res = opt.solve(v)
    if res.termination_condition == TC.optimal:
        res.solution_loader.load_vars()
        return "optimal"
    return str(res.termination_condition)


# =============================================================================
# Ledger: every realised cost exactly once
# =============================================================================
CAPITALISED = ["EXTERNAL_PURCHASE", "FREIGHT", "DUTY", "INSURANCE", "FIXED_ORDER", "FIXED_SHIPMENT",
               "CONVERSION", "SETUP", "OVERHEAD", "SURGE", "MARKUP"]
NON_CAPITALISED = ["HOLDING", "ACTIVATION", "SHORTAGE"]


def ledger_entries(d, q, v):
    """One row per (component, entity, period) with its EUR amount and local amount."""
    rows = []
    fx, routes = d["fx"], d["routes"]

    def add(comp, etype, eid, t, eur, currency="EUR", local=None):
        if abs(eur) > 1e-9:
            rows.append({"cost_component": comp, "entity_type": etype, "entity_id": eid, "period_id": t,
                         "amount_eur": eur, "currency": currency,
                         "amount_local": eur if local is None else local})

    for (n, k, t), amount in v.purchase.items():
        add("EXTERNAL_PURCHASE", "SOURCE_POOL", f"{n}|{k}", t, amount)
    for (n, k, t), amount in v.source_surge.items():
        add("SURGE", "SOURCE_POOL", f"{n}|{k}", t, amount)
    for s in v.SHIP:
        c, l, t = s
        r = routes.loc[(c, l)]
        rid = f"{c}|{l}|{t}"
        add("FREIGHT", "ROUTE", rid, t, pyo.value(v.freight[s]), r.freight_currency,
            pyo.value(v.freight[s]) / fx[r.freight_currency, t])
        add("DUTY", "ROUTE", rid, t, pyo.value(v.duty[s]))
        add("INSURANCE", "ROUTE", rid, t, pyo.value(v.insurance[s]))
        add("FIXED_SHIPMENT", "ROUTE", rid, t, pyo.value(v.fixed_shipment[s]), r.freight_currency,
            pyo.value(v.fixed_shipment[s]) / fx[r.freight_currency, t])
        add("FIXED_ORDER", "ROUTE", rid, t, pyo.value(v.fixed_order[s]), r.currency, r.fixed_order_cost)
    for p in v.PROD:
        r, t = p
        cur = d["prod"][p]["currency"]
        for comp, expr in [("CONVERSION", v.conversion), ("SETUP", v.setup), ("OVERHEAD", v.overhead),
                           ("MARKUP", v.markup), ("SURGE", v.surge)]:
            eur = pyo.value(expr[p])
            local = eur if comp == "MARKUP" else eur / fx[cur, t]
            add(comp, "RECIPE_RUN", f"{r}|{t}", t, eur, "EUR" if comp == "MARKUP" else cur, local)
    for (n, k, t), qty in q["inv"].items():
        add("HOLDING", "POOL", f"{n}|{k}", t, qty * d["holding"][n, k])
    first = d["periods"][0]
    for c in q["active"]:
        r = d["contracts"].loc[c]
        add("ACTIVATION", "CONTRACT", c, first, d["activation_eur"][c], r.currency, r.horizon_activation_cost)
    for i, served in q["serve"].items():
        add("SHORTAGE", "DEMAND", "|".join(i[:2]), i[2], (d["demand"][i] - served) * d["penalty"][i])
    return rows


def component_totals(rows):
    totals = {c: 0.0 for c in CAPITALISED + NON_CAPITALISED}
    for row in rows:
        totals[row["cost_component"]] += row["amount_eur"]
    return totals


# =============================================================================
# The full heuristic run
# =============================================================================
@dataclass
class Run:
    d: dict
    q: dict
    v: object
    stages: list
    stage1: float
    stage2: float           # EXACT: served + closing + activation + holding
    tiebreak: float
    totals: dict
    iterations: list = field(default_factory=list)
    seconds: float = 0.0


def initial_estimate(d):
    """Starting unit values: the pool's opening book cost, else the mean opening cost of the
    same material elsewhere, else its boundary source value."""
    by_material = {}
    for (n, k), uc in d["opening_unit_cost"].items():
        by_material.setdefault(k, []).append(uc)
    est = {}
    for (n, k) in d["pools"]:
        if d["opening"].get((n, k), 0) > 0:
            est[n, k] = d["opening_unit_cost"][n, k]
        elif k in by_material:
            est[n, k] = sum(by_material[k]) / len(by_material[k])
        else:
            quotes = [s["unit_value"] for (sn, sk, _t), s in d["source"].items() if (sn, sk) == (n, k)]
            est[n, k] = sum(quotes) / len(quotes) if quotes else 0.0
    return est


def update_estimate(d, q, v, est):
    new = dict(est)
    for (n, k) in d["pools"]:
        live = [pyo.value(v.unit_cost[n, k, t]) for t in d["periods"] if q["pool"][n, k, t] > 1e-6]
        if live:
            new[n, k] = sum(live) / len(live)
    return new


def evaluate(d, q):
    """Layer 2 on a fixed plan, then the exact stage values."""
    v = build_value_model(d, q)
    status = solve_values(v)
    if status != "optimal":
        raise RuntimeError(f"Value equations did not solve ({status}): an accounting rule is inconsistent")
    totals = component_totals(ledger_entries(d, q, v))
    stage2 = (pyo.value(v.served_value) + pyo.value(v.terminal_closing_value)
              + totals["ACTIVATION"] + totals["HOLDING"])
    return v, totals, stage2


def run(source, iterations=3, time_limit=120, mip_gap=1e-4, log=print, policy=None, stage1_time_limit=600):
    start = time.time()
    d = load_data(source, policy)
    est = initial_estimate(d)
    best = None
    history = []
    stage1 = None              # solved once (iteration 1), then reused
    for i in range(iterations):
        m = build_model(d, est)
        stages = solve_lexicographic(m, time_limit=time_limit, mip_gap=mip_gap, stage1_lock=1e-8,
                                     stage2_rel_lock=d["policy_config"]["objective"]["stage_2_lock_relative"],
                                     stage1_time_limit=stage1_time_limit, known_stage1=stage1)
        if stage1 is None and stages and stages[0].status not in ("infeasible", "solver_failed"):
            stage1 = stages[0]
            if stage1.status != "optimal":
                log(f"stage 1 stopped at its {stage1_time_limit:.0f}s limit: weighted shortage {stage1.objective:.4f}, "
                    f"bound {stage1.bound}; the shortage is NOT proven minimal")
        if not any(s.status in ("infeasible", "solver_failed") for s in stages):
            polished = polish(m, d["policy_config"]["objective"]["stage_2_lock_relative"])
            if any(s.status != "optimal" for s in polished):
                stages = stages + polished          # surfaces the failure below
        if any(s.status in ("infeasible", "solver_failed") for s in stages):
            log(f"iteration {i + 1}: {[(s.name, s.status) for s in stages]}")
            if best is None:
                raise RuntimeError(f"No feasible plan: {[(s.name, s.status) for s in stages]}")
            break
        q = fixed_plan(d, m)
        v, totals, stage2 = evaluate(d, q)
        shortage = sum(d["weight"][i] * (d["demand"][i] - q["serve"][i]) for i in d["demand"])
        history.append({"iteration": i + 1, "proxy": pyo.value(m.realised_cost), "stage2": stage2,
                        "stages": [(s.name, s.status, s.objective, s.bound, round(s.seconds, 1)) for s in stages]})
        log(f"iteration {i + 1}: shortage {shortage:.6f}  stage 2 {stage2:,.2f}  "
            f"(proxy {pyo.value(m.realised_cost):,.2f})  {[(s.name, s.status) for s in stages]}")
        if best is None or stage2 < best.stage2 - 1e-6:
            best = Run(d, q, v, stages, shortage, stage2, pyo.value(m.tiebreak), totals)
        est = update_estimate(d, q, v, est)
    best.iterations = history
    best.seconds = time.time() - start
    return best


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "BASE"
    r = run(DATASETS / name / "data")
    print(f"\nBest: weighted shortage {r.stage1:.6f}, stage 2 {r.stage2:,.2f} EUR, {r.seconds:.0f}s")
    for comp, total in r.totals.items():
        print(f"  {comp:<18} {total:>14,.2f}")
