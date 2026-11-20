"""Write the per-run evidence files (APPLICATION_AND_EVIDENCE_GUIDE §5.1).

Solution files come straight from the solved model. The validation files
(constraint_report.csv, reconciliation_summary.json) are written by the
independent validator, not here.

    <run_dir>/solution/   orders, shipments, production, inventory_cost_rollforward,
                          demand_service, cost_component_ledger, cost_lineage (.csv)
    <run_dir>/evaluation/ run_metadata, metrics (.json); constraint_report.csv and
                          reconciliation_summary.json from the validator
"""
import csv
import hashlib
import json
import math

import pandas as pd
import pyomo.environ as pyo

from capstone.model.network_model import CAPITALISED, NON_CAPITALISED, ledger_entries

SOLUTION_FILES = ["orders.csv", "shipments.csv", "production.csv", "inventory_cost_rollforward.csv",
                  "demand_service.csv", "cost_component_ledger.csv", "cost_lineage.csv"]
EVALUATION_FILES = ["run_metadata.json", "metrics.json", "constraint_report.csv", "reconciliation_summary.json",
                    "solver_stages.json"]


def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode()).hexdigest()


def num(x):
    """Plain float for output; solver dust (|x| < 1e-9) becomes exactly 0."""
    x = float(x)
    return 0.0 if abs(x) < 1e-9 else x


def write_csv(path, rows, columns):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        for row in rows:
            w.writerow({c: ("" if row[c] is None else row[c]) for c in columns})


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n")


# =============================================================================
# Dataset identity
# =============================================================================
def dataset_identity(folder):
    """Package identity from dataset_manifest.json, with every file's hash re-checked (CAP-D-001)."""
    manifest_path = folder.parent / "dataset_manifest.json"
    hashes = {p.name: sha256_file(p) for p in sorted(folder.glob("*.csv"))}
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    return identity_from(manifest, hashes, default_id=folder.parent.name)


def identity_from(manifest, hashes, default_id):
    """Identity from a manifest and the actual file hashes (used for both CSV and PostgreSQL sources)."""
    ident = {"dataset_id": default_id, "dataset_sha256": sha256_text(json.dumps(hashes, sort_keys=True)),
             "data_version": "unversioned", "capstone_version": "unknown", "source_package_id": None,
             "manifest_hash_mismatches": []}
    if manifest:
        ident.update({k: manifest[k] for k in ("dataset_id", "dataset_sha256", "data_version", "capstone_version",
                                               "source_package_id") if k in manifest})
        ident["manifest_hash_mismatches"] = [n for n, meta in manifest.get("files", {}).items()
                                             if hashes.get(n) != meta["sha256"]]
    ident["dataset_version_id"] = f"{ident['dataset_id']}@{ident['dataset_sha256'][:12]}"
    ident["input_checksums_hash"] = sha256_text(json.dumps(hashes, sort_keys=True))
    return ident


# =============================================================================
# Cost rule resolution (COST_POLICY: highest precedence wins, ties fail)
# =============================================================================
class CostRules:
    def __init__(self, rules):
        self.rules = rules

    def resolve(self, component, scopes):
        """scopes: {"CONTRACT": [ids], "RECIPE": [ids], ...}. Returns the winning rule row."""
        r = self.rules[self.rules["cost_component"] == component]
        match = r[(r["scope_type"] == "GLOBAL")
                  | r.apply(lambda x: x["scope_type"] in scopes and x["scope_id"] in scopes[x["scope_type"]], axis=1)]
        if match.empty:
            raise ValueError(f"No cost rule for {component}")
        top = match[match["precedence"] == match["precedence"].max()]
        if len(top) > 1 and top[["capitalised_flag", "capitalisation_stage", "markup_eligible_flag"]].nunique().max() > 1:
            raise ValueError(f"Unresolved cost-rule tie for {component} {scopes}: {list(top['cost_rule_id'])}")
        return top.iloc[0]


