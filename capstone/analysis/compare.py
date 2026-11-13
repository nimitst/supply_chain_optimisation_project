"""Comparisons of solved runs (CAP-F-020, CAP-F-024, CAP-F-029, CAP-F-031).

Two runs are compared only when exactly one input differs, so every difference has
one cause:

  dataset        same policy, different dataset version  -> a data effect
                 (e.g. a stress scenario against BASE)
  configuration  same dataset version, different policy  -> a policy effect
                 (e.g. a resilience intervention on unchanged BASE)

Runs that differ in both are refused: a difference couldn't be put down to either
(CAP-F-031 keeps data and policy effects apart). Runs whose evidence files are missing
are refused too. A BASE run can also be set against the published reference benchmark
(`benchmark`, CAP-F-020) at the service, objective, aggregate-plan and validation grain.

`write` saves a comparison set as evidence:

  capstone/artifacts/comparisons/<comparison_id>/dataset_comparison.csv
                                             or configuration_comparison.csv  (schema-valid)
  capstone/artifacts/comparisons/<comparison_id>/summary.md                   (what changed and why)

Run:  python -m capstone.analysis.compare --base BASE@v1 --compare SCN-02@v1 SCN-05@v1 --policy DEFAULT@v1
      python -m capstone.analysis.compare --runs <base_run_id> <comparison_run_id>
"""
import argparse
import json
from pathlib import Path

import jsonschema
import pandas as pd

from capstone.app import labels
from capstone.jobs import runs
from capstone.paths import REPO_ROOT

OUT = REPO_ROOT / "capstone" / "artifacts" / "comparisons"
SCHEMAS = REPO_ROOT / "schemas" / "required_outputs"
SCHEMA = SCHEMAS / "dataset_comparison.schema.json"
BENCHMARK = REPO_ROOT / "reference" / "base_benchmark" / "benchmark_contract.json"
REQUIRED = ["evaluation/metrics.json", "evaluation/run_metadata.json", "solution/shipments.csv",
            "solution/production.csv", "solution/cost_component_ledger.csv",
            "solution/inventory_cost_rollforward.csv", "solution/demand_service.csv",
            "inputs/data/shipping_lanes.csv", "inputs/data/disruption_impacts.csv"]
COMPONENTS = ["EXTERNAL_PURCHASE", "FREIGHT", "DUTY", "INSURANCE", "FIXED_ORDER", "FIXED_SHIPMENT", "CONVERSION",
              "SETUP", "OVERHEAD", "SURGE", "MARKUP", "HOLDING", "ACTIVATION", "SHORTAGE"]


class EvidenceMissing(RuntimeError):
    pass


# =============================================================================
# Runs
# =============================================================================
def _with_evidence(status):
    """A SUCCEEDED run as {run_id, dir, ...}, refused if its evidence files are missing."""
    path = Path(status["artifact_dir"] or "")
    missing = [f for f in REQUIRED if not (path / f).is_file() or (path / f).stat().st_size == 0]
    if missing:
        raise EvidenceMissing(f"{status['run_id']} has no evidence files ({', '.join(missing[:3])}...); "
                              "re-run it, a comparison can't rest on a result it can't show")
    return {**status, "dir": path, "label": runs.label(status)}


def latest_run(conn, version_id, policy_id):
    cur = conn.cursor()
    cur.execute("SELECT run_id FROM solve.run_status"
                " WHERE dataset_version_id = %s AND policy_configuration_id = %s AND state = 'SUCCEEDED'"
                " ORDER BY finished_at DESC LIMIT 1", (version_id, policy_id))
    found = cur.fetchone()
    if not found:
        raise EvidenceMissing(f"no successful run of {version_id} with {policy_id}; submit one first")
    return _with_evidence(runs.status(conn, found[0]))


def solved_run(conn, run_id):
    """A named run, refused unless it SUCCEEDED and still has its evidence files."""
    status = runs.status(conn, run_id)          # KeyError for an unknown run
    if status["state"] != "SUCCEEDED":
        raise ValueError(f"{run_id} is {status['state']}; only a run that passed validation can be compared")
    return _with_evidence(status)


