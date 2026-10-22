"""Dataset comparison (CAP-F-024, CAP-F-029): a stress scenario against its baseline, same policy.

Takes the latest SUCCEEDED run of each published dataset version under one policy
configuration, refuses runs whose evidence files are missing, and writes

  capstone/artifacts/comparisons/<comparison_id>/dataset_comparison.csv   (schema-valid)
  capstone/artifacts/comparisons/<comparison_id>/summary.md               (what changed and why)

Only the dataset differs between the runs, so every difference is a data effect, never
a policy effect (CAP-F-031 keeps those separate).

Run:  python -m capstone.analysis.compare --base BASE@v1 --compare SCN-02@v1 SCN-05@v1 --policy DEFAULT@v1
"""
import argparse
import json
from pathlib import Path

import jsonschema
import pandas as pd

from capstone.paths import REPO_ROOT

OUT = REPO_ROOT / "capstone" / "artifacts" / "comparisons"
SCHEMA = REPO_ROOT / "schemas" / "required_outputs" / "dataset_comparison.schema.json"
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
def latest_run(conn, version_id, policy_id):
    cur = conn.cursor()
    cur.execute("SELECT run_id, artifact_dir, freshness, stage_1_status FROM solve.run_status"
                " WHERE dataset_version_id = %s AND policy_configuration_id = %s AND state = 'SUCCEEDED'"
                " ORDER BY finished_at DESC LIMIT 1", (version_id, policy_id))
    found = cur.fetchone()
    if not found:
        raise EvidenceMissing(f"no successful run of {version_id} with {policy_id}; submit one first")
    run_id, path, freshness, stage1 = found
    path = Path(path)
    missing = [f for f in REQUIRED if not (path / f).is_file() or (path / f).stat().st_size == 0]
    if missing:
        raise EvidenceMissing(f"{run_id} has no evidence files ({', '.join(missing[:3])}...); "
                              "re-run it, a comparison can't rest on a result it can't show")
    return {"run_id": run_id, "dir": path, "freshness": freshness, "stage_1_status": stage1}


class RunData:
    def __init__(self, run):
        self.run, d = run, run["dir"]
        self.metrics = json.loads((d / "evaluation/metrics.json").read_text())
        self.meta = json.loads((d / "evaluation/run_metadata.json").read_text())
        self.ship = pd.read_csv(d / "solution/shipments.csv")
        self.prod = pd.read_csv(d / "solution/production.csv")
        self.ledger = pd.read_csv(d / "solution/cost_component_ledger.csv")
        self.roll = pd.read_csv(d / "solution/inventory_cost_rollforward.csv")
        self.lanes = pd.read_csv(d / "inputs/data/shipping_lanes.csv").set_index("lane_id")
        self.impacts = pd.read_csv(d / "inputs/data/disruption_impacts.csv")
        periods = sorted(self.roll["period_id"].unique())
        self.ship["lead_weeks"] = [periods.index(a) - periods.index(t) for t, a in
                                   zip(self.ship["dispatch_period_id"], self.ship["arrival_period_id"])]
        self.ship["expedited"] = self.ship["lane_id"].map(self.lanes["expedited_flag"]).astype(bool)
        self.ship["mode"] = self.ship["lane_id"].map(self.lanes["transport_mode"])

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
    change = comp - base
    if abs(change) <= 1e-6 * max(1.0, abs(base)):
        return f"Unchanged. {text}"
    direction = "up" if change > 0 else "down"
    pct = f" ({change / base:+.1%})" if base else ""
    amount = f"{abs(change):,.2f} EUR" if unit == "EUR" else f"{abs(change):,.4g} {unit}"
    return f"{direction} {amount}{pct}. {text}"


# =============================================================================
# Comparison
# =============================================================================
def compare(conn, base_version, comp_version, policy_id):
    base, comp = RunData(latest_run(conn, base_version, policy_id)), RunData(latest_run(conn, comp_version, policy_id))
    cid = f"CMP-{base_version}-vs-{comp_version}-{policy_id}".replace("@", "-")
    rows = []
    for name, unit, f, text in METRICS:
        b, c = float(f(base)), float(f(comp))
        rows.append({"comparison_id": cid, "base_run_id": base.run["run_id"], "comparison_run_id": comp.run["run_id"],
                     "base_dataset_version_id": base_version, "comparison_dataset_version_id": comp_version,
                     "policy_configuration_id": policy_id, "metric_name": name, "base_value": b,
                     "comparison_value": c, "absolute_change": c - b, "unit": unit,
                     "business_interpretation": interpretation(name, unit, b, c, text)})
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
    return df.reindex(df["change"].abs().sort_values(ascending=False).index).head(top)


