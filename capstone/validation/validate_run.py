"""Independent run validator (CAP-V-003, plan Day 8 "must be separate code from the model").

Reads ONLY the supplied input CSVs and a run's output files. It imports nothing from
capstone.model: every rule is re-implemented here from the specification, so a bug in
the model can't hide itself by being repeated in the check.

It checks:
  1. schema    every output file against schemas/required_outputs
  2. physical  pool roll-forward, cross-file flow totals, timing, lots, MOQ, capacity,
               shared capacity, exclusivity, storage, HARD safety stock, approval share,
               demand
  3. values    receipt, transformation, pool, unit cost, closing and served value
               recomputed from leg-local facts; exactly-once ledger; value conservation;
               lineage totals
  4. stages    stage 1 and stage 2 recomputed from the files (and the BASE benchmark,
               when the dataset is BASE)

Writes evaluation/constraint_report.csv and evaluation/reconciliation_summary.json.

Run:  python -m capstone.validation.validate_run <run_dir> [DATASET]
"""
import csv
import json
import math
import sys
from pathlib import Path

import jsonschema
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
SCHEMAS = REPO / "schemas" / "required_outputs"
BENCHMARK = REPO / "reference" / "base_benchmark" / "benchmark_contract.json"

# Controlled tolerances from the benchmark contract: max(absolute, relative x scale)
TOL = {"quantity": (1e-5, 1e-7), "value": (1e-3, 1e-7), "unit_cost": (1e-5, 1e-7), "integrality": (1e-6, 0.0)}

FILES = {
    "solution/orders.csv": "orders", "solution/shipments.csv": "shipments",
    "solution/production.csv": "production",
    "solution/inventory_cost_rollforward.csv": "inventory_cost_rollforward",
    "solution/demand_service.csv": "demand_service",
    "solution/cost_component_ledger.csv": "cost_component_ledger",
    "solution/cost_lineage.csv": "cost_lineage",
    "evaluation/constraint_report.csv": "constraint_report",
    "evaluation/reconciliation_summary.json": "reconciliation_summary",
    "evaluation/metrics.json": "metrics",
    "evaluation/run_metadata.json": "run_metadata",
}


# =============================================================================
# Schema checks
# =============================================================================
def _typed(value, spec):
    """Turn one CSV cell into the JSON type its schema expects."""
    types = spec.get("type", "string")
    types = types if isinstance(types, list) else [types]
    if value == "" and "null" in types:
        return None
    if "boolean" in types:
        return {"true": True, "false": False}.get(value.lower(), value)
    if "integer" in types:
        try:
            return int(value)
        except ValueError:
            return value
    if "number" in types:
        try:
            return float(value)
        except ValueError:
            return value
    return value


def check_schemas(run_dir, names=None):
    """Return {file: [error messages]} for every output file that exists."""
    errors = {}
    for rel, schema_name in FILES.items():
        if names and rel not in names:
            continue
        path = run_dir / rel
        if not path.exists():
            errors[rel] = ["missing"]
            continue
        schema = json.loads((SCHEMAS / f"{schema_name}.schema.json").read_text())
        if rel.endswith(".json"):
            doc = json.loads(path.read_text())
        else:
            props = schema["items"]["properties"]
            with path.open() as f:
                reader = csv.DictReader(f)
                if set(reader.fieldnames or []) != set(props):
                    errors[rel] = [f"columns differ from schema: {sorted(set(reader.fieldnames or []) ^ set(props))}"]
                    continue
                doc = [{k: _typed(v, props[k]) for k, v in row.items()} for row in reader]
        found = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.path))
        if found:
            errors[rel] = [f"{list(e.path)[:2]}: {e.message[:120]}" for e in found[:5]]
    return errors