def kind_of(base, comp):
    """'dataset' or 'configuration': which single input differs between two runs."""
    same_data = base["dataset_version_id"] == comp["dataset_version_id"]
    same_policy = base["policy_configuration_id"] == comp["policy_configuration_id"]
    if same_data and same_policy:
        raise ValueError(f"both runs solved {base['dataset_version_id']} with {base['policy_configuration_id']}; "
                         "pick runs that differ in the dataset or in the policy")
    if not same_data and not same_policy:
        raise ValueError(f"the runs differ in both dataset ({base['dataset_version_id']} vs "
                         f"{comp['dataset_version_id']}) and policy ({base['policy_configuration_id']} vs "
                         f"{comp['policy_configuration_id']}), so a difference couldn't be put down to either; "
                         "compare one change at a time")
    return "configuration" if same_data else "dataset"


class RunData:
    def __init__(self, run):
        self.run, d = run, run["dir"]
        self.metrics = json.loads((d / "evaluation/metrics.json").read_text())
        self.meta = json.loads((d / "evaluation/run_metadata.json").read_text())
        policy_file = d / "inputs/policy_configuration.json"
        self.policy = json.loads(policy_file.read_text())["content"] if policy_file.is_file() else {}
        self.ship = pd.read_csv(d / "solution/shipments.csv")
        self.prod = pd.read_csv(d / "solution/production.csv")
        self.ledger = pd.read_csv(d / "solution/cost_component_ledger.csv")
        self.roll = pd.read_csv(d / "solution/inventory_cost_rollforward.csv")
        self.lanes = pd.read_csv(d / "inputs/data/shipping_lanes.csv").set_index("lane_id")
        self.impacts = pd.read_csv(d / "inputs/data/disruption_impacts.csv")
        nodes_file = d / "inputs/data/network_nodes.csv"
        self.node_names = (pd.read_csv(nodes_file).set_index("node_id")["node_name"].to_dict()
                           if nodes_file.is_file() else {})
        periods = sorted(self.roll["period_id"].unique())
        self.ship["lead_weeks"] = [periods.index(a) - periods.index(t) for t, a in
                                   zip(self.ship["dispatch_period_id"], self.ship["arrival_period_id"])]
        self.ship["expedited"] = self.ship["lane_id"].map(self.lanes["expedited_flag"]).astype(bool)
        self.ship["mode"] = self.ship["lane_id"].map(self.lanes["transport_mode"])

    def site(self, node):
        name = self.node_names.get(node)
        return f"{name} ({node})" if name else node

    def lane_route(self, lane_id):
        """(from, to) in words for a lane: ('Shenzhen Site 01 (NODE-0001)', 'Dortmund (NODE-0036)')."""
        if lane_id not in self.lanes.index:
            return lane_id, ""
        lane = self.lanes.loc[lane_id]
        return self.site(lane["origin_node_id"]), self.site(lane["destination_node_id"])

    def component(self, name):
        return float(self.ledger.loc[self.ledger["cost_component"] == name, "amount_eur"].sum())


# =============================================================================
# Metrics: (name, unit, how to compute, how to read a change)
# =============================================================================
def _share(part, whole):
    return part / whole if whole else 0.0


