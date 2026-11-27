"""Decision summary (CAP-F-026): one page that connects the selected dataset and policy
versions, what changed in the data or the policy, the plan, its validation, the trade-off
against a baseline, a recommendation, who has authority to act, and the limitations.

Every statement is built from stored evidence (the run's files, the published version, the
policy record, the authority grants), so the summary can't claim more than the run shows.
The recommendation is a templated reading of those numbers, labelled as such; the planner
adds their own judgement on the screen before downloading it.

  build(conn, run_id, baseline_id=None)  the summary as a dict (baseline chosen if omitted)
  markdown(summary)                     the same as a Markdown document, for the evidence pack

Run:  python -m capstone.analysis.decision <run_id> [--baseline <run_id>]
      writes capstone/artifacts/decisions/<run_id>.md (the run's own folder stays as solved)
"""
import argparse
import json
from pathlib import Path

import pandas as pd

from capstone.analysis import compare as cmp
from capstone.app import labels
from capstone.db import drafts
from capstone.db import policy as pol
from capstone.db import publish as pb
from capstone.paths import REPO_ROOT

TOL = 1e-5          # the validator's quantity tolerance


# =============================================================================
# Baseline
# =============================================================================
def baselines(conn, run):
    """Succeeded runs that differ from `run` in exactly one input, latest per (dataset,
    policy), best candidates first: the dataset's parent under the same policy, then the same
    dataset under another policy."""
    version = pb.get_version(conn, run["dataset_version_id"])
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT ON (dataset_version_id, policy_configuration_id) run_id, dataset_version_id,"
                " policy_configuration_id FROM solve.run_status WHERE state = 'SUCCEEDED' AND run_id <> %s"
                " AND ((dataset_version_id = %s) <> (policy_configuration_id = %s))"
                " ORDER BY dataset_version_id, policy_configuration_id, finished_at DESC",
                (run["run_id"], run["dataset_version_id"], run["policy_configuration_id"]))

    def rank(row):
        _rid, dsv, policy = row
        if dsv == version["parent_dataset_version_id"]:
            return 0
        if dsv.startswith("BASE@") and policy == run["policy_configuration_id"]:
            return 1
        if dsv == run["dataset_version_id"] and policy.startswith("DEFAULT@"):
            return 2
        return 3
    return [{"run_id": r[0], "dataset_version_id": r[1], "policy_configuration_id": r[2]}
            for r in sorted(cur.fetchall(), key=rank)]


# =============================================================================
# Sections
# =============================================================================
def _versions(conn, run):
    v = pb.get_version(conn, run["dataset_version_id"])
    p = pol.get(conn, run["policy_configuration_id"])
    return {
        "dataset": {k: v[k] for k in ("dataset_version_id", "lineage_id", "parent_dataset_version_id",
                                      "source_package_id", "published_by", "published_at", "purpose",
                                      "dataset_content_hash", "withdrawn_at", "withdrawal_reason")},
        "policy": {k: p[k] for k in ("policy_configuration_id", "name", "created_by", "created_at", "reason",
                                     "content_hash", "withdrawn_at")},
        "policy_content": p["content"],
    }


class _RunInputs:
    """The run's own input CSVs as a data source, for naming IDs."""
    def __init__(self, d):
        self.d = Path(d) / "inputs" / "data"

    def read(self, table):
        return pd.read_csv(self.d / f"{table}.csv")


def _data_changes(conn, run, names):
    """Field changes of the run's dataset version against its parent version, if it has one,
    each with its record in words."""
    v = pb.get_version(conn, run["dataset_version_id"])
    if not v["parent_dataset_version_id"]:
        return {"parent": None, "rows": [], "records": 0}
    rows = [{**r, "record_label": names.key(r["business_key"])}
            for r in drafts.change_set(conn, v["parent_dataset_version_id"], v["dataset_version_id"])]
    return {"parent": v["parent_dataset_version_id"], "rows": rows,
            "records": len({(r["master_name"], r["business_key"]) for r in rows})}


def _demand_at_risk(d, names):
    """Demand not served, per plant and material, largest first."""
    ds = pd.read_csv(d / "solution" / "demand_service.csv")
    short = ds[ds["shortage_quantity"] > TOL]
    if short.empty:
        return []
    g = short.groupby(["plant_id", "material_id"]).agg(shortage=("shortage_quantity", "sum"),
                                                       weeks=("period_id", lambda s: ", ".join(sorted(s))))
    g = g.sort_values("shortage", ascending=False).reset_index()
    return [{"plant": r.plant_id, "material": r.material_id, "plant_name": names.one(r.plant_id) or r.plant_id,
             "material_name": names.one(r.material_id) or r.material_id, "shortage": round(float(r.shortage), 3),
             "weeks": r.weeks} for r in g.itertuples()]