# =============================================================================
# Solution files
# =============================================================================
def write_solution(r, run_dir, run_id, dsv):
    d, q, v = r.d, r.q, r.v
    routes, periods, fx = d["routes"], d["periods"], d["fx"]
    base = {"run_id": run_id, "dataset_version_id": dsv}
    sol = run_dir / "solution"
    uc = {(n, k, t): num(pyo.value(v.unit_cost[n, k, t])) for (n, k) in d["pools"] for t in periods}

    # ---- orders.csv: contract x dispatch period ----
    rows, first_active = [], {}
    for s in sorted(q["ship"]):
        first_active.setdefault(s[0], s[2])
    contract_periods = sorted({(c, t) for (c, _l, t) in d["ship_slots"]})
    for c, t in contract_periods:
        lanes = [s for s in q["ship"] if s[0] == c and s[2] == t]
        cr = d["contracts"].loc[c]
        price = d["price_local"].get((c, t))
        rows.append({**base, "contract_id": c, "material_id": cr.material_id, "dispatch_period_id": t,
                     "order_active": bool(lanes), "order_lots": int(sum(q["lots"][s] for s in lanes)),
                     "order_quantity": num(sum(q["ship"][s] for s in lanes)),
                     "external_unit_price": price[0] if (price and cr.boundary) else None,
                     "fixed_order_cost_eur": num(sum(cr.fixed_order_cost * fx[cr.currency, t] for _ in lanes)),
                     # activation is a horizon cost: shown once, on the contract's first active order
                     "horizon_activation_cost_eur": num(d["activation_eur"][c] if first_active.get(c) == t else 0)})
    write_csv(sol / "orders.csv", rows, ["run_id", "dataset_version_id", "contract_id", "material_id",
                                         "dispatch_period_id", "order_active", "order_lots", "order_quantity",
                                         "external_unit_price", "fixed_order_cost_eur", "horizon_activation_cost_eur"])

    # ---- shipments.csv ----
    rows = []
    for s in sorted(q["ship"]):
        c, l, t = s
        ro = routes.loc[(c, l)]
        rows.append({**base, "approval_id": ro.approval_id, "lane_id": l, "material_id": ro.material_id,
                     "dispatch_period_id": t, "arrival_period_id": d["arrival"][s], "quantity": num(q["ship"][s]),
                     "source_pool_unit_cost_eur": uc[ro.seller_node_id, ro.material_id, t],
                     "dispatched_value_eur": num(pyo.value(v.goods[s])), "freight_eur": num(pyo.value(v.freight[s])),
                     "duty_eur": num(pyo.value(v.duty[s])), "insurance_eur": num(pyo.value(v.insurance[s])),
                     "fixed_shipment_addition_eur": num(pyo.value(v.fixed_shipment[s])),
                     "receipt_value_eur": num(pyo.value(v.receipt_value[s]))})
    write_csv(sol / "shipments.csv", rows, ["run_id", "dataset_version_id", "approval_id", "lane_id", "material_id",
                                            "dispatch_period_id", "arrival_period_id", "quantity",
                                            "source_pool_unit_cost_eur", "dispatched_value_eur", "freight_eur",
                                            "duty_eur", "insurance_eur", "fixed_shipment_addition_eur",
                                            "receipt_value_eur"])

    # ---- production.csv ----
    rows = []
    for p in sorted(q["out"]):
        rid, t = p
        rec = d["recipes"].loc[rid]
        rows.append({**base, "node_id": rec.node_id, "recipe_id": rid, "period_id": t,
                     "output_quantity": num(q["out"][p]),
                     "input_quantity": num(sum(q["out"][p] * qpo / rec.yield_rate for _m, qpo in d["inputs"][rid])),
                     "input_value_eur": num(pyo.value(v.input_value[p])), "yield_rate": rec.yield_rate,
                     "regular_capacity_used": num(q["reg"][p]), "surge_capacity_used": num(q["sur"][p]),
                     "conversion_eur": num(pyo.value(v.conversion[p])), "setup_eur": num(pyo.value(v.setup[p])),
                     "overhead_eur": num(pyo.value(v.overhead[p])), "markup_eur": num(pyo.value(v.markup[p])),
                     "output_value_eur": num(pyo.value(v.output_value[p]))})
    write_csv(sol / "production.csv", rows, ["run_id", "dataset_version_id", "node_id", "recipe_id", "period_id",
                                             "output_quantity", "input_quantity", "input_value_eur", "yield_rate",
                                             "regular_capacity_used", "surge_capacity_used", "conversion_eur",
                                             "setup_eur", "overhead_eur", "markup_eur", "output_value_eur"])

    # ---- inventory_cost_rollforward.csv ----
    flows = d["flows"]
    rows = []
    for (n, k) in sorted(d["pools"]):
        for i, t in enumerate(periods):
            key = (n, k, t)
            arr = [s for s in flows["arrive"].get(key, []) if s in q["ship"]]
            made = [p for p in flows["produce"].get(key, []) if p in q["out"]]
            src_q = q["src"].get(key, 0.0)
            src_v = v.purchase.get(key, 0.0) + v.source_surge.get(key, 0.0)
            open_q = q["inv"][n, k, periods[i - 1]] if i else d["opening"].get((n, k), 0.0)
            open_v = pyo.value(v.closing_value[n, k, periods[i - 1]]) if i else d["opening_value"].get((n, k), 0.0)
            rows.append({**base, "node_id": n, "material_id": k, "period_id": t,
                         "opening_quantity": num(open_q), "opening_value_eur": num(open_v),
                         # receipts include boundary origination (source supply) for source pools
                         "receipt_quantity": num(sum(q["ship"][s] for s in arr) + src_q),
                         "receipt_value_eur": num(sum(pyo.value(v.receipt_value[s]) for s in arr) + src_v),
                         "production_quantity": num(sum(q["out"][p] for p in made)),
                         "production_value_eur": num(sum(pyo.value(v.output_value[p]) for p in made)),
                         "pool_quantity": num(q["pool"][key]), "pool_value_eur": num(pyo.value(v.pool_value[key])),
                         "pool_unit_cost_eur": uc[key],
                         "shipped_quantity": num(sum(q["ship"].get(s, 0) for s in flows["ship"].get(key, []))),
                         "consumed_quantity": num(sum(q["out"].get((rr, ss), 0) * per
                                                      for (rr, ss, per) in flows["consume"].get(key, []))),
                         "served_quantity": num(q["serve"].get(key, 0.0)),
                         "closing_quantity": num(q["inv"][key]),
                         "closing_value_eur": num(pyo.value(v.closing_value[key]))})
    write_csv(sol / "inventory_cost_rollforward.csv", rows,
              ["run_id", "dataset_version_id", "node_id", "material_id", "period_id", "opening_quantity",
               "opening_value_eur", "receipt_quantity", "receipt_value_eur", "production_quantity",
               "production_value_eur", "pool_quantity", "pool_value_eur", "pool_unit_cost_eur", "shipped_quantity",
               "consumed_quantity", "served_quantity", "closing_quantity", "closing_value_eur"])

    # ---- demand_service.csv ----
    rows = []
    for key in sorted(d["demand"]):
        served = q["serve"][key]
        rows.append({**base, "plant_id": key[0], "material_id": key[1], "period_id": key[2],
                     "demand_quantity": d["demand"][key], "served_quantity": num(served),
                     "shortage_quantity": num(d["demand"][key] - served), "unit_cost_eur": uc[key],
                     "served_value_eur": num(uc[key] * served)})
    write_csv(sol / "demand_service.csv", rows, ["run_id", "dataset_version_id", "plant_id", "material_id",
                                                 "period_id", "demand_quantity", "served_quantity",
                                                 "shortage_quantity", "unit_cost_eur", "served_value_eur"])

    # ---- cost_component_ledger.csv ----
    rules = CostRules(d["cost_rules"])
    sellers_of_pool = {}
    for c, cr in d["contracts"].iterrows():
        sellers_of_pool.setdefault(f"{cr.seller_node_id}|{cr.material_id}", []).append(c)
    rows = []
    for i, e in enumerate(ledger_entries(d, q, v), start=1):
        scopes = {}
        if e["entity_type"] == "ROUTE" or e["entity_type"] == "CONTRACT":
            scopes["CONTRACT"] = [e["entity_id"].split("|")[0]]
        if e["entity_type"] == "ROUTE":
            scopes["LANE"] = [e["entity_id"].split("|")[1]]
        if e["entity_type"] == "RECIPE_RUN":
            scopes["RECIPE"] = [e["entity_id"].split("|")[0]]
        if e["entity_type"] == "SOURCE_POOL":
            scopes["CONTRACT"] = sellers_of_pool.get(e["entity_id"], [])
        rule = rules.resolve(e["cost_component"], scopes)
        capitalised = bool(rule.capitalised_flag)
        rows.append({**base, "ledger_entry_id": f"LED-{i:06d}", "cost_component": e["cost_component"],
                     "entity_type": e["entity_type"], "entity_id": e["entity_id"], "period_id": e["period_id"],
                     "amount_local": num(e["amount_local"]), "currency": e["currency"],
                     "amount_eur": num(e["amount_eur"]), "capitalised_flag": capitalised,
                     "capitalisation_stage": rule.capitalisation_stage,
                     "markup_eligible_flag": bool(rule.markup_eligible_flag),
                     "ledger_classification": (f"CAPITALISED_{rule.capitalisation_stage}" if capitalised
                                               else rule.noncapitalised_ledger_category)})
    write_csv(sol / "cost_component_ledger.csv", rows,
              ["run_id", "dataset_version_id", "ledger_entry_id", "cost_component", "entity_type", "entity_id",
               "period_id", "amount_local", "currency", "amount_eur", "capitalised_flag", "capitalisation_stage",
               "markup_eligible_flag", "ledger_classification"])

    # ---- cost_lineage.csv ----
    write_csv(sol / "cost_lineage.csv", lineage_rows(r, base, uc),
              ["run_id", "dataset_version_id", "plant_id", "terminal_material_id", "period_id",
               "contribution_type", "contribution_entity_id", "cost_component", "contribution_value_eur",
               "contribution_share"])