METRICS = [
    ("service_rate", "fraction", lambda r: r.metrics["service_rate"],
     "Share of terminal demand served. Any fall is the first thing to explain: stage 1 protects service before cost."),
    ("weighted_shortage", "weighted units", lambda r: r.metrics["weighted_shortage"],
     "Stage-1 objective. Zero in both means the disruption was absorbed without unmet demand."),
    ("stage_2_value_cost_eur", "EUR", lambda r: r.metrics["resilience_metrics"]["stage_2_value_cost_eur"],
     "Stage-2 objective (served + closing value + activation + holding): the total cost of serving under this reality."),
    ("terminal_served_value_eur", "EUR", lambda r: r.metrics["terminal_served_value_eur"],
     "Recursive value of what the plants received; higher means each unit carries more accumulated cost."),
    ("closing_inventory_value_eur", "EUR", lambda r: r.metrics["closing_inventory_value_eur"],
     "Value left in stock at P12."),
    ("closing_inventory_quantity", "units", lambda r: r.metrics["closing_inventory_quantity"],
     "Units left in stock at P12; a fall means buffer stock was consumed to cover the disruption."),
    ("average_inventory_quantity", "units", lambda r: float(r.roll.groupby("period_id")["closing_quantity"].sum().mean()),
     "Average units held across the 12 weeks; a rise means stock was built ahead of the disruption."),
    ("shipped_quantity", "units", lambda r: float(r.ship["quantity"].sum()),
     "Total units moved on all lanes."),
    ("expedited_quantity", "units", lambda r: float(r.ship.loc[r.ship["expedited"], "quantity"].sum()),
     "Units moved on expedited (premium) lanes: the main lever against transit delay."),
    ("expedited_share", "fraction", lambda r: _share(r.ship.loc[r.ship["expedited"], "quantity"].sum(), r.ship["quantity"].sum()),
     "Share of shipped units on expedited lanes."),
    ("quantity_weighted_lead_weeks", "weeks", lambda r: _share((r.ship["quantity"] * r.ship["lead_weeks"]).sum(), r.ship["quantity"].sum()),
     "Average dispatch-to-arrival time per unit shipped."),
    ("active_shipments", "count", lambda r: r.metrics["resilience_metrics"]["active_shipments"],
     "Route-period shipments used."),
    ("active_contracts", "count", lambda r: r.metrics["resilience_metrics"]["active_contracts"],
     "Supply relationships activated over the horizon; a rise means extra sources were brought in."),
    ("production_quantity", "units", lambda r: float(r.prod["output_quantity"].sum()),
     "Units made by all recipes."),
    ("active_production_runs", "count", lambda r: r.metrics["resilience_metrics"]["active_production_runs"],
     "Recipe-period runs used."),
    ("surge_quantity", "units", lambda r: r.metrics["resilience_metrics"]["total_surge_quantity"],
     "Units made or sourced above regular capacity, at a premium."),
    ("boundary_source_quantity", "units", lambda r: r.metrics["resilience_metrics"]["total_source_quantity"],
     "Units bought in at external boundaries."),
] + [(f"cost_{c.lower()}_eur", "EUR", (lambda r, c=c: r.component(c)),
      f"Ledger total for {c} (each realised cost counted once).") for c in COMPONENTS]


def interpretation(name, unit, base, comp, text):
    """A change in plain words (lead review): what moved, whether that is better or worse, and
    what the measure means, from the shared glossary (capstone/app/labels.py)."""
    meaning = labels.explain(name) or text
    change = comp - base
    if abs(change) <= 1e-6 * max(1.0, abs(base)):
        return f"No change. {meaning}"
    direction = "Up" if change > 0 else "Down"
    pct = f" ({change / base:+.2%})" if base else ""
    if unit == "EUR":
        amount = f"{abs(change):,.2f} EUR"
    elif unit == "fraction":
        amount = f"{abs(change) * 100:.2f} percentage points"
    else:
        amount = f"{abs(change):,.4g} {unit}"
    better = labels.GLOSSARY.get(name, {}).get("better")
    verdict = ""
    if better:
        verdict = ", better" if (change > 0) == (better == "higher") else ", worse"
    return f"{direction} {amount}{pct}{verdict}. {meaning}"


# =============================================================================
# Comparison
# =============================================================================
EFFECT = {"dataset": "data effect", "configuration": "policy effect"}