def _validation(run, d):
    rec = json.loads((d / "evaluation" / "reconciliation_summary.json").read_text())
    meta = json.loads((d / "evaluation" / "run_metadata.json").read_text())
    return {"validation_pass": run["validation_pass"], "benchmark_pass": run["benchmark_pass"],
            "failed_checks": rec.get("failed_checks"), "reconciliation_pass": rec.get("reconciliation_pass_flag"),
            "hard_violations": meta.get("hard_violation_count"),
            "max_quantity_residual": rec.get("maximum_quantity_residual"),
            "max_value_residual_eur": rec.get("maximum_value_residual_eur"),
            "solver_status": meta.get("status"), "classification": meta.get("formulation_classification"),
            "relative_gap": meta.get("relative_gap"), "relative_gap_cost": _cost_gap(d),
            "termination": meta.get("termination_message")}


def _cost_gap(d):
    """Relative gap of step 2 (lowest cost) in the kept pass, or None for runs without solver_stages.json."""
    f = d / "evaluation" / "solver_stages.json"
    if not f.is_file():
        return None
    it = next(i for i in json.loads(f.read_text())["iterations"] if i["selected"])
    return next((st.get("relative_gap") for st in it["stages"] if st["stage"] == "REALISED_COST_PROXY"), None)


def _holders(conn, role):
    cur = conn.cursor()
    cur.execute("SELECT actor_id FROM governance.role_grant WHERE role = %s AND revoked_at IS NULL ORDER BY 1", (role,))
    return [r[0] for r in cur.fetchall()]


def _authority(conn, run, versions, d, kind):
    """Who decided what so far, and which roles must act to adopt the recommendation."""
    exceptions = json.loads((d / "evaluation" / "policy_exceptions.json").read_text()).get("exceptions", []) \
        if (d / "evaluation" / "policy_exceptions.json").is_file() else []
    so_far = [
        {"step": f"published {versions['dataset']['dataset_version_id']}", "by": versions["dataset"]["published_by"],
         "role": "PUBLISHER"},
        {"step": f"created {versions['policy']['policy_configuration_id']}", "by": versions["policy"]["created_by"],
         "role": "POLICY_OWNER"},
        {"step": f"requested run {run['run_id']}", "by": run["requested_by"], "role": "PLANNER"},
    ] + [{"step": f"approved exception {e['exception_id']} ({e['master']} {e['business_key']}.{e['field']})",
          "by": e["approved_by"], "role": "EXCEPTION_APPROVER"} for e in exceptions]
    needed = []
    if kind == "configuration":
        needed.append(("POLICY_OWNER", f"make {run['policy_configuration_id']} the planning policy"))
    if kind == "dataset" or versions["dataset"]["parent_dataset_version_id"]:
        needed.append(("PUBLISHER", f"keep {run['dataset_version_id']} as the selected dataset version"))
    if exceptions:
        needed.append(("EXCEPTION_APPROVER", "confirm the exceptions still apply when the plan is released"))
    needed.append(("PLANNER", "re-solve if any version becomes stale before release"))
    return {"so_far": so_far,
            "needed": [{"role": r, "for": why, "holders": _holders(conn, r)} for r, why in needed]}


def _limitations(run, validation, versions):
    out = []
    if validation["classification"] == "HEURISTIC":
        out.append("The method is a declared heuristic: each stage is an exact MILP, but the value estimates for "
                   "insurance, duty and markup make the whole a heuristic. No global optimality is claimed.")
    if validation["solver_status"] == "feasible_time_limited":
        gap = validation["relative_gap"]
        out.append("At least one stage stopped at its time limit with a valid plan"
                   + (f" (final tie-break gap {gap:.1%})" if gap is not None else "") +
                   ". A longer run might find a cheaper or simpler plan; service is unaffected when stage 1 is optimal.")
    if not run["label"].startswith("CURRENT"):
        out.append(f"The result is {run['label']}: a newer dataset or policy version exists, or one was withdrawn.")
    out.append("Every interpretation the data pack doesn't state is declared in the policy (interpretations): "
               + "; ".join(f"{k}: {v}" for k, v in versions["policy_content"].get("interpretations", {}).items()) + ".")
    out.append("The published BASE reference is calibration evidence only; it is never a model input.")
    out.append("Origin-transport responsibility is recorded on Incoterms but not costed: the data has no origin-leg cost.")
    out.append("The plan covers P01-P12 only; stock left at P12 is valued, but what happens after it is not planned.")
    return out