def lineage_rows(r, base, uc):
    """Trace each served terminal value back to where it was created.

    Every pool's value is carried as a breakdown {(type, entity, component): EUR}. Outflows
    take the pool's breakdown pro rata (the weighted-average rule applied to the
    breakdown), receipts and recipes add their own components. Opening stock is an
    EXTERNAL_SOURCE contribution with component OPENING_BOOK_VALUE.
    """
    d, q, v = r.d, r.q, r.v
    periods, flows, routes = d["periods"], d["flows"], d["routes"]
    unit = {}           # (n, k, t) -> per-unit breakdown
    closing = {}        # (n, k) -> breakdown of closing stock carried into the next period

    def add(acc, src, scale):
        for key, val in src.items():
            acc[key] = acc.get(key, 0.0) + val * scale

    for (n, k) in d["pools"]:
        ov = d["opening_value"].get((n, k), 0.0)
        closing[n, k] = {("EXTERNAL_SOURCE", f"OPENING|{n}|{k}", "OPENING_BOOK_VALUE"): ov} if ov else {}

    for t in periods:
        made = {p: {} for p in q["out"] if p[1] == t}
        for _ in range(10):          # recipes feeding recipes in the same period: iterate to a fixed point
            pools = {}
            for (n, k) in d["pools"]:
                key = (n, k, t)
                acc = dict(closing[n, k])
                for s in flows["arrive"].get(key, []):
                    if s not in q["ship"]:
                        continue
                    c, l, ts = s
                    ro = routes.loc[(c, l)]
                    add(acc, unit[ro.seller_node_id, ro.material_id, ts], q["ship"][s])
                    for comp, expr in [("FREIGHT", v.freight), ("DUTY", v.duty), ("INSURANCE", v.insurance),
                                       ("FIXED_SHIPMENT", v.fixed_shipment), ("FIXED_ORDER", v.fixed_order)]:
                        val = pyo.value(expr[s])
                        if val:
                            add(acc, {("VALUE_ADD", c, comp): val}, 1)
                for p in flows["produce"].get(key, []):
                    if p in made:
                        add(acc, made[p], 1)
                if key in q["src"]:
                    add(acc, {("EXTERNAL_SOURCE", f"{n}|{k}", "EXTERNAL_PURCHASE"): v.purchase[key]}, 1)
                    if v.source_surge[key]:
                        add(acc, {("EXTERNAL_SOURCE", f"{n}|{k}", "SURGE"): v.source_surge[key]}, 1)
                pools[key] = acc
            for key, acc in pools.items():
                qty = q["pool"][key]
                unit[key] = {kk: val / qty for kk, val in acc.items()} if qty > 1e-9 else {}
            new_made = {}
            for p in made:
                rid = p[0]
                rec = d["recipes"].loc[rid]
                acc = {}
                for mat, qpo in d["inputs"][rid]:
                    add(acc, unit[rec.node_id, mat, t], q["out"][p] * qpo / rec.yield_rate)
                markup_rate = d["prod"][p]["markup"]
                adds = {comp: pyo.value(expr[p]) for comp, expr in
                        [("CONVERSION", v.conversion), ("SETUP", v.setup), ("OVERHEAD", v.overhead), ("SURGE", v.surge)]}
                # markup is charged on the inputs too, but is booked as one MARKUP value-add
                adds["MARKUP"] = pyo.value(v.markup[p])
                _ = markup_rate
                for comp, val in adds.items():
                    if val:
                        acc[("VALUE_ADD", rid, comp)] = acc.get(("VALUE_ADD", rid, comp), 0.0) + val
                new_made[p] = acc
            if all(_close(new_made[p], made[p]) for p in made):
                break
            made = new_made
        for (n, k) in d["pools"]:
            key = (n, k, t)
            closing[n, k] = {kk: val * q["inv"][key] for kk, val in unit[key].items()}

    rows = []
    for key in sorted(d["demand"]):
        served = q["serve"][key]
        if served <= 1e-9:
            continue
        total = uc[key] * served
        for (ctype, entity, comp), per_unit in sorted(unit[key].items()):
            val = per_unit * served
            if val <= 1e-9:
                continue
            rows.append({**base, "plant_id": key[0], "terminal_material_id": key[1], "period_id": key[2],
                         "contribution_type": ctype, "contribution_entity_id": entity, "cost_component": comp,
                         "contribution_value_eur": val, "contribution_share": min(1.0, val / total) if total else 0.0})
    return rows