def _identity(kind, b, c):
    """The schema's identity columns, and the comparison id, for one kind of comparison."""
    if kind == "dataset":
        cid = f"CMP-{b['dataset_version_id']}-vs-{c['dataset_version_id']}-{b['policy_configuration_id']}"
        return cid.replace("@", "-"), {"base_dataset_version_id": b["dataset_version_id"],
                                       "comparison_dataset_version_id": c["dataset_version_id"],
                                       "policy_configuration_id": b["policy_configuration_id"]}
    cid = f"CFG-{b['dataset_version_id']}-{b['policy_configuration_id']}-vs-{c['policy_configuration_id']}"
    return cid.replace("@", "-"), {"dataset_version_id": b["dataset_version_id"],
                                   "base_policy_configuration_id": b["policy_configuration_id"],
                                   "comparison_policy_configuration_id": c["policy_configuration_id"]}


def compare_runs(base_run, comp_run):
    """(kind, comparison_id, base RunData, comparison RunData, schema rows) for two solved runs."""
    kind = kind_of(base_run, comp_run)
    base, comp = RunData(base_run), RunData(comp_run)
    cid, ids = _identity(kind, base_run, comp_run)
    rows = []
    for name, unit, f, text in METRICS:
        b, c = float(f(base)), float(f(comp))
        rows.append({"comparison_id": cid, "base_run_id": base_run["run_id"], "comparison_run_id": comp_run["run_id"],
                     **ids, "metric_name": name, "base_value": b, "comparison_value": c, "absolute_change": c - b,
                     "unit": unit, "business_interpretation": interpretation(name, unit, b, c, text)})
    return kind, cid, base, comp, rows


def compare(conn, base_version, comp_version, policy_id):
    """Dataset comparison: the latest successful run of each version under one policy."""
    _, cid, base, comp, rows = compare_runs(latest_run(conn, base_version, policy_id),
                                            latest_run(conn, comp_version, policy_id))
    return cid, base, comp, rows


def lane_changes(base, comp, top=8):
    """Where the flow moved: units per lane, baseline vs scenario."""
    b = base.ship.groupby("lane_id")["quantity"].sum()
    c = comp.ship.groupby("lane_id")["quantity"].sum()
    df = pd.DataFrame({"base": b, "scenario": c}).fillna(0.0)
    df["change"] = df["scenario"] - df["base"]
    df["mode"] = df.index.map(comp.lanes["transport_mode"])
    df["expedited"] = df.index.map(comp.lanes["expedited_flag"])
    df["disrupted"] = df.index.isin(comp.impacts.loc[comp.impacts["target_entity_type"] == "LANE", "target_entity_id"])
    df["origin"] = [comp.lane_route(lane)[0] for lane in df.index]
    df["destination"] = [comp.lane_route(lane)[1] for lane in df.index]
    return df.reindex(df["change"].abs().sort_values(ascending=False).index).head(top)


def disruptions(base, comp):
    """Disruption impacts in the comparison dataset that the base dataset doesn't have."""
    def key(r):
        return tuple(str(v) for k, v in r.items() if k not in ("impact_id", "scenario_id"))
    known = {key(r) for r in base.impacts.to_dict("records")}
    rows = comp.impacts.astype(object).where(comp.impacts.notna(), None)
    out = [r for r in rows.to_dict("records") if key(r) not in known]
    for r in out:      # what the target is, in words: a lane as from -> to, a node by name
        kind, target = r["target_entity_type"], r["target_entity_id"]
        r["target_label"] = (" → ".join(comp.lane_route(target)) if kind == "LANE"
                             else comp.site(target) if kind == "NODE" else f"{kind} {target}")
    return out


def _flatten(d, prefix=""):
    out = {}
    for k, v in d.items():
        if isinstance(v, dict) and v:
            out.update(_flatten(v, f"{prefix}{k}."))
        else:
            out[f"{prefix}{k}"] = v
    return out


def policy_changes(base, comp):
    """Every policy setting that differs, as {setting, base, comparison}. Names and wording are left out."""
    b, c = _flatten(base.policy), _flatten(comp.policy)
    return [{"setting": k, "base": b.get(k), "comparison": c.get(k)} for k in sorted(set(b) | set(c))
            if b.get(k) != c.get(k) and k not in ("name", "description") and not k.startswith("interpretations.")]