# =============================================================================
# Disruption impacts, read independently from the specification (not the model's code)
# =============================================================================
class Disruptions:
    """Per-period factors from disruption_impacts.csv: availability=false zeroes capacity,
    multipliers scale capacity / lane capacity / transit days / cost / demand within
    [start, end]; target_material_id narrows a node impact; overlapping rows multiply."""

    def __init__(self, load, nodes):
        scen = load("disruption_scenarios")
        active = set(scen.loc[scen["active_flag"].astype(bool), "scenario_id"])
        orgs = load("supplier_organisations").set_index("supplier_id")
        self.rows = []
        for r in load("disruption_impacts").itertuples():
            if r.scenario_id not in active:
                continue
            if isinstance(r.replacement_field, str) and r.replacement_field:
                raise ValueError(f"{r.impact_id}: replacement impacts are not supported")
            kind, target = r.target_entity_type, r.target_entity_id
            if kind == "NODE":
                where = {target}
            elif kind == "ORGANISATION":
                where = set(nodes.index[nodes["supplier_id"] == target])
            elif kind == "PARENT_GROUP":
                group = set(orgs.index[orgs["parent_group_id"] == target]) | {target}
                where = set(nodes.index[nodes["supplier_id"].isin(group)])
            elif kind == "REGION":
                where = set(nodes.index[nodes["region_code"] == target])
            else:
                where = set()
            text = lambda v: v if isinstance(v, str) and v else None
            self.rows.append({"kind": kind, "target": target, "nodes": where, "material": text(r.target_material_id),
                              "component": text(r.target_cost_component), "start": r.start_period_id,
                              "end": r.end_period_id, "available": bool(r.availability_flag),
                              "capacity": r.capacity_multiplier, "lane": r.lane_capacity_multiplier,
                              "transit": r.transit_time_multiplier, "cost": r.cost_multiplier,
                              "demand": r.demand_multiplier})

    def factor(self, t, field, applies, zero_if_unavailable=True):
        f = 1.0
        for r in self.rows:
            if r["start"] <= t <= r["end"] and applies(r):
                f *= r[field] if (r["available"] or not zero_if_unavailable) else 0.0
        return f

    def at_node(self, r, node, material):
        node_kind = r["kind"] in ("NODE", "ORGANISATION", "PARENT_GROUP", "REGION")
        return (node_kind and node in r["nodes"] and r["material"] in (None, material)) or (
            r["kind"] == "MATERIAL" and r["target"] == material)

    def source(self, node, material, t):
        return self.factor(t, "capacity", lambda r: self.at_node(r, node, material))

    def recipe(self, recipe, node, output, t):
        return self.factor(t, "capacity", lambda r: self.at_node(r, node, output)
                           or (r["kind"] == "RECIPE" and r["target"] == recipe))

    def lane(self, lane, t, field, component=None):
        on_lane = lambda r: r["kind"] == "LANE" and r["target"] == lane
        if field == "cost":
            allowed = {None: {"FREIGHT", "FIXED_SHIPMENT"}, "FREIGHT": {"FREIGHT"}, "FIXED_SHIPMENT": {"FIXED_SHIPMENT"}}
            return self.factor(t, "cost", lambda r: on_lane(r) and component in allowed.get(r["component"], set()),
                               zero_if_unavailable=False)
        return self.factor(t, field, on_lane, zero_if_unavailable=(field == "lane"))

    def demand(self, plant, material, t):
        return self.factor(t, "demand", lambda r: r["kind"] == "TERMINAL_DEMAND" and r["target"] == f"{plant}|{material}",
                           zero_if_unavailable=False)

    def cost(self, t, component, applies):
        return self.factor(t, "cost", lambda r: r["component"] in (None, component) and applies(r),
                           zero_if_unavailable=False)


# =============================================================================
# The independent recomputation
# =============================================================================
class Checker:
    def __init__(self):
        self.counts = {"quantity": 0, "value": 0, "unit_cost": 0, "integrality": 0, "bound": 0}
        self.worst = {"quantity": 0.0, "value": 0.0, "unit_cost": 0.0, "integrality": 0.0, "bound": 0.0}
        self.failures = []
        self.report = []           # constraint_report rows

    def eq(self, kind, label, actual, expected):
        """An equality: |actual - expected| within the controlled tolerance."""
        self.counts[kind] += 1
        res = abs(actual - expected)
        self.worst[kind] = max(self.worst[kind], res)
        a, r = TOL[kind]
        if res > max(a, r * max(abs(actual), abs(expected))):
            self.failures.append(f"{kind}: {label}: {actual:.10g} vs {expected:.10g}")

    def bound(self, family, etype, eid, period, lhs, sense, rhs, hard=True, kind="quantity"):
        """An inequality; also becomes one constraint_report row."""
        if sense == "<=":
            slack = rhs - lhs
        elif sense == ">=":
            slack = lhs - rhs
        else:
            slack = -abs(lhs - rhs)
        a, r = TOL[kind]
        violation = max(0.0, -slack)
        if hard:
            self.counts["bound"] += 1
            self.worst["bound"] = max(self.worst["bound"], violation)
            if violation > max(a, r * max(abs(lhs), abs(rhs))):
                self.failures.append(f"bound: {family} {eid} {period}: {lhs:.10g} {sense} {rhs:.10g}")
        self.report.append({"constraint_family": family, "entity_type": etype, "entity_id": eid,
                            "period_id": period, "lhs_value": lhs, "sense": sense, "rhs_value": rhs,
                            "slack": slack, "bound_or_dual_value": None, "violation_amount": violation,
                            "hard_constraint_flag": hard})