def _close(a, b):
    keys = set(a) | set(b)
    return all(math.isclose(a.get(k, 0), b.get(k, 0), rel_tol=1e-10, abs_tol=1e-9) for k in keys)


# =============================================================================
# Run-level JSON (written after the validator, so it can carry its results)
# =============================================================================
def write_metrics(r, run_dir, run_id, dsv, validation):
    d, q, v = r.d, r.q, r.v
    demand = sum(d["demand"].values())
    served = sum(q["serve"].values())
    last = d["periods"][-1]
    critical = [i for i in d["demand"] if d["weight"][i] >= max(d["weight"].values())]
    crit_demand = sum(d["demand"][i] for i in critical)
    obj = {
        "capstone_id": "CAP-001", "run_id": run_id, "dataset_version_id": dsv,
        "demand_quantity": num(demand), "served_quantity": num(served),
        "shortage_quantity": num(demand - served), "service_rate": num(served / demand) if demand else 1.0,
        "weighted_shortage": num(r.stage1),
        "terminal_served_value_eur": num(pyo.value(v.served_value)),
        "incremental_spend_eur": num(sum(r.totals[c] for c in CAPITALISED)),
        "closing_inventory_quantity": num(sum(q["inv"][n, k, last] for (n, k) in d["pools"])),
        "closing_inventory_value_eur": num(pyo.value(v.terminal_closing_value)),
        "noncapitalised_cost_eur": num(sum(r.totals[c] for c in NON_CAPITALISED)),
        "hard_violation_count": validation["hard_violation_count"],
        "maximum_residual": validation["maximum_residual"],
        "resilience_metrics": {
            "active_contracts": len(q["active"]),
            "active_shipments": len(q["ship"]),
            "active_production_runs": len(q["out"]),
            "total_source_quantity": num(sum(q["src"].values())),
            "total_surge_quantity": num(sum(q["sur"].values()) + sum(q["ssur"].values())),
            "critical_service_rate": num(sum(q["serve"][i] for i in critical) / crit_demand) if crit_demand else 1.0,
            "stage_2_value_cost_eur": num(r.stage2),
        },
    }
    write_json(run_dir / "evaluation" / "metrics.json", obj)
    return obj


