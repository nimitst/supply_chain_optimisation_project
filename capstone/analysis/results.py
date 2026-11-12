"""Results of one solved run, for the results screens (CAP-F-021..F-023).

  plan()          F-021  sourcing, orders, shipments, transformations, inventory and service,
                         week by week over the whole horizon, plus a weekly summary
  constraints()   F-022  what limits the plan: capacities and approval caps at or near their
                         limit, minimum order quantities that set the lot, safety stock held at
                         its floor, SOFT buffers not met, approval gates in the data, demand at risk
  trace()         F-023  where one pool's value comes from: opening stock, each receipt (from
                         which pool, plus which costs were added on the way), boundary purchases
                         and each transformation (from which input pools, plus conversion,
                         setup, overhead and markup). Each part links to the pool it came from,
                         so the screen can follow value back to external sources step by step.

Everything is read from the run's own files (solution/, evaluation/, inputs/data/), which never
change after the run, so a result is cached per run directory.
"""
from functools import lru_cache
from pathlib import Path

import pandas as pd

TOL = 1e-5                 # the validator's quantity tolerance
NEAR = 0.9                 # "near its limit": at least 90% used

# Plain words per constraint family: what it is, and what being at its limit means for the plan
FAMILIES = {
    "APPROVAL_SHARE": ("Approval share cap", "A contract may supply at most its approved share of a pool's receipts. "
                       "At the cap, the plan would buy more from this source if it were allowed: an approval gate."),
    "LANE_CAPACITY": ("Lane capacity", "Units a lane can carry in a week. At the limit, more must go another way or wait."),
    "STORAGE_CAPACITY": ("Storage capacity", "Units a site can hold. At the limit, stock can't be built ahead here."),
    "SOURCE_CAPACITY": ("Boundary source capacity", "Units an external source can supply in a week."),
    "SOURCE_MINIMUM": ("Boundary source minimum", "A minimum purchase once a boundary source is used."),
    "RECIPE_REGULAR_CAPACITY": ("Production capacity (regular)", "Output a recipe can make at normal cost."),
    "RECIPE_SURGE_CAPACITY": ("Production capacity (surge)", "Extra output at a premium."),
    "SHARED_CAPACITY_REGULAR": ("Shared production capacity (regular)", "Recipes at one site sharing one budget."),
    "SHARED_CAPACITY_SURGE": ("Shared production capacity (surge)", "Shared surge budget."),
    "EXCLUSIVE_RECIPE_GROUP": ("Exclusive recipe group", "At most one alternative recipe runs per week."),
    "MINIMUM_ORDER_QUANTITY": ("Minimum order quantity", "An order is at least the MOQ. At the limit, the plan orders "
                               "exactly the minimum: the MOQ, not need, sets the lot."),
    "MINIMUM_RUN": ("Minimum production run", "A run makes at least its minimum quantity."),
    "SAFETY_STOCK_HARD": ("HARD safety stock", "Stock that must stay at a site. At the limit, the buffer itself is what "
                          "the plan keeps; it can't be drawn down."),
    "SAFETY_STOCK_SOFT": ("SOFT safety stock", "A target buffer, reported but not enforced by the default policy."),
    "DEMAND_SERVICE": ("Demand", "Served can't exceed demand. At the limit means demand is served in full."),
    "NON_NEGATIVE_INVENTORY": ("No negative stock", "At the limit means the pool is empty that week."),
    "POOL_BALANCE": ("Pool balance", "Opening + receipts + production = uses + closing. Always exact."),
    "LEAD_TIME": ("Lead time", "Arrival = dispatch + whole weeks of handling and transit. Always exact."),
    "ROUTE_ELIGIBILITY": ("Route eligibility", "Only active contracts on active Incoterms, approved flows and open lanes ship."),
    "RECIPE_ELIGIBILITY": ("Recipe eligibility", "Only active recipes in their effective weeks run."),
}
CAPACITY = ["APPROVAL_SHARE", "LANE_CAPACITY", "STORAGE_CAPACITY", "SOURCE_CAPACITY", "RECIPE_REGULAR_CAPACITY",
            "RECIPE_SURGE_CAPACITY", "SHARED_CAPACITY_REGULAR", "SHARED_CAPACITY_SURGE"]