def _recommendation(run, validation, metrics, comparison, d):
    """(verdict, text): a templated reading of the evidence, never stronger than it."""
    if run["state"] != "SUCCEEDED" or validation["validation_pass"] is False:
        return "DO NOT ACT", f"The run is {run['label']} and has no validated plan. Fix the cause and re-solve.", []
    if not run["label"].startswith("CURRENT"):
        return "DO NOT ACT", (f"The result is {run['label']}. Re-solve against the current dataset and policy "
                              "versions before acting on it."), []
    caution = validation["solver_status"] == "feasible_time_limited"
    service = metrics["service_rate"]
    lines = [f"The plan serves {service:.2%} of demand"
             + (" in full" if service >= 1 - 1e-9 else f", leaving {metrics['shortage_quantity']:,.1f} units short")
             + f", for a total plan cost of {metrics['resilience_metrics']['stage_2_value_cost_eur']:,.0f} EUR."]
    verdict = "ACT"
    if comparison:
        by = {m["metric_name"]: m for m in comparison["metrics"]}
        ds, dc = by["service_rate"]["absolute_change"], by["stage_2_value_cost_eur"]["absolute_change"]
        pct = dc / by["stage_2_value_cost_eur"]["base_value"] if by["stage_2_value_cost_eur"]["base_value"] else 0
        inv = by["closing_inventory_quantity"]["absolute_change"]
        exp = by["expedited_quantity"]["absolute_change"]
        base = comparison["base"]
        if comparison["kind"] == "configuration":
            what = f"{run['policy_configuration_id']} instead of {base['policy_configuration_id']}"
            if ds < -1e-9:
                verdict = "DO NOT ACT"
                lines.append(f"Using {what} loses {-ds:.2%} of service: don't adopt it.")
            elif ds > 1e-9:
                lines.append(f"Using {what} raises service by {ds:.2%} for {dc:+,.0f} EUR ({pct:+.2%}): adopt it "
                             "if that service is worth the cost.")
            else:
                lines.append(f"Using {what} keeps service the same and changes cost by {dc:+,.0f} EUR ({pct:+.2%}); "
                             f"stock at P12 changes by {inv:+,.0f} units.")
                # The "buffer" reading only fits a policy that adds safety stock (e.g. RESILIENT), not every policy
                if any(x["setting"].startswith("resilience.") for x in comparison.get("policy_changes", [])):
                    lines.append("Its benefit is the buffer it holds against a future disruption, not service today: "
                                 "adopt it if that protection is worth the cost.")
                else:
                    lines.append("With service unchanged, adopt it only if the cost difference is real and worth it.")
            gap = validation["relative_gap_cost"]
            if caution and gap is not None and abs(pct) < gap:
                lines.append(f"The cost difference ({pct:+.2%}) is smaller than how far the cost step could still be "
                             f"from the cheapest plan ({gap:.1%}), so it may come from the time limit, not the policy.")
        else:
            what = f"{run['dataset_version_id']} (against {base['dataset_version_id']})"
            lines.append(f"Under {what} service changes by {ds:+.2%} and cost by {dc:+,.0f} EUR ({pct:+.2%}). "
                         f"The plan responds with {exp:+,.0f} units on expedited lanes and "
                         f"{by['active_contracts']['absolute_change']:+.0f} active contracts.")
            if ds < -1e-9:
                verdict = "ACT WITH CAUTION"
                lines.append("Demand is at risk in this reality: act on the plan and escalate the shortages below.")
    why = []
    if caution:
        why = _proof_status(d)
        if verdict == "ACT":
            verdict = "ACT WITH CAUTION"
            lines.append("The caution is about cost, not about the plan's validity: see why below.")
    return verdict, " ".join(lines), why


# Lead review (23 Nov): "'act with caution': why does it say 'not proven best'?" The verdict
# said only "part of the solve was time-limited". This says, per step, what was proven and how
# far the time-limited steps could still be from the best, from evaluation/solver_stages.json.
_STEP = {"WEIGHTED_SHORTAGE": "Step 1, Protect service",
         "REALISED_COST_PROXY": "Step 2, Lowest total plan cost",
         "SURPLUS_AND_ACTIVATION_TIEBREAK": "Step 3, Tie-break"}