def _card(run):
    return {k: run.get(k) for k in ("run_id", "dataset_version_id", "policy_configuration_id", "label", "freshness",
                                    "stage_1_status", "solver_status", "finished_at")}


def explain_runs(conn, base_run_id, comp_run_id):
    """Everything the comparison screen shows for two run ids."""
    kind, cid, base, comp, rows = compare_runs(solved_run(conn, base_run_id), solved_run(conn, comp_run_id))
    lanes = [{"lane_id": lane, "origin": r["origin"], "destination": r["destination"], "mode": r["mode"],
              "expedited": bool(r["expedited"]), "disrupted": bool(r["disrupted"]),
              "base": float(r["base"]), "comparison": float(r["scenario"]), "change": float(r["change"])}
             for lane, r in lane_changes(base, comp).iterrows()]
    return {"kind": kind, "comparison_id": cid, "effect": EFFECT[kind],
            "base": _card(base.run), "comparison": _card(comp.run), "lanes": lanes,
            "metrics": [{**r, "label": labels.label(r["metric_name"]), "explain": labels.explain(r["metric_name"])}
                        for r in rows],
            "disruptions": disruptions(base, comp) if kind == "dataset" else [],
            "policy_changes": policy_changes(base, comp) if kind == "configuration" else []}


def _save(kind, cid, base, comp, rows):
    jsonschema.validate(rows, json.loads((SCHEMAS / f"{kind}_comparison.schema.json").read_text()))
    out = OUT / cid
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out / f"{kind}_comparison.csv", index=False)
    (out / "summary.md").write_text(summary(kind, cid, base, comp, rows))
    return out


def write(conn, base_version, comp_versions, policy_id):
    written = []
    results = {}
    for comp_version in comp_versions:
        cid, base, comp, rows = compare(conn, base_version, comp_version, policy_id)
        written.append(_save("dataset", cid, base, comp, rows))
        results[comp_version] = {r["metric_name"]: r for r in rows}
    return written, results


def write_runs(conn, base_run_id, comp_run_id):
    kind, cid, base, comp, rows = compare_runs(solved_run(conn, base_run_id), solved_run(conn, comp_run_id))
    return _save(kind, cid, base, comp, rows)