ADDED = [("freight_eur", "FREIGHT"), ("duty_eur", "DUTY"), ("insurance_eur", "INSURANCE"),
         ("fixed_shipment_addition_eur", "FIXED_SHIPMENT")]


def _r(x, n=2):
    return round(float(x), n)


def _week(period):
    """A constraint's week; horizon-wide ones (approval share caps) have none."""
    return period if isinstance(period, str) else "whole horizon"


class RunResults:
    def __init__(self, run_dir):
        d = Path(run_dir)
        sol, data = d / "solution", d / "inputs" / "data"
        self.roll = pd.read_csv(sol / "inventory_cost_rollforward.csv")
        self.ship = pd.read_csv(sol / "shipments.csv")
        self.orders = pd.read_csv(sol / "orders.csv")
        self.prod = pd.read_csv(sol / "production.csv")
        self.service = pd.read_csv(sol / "demand_service.csv")
        self.ledger = pd.read_csv(sol / "cost_component_ledger.csv")
        self.lineage = pd.read_csv(sol / "cost_lineage.csv")
        self.report = pd.read_csv(d / "evaluation" / "constraint_report.csv")
        read = lambda t: pd.read_csv(data / f"{t}.csv")
        self.node_name = read("network_nodes").set_index("node_id")["node_name"].to_dict()
        self.mat_name = read("materials").set_index("material_id")["material_name"].to_dict()
        self.lanes = read("shipping_lanes").set_index("lane_id")
        self.approvals = read("material_flow_approvals").set_index("approval_id")
        self.contracts = read("supply_contracts").set_index("contract_id")
        self.incoterms = read("incoterm_rules").set_index("incoterm_code")
        self.recipes = read("transformation_recipes").set_index("recipe_id")
        self.inputs = read("transformation_inputs")
        self.periods = sorted(self.roll["period_id"].unique())

        lane = self.ship["lane_id"]
        self.ship = self.ship.assign(seller=lane.map(self.lanes["origin_node_id"]),
                                     buyer=lane.map(self.lanes["destination_node_id"]),
                                     mode=lane.map(self.lanes["transport_mode"]))
        self.contract_of = {a: c for c, a in self.contracts["approval_id"].items()}
        self.pools = self.roll.set_index(["node_id", "material_id", "period_id"])

    # --------------------------------------------------------------- naming
    def site(self, n):
        return f"{self.node_name.get(n, n)} ({n})"

    def mat(self, m):
        return f"{m} {self.mat_name.get(m, '')}".strip()

    def entity_label(self, family, entity):
        """A constraint's entity in words: a lane as from -> to, a pool as material at site."""
        parts = str(entity).split("|")
        if family == "LANE_CAPACITY" and entity in self.lanes.index:
            ln = self.lanes.loc[entity]
            return f"{self.site(ln['origin_node_id'])} → {self.site(ln['destination_node_id'])}, {ln['transport_mode']}"
        if family == "APPROVAL_SHARE" and entity in self.contracts.index:
            a = self.approvals.loc[self.contracts.loc[entity, "approval_id"]]
            return f"{entity}: {self.mat(a['material_id'])} from {self.site(a['seller_node_id'])} to {self.site(a['buyer_node_id'])}"
        if len(parts) == 2 and parts[0].startswith("NODE-"):
            return f"{self.mat(parts[1])} at {self.site(parts[0])}"
        if len(parts) == 3 and parts[0].startswith("CTR-") and parts[1] in self.lanes.index:
            ln = self.lanes.loc[parts[1]]
            return (f"{parts[0]} via {self.site(ln['origin_node_id'])} → {self.site(ln['destination_node_id'])}, "
                    f"dispatched {parts[2]}")
        if parts[0].startswith("RCP-") and parts[0] in self.recipes.index:
            r = self.recipes.loc[parts[0]]
            return f"{parts[0]}: makes {self.mat(r['output_material_id'])} at {self.site(r['node_id'])}"
        if parts[0].startswith("SHR-"):
            return f"shared capacity at {self.site(parts[0][4:])}"
        return str(entity)

    # ================================================================= F-021
    def plan(self):
        p = self.periods
        by = lambda df, col, period: df.groupby(period)[col].sum().reindex(p, fill_value=0.0)
        orders = self.orders[self.orders["order_active"].astype(bool)]
        cost = self.ledger.groupby("period_id")["amount_eur"].sum().reindex(p, fill_value=0.0)
        stock = self.roll.groupby("period_id")[["closing_quantity", "closing_value_eur"]].sum().reindex(p, fill_value=0.0)
        weekly = pd.DataFrame({
            "demand": by(self.service, "demand_quantity", "period_id"),
            "served": by(self.service, "served_quantity", "period_id"),
            "short": by(self.service, "shortage_quantity", "period_id"),
            "ordered": by(orders, "order_quantity", "dispatch_period_id"),
            "shipped": by(self.ship, "quantity", "dispatch_period_id"),
            "received": by(self.ship, "quantity", "arrival_period_id"),
            "produced": by(self.prod, "output_quantity", "period_id"),
            "closing_stock": stock["closing_quantity"], "closing_value_eur": stock["closing_value_eur"],
            "cost_eur": cost,
        })
        weekly = [{"period": t, **{k: _r(v) for k, v in row.items()}} for t, row in weekly.iterrows()]

        def order_row(o):
            a = self.approvals.loc[self.contracts.loc[o.contract_id, "approval_id"]]
            return {"contract": o.contract_id, "material": self.mat(o.material_id), "week": o.dispatch_period_id,
                    "seller": self.site(a["seller_node_id"]), "buyer": self.site(a["buyer_node_id"]),
                    "boundary": False, "lots": int(o.order_lots), "quantity": _r(o.order_quantity),
                    "unit_price": _r(o.external_unit_price, 4), "fixed_order_eur": _r(o.fixed_order_cost_eur)}
        order_rows = [order_row(o) for o in orders.itertuples()]
        purchases = self.ledger[(self.ledger["entity_type"] == "SOURCE_POOL")]
        for (entity, t), g in purchases.groupby(["entity_id", "period_id"]):
            n, m = entity.split("|")
            q = float(self.pools.loc[(n, m, t), "receipt_quantity"]) if (n, m, t) in self.pools.index else 0.0
            order_rows.append({"contract": "boundary purchase", "material": self.mat(m), "week": t, "seller": "external source",
                               "buyer": self.site(n), "boundary": True, "lots": None, "quantity": _r(q),
                               "unit_price": _r(g["amount_eur"].sum() / q, 4) if q else None, "fixed_order_eur": 0.0})

        ships = [{"week": s.dispatch_period_id, "arrives": s.arrival_period_id, "from": self.site(s.seller),
                  "to": self.site(s.buyer), "lane": s.lane_id, "mode": s.mode,
                  "contract": self.contract_of.get(s.approval_id, ""), "material": self.mat(s.material_id),
                  "quantity": _r(s.quantity), "dispatched_value_eur": _r(s.dispatched_value_eur),
                  "added_cost_eur": _r(sum(getattr(s, c) for c, _ in ADDED)), "receipt_value_eur": _r(s.receipt_value_eur)}
                 for s in self.ship[self.ship["quantity"] > TOL].itertuples()]
        production = [{"week": r.period_id, "site": self.site(r.node_id), "recipe": r.recipe_id,
                       "makes": self.mat(self.recipes.loc[r.recipe_id, "output_material_id"]),
                       "output": _r(r.output_quantity), "input": _r(r.input_quantity), "yield": r.yield_rate,
                       "surge": _r(r.surge_capacity_used), "input_value_eur": _r(r.input_value_eur),
                       "added_cost_eur": _r(r.conversion_eur + r.setup_eur + r.overhead_eur + r.markup_eur),
                       "output_value_eur": _r(r.output_value_eur)}
                      for r in self.prod[self.prod["output_quantity"] > TOL].itertuples()]
        live = self.roll[(self.roll[["pool_quantity", "closing_quantity"]].abs().sum(axis=1) > TOL)]
        inventory = [{"week": r.period_id, "site": self.site(r.node_id), "node": r.node_id, "material": self.mat(r.material_id),
                      "material_id": r.material_id, "opening": _r(r.opening_quantity), "received": _r(r.receipt_quantity),
                      "produced": _r(r.production_quantity), "shipped": _r(r.shipped_quantity),
                      "consumed": _r(r.consumed_quantity), "served": _r(r.served_quantity),
                      "closing": _r(r.closing_quantity), "unit_cost_eur": _r(r.pool_unit_cost_eur, 4),
                      "closing_value_eur": _r(r.closing_value_eur)} for r in live.itertuples()]
        service = [{"week": r.period_id, "plant": self.site(r.plant_id), "node": r.plant_id, "material": self.mat(r.material_id),
                    "material_id": r.material_id, "demand": _r(r.demand_quantity), "served": _r(r.served_quantity),
                    "short": _r(r.shortage_quantity, 3), "unit_cost_eur": _r(r.unit_cost_eur, 4),
                    "served_value_eur": _r(r.served_value_eur)} for r in self.service.itertuples()]
        return {"periods": p, "weekly": weekly, "orders": sorted(order_rows, key=lambda r: (r["week"], r["contract"])),
                "shipments": ships, "production": production, "inventory": inventory, "service": service}

    # ================================================================= F-022
    def constraints(self):
        rep = self.report.copy()
        rep["at_limit"] = rep["slack"].abs() <= TOL * rep["rhs_value"].abs().clip(lower=1)
        families = []
        for f, g in rep.groupby("constraint_family"):
            name, meaning = FAMILIES.get(f, (f.replace("_", " ").lower(), ""))
            families.append({"family": f, "name": name, "meaning": meaning, "rows": len(g),
                             "at_limit": int(g["at_limit"].sum()), "violations": int((g["violation_amount"] > TOL).sum()),
                             "hard": bool(g["hard_constraint_flag"].iloc[0])})

        cap = rep[rep["constraint_family"].isin(CAPACITY) & (rep["rhs_value"] > TOL)].copy()
        cap["use"] = cap["lhs_value"] / cap["rhs_value"]
        tight = cap[cap["use"] >= NEAR].sort_values("use", ascending=False)
        bottlenecks = [{"family": r.constraint_family, "name": FAMILIES[r.constraint_family][0],
                        "entity": r.entity_id, "label": self.entity_label(r.constraint_family, r.entity_id),
                        "week": _week(r.period_id), "used": _r(r.lhs_value), "limit": _r(r.rhs_value), "use": _r(r.use, 4)}
                       for r in tight.itertuples()]
        busiest = (cap.sort_values("use", ascending=False).groupby("constraint_family").head(1))
        busiest = [{"family": r.constraint_family, "name": FAMILIES[r.constraint_family][0],
                    "label": self.entity_label(r.constraint_family, r.entity_id), "week": _week(r.period_id),
                    "use": _r(r.use, 4)} for r in busiest.itertuples()]

        def rows(family, cond):
            g = rep[(rep["constraint_family"] == family) & cond(rep)]
            return [{"entity": r.entity_id, "label": self.entity_label(family, r.entity_id), "week": _week(r.period_id),
                     "value": _r(r.lhs_value), "limit": _r(r.rhs_value), "gap": _r(r.violation_amount)}
                    for r in g.itertuples()]
        moq = rows("MINIMUM_ORDER_QUANTITY", lambda d: d["at_limit"])
        hard_ss = rows("SAFETY_STOCK_HARD", lambda d: d["at_limit"])
        soft = rep[(rep["constraint_family"] == "SAFETY_STOCK_SOFT") & (rep["violation_amount"] > TOL)]
        soft_pools = (soft.groupby("entity_id").agg(weeks=("period_id", "count"), worst=("violation_amount", "max"),
                                                    first=("period_id", "min"))
                      .sort_values("worst", ascending=False).reset_index())
        soft_rows = [{"entity": r.entity_id, "label": self.entity_label("SAFETY_STOCK_SOFT", r.entity_id),
                      "weeks": int(r.weeks), "worst_gap": _r(r.worst), "first_week": r.first}
                     for r in soft_pools.itertuples()]

        inactive_rules = set(self.incoterms.index[~self.incoterms["active_flag"].astype(bool)])
        gates = {
            "approvals_not_approved": [{"approval": a, "status": r["approval_status"], "label":
                                        f"{self.mat(r['material_id'])} from {self.site(r['seller_node_id'])} to {self.site(r['buyer_node_id'])}"}
                                       for a, r in self.approvals.iterrows() if r["approval_status"] != "APPROVED"],
            "contracts_inactive": sorted(self.contracts.index[~self.contracts["active_flag"].astype(bool)]),
            "contracts_on_inactive_incoterm": sorted(self.contracts.index[self.contracts["incoterm_code"].isin(inactive_rules)]),
            "approval_caps_near_limit": [b for b in bottlenecks if b["family"] == "APPROVAL_SHARE"],
        }
        short = self.service[self.service["shortage_quantity"] > TOL]
        at_risk = [{"plant": self.site(r.plant_id), "material": self.mat(r.material_id), "week": r.period_id,
                    "demand": _r(r.demand_quantity), "short": _r(r.shortage_quantity, 3)} for r in short.itertuples()]
        plants = set(self.service["plant_id"])
        thin = [s for s in soft_rows if s["entity"].split("|")[0] in plants]
        return {"families": sorted(families, key=lambda f: (-f["at_limit"] if f["family"] in CAPACITY else 0, f["family"])),
                "bottlenecks": bottlenecks, "busiest": busiest, "near": NEAR, "moq_at_limit": moq,
                "hard_safety_stock_at_floor": hard_ss, "soft_shortfalls": soft_rows, "gates": gates,
                "demand_at_risk": at_risk, "plant_buffers_short": thin,
                "duals": "not available: the plan is a MILP, which has no dual values; 'at its limit' means the "
                         "constraint holds with no slack in this plan"}

    # ================================================================= F-023
    def trace(self, node, material, period):
        """Where the value of pool (node, material, period) comes from, one step back."""
        key = (node, material, period)
        if key not in self.pools.index:
            raise KeyError(f"No pool {material} at {node} in {period} in this run.")
        p = self.pools.loc[key]
        parts = []
        i = self.periods.index(period)
        if p["opening_value_eur"] > TOL or p["opening_quantity"] > TOL:
            if i == 0:
                parts.append({"kind": "OPENING_BOOK", "label": "Opening stock at its book value (an external source)",
                              "quantity": _r(p["opening_quantity"]), "value": _r(p["opening_value_eur"], 4), "link": None,
                              "added": []})
            else:
                prev = self.periods[i - 1]
                parts.append({"kind": "CARRIED", "label": f"Stock carried over from {prev}",
                              "quantity": _r(p["opening_quantity"]), "value": _r(p["opening_value_eur"], 4),
                              "link": {"node": node, "material": material, "period": prev}, "added": []})
        for s in self.ship[(self.ship["buyer"] == node) & (self.ship["material_id"] == material)
                           & (self.ship["arrival_period_id"] == period) & (self.ship["quantity"] > TOL)].itertuples():
            added = [{"component": comp, "value": _r(getattr(s, col), 4)} for col, comp in ADDED if abs(getattr(s, col)) > TOL]
            parts.append({"kind": "RECEIPT",
                          "label": f"Received from {self.site(s.seller)} ({self.contract_of.get(s.approval_id, s.approval_id)}, "
                                   f"{s.mode}, dispatched {s.dispatch_period_id})",
                          "quantity": _r(s.quantity), "value": _r(s.receipt_value_eur, 4),
                          "link": {"node": s.seller, "material": material, "period": s.dispatch_period_id},
                          "link_value": _r(s.dispatched_value_eur, 4), "added": added})
        bought = self.ledger[(self.ledger["entity_type"] == "SOURCE_POOL") & (self.ledger["entity_id"] == f"{node}|{material}")
                             & (self.ledger["period_id"] == period)]
        if not bought.empty:
            q = float(p["receipt_quantity"]) - float(self.ship[(self.ship["buyer"] == node) & (self.ship["material_id"] == material)
                                                               & (self.ship["arrival_period_id"] == period)]["quantity"].sum())
            parts.append({"kind": "PURCHASE", "label": "Bought from outside the network (boundary source, an external source)",
                          "quantity": _r(q), "value": _r(bought["amount_eur"].sum(), 4), "link": None,
                          "added": [{"component": c, "value": _r(v, 4)} for c, v in
                                    bought.groupby("cost_component")["amount_eur"].sum().items()]})
        for r in self.prod[(self.prod["node_id"] == node) & (self.prod["period_id"] == period)
                           & (self.prod["output_quantity"] > TOL)].itertuples():
            if self.recipes.loc[r.recipe_id, "output_material_id"] != material:
                continue
            inputs = []
            for x in self.inputs[self.inputs["recipe_id"] == r.recipe_id].itertuples():
                q = x.quantity_per_output * r.output_quantity / r.yield_rate
                pool = self.pools.loc[(node, x.input_material_id, period)] if (node, x.input_material_id, period) in self.pools.index else None
                unit = float(pool["pool_unit_cost_eur"]) if pool is not None else 0.0
                inputs.append({"material": self.mat(x.input_material_id), "quantity": _r(q, 4), "value": _r(q * unit, 4),
                               "link": {"node": node, "material": x.input_material_id, "period": period}})
            added = [{"component": c, "value": _r(getattr(r, f), 4)} for f, c in
                     (("conversion_eur", "CONVERSION"), ("setup_eur", "SETUP"), ("overhead_eur", "OVERHEAD"),
                      ("markup_eur", "MARKUP")) if abs(getattr(r, f)) > TOL]
            parts.append({"kind": "PRODUCTION", "label": f"Made here by {r.recipe_id} (yield {r.yield_rate})",
                          "quantity": _r(r.output_quantity), "value": _r(r.output_value_eur, 4), "link": None,
                          "inputs": inputs, "added": added})
        total = float(p["pool_value_eur"])
        for x in parts:
            x["share"] = _r(x["value"] / total, 4) if total else 0.0
        uses = {k: _r(p[c]) for k, c in (("shipped", "shipped_quantity"), ("consumed", "consumed_quantity"),
                                          ("served", "served_quantity"), ("closing", "closing_quantity"))}
        return {"node": node, "site": self.site(node), "material": material, "material_label": self.mat(material),
                "period": period, "pool_quantity": _r(p["pool_quantity"]), "pool_value_eur": _r(total, 4),
                "unit_cost_eur": _r(p["pool_unit_cost_eur"], 4), "uses": uses,
                "closing_value_eur": _r(p["closing_value_eur"], 4), "parts": parts,
                "residual_eur": _r(total - sum(x["value"] for x in parts), 6)}

    def trace_starts(self):
        """Where a trace can start: served demand and stock left at the end of the horizon."""
        last = self.periods[-1]
        served = self.service[self.service["served_quantity"] > TOL]
        served = (served.groupby(["plant_id", "material_id"]).agg(value=("served_value_eur", "sum"),
                                                                  last=("period_id", "max")).reset_index())
        closing = self.roll[(self.roll["period_id"] == last) & (self.roll["closing_value_eur"] > TOL)]
        return {
            "served": [{"node": r.plant_id, "material": r.material_id, "period": r.last,
                        "label": f"{self.mat(r.material_id)} served at {self.site(r.plant_id)}", "value": _r(r.value)}
                       for r in served.sort_values("value", ascending=False).itertuples()],
            "closing": [{"node": r.node_id, "material": r.material_id, "period": last,
                         "label": f"{self.mat(r.material_id)} left at {self.site(r.node_id)}", "value": _r(r.closing_value_eur)}
                        for r in closing.sort_values("closing_value_eur", ascending=False).itertuples()],
            "periods": self.periods,
        }

    def lineage_of(self, plant, material, period):
        """The run's own cost_lineage.csv rows for one served demand: the flat end-to-end answer
        (which external sources and which added costs make up its value)."""
        g = self.lineage[(self.lineage["plant_id"] == plant) & (self.lineage["terminal_material_id"] == material)
                         & (self.lineage["period_id"] == period)]
        return [{"type": r.contribution_type, "entity": r.contribution_entity_id, "component": r.cost_component,
                 "value": _r(r.contribution_value_eur, 4), "share": _r(r.contribution_share, 4)}
                for r in g.sort_values("contribution_value_eur", ascending=False).itertuples()]


@lru_cache(maxsize=8)
def for_run(run_dir):
    """A run's files never change after it finishes, so its results are read once."""
    return RunResults(run_dir)