def _proof_status(d):
    f = d / "evaluation" / "solver_stages.json"
    if not f.is_file():   # runs before 20 Nov 2026 have no per-step file
        return ["At least one step stopped at its time limit with a valid plan, so the plan's cost is not proven "
                "lowest. Treat the cost, and any cost difference against the baseline, as approximate."]
    data = json.loads(f.read_text())
    it = next(i for i in data["iterations"] if i["selected"])
    out = []
    for st in it["stages"]:
        step, gap = _STEP.get(st["stage"], st["stage"]), st.get("relative_gap")
        if st["status"] == "optimal":
            out.append(f"{step}: proven best." + (" No plan can leave less demand unmet."
                                                  if st["stage"] == "WEIGHTED_SHORTAGE" else ""))
        elif st["status"] != "feasible_time_limited":
            out.append(f"{step}: {st['status'].replace('_', ' ')}.")
        elif st["stage"] == "WEIGHTED_SHORTAGE":
            out.append(f"{step}: stopped at its time limit ({st['seconds']:.0f} s). Less unmet demand might be "
                       f"possible (gap {gap:.1%}).")
        elif st["stage"] == "REALISED_COST_PROXY":
            out.append(f"{step}: stopped at its time limit ({st['seconds']:.0f} s) with a valid plan. The cheapest "
                       f"plan could cost up to {gap:.1%} less (on the solver's cost estimate). This is why the plan "
                       "is 'not proven best': treat its cost, and any cost difference against the baseline, as "
                       "approximate. A longer time limit can narrow the gap.")
        else:
            out.append(f"{step}: stopped at its time limit with a valid plan. This only affects how simple the plan "
                       "is (leftover stock, number of shipments); it cannot make service or cost worse.")
    out.append("The plan passed every independent check (stock balances, costs, hard rules), so it is valid to act on.")
    return out


# =============================================================================
# Summary
# =============================================================================
def build(conn, run_id, baseline_id=None):
    run = cmp.solved_run(conn, run_id)
    d = Path(run["dir"])
    metrics = json.loads((d / "evaluation" / "metrics.json").read_text())
    versions = _versions(conn, run)
    names = labels.Names(_RunInputs(d))
    options = baselines(conn, run)
    baseline_id = baseline_id if baseline_id is not None else (options[0]["run_id"] if options else "")
    comparison = cmp.explain_runs(conn, baseline_id, run_id) if baseline_id else None
    kind = comparison["kind"] if comparison else None
    validation = _validation(run, d)
    verdict, text, why = _recommendation(run, validation, metrics, comparison, d)
    return {
        "run": {k: run.get(k) for k in ("run_id", "label", "state", "freshness", "requested_by", "requested_at",
                                        "finished_at", "purpose", "dataset_version_id", "policy_configuration_id")},
        "versions": {k: v for k, v in versions.items() if k != "policy_content"},
        "data_changes": _data_changes(conn, run, names),
        "comparison": comparison,
        "baselines": options,
        "plan": {k: metrics[k] for k in ("service_rate", "demand_quantity", "served_quantity", "shortage_quantity",
                                         "weighted_shortage", "terminal_served_value_eur",
                                         "closing_inventory_quantity", "closing_inventory_value_eur",
                                         "noncapitalised_cost_eur")}
                | {"stage_2_value_cost_eur": metrics["resilience_metrics"]["stage_2_value_cost_eur"],
                   "active_contracts": metrics["resilience_metrics"]["active_contracts"],
                   "critical_service_rate": metrics["resilience_metrics"].get("critical_service_rate")},
        "demand_at_risk": _demand_at_risk(d, names),
        "validation": validation,
        "recommendation": {"verdict": verdict, "text": text, "why": why,
                           "basis": "Generated from the evidence by fixed rules; the planner's own judgement is added separately."},
        "authority": _authority(conn, run, versions, d, kind),
        "limitations": _limitations(run, validation, versions),
    }