def write(conn, base_version, comp_versions, policy_id):
    schema = json.loads(SCHEMA.read_text())
    written = []
    results = {}
    for comp_version in comp_versions:
        cid, base, comp, rows = compare(conn, base_version, comp_version, policy_id)
        jsonschema.validate(rows, schema)
        out = OUT / cid
        out.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(rows).to_csv(out / "dataset_comparison.csv", index=False)
        (out / "summary.md").write_text(summary(cid, base, comp, rows, base_version, comp_version, policy_id))
        written.append(out)
        results[comp_version] = {r["metric_name"]: r for r in rows}
    return written, results


def summary(cid, base, comp, rows, base_version, comp_version, policy_id):
    m = {r["metric_name"]: r for r in rows}
    stage2 = m["stage_2_value_cost_eur"]
    movers = sorted((r for r in rows if r["metric_name"].startswith("cost_") and abs(r["absolute_change"]) > 1),
                    key=lambda r: -abs(r["absolute_change"]))
    lines = [f"# {comp_version} vs {base_version} ({policy_id})", "",
             f"Comparison `{cid}`. Same policy, so every difference below is a data effect.", "",
             "| Run | Freshness | Stage 1 |", "|---|---|---|",
             f"| {base.run['run_id']} | {base.run['freshness']} | {base.run['stage_1_status'] or 'not recorded'} |",
             f"| {comp.run['run_id']} | {comp.run['freshness']} | {comp.run['stage_1_status'] or 'not recorded'} |", "",
             "## Headline", "",
             f"- Service: {m['service_rate']['base_value']:.2%} -> {m['service_rate']['comparison_value']:.2%}; "
             f"weighted shortage {m['weighted_shortage']['base_value']:.4g} -> {m['weighted_shortage']['comparison_value']:.4g}",
             f"- Stage 2: {stage2['base_value']:,.2f} -> {stage2['comparison_value']:,.2f} EUR "
             f"({stage2['absolute_change']:+,.2f}, {stage2['absolute_change'] / stage2['base_value']:+.2%})", "",
             "## Cost components that moved", "", "| Component | Base | Scenario | Change |", "|---|---:|---:|---:|"]
    lines += [f"| {r['metric_name'][5:-4].upper()} | {r['base_value']:,.2f} | {r['comparison_value']:,.2f} | "
              f"{r['absolute_change']:+,.2f} |" for r in movers]
    lines += ["", "## Plan changes", "", "| Metric | Base | Scenario | Change |", "|---|---:|---:|---:|"]
    for name in ("shipped_quantity", "expedited_quantity", "expedited_share", "quantity_weighted_lead_weeks",
                 "average_inventory_quantity", "closing_inventory_quantity", "active_contracts", "active_shipments",
                 "production_quantity", "surge_quantity"):
        r = m[name]
        lines.append(f"| {name} | {r['base_value']:,.4g} | {r['comparison_value']:,.4g} | {r['absolute_change']:+,.4g} |")
    lines += ["", "## Lanes with the largest flow change", "",
              "| Lane | Mode | Expedited | Disrupted | Base | Scenario | Change |", "|---|---|---|---|---:|---:|---:|"]
    for lane, r in lane_changes(base, comp).iterrows():
        lines.append(f"| {lane} | {r['mode']} | {'yes' if r['expedited'] else ''} | {'yes' if r['disrupted'] else ''} | "
                     f"{r['base']:,.0f} | {r['scenario']:,.0f} | {r['change']:+,.0f} |")
    lines += ["", "## Disruption applied", ""]
    lines += [f"- {r.target_entity_type} {r.target_entity_id}"
              f"{' ' + r.target_material_id if isinstance(r.target_material_id, str) else ''} "
              f"{r.start_period_id}-{r.end_period_id}: {r.notes}" for r in comp.impacts.itertuples()]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    from capstone.db.connection import connect
    p = argparse.ArgumentParser()
    p.add_argument("--base", required=True)
    p.add_argument("--compare", nargs="+", required=True)
    p.add_argument("--policy", required=True)
    a = p.parse_args()
    with connect() as c:
        paths, _ = write(c, a.base, a.compare, a.policy)
    for path in paths:
        print(f"wrote {path.relative_to(REPO_ROOT)}")