def write_solver_stages(r, run_dir, run_id):
    """Incumbent, bound and gap for every stage of every iteration (CAP-M-006).

    run_metadata.json has room for one incumbent/bound/gap only (its schema is closed), so the
    full picture goes here: which stage stopped on its time limit, how far its incumbent may be
    from the best possible value, and which iteration's plan was kept.
    """
    def stage(name, status, objective, bound, seconds):
        gap = (abs(objective - bound) / max(1.0, abs(objective))
               if objective is not None and bound is not None else None)
        return {"stage": name, "status": status, "incumbent": num(objective) if objective is not None else None,
                "bound": num(bound) if bound is not None else None,
                "absolute_gap": num(abs(objective - bound)) if gap is not None else None,
                "relative_gap": num(gap) if gap is not None else None, "seconds": seconds}
    selected = min(r.iterations, key=lambda it: it["stage2"])["iteration"]
    write_json(run_dir / "evaluation" / "solver_stages.json", {
        "run_id": run_id,
        "note": ("Stage 1 and 3 incumbents are exact model objectives. Stage 2's MILP objective is the linear "
                 "cost proxy (insurance, duty and markup at estimated unit values); exact_stage_2_eur is the "
                 "value-model result for the same plan, and the kept plan is the iteration with the lowest one."),
        "selected_iteration": selected,
        "iterations": [{"iteration": it["iteration"], "proxy_stage_2_eur": num(it["proxy"]),
                        "exact_stage_2_eur": num(it["stage2"]), "selected": it["iteration"] == selected,
                        "stages": [stage(*s) for s in it["stages"]]} for it in r.iterations],
    })