def validate(run_dir, data_dir):
    run_dir, data_dir = Path(run_dir), Path(data_dir)
    load = lambda t: pd.read_csv(data_dir / f"{t}.csv")
    out = lambda f: pd.read_csv(run_dir / "solution" / f)
    ck = Checker()

    periods = load("planning_calendar").sort_values("period_number")["period_id"].tolist()
    idx = {t: i for i, t in enumerate(periods)}
    fx = {(r.currency, r.period_id): r.eur_per_currency_unit for r in load("fx_rates").itertuples()}
    for t in periods:
        fx.setdefault(("EUR", t), 1.0)
    nodes = load("network_nodes").set_index("node_id")
    mats = load("materials").set_index("material_id")
    inc = load("incoterm_rules").set_index("incoterm_code")
    apr = load("material_flow_approvals").set_index("approval_id")
    ctr = load("supply_contracts").set_index("contract_id")

    # The run's policy: approved exceptions change eligibility, and a resilience lever can
    # make SOFT safety stock binding. Read from the run's own inputs, never from the model.
    policy_path = run_dir / "inputs" / "policy_configuration.json"
    policy = json.loads(policy_path.read_text())["content"] if policy_path.exists() else None
    for e in (policy or {}).get("exceptions", []):
        table = apr if e["master"] == "material_flow_approvals" else ctr
        value = table.at[e["business_key"], e["field"]]
        if (None if pd.isna(value) else value) != e["original_value"]:
            ck.failures.append(f"bound: exception {e['exception_id']} original value doesn't match the input data")
        table.at[e["business_key"], e["field"]] = e["effective_value"]
    ctr_by_apr = {r.approval_id: c for c, r in ctr.iterrows()}
    lanes = load("shipping_lanes").set_index("lane_id")
    rec = load("transformation_recipes").set_index("recipe_id")
    inputs = load("transformation_inputs")
    tcap = load("transformation_capacity").set_index(["recipe_id", "period_id"])
    conv = load("conversion_costs").set_index(["recipe_id", "period_id"])
    scap = load("source_capacity").set_index(["node_id", "material_id", "period_id"])
    pol = load("inventory_policies").set_index(["node_id", "material_id"])
    opening = load("opening_inventory").set_index(["node_id", "material_id"])
    demand = load("terminal_demand").set_index(["plant_id", "material_id", "period_id"])
    dis = Disruptions(load, nodes)
    demand["demand_quantity"] = [q * dis.demand(p, m, t) for (p, m, t), q in demand["demand_quantity"].items()]
    prices = load("external_source_prices").set_index(["contract_id", "period_id"])
    duty = load("import_duty_rates")

    ship, prod, roll = out("shipments.csv"), out("production.csv"), out("inventory_cost_rollforward.csv")
    serv, orders, ledger = out("demand_service.csv"), out("orders.csv"), out("cost_component_ledger.csv")
    lineage = out("cost_lineage.csv")

    roll = roll.set_index(["node_id", "material_id", "period_id"])
    uc = roll["pool_unit_cost_eur"].to_dict()

    # ------------------------------------------------------------------ shipments
    arrive_q, ship_q, arrive_v = {}, {}, {}
    lane_load, contract_q, buyer_pool_q = {}, {}, {}
    totals = {k: 0.0 for k in ["FREIGHT", "DUTY", "INSURANCE", "FIXED_SHIPMENT", "FIXED_ORDER"]}
    used_contracts = set()
    for s in ship.itertuples():
        a = apr.loc[s.approval_id]
        c = ctr_by_apr[s.approval_id]
        cr, ln, ic = ctr.loc[c], lanes.loc[s.lane_id], inc.loc[ctr.loc[c, "incoterm_code"]]
        t = s.dispatch_period_id
        label = f"{c}|{s.lane_id}|{t}"
        used_contracts.add(c)
        # eligibility and routing
        ok = (a.approval_status != "SUSPENDED" and bool(cr.active_flag) and bool(ic.active_flag)
              and bool(ln.active_flag) and a.valid_from_period <= t <= a.valid_to_period
              and cr.effective_from_period <= t <= cr.effective_to_period
              and (ln.origin_node_id, ln.destination_node_id) == (a.seller_node_id, a.buyer_node_id)
              and s.material_id == a.material_id)
        ck.bound("ROUTE_ELIGIBILITY", "ROUTE", label, t, 1.0 if ok else 0.0, ">=", 1.0)
        lead = math.ceil((cr.contract_handling_days + ln.base_transit_days * dis.lane(s.lane_id, t, "transit")) / 7)
        ck.bound("LEAD_TIME", "ROUTE", label, t, float(idx[s.arrival_period_id]), "=", float(idx[t] + lead))
        lots = s.quantity / cr.order_multiple
        ck.counts["integrality"] += 1
        ck.worst["integrality"] = max(ck.worst["integrality"], abs(lots - round(lots)))
        if abs(lots - round(lots)) > TOL["integrality"][0]:
            ck.failures.append(f"integrality: {label} {s.quantity} not a multiple of {cr.order_multiple}")
        ck.bound("MINIMUM_ORDER_QUANTITY", "ROUTE", label, t, s.quantity, ">=", cr.minimum_order_quantity)
        lane_load[s.lane_id, t] = lane_load.get((s.lane_id, t), 0.0) + s.quantity
        contract_q[c] = contract_q.get(c, 0.0) + s.quantity
        bp = (a.buyer_node_id, a.material_id)
        buyer_pool_q[bp] = buyer_pool_q.get(bp, 0.0) + s.quantity
        ship_q[a.seller_node_id, a.material_id, t] = ship_q.get((a.seller_node_id, a.material_id, t), 0.0) + s.quantity
        k_arr = (a.buyer_node_id, a.material_id, s.arrival_period_id)
        arrive_q[k_arr] = arrive_q.get(k_arr, 0.0) + s.quantity
        arrive_v[k_arr] = arrive_v.get(k_arr, 0.0) + s.receipt_value_eur

        # receipt value from leg-local facts
        seller_uc = uc[a.seller_node_id, a.material_id, t]
        ck.eq("unit_cost", f"{label} source unit cost", s.source_pool_unit_cost_eur, seller_uc)
        goods = s.quantity * seller_uc
        ck.eq("value", f"{label} dispatched value", s.dispatched_value_eur, goods)
        rate = fx[ln.freight_currency, t]
        freight = (ic.buyer_pays_main_carriage * ln.variable_freight_cost_per_unit
                   * dis.lane(s.lane_id, t, "cost", "FREIGHT") * rate * s.quantity)
        rule = duty[(duty.origin_country_code == nodes.loc[a.seller_node_id, "country_code"])
                    & (duty.destination_country_code == nodes.loc[a.buyer_node_id, "country_code"])
                    & (duty.material_family == mats.loc[a.material_id, "material_family"])
                    & (duty.effective_from_period <= t) & (duty.effective_to_period >= t)]
        if len(rule) > 1:
            ck.failures.append(f"value: {label} matches {len(rule)} duty rules")
        duty_eur = 0.0
        if len(rule):
            base = goods + (freight if rule.customs_value_basis.iloc[0] == "GOODS_PLUS_FREIGHT" else 0.0)
            duty_eur = ic.buyer_pays_import_duty * rule.duty_rate.iloc[0] * base
        insurance = ic.buyer_pays_insurance * ln.insurance_rate_pct_of_goods * goods
        fixed_ship = (ic.buyer_pays_main_carriage * ln.fixed_shipment_cost
                      * dis.lane(s.lane_id, t, "cost", "FIXED_SHIPMENT") * rate)
        fixed_order = cr.fixed_order_cost * fx[cr.currency, t]
        for name, got, want in [("freight", s.freight_eur, freight), ("duty", s.duty_eur, duty_eur),
                                ("insurance", s.insurance_eur, insurance),
                                ("fixed shipment", s.fixed_shipment_addition_eur, fixed_ship)]:
            ck.eq("value", f"{label} {name}", got, want)
        ck.eq("value", f"{label} receipt value", s.receipt_value_eur,
              goods + freight + duty_eur + insurance + fixed_ship + fixed_order)
        for k, val in [("FREIGHT", freight), ("DUTY", duty_eur), ("INSURANCE", insurance),
                       ("FIXED_SHIPMENT", fixed_ship), ("FIXED_ORDER", fixed_order)]:
            totals[k] += val

    for (l, t), q in lane_load.items():
        ck.bound("LANE_CAPACITY", "LANE", l, t, q, "<=", float(lanes.loc[l, "weekly_capacity"]) * dis.lane(l, t, "lane"))
    for c, q in contract_q.items():
        a = apr.loc[ctr.loc[c, "approval_id"]]
        if pd.notna(a.maximum_approved_share):
            ck.bound("APPROVAL_SHARE", "CONTRACT", c, None, q, "<=",
                     a.maximum_approved_share * buyer_pool_q[a.buyer_node_id, a.material_id])

    # ------------------------------------------------------------------ orders agree with shipments
    for o in orders.itertuples():
        if o.order_active:
            q = sum(r.quantity for r in ship.itertuples()
                    if ctr_by_apr[r.approval_id] == o.contract_id and r.dispatch_period_id == o.dispatch_period_id)
            ck.eq("quantity", f"order {o.contract_id} {o.dispatch_period_id}", o.order_quantity, q)
            ck.eq("quantity", f"order lots {o.contract_id}", o.order_lots * ctr.loc[o.contract_id, "order_multiple"], q)

    # ------------------------------------------------------------------ production
    made_q, made_v, consumed = {}, {}, {}
    group_load = {}
    for p in prod.itertuples():
        r, t = p.recipe_id, p.period_id
        rr = rec.loc[r]
        label = f"{r}|{t}"
        ck.bound("RECIPE_ELIGIBILITY", "RECIPE", r, t,
                 1.0 if (bool(rr.active_flag) and rr.effective_from_period <= t <= rr.effective_to_period
                         and rr.node_id == p.node_id) else 0.0, ">=", 1.0)
        ck.eq("quantity", f"{label} output = regular + surge", p.output_quantity,
              p.regular_capacity_used + p.surge_capacity_used)
        ck.bound("MINIMUM_RUN", "RECIPE", r, t, p.output_quantity, ">=", float(rr.minimum_run_quantity))
        tc = tcap.loc[(r, t)]
        up = (1 - tc.planned_downtime_fraction) * dis.recipe(r, rr.node_id, rr.output_material_id, t)
        group_up = (1 - tc.planned_downtime_fraction) * dis.recipe(r, rr.node_id, None, t)
        if pd.isna(tc.shared_capacity_group_id):
            ck.bound("RECIPE_REGULAR_CAPACITY", "RECIPE", r, t, p.regular_capacity_used, "<=",
                     tc.regular_output_capacity * up)
            ck.bound("RECIPE_SURGE_CAPACITY", "RECIPE", r, t, p.surge_capacity_used, "<=",
                     tc.surge_output_capacity * up)
        else:
            g = group_load.setdefault((tc.shared_capacity_group_id, t),
                                      {"reg": 0.0, "sur": 0.0, "reg_cap": tc.regular_output_capacity * group_up,
                                       "sur_cap": tc.surge_output_capacity * group_up})
            g["reg"] += tc.shared_capacity_coefficient * p.regular_capacity_used
            g["sur"] += tc.shared_capacity_coefficient * p.surge_capacity_used
        ck.eq("unit_cost", f"{label} yield", p.yield_rate, rr.yield_rate)

        # transformation value from leg-local facts
        c = conv.loc[(r, t)]
        rate = fx[c.currency, t]
        node_r = rr.node_id

        def cf(component, c=c, r=r, t=t, node_r=node_r):
            # conversion-cost impacts only where the row is scenario-sensitive
            if not bool(c.scenario_sensitive_flag):
                return 1.0
            return dis.cost(t, component, lambda i: (i["kind"] == "CONVERSION_COST" and i["target"] in (r, f"{node_r}|{r}"))
                            or (i["kind"] == "RECIPE" and i["target"] == r) or dis.at_node(i, node_r, None))
        in_value, in_qty = 0.0, 0.0
        for x in inputs[inputs.recipe_id == r].itertuples():
            use = p.output_quantity * x.quantity_per_output / rr.yield_rate
            in_qty += use
            in_value += use * uc[rr.node_id, x.input_material_id, t]
            consumed[rr.node_id, x.input_material_id, t] = consumed.get((rr.node_id, x.input_material_id, t), 0.0) + use
        conversion = c.variable_conversion_cost_per_output * rate * cf("CONVERSION") * p.output_quantity
        setup = c.fixed_setup_cost * rate * cf("SETUP") if bool(rr.setup_required_flag) else 0.0
        overhead = (c.eligible_overhead_fixed + c.eligible_overhead_variable * p.output_quantity) * rate * cf("OVERHEAD")
        markup = c.markup_rate * (in_value + conversion + setup + overhead)
        surge = tc.surge_conversion_premium * rate * cf("SURGE") * p.surge_capacity_used
        for name, got, want in [("input quantity", p.input_quantity, in_qty)]:
            ck.eq("quantity", f"{label} {name}", got, want)
        for name, got, want in [("input value", p.input_value_eur, in_value), ("conversion", p.conversion_eur, conversion),
                                ("setup", p.setup_eur, setup), ("overhead", p.overhead_eur, overhead),
                                ("markup", p.markup_eur, markup),
                                ("output value", p.output_value_eur,
                                 in_value + conversion + setup + overhead + markup + surge)]:
            ck.eq("value", f"{label} {name}", got, want)
        for k, val in [("CONVERSION", conversion), ("SETUP", setup), ("OVERHEAD", overhead), ("MARKUP", markup),
                       ("SURGE", surge)]:
            totals[k] = totals.get(k, 0.0) + val
        key = (rr.node_id, rr.output_material_id, t)
        made_q[key] = made_q.get(key, 0.0) + p.output_quantity
        made_v[key] = made_v.get(key, 0.0) + p.output_value_eur
    for (g, t), x in group_load.items():
        ck.bound("SHARED_CAPACITY_REGULAR", "CAPACITY_GROUP", g, t, x["reg"], "<=", x["reg_cap"])
        ck.bound("SHARED_CAPACITY_SURGE", "CAPACITY_GROUP", g, t, x["sur"], "<=", x["sur_cap"])
    for grp, members in rec[rec.activation_mode == "EXCLUSIVE"].groupby("recipe_group_id"):
        for t in periods:
            runs = int(((prod.recipe_id.isin(members.index)) & (prod.period_id == t)).sum())
            ck.bound("EXCLUSIVE_RECIPE_GROUP", "RECIPE_GROUP", grp, t, float(runs), "<=", 1.0)

    # ------------------------------------------------------------------ demand
    served_q = {}
    for x in serv.itertuples():
        key = (x.plant_id, x.material_id, x.period_id)
        dem = demand.loc[key]
        ck.eq("quantity", f"{key} demand", x.demand_quantity, dem.demand_quantity)
        ck.bound("DEMAND_SERVICE", "DEMAND", f"{x.plant_id}|{x.material_id}", x.period_id,
                 x.served_quantity, "<=", float(dem.demand_quantity))
        ck.eq("quantity", f"{key} shortage", x.shortage_quantity, x.demand_quantity - x.served_quantity)
        ck.eq("unit_cost", f"{key} unit cost", x.unit_cost_eur, uc[key])
        ck.eq("value", f"{key} served value", x.served_value_eur, x.served_quantity * uc[key])
        served_q[key] = x.served_quantity
    missing = [k for k, r in demand.iterrows() if r.demand_quantity > 0 and k not in served_q]
    if missing:
        ck.failures.append(f"quantity: {len(missing)} positive demand rows missing from demand_service")

    # ------------------------------------------------------------------ boundary sources
    boundary_sellers = {}
    for c, cr in ctr.iterrows():
        a = apr.loc[cr.approval_id]
        if bool(nodes.loc[a.seller_node_id, "external_boundary_flag"]) and bool(cr.active_flag):
            boundary_sellers.setdefault((a.seller_node_id, a.material_id), []).append(c)

    # ------------------------------------------------------------------ pools
    source_value_total, surge_source_total = 0.0, 0.0
    prev_close = {}
    for (n, k, t), x in roll.iterrows():
        key = (n, k, t)
        i = idx[t]
        if i == 0:
            oq = opening.loc[(n, k), "usable_quantity"] if (n, k) in opening.index else 0.0
            ov = opening.loc[(n, k), "opening_total_value_eur"] if (n, k) in opening.index else 0.0
        else:
            oq, ov = prev_close[n, k]
        ck.eq("quantity", f"{key} opening qty", x.opening_quantity, oq)
        ck.eq("value", f"{key} opening value", x.opening_value_eur, ov)
        src = x.receipt_quantity - arrive_q.get(key, 0.0)
        src_value = 0.0
        if abs(src) > TOL["quantity"][0]:
            if key not in scap.index or (n, k) not in boundary_sellers:
                ck.failures.append(f"quantity: {key} receives {src:.6g} that no shipment explains")
            else:
                s = scap.loc[key]
                up = (1 - s.planned_downtime_fraction) * dis.source(n, k, t)
                ck.bound("SOURCE_CAPACITY", "SOURCE", f"{n}|{k}", t, src, "<=",
                         (s.regular_capacity + s.surge_capacity) * up)
                if src > TOL["quantity"][0]:
                    ck.bound("SOURCE_MINIMUM", "SOURCE", f"{n}|{k}", t, src, ">=", float(s.minimum_supply_quantity))
                def price_f(c, n=n, k=k, t=t):
                    if not bool(prices.loc[(c, t), "scenario_sensitive_flag"]):
                        return 1.0
                    return dis.cost(t, "EXTERNAL_PURCHASE", lambda i: (i["kind"] == "EXTERNAL_PRICE" and i["target"] == c)
                                    or dis.at_node(i, n, k))
                quotes = [prices.loc[(c, t), "unit_price"] * price_f(c) * fx[prices.loc[(c, t), "currency"], t]
                          for c in boundary_sellers[n, k] if (c, t) in prices.index]
                surge_q = max(0.0, src - s.regular_capacity * up)
                src_value = src * sum(quotes) / len(quotes) + s.surge_unit_premium * surge_q
                source_value_total += src * sum(quotes) / len(quotes)
                surge_source_total += s.surge_unit_premium * surge_q
        ck.eq("value", f"{key} receipt value", x.receipt_value_eur, arrive_v.get(key, 0.0) + src_value)
        ck.eq("quantity", f"{key} production qty", x.production_quantity, made_q.get(key, 0.0))
        ck.eq("value", f"{key} production value", x.production_value_eur, made_v.get(key, 0.0))
        ck.eq("quantity", f"{key} shipped", x.shipped_quantity, ship_q.get(key, 0.0))
        ck.eq("quantity", f"{key} consumed", x.consumed_quantity, consumed.get(key, 0.0))
        ck.eq("quantity", f"{key} served", x.served_quantity, served_q.get(key, 0.0))
        pool_q = oq + x.receipt_quantity + x.production_quantity
        ck.eq("quantity", f"{key} pool qty", x.pool_quantity, pool_q)
        pool_v = ov + x.receipt_value_eur + x.production_value_eur
        ck.eq("value", f"{key} pool value", x.pool_value_eur, pool_v)
        close_q = pool_q - x.shipped_quantity - x.consumed_quantity - x.served_quantity
        ck.eq("quantity", f"{key} closing qty", x.closing_quantity, close_q)
        ck.bound("POOL_BALANCE", "POOL", f"{n}|{k}", t, close_q, "=", x.closing_quantity)
        ck.bound("NON_NEGATIVE_INVENTORY", "POOL", f"{n}|{k}", t, close_q, ">=", 0.0)
        # weighted average: one unit cost per pool-period
        expected_uc = pool_v / pool_q if pool_q > 1e-9 else 0.0
        ck.eq("unit_cost", f"{key} unit cost", x.pool_unit_cost_eur, expected_uc)
        ck.eq("value", f"{key} closing value", x.closing_value_eur, x.closing_quantity * x.pool_unit_cost_eur)
        p = pol.loc[(n, k)]
        cap = p.maximum_storage_quantity if bool(p.allow_inventory_flag) else 0.0
        ck.bound("STORAGE_CAPACITY", "POOL", f"{n}|{k}", t, x.closing_quantity, "<=", float(cap))
        if p.safety_stock_quantity > 0:
            res = (policy or {}).get("resilience", {})
            listed = res.get("soft_safety_stock_pools")         # none listed: every SOFT pool
            enforced_soft = (p.safety_stock_treatment == "SOFT" and "SOFT" in res.get("enforce_safety_stock", [])
                             and t >= res.get("soft_safety_stock_from_period", "P99")
                             and (not listed or f"{n}/{k}" in listed))
            target = p.safety_stock_quantity * (res.get("safety_stock_multiplier", 1.0) if enforced_soft else 1.0)
            ck.bound(f"SAFETY_STOCK_{p.safety_stock_treatment}", "POOL", f"{n}|{k}", t, x.closing_quantity, ">=",
                     float(target), hard=p.safety_stock_treatment == "HARD" or enforced_soft)
        prev_close[n, k] = (x.closing_quantity, x.closing_value_eur)
    totals["EXTERNAL_PURCHASE"] = source_value_total
    totals["SURGE"] = totals.get("SURGE", 0.0) + surge_source_total

    # ------------------------------------------------------------------ non-capitalised
    first, last = periods[0], periods[-1]
    totals["HOLDING"] = sum(x.closing_quantity * pol.loc[(n, k), "holding_cost_eur_per_unit_week"]
                            for (n, k, t), x in roll.iterrows())
    totals["ACTIVATION"] = sum(ctr.loc[c, "horizon_activation_cost"] * fx[ctr.loc[c, "currency"], first]
                               for c in used_contracts)
    totals["SHORTAGE"] = sum((demand.loc[k, "demand_quantity"] - q)
                             * (demand.loc[k, "shortage_penalty_eur_per_unit"]
                                if pd.notna(demand.loc[k, "shortage_penalty_eur_per_unit"]) else 0.0)
                             for k, q in served_q.items())

    # ------------------------------------------------------------------ ledger: exactly once
    dup = ledger.duplicated(["cost_component", "entity_type", "entity_id", "period_id"]).sum()
    if dup:
        ck.failures.append(f"value: {dup} duplicated ledger entries")
    by_comp = ledger.groupby("cost_component")["amount_eur"].sum().to_dict()
    for comp, want in totals.items():
        ck.eq("value", f"ledger total {comp}", by_comp.get(comp, 0.0), want)
    rules = load("cost_allocation_rules")
    for comp, rows in ledger.groupby("cost_component"):
        glob = rules[(rules.cost_component == comp) & (rules.scope_type == "GLOBAL")].iloc[0]
        flags = rows["capitalised_flag"].astype(str).str.lower().eq("true")
        if flags.nunique() > 1 or flags.iloc[0] != bool(glob.capitalised_flag):
            ck.failures.append(f"value: ledger {comp} capitalisation differs from policy")
    capitalised = ledger[ledger["capitalised_flag"].astype(str).str.lower() == "true"]["amount_eur"].sum()

    # value conservation: opening book value + capitalised costs = served value + closing value
    opening_value = float(opening["opening_total_value_eur"].sum())
    served_value = float(serv["served_value_eur"].sum())
    closing_value = float(roll.xs(last, level="period_id")["closing_value_eur"].sum())
    ck.eq("value", "value conservation", opening_value + capitalised, served_value + closing_value)

    # lineage reaches every served value exactly
    if len(lineage):
        lin = lineage.groupby(["plant_id", "terminal_material_id", "period_id"])["contribution_value_eur"].sum()
        for x in serv.itertuples():
            if x.served_value_eur > 1e-9:
                key = (x.plant_id, x.material_id, x.period_id)
                ck.eq("value", f"lineage {key}", float(lin.get(key, 0.0)), x.served_value_eur)

    # ------------------------------------------------------------------ stages
    # Stage-1 weights under the run's policy (service weight, optional plant priority, class override)
    sw = (policy or {}).get("objective", {}).get("shortage_weights", {"basis": "SERVICE_WEIGHT"})
    plant_w = load("plants").set_index("plant_id")["plant_priority_weight"].to_dict()
    weights = {k: sw.get("priority_class_override", {}).get(r.priority_class, r.service_weight)
               * (plant_w[k[0]] if sw["basis"] == "SERVICE_WEIGHT_X_PLANT_PRIORITY" else 1.0)
               for k, r in demand.iterrows()}
    stage1 = sum(weights[k] * (demand.loc[k, "demand_quantity"] - q) for k, q in served_q.items())
    stage2 = served_value + closing_value + totals["ACTIVATION"] + totals["HOLDING"]

    hard_failures = len(ck.failures)
    summary = {
        "quantity_checks": ck.counts["quantity"] + ck.counts["bound"] + ck.counts["integrality"],
        "value_checks": ck.counts["value"],
        "unit_cost_checks": ck.counts["unit_cost"],
        "failed_checks": hard_failures,
        "maximum_quantity_residual": ck.worst["quantity"],
        "maximum_value_residual_eur": ck.worst["value"],
        "maximum_unit_cost_residual_eur_per_unit": ck.worst["unit_cost"],
        "maximum_integrality_residual": ck.worst["integrality"],
        "maximum_bound_violation": ck.worst["bound"],
        "reconciliation_pass_flag": hard_failures == 0,
    }
    extra = {"stage_1_weighted_shortage": stage1, "stage_2_value_cost_eur": stage2,
             "served_value_eur": served_value, "closing_value_eur": closing_value,
             "component_totals_eur": totals, "failures": ck.failures,
             "hard_violation_count": sum(1 for r in ck.report if r["hard_constraint_flag"]
                                         and r["violation_amount"] > max(TOL["quantity"][0],
                                                                         TOL["quantity"][1] * abs(r["rhs_value"]))),
             "demand_quantity": float(serv["demand_quantity"].sum()),
             "served_quantity": float(serv["served_quantity"].sum())}
    extra["maximum_residual"] = max(ck.worst.values())
    extra["physical_pass"] = not any(f.startswith(("quantity", "bound", "integrality")) for f in ck.failures)
    extra["recursive_pass"] = not any(f.startswith(("value", "unit_cost")) for f in ck.failures)
    return summary, extra, ck.report