def markdown(s, planner_note=""):
    r, v, p, val, rec = s["run"], s["versions"], s["plan"], s["validation"], s["recommendation"]
    c = s["comparison"]
    lines = [f"# Decision summary: {r['dataset_version_id']} with {r['policy_configuration_id']}", "",
             f"**{rec['verdict']}.** {rec['text']}", ""] + [f"- {w}" for w in rec.get("why", [])] \
            + ([""] if rec.get("why") else []) + [f"_{rec['basis']}_", ""]
    if planner_note.strip():
        lines += ["## Planner's recommendation", "", planner_note.strip(), ""]
    lines += ["## Versions", "", "| | Version | By | Purpose / reason | Hash |", "|---|---|---|---|---|",
              f"| Dataset | {v['dataset']['dataset_version_id']} (parent {v['dataset']['parent_dataset_version_id'] or '—'}) | "
              f"{v['dataset']['published_by']} | {v['dataset']['purpose']} | `{v['dataset']['dataset_content_hash'][:12]}` |",
              f"| Policy | {v['policy']['policy_configuration_id']} | {v['policy']['created_by']} | {v['policy']['reason']} | "
              f"`{v['policy']['content_hash'][:12]}` |",
              f"| Run | {r['run_id']} ({r['label']}) | {r['requested_by']} | {r['purpose']} | |", ""]
    dc = s["data_changes"]
    lines += ["## What changed", ""]
    if dc["parent"]:
        lines.append(f"{dc['records']} records changed against {dc['parent']}:")
        lines += [f"- {x['change_type']} {x['master_name']} {x['business_key']}"
                  f"{' (' + x['record_label'] + ')' if x['record_label'] else ''} {x['field_name']}: "
                  f"{x['old_value'] or '—'} -> {x['new_value'] or '—'} ({x['change_reason']})" for x in dc["rows"][:30]]
    if c and c["kind"] == "dataset":
        lines += [f"- Disruption: {x['target_label']} {x['start_period_id']}-{x['end_period_id']}: {x['notes']}"
                  for x in c["disruptions"]]
    if c and c["kind"] == "configuration":
        lines += [f"- Policy `{x['setting']}`: {x['base']} -> {x['comparison']}" for x in c["policy_changes"]]
    if not dc["parent"] and not c:
        lines.append("No baseline: the dataset has no parent version and no comparable run was chosen.")
    lines += ["", "## Plan", "",
              f"- Service {p['service_rate']:.2%} ({p['served_quantity']:,.1f} of {p['demand_quantity']:,.1f} units); "
              f"{labels.label('weighted_shortage').lower()} {p['weighted_shortage']:.4g}",
              f"- {labels.label('stage_2_value_cost_eur')}: {p['stage_2_value_cost_eur']:,.2f}. "
              f"{labels.explain('stage_2_value_cost_eur')}",
              f"- Closing stock {p['closing_inventory_quantity']:,.1f} units worth {p['closing_inventory_value_eur']:,.2f} EUR; "
              f"{p['active_contracts']} active contracts", ""]
    if c:
        lines += [f"## Trade-off against {c['base']['run_id']} ({c['effect']})", "",
                  "| Metric | Baseline | This run | Change |", "|---|---:|---:|---:|"]
        for m in c["metrics"]:
            if m["metric_name"] in ("service_rate", "weighted_shortage", "stage_2_value_cost_eur",
                                    "closing_inventory_quantity", "average_inventory_quantity", "expedited_quantity",
                                    "active_contracts") or (m["metric_name"].startswith("cost_") and abs(m["absolute_change"]) > 1):
                f = {"EUR": "{:,.2f}", "fraction": "{:.2%}"}.get(m["unit"], "{:,.4g}")
                lines.append(f"| {labels.label(m['metric_name'])} | {f.format(m['base_value'])} | {f.format(m['comparison_value'])} | "
                             f"{'+' if m['absolute_change'] >= 0 else ''}{f.format(m['absolute_change'])} |")
        lines.append("")
    lines += ["## Demand at risk", ""]
    lines += ([f"- {x['plant_name']} ({x['plant']}), {x['material_name']} ({x['material']}): "
               f"{x['shortage']:,.3f} units short in {x['weeks']}" for x in s["demand_at_risk"]]
              or ["None: all demand is served."])
    lines += ["", "## Validation", "",
              f"- Independent validation: {'passed' if val['validation_pass'] else 'FAILED'}; "
              f"{val['failed_checks']} failed checks; {val['hard_violations']} hard violations",
              f"- Largest residuals: quantity {val['max_quantity_residual']:.2e}, value {val['max_value_residual_eur']:.2e} EUR",
              f"- Solver: {val['solver_status']} ({val['termination']})", "",
              "## Authority", "", "Decided so far:"]
    lines += [f"- {a['step']}: {a['by']} ({a['role']})" for a in s["authority"]["so_far"]]
    lines += ["", "Needed to act:"]
    lines += [f"- {a['role']} to {a['for']} (held by {', '.join(a['holders']) or 'nobody yet'})" for a in s["authority"]["needed"]]
    lines += ["", "## Limitations", ""] + [f"- {x}" for x in s["limitations"]]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    from capstone.db.connection import connect
    ap = argparse.ArgumentParser()
    ap.add_argument("run_id")
    ap.add_argument("--baseline", default=None)
    a = ap.parse_args()
    conn = connect()
    summary = build(conn, a.run_id, a.baseline)
    out = REPO_ROOT / "capstone" / "artifacts" / "decisions" / f"{a.run_id}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(markdown(summary))
    print(f"wrote {out}")