def write_run_metadata(r, run_dir, ident, run_id, info, validation):
    stages = r.stages
    worst = ("infeasible" if any(s.status == "infeasible" for s in stages) else
             "solver_failed" if any(s.status == "solver_failed" for s in stages) else
             "feasible_time_limited" if any(s.status == "feasible_time_limited" for s in stages) else
             "best_found")
    last_mip = [s for s in stages if s.objective is not None][-1]
    write_solver_stages(r, run_dir, run_id)
    out_hashes = {}
    for sub, names in [("solution", SOLUTION_FILES), ("evaluation", EVALUATION_FILES)]:
        for name in names:
            path = run_dir / sub / name
            if path.exists() and name != "run_metadata.json":
                out_hashes[f"{sub}/{name}"] = sha256_file(path)
    obj = {
        "capstone_id": "CAP-001",
        "capstone_version": ident["capstone_version"],
        "data_version": ident["data_version"],
        "model_version": info["model_version"],
        "dataset_version_id": ident["dataset_version_id"],
        "dataset_content_hash": ident["dataset_sha256"],
        # Published versions carry their real resolved-record hash; file runs fall back to file hashes
        "resolved_record_versions_hash": ident.get("resolved_record_versions_hash", ident["input_checksums_hash"]),
        "source_package_id": ident["source_package_id"],
        "policy_configuration_id": info["policy_configuration_id"],
        "policy_configuration_hash": info["policy_configuration_hash"],
        "method_configuration_hash": info["method_configuration_hash"],
        "run_id": run_id,
        "git_commit": info["git_commit"],
        "run_purpose": info["run_purpose"],
        "formulation_type": "MINLP",
        "formulation_classification": "HEURISTIC",
        "method_description": info["method_description"],
        "approximation_identifier": "SUCCESSIVE_LINEARISATION_OF_GOODS_VALUE_COSTS",
        "solver_name": "HiGHS (MILP and value LP)",
        "solver_version": info["solver_version"],
        "solver_options_hash": info["solver_options_hash"],
        "licence_access_route": "open source (MIT), highspy wheel from PyPI",
        "status": worst,
        "raw_termination_condition": "; ".join(f"{s.name}={s.raw}" for s in stages),
        "termination_message": "; ".join(f"{s.name}: {s.status} in {s.seconds:.1f}s" for s in stages),
        "success_flag": worst in ("best_found", "feasible_time_limited") and validation["reconciliation_pass_flag"],
        "stage_1_shortage": num(r.stage1),
        "stage_2_value_cost": num(r.stage2),
        "stage_3_tiebreak": num(r.tiebreak),
        "incumbent_primal_objective": last_mip.objective,
        "best_bound": last_mip.bound,
        "absolute_gap": (abs(last_mip.objective - last_mip.bound) if last_mip.bound is not None else None),
        "relative_gap": last_mip.gap,
        "random_seed": None,
        "number_of_starts": len(r.iterations),
        "selected_start": min(r.iterations, key=lambda it: it["stage2"])["iteration"],
        "warm_start_source": "stage 2 incumbent used as the stage 3 starting point",
        "iteration_or_node_count": None,
        "started_at": info["started_at"],
        "completed_at": info["completed_at"],
        "runtime_seconds": num(info["runtime_seconds"]),
        "hardware_profile": info["hardware_profile"],
        "peak_memory_mb": info["peak_memory_mb"],
        "hard_violation_count": validation["hard_violation_count"],
        "max_quantity_residual": validation["maximum_quantity_residual"],
        "max_value_residual_eur": validation["maximum_value_residual_eur"],
        "max_unit_cost_residual_eur_per_unit": validation["maximum_unit_cost_residual_eur_per_unit"],
        "reconciliation_pass_flag": validation["reconciliation_pass_flag"],
        "input_checksums_hash": ident["input_checksums_hash"],
        "output_checksums_hash": sha256_text(json.dumps(out_hashes, sort_keys=True)),
    }
    write_json(run_dir / "evaluation" / "run_metadata.json", obj)
    return obj