def write_validation(run_dir, data_dir):
    """Validate, then write constraint_report.csv and reconciliation_summary.json."""
    run_dir = Path(run_dir)
    meta_path = run_dir / "evaluation" / "metrics.json"
    ident = {"run_id": "", "dataset_version_id": ""}
    first = pd.read_csv(run_dir / "solution" / "demand_service.csv", nrows=1)
    if len(first):
        ident = {"run_id": first.run_id[0], "dataset_version_id": first.dataset_version_id[0]}
    summary, extra, report = validate(run_dir, data_dir)
    (run_dir / "evaluation").mkdir(parents=True, exist_ok=True)
    cols = ["run_id", "dataset_version_id", "constraint_family", "entity_type", "entity_id", "period_id",
            "lhs_value", "sense", "rhs_value", "slack", "bound_or_dual_value", "violation_amount",
            "hard_constraint_flag"]
    with (run_dir / "evaluation" / "constraint_report.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for row in report:
            full = {**ident, **row}
            w.writerow({c: ("" if full[c] is None else full[c]) for c in cols})
    (run_dir / "evaluation" / "reconciliation_summary.json").write_text(
        json.dumps({**ident, **summary}, indent=2) + "\n")
    _ = meta_path
    return summary, extra


def benchmark_comparison(extra, dataset_sha):
    """Compare with the published BASE controls. None when the dataset isn't the benchmark's."""
    contract = json.loads(BENCHMARK.read_text())
    if dataset_sha != contract["dataset_sha256"]:
        return None
    s1, s2 = contract["objective_stages"]
    stage1_ok = extra["stage_1_weighted_shortage"] <= s1["reproduction_upper_bound"]
    stage2_ok = stage1_ok and extra["stage_2_value_cost_eur"] <= s2["reproduction_upper_bound"]
    return {"contract": contract, "stage1_pass": stage1_ok, "stage2_pass": stage2_ok,
            "ceiling": s2["reproduction_upper_bound"], "reference": s2["reference_value"]}


if __name__ == "__main__":
    run_dir = Path(sys.argv[1])
    dataset = sys.argv[2] if len(sys.argv) > 2 else "BASE"
    data_dir = REPO / "data" / "datasets" / dataset / "data"
    summary, extra = write_validation(run_dir, data_dir)
    schema_errors = check_schemas(run_dir)
    print(json.dumps(summary, indent=2))
    print(f"stage 1 {extra['stage_1_weighted_shortage']:.6f}   stage 2 {extra['stage_2_value_cost_eur']:,.2f}")
    for f in extra["failures"][:20]:
        print("  ✗", f)
    for name, errs in schema_errors.items():
        print(f"  ✗ schema {name}: {errs}")
    ok = summary["reconciliation_pass_flag"] and not schema_errors
    print("VALID" if ok else "INVALID")
    sys.exit(0 if ok else 1)