def summary(kind, cid, base, comp, rows):
    b, c = base.run, comp.run
    m = {r["metric_name"]: r for r in rows}
    stage2 = m["stage_2_value_cost_eur"]
    movers = sorted((r for r in rows if r["metric_name"].startswith("cost_") and abs(r["absolute_change"]) > 1),
                    key=lambda r: -abs(r["absolute_change"]))
    if kind == "dataset":
        title = f"# {c['dataset_version_id']} vs {b['dataset_version_id']} ({b['policy_configuration_id']})"
        same = "Same policy, so every difference below is a data effect."
    else:
        title = f"# {c['policy_configuration_id']} vs {b['policy_configuration_id']} on {b['dataset_version_id']}"
        same = "Same dataset, so every difference below is a policy effect."
    lines = [title, "", f"Comparison `{cid}`. {same}", "",
             "| Run | Freshness | Stage 1 |", "|---|---|---|",
             f"| {b['run_id']} | {b['freshness']} | {b['stage_1_status'] or 'not recorded'} |",
             f"| {c['run_id']} | {c['freshness']} | {c['stage_1_status'] or 'not recorded'} |", "",
             "## Headline", "",
             f"- {labels.label('service_rate')}: {m['service_rate']['base_value']:.2%} -> "
             f"{m['service_rate']['comparison_value']:.2%}; {labels.label('weighted_shortage').lower()} "
             f"{m['weighted_shortage']['base_value']:.4g} -> {m['weighted_shortage']['comparison_value']:.4g}",
             f"- {labels.label('stage_2_value_cost_eur')}: {stage2['base_value']:,.2f} -> {stage2['comparison_value']:,.2f} "
             f"({stage2['absolute_change']:+,.2f}, {stage2['absolute_change'] / stage2['base_value']:+.2%})",
             f"  _{labels.explain('stage_2_value_cost_eur')}_", "",
             "## Cost components that moved", "", "| Cost | Base | Comparison | Change |", "|---|---:|---:|---:|"]
    lines += [f"| {labels.label(r['metric_name'])} | {r['base_value']:,.2f} | {r['comparison_value']:,.2f} | "
              f"{r['absolute_change']:+,.2f} |" for r in movers]
    lines += ["", "## Plan changes", "", "| Measure | Base | Comparison | Change |", "|---|---:|---:|---:|"]
    for name in ("shipped_quantity", "expedited_quantity", "expedited_share", "quantity_weighted_lead_weeks",
                 "average_inventory_quantity", "closing_inventory_quantity", "active_contracts", "active_shipments",
                 "production_quantity", "surge_quantity"):
        r = m[name]
        lines.append(f"| {labels.label(name)} | {r['base_value']:,.4g} | {r['comparison_value']:,.4g} | {r['absolute_change']:+,.4g} |")
    lines += ["", "## Lanes with the largest flow change", "",
              "| From | To | Mode | Expedited | Disrupted | Base | Comparison | Change |",
              "|---|---|---|---|---|---:|---:|---:|"]
    for lane, r in lane_changes(base, comp).iterrows():
        lines.append(f"| {r['origin']} | {r['destination']} ({lane}) | {r['mode']} | {'yes' if r['expedited'] else ''} | {'yes' if r['disrupted'] else ''} | "
                     f"{r['base']:,.0f} | {r['scenario']:,.0f} | {r['change']:+,.0f} |")
    if kind == "dataset":
        lines += ["", "## Disruption applied", ""]
        lines += [f"- {r['target_label']}"
                  f"{' ' + r['target_material_id'] if r['target_material_id'] else ''} "
                  f"{r['start_period_id']}-{r['end_period_id']}: {r['notes']}" for r in disruptions(base, comp)]
    else:
        lines += ["", "## Policy settings changed", "", "| Setting | Base | Comparison |", "|---|---|---|"]
        lines += [f"| {p['setting']} | {p['base']} | {p['comparison']} |" for p in policy_changes(base, comp)]
    return "\n".join(lines) + "\n"


# =============================================================================
# BASE against the published reference benchmark (CAP-F-020, CAP-F-028)
# =============================================================================
def benchmark(conn, run_id):
    """A BASE run against the published reference controls, grain by grain. The reference
    allocation is only compared with, never used as a model input or as the unique answer."""
    run = solved_run(conn, run_id)
    rep_file = run["dir"] / "evaluation" / "base_benchmark_reproduction.json"
    if not rep_file.is_file():
        raise ValueError(f"{run_id} solved {run['dataset_version_id']}, which isn't the unedited BASE package, "
                         "so the published BASE benchmark doesn't apply to it")
    rep = json.loads(rep_file.read_text())
    contract = json.loads(BENCHMARK.read_text())
    ref, (s1, s2) = contract["metrics"], contract["objective_stages"]
    r = RunData(run)
    rm = r.metrics["resilience_metrics"]
    recon = json.loads((run["dir"] / "evaluation" / "reconciliation_summary.json").read_text())

    def row(grain, metric, unit, ours, theirs, rule=None):
        return {"grain": grain, "metric": metric, "label": labels.label(metric), "explain": labels.explain(metric),
                "unit": unit, "run_value": ours, "reference_value": theirs,
                "difference": None if theirs is None else ours - theirs, "rule": rule}
    rows = [
        row("service", "service_rate", "fraction", r.metrics["service_rate"], ref["service_rate"]),
        row("service", "served_quantity", "units", r.metrics["served_quantity"], ref["served_quantity"]),
        row("service", "weighted_shortage", "weighted units", rep["candidate_weighted_shortage"], s1["reference_value"],
            f"must be at most {s1['reproduction_upper_bound']:g}"),
        row("objective", "stage_2_value_cost_eur", "EUR", rep["candidate_stage_2_value_cost_eur"], s2["reference_value"],
            f"must be at most the ceiling {s2['reproduction_upper_bound']:,.2f} EUR; lower is a stronger valid plan"),
        row("objective", "served_value_eur", "EUR", r.metrics["terminal_served_value_eur"],
            ref["terminal_served_value_eur"]),
        row("objective", "closing_inventory_value_eur", "EUR", r.metrics["closing_inventory_value_eur"],
            ref["terminal_closing_inventory_value_eur"]),
        row("plan", "shipped_quantity", "units", float(r.ship["quantity"].sum()), ref["total_shipment_quantity"]),
        row("plan", "production_quantity", "units", float(r.prod["output_quantity"].sum()),
            ref["total_production_quantity"]),
        row("plan", "boundary_source_quantity", "units", rm["total_source_quantity"], ref["total_source_quantity"]),
        row("plan", "closing_inventory_quantity", "units", r.metrics["closing_inventory_quantity"],
            ref["terminal_closing_inventory_quantity"]),
        row("plan", "active_contracts", "count", rm["active_contracts"], ref["active_contracts"]),
        row("plan", "active_shipments", "count", rm["active_shipments"], ref["active_shipments"]),
        row("plan", "active_production_runs", "count", rm["active_production_runs"], ref["active_production_runs"]),
    ] + [row("cost", c, "EUR", r.component(c), ref["component_totals_eur"].get(c, 0.0)) for c in COMPONENTS]
    iv = contract["independent_validation"]
    return {"run": _card(run), "benchmark_id": contract["benchmark_id"],
            "reproduction_pass": rep["reproduction_pass_flag"], "ceiling_eur": s2["reproduction_upper_bound"],
            "reference_eur": s2["reference_value"], "explanation": rep["material_difference_explanation"],
            "aggregate_rule": contract["reproduction_contract"]["aggregate_difference_rule"],
            "rows": rows,
            "validation": {
                "run": {"physical_pass": rep["physical_validation_pass_flag"],
                        "recursive_pass": rep["recursive_validation_pass_flag"],
                        "checks": recon["quantity_checks"] + recon["value_checks"] + recon["unit_cost_checks"],
                        "failed_checks": recon["failed_checks"],
                        "max_quantity_residual": recon["maximum_quantity_residual"],
                        "max_value_residual_eur": recon["maximum_value_residual_eur"]},
                "reference": {"physical_pass": iv["physical"]["passed"],
                              "recursive_pass": iv["recursive_accounting"]["passed"],
                              "checks": iv["physical"]["checked_equations"] + iv["recursive_accounting"]["checked_equations"],
                              "max_quantity_residual": iv["physical"]["maximum_residual"],
                              "max_value_residual_eur": iv["recursive_accounting"]["maximum_residual"]}},
            "method": {"run": r.meta.get("formulation_classification"), "reference": contract["method_classification"],
                       "global_optimality_claimed": False, "reference_allocation_unique": False}}


if __name__ == "__main__":
    from capstone.db.connection import connect
    p = argparse.ArgumentParser()
    p.add_argument("--base", help="base dataset version, e.g. BASE@v1")
    p.add_argument("--compare", nargs="+", help="comparison dataset versions")
    p.add_argument("--policy", help="policy configuration both are solved with")
    p.add_argument("--runs", nargs=2, metavar=("BASE_RUN", "COMPARISON_RUN"),
                   help="compare two named runs (dataset or configuration comparison)")
    a = p.parse_args()
    with connect() as c:
        if a.runs:
            paths = [write_runs(c, *a.runs)]
        else:
            if not (a.base and a.compare and a.policy):
                p.error("give --runs, or --base, --compare and --policy")
            paths, _ = write(c, a.base, a.compare, a.policy)
    for path in paths:
        print(f"wrote {path.relative_to(REPO_ROOT)}")
