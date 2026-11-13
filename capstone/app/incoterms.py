"""Incoterm screens (CAP-F-007..F-010, CAP-D-013): every rule with its history and the
contracts that use it, what a proposed change would affect before it is saved, and what a
published change did to the plan after solving.

  overview()   every Incoterm in a lineage, current and historical (retired ones included)
  detail()     one rule: content, versions, published versions, contracts, effect after solving
  impact()     a proposed change: fields, cost responsibilities and contracts it moves, and
               whether validation would refuse it (nothing is written)

The model reads three responsibility fields (capstone/model/network_model.py): when the
buyer pays main carriage, insurance or import duty, the plan carries that cost on the
contract's shipments; when the seller pays, it is inside the seller's price and the plan adds
nothing. Origin transport is recorded but not costed separately (no origin-leg cost exists
in the data), and the screens say so.
"""
from pathlib import Path

import pandas as pd

from capstone.analysis import compare as cmp
from capstone.db import drafts
from capstone.db import masters as mr
from capstone.db import publish as pb

MASTER = "incoterm_rules"

# (field, what it covers, ledger cost components the model charges for it)
RESPONSIBILITIES = [
    ("buyer_pays_origin_transport", "Origin transport", []),
    ("buyer_pays_main_carriage", "Main carriage (freight and fixed shipment cost)", ["FREIGHT", "FIXED_SHIPMENT"]),
    ("buyer_pays_insurance", "Insurance", ["INSURANCE"]),
    ("buyer_pays_import_duty", "Import duty", ["DUTY"]),
]
COSTED = [c for _f, _l, comps in RESPONSIBILITIES for c in comps]
NOT_COSTED = "recorded, but the data has no separate origin-leg cost, so the plan's cost doesn't change"


def _versions(conn, lineage):
    """Every incoterm_rules version in the lineage, oldest first, grouped by code."""
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join(mr.COLUMNS)} FROM master.record_version WHERE lineage_id = %s AND master_name = %s"
                " ORDER BY business_key, recorded_at, lower(effective)", (lineage, MASTER))
    out = {}
    for r in mr._rows(cur):
        out.setdefault(r["business_key"], []).append(r)
    return out


def _state(versions, current_row):
    """The record's state in words, from its versions as recorded now."""
    live = [v for v in versions if v["superseded_at"] is None]
    if not any(v["active_flag"] for v in live):
        return "RETIRED"
    if current_row is None:
        ends = [v["effective"].upper for v in live if v["active_flag"] and v["effective"].upper]
        return "END-DATED" if ends else "NOT YET EFFECTIVE"
    return "ACTIVE" if current_row["content"]["active_flag"] else "INACTIVE"


def _published_members(conn, lineage):
    """{record_version_id: [dataset_version_id]} for this lineage's Incoterm versions."""
    cur = conn.cursor()
    cur.execute("SELECT m.record_version_id::text, m.dataset_version_id FROM master.published_member m"
                " JOIN master.published_version v USING (dataset_version_id)"
                " WHERE v.lineage_id = %s AND m.master_name = %s ORDER BY v.version_number", (lineage, MASTER))
    out = {}
    for vid, dsv in cur.fetchall():
        out.setdefault(vid, []).append(dsv)
    return out


def _contracts(conn, lineage):
    return [r["content"] for r in mr.current(conn, lineage, "supply_contracts")]


def overview(conn, lineage):
    versions = _versions(conn, lineage)
    if not versions:
        raise KeyError(f"No Incoterm rules in {lineage}.")
    current = {r["business_key"]: r for r in mr.current(conn, lineage, MASTER)}
    contracts = _contracts(conn, lineage)
    pending = {c["business_key"] for c in drafts.pending(conn, lineage)["changes"] if c["master_name"] == MASTER}
    rows = []
    for code, vs in versions.items():
        cur = current.get(code)
        content = (cur or vs[-1])["content"]
        using = [c for c in contracts if c["incoterm_code"] == code]
        rows.append({
            "code": code, "state": _state(vs, cur), "content": content, "versions": len(vs),
            "active_contracts": sum(1 for c in using if c["active_flag"]),
            "inactive_contracts": sum(1 for c in using if not c["active_flag"]),
            "draft_change": code in pending,
        })
    return {"lineage_id": lineage, "incoterms": rows, "responsibilities": _responsibility_labels()}


def _responsibility_labels():
    return [{"field": f, "label": label, "costs": comps, "note": "" if comps else NOT_COSTED}
            for f, label, comps in RESPONSIBILITIES]


def _names(conn, lineage):
    nodes = {r["business_key"]: r["content"]["node_name"] for r in mr.current(conn, lineage, "network_nodes")}
    materials = {r["business_key"]: r["content"]["material_name"] for r in mr.current(conn, lineage, "materials")}
    approvals = {r["business_key"]: r["content"] for r in mr.current(conn, lineage, "material_flow_approvals")}
    return nodes, materials, approvals


def _contract_rows(conn, lineage, code, costs=None):
    """The contracts on `code`, with who sells what to whom, and (optionally) the costs the
    latest run carried on them for each responsibility."""
    nodes, materials, approvals = _names(conn, lineage)
    out = []
    for c in sorted(_contracts(conn, lineage), key=lambda c: c["contract_id"]):
        if c["incoterm_code"] != code:
            continue
        a = approvals.get(c["approval_id"], {})
        seller, buyer, mat = a.get("seller_node_id"), a.get("buyer_node_id"), a.get("material_id")
        out.append({"contract_id": c["contract_id"], "active": bool(c["active_flag"]),
                    "seller": seller, "seller_name": nodes.get(seller, seller),
                    "buyer": buyer, "buyer_name": nodes.get(buyer, buyer),
                    "material": mat, "material_name": materials.get(mat, mat),
                    "periods": f"{c['effective_from_period']}–{c['effective_to_period']}",
                    "costs": (costs or {}).get(c["contract_id"], {})})
    return out


def latest_run(conn, lineage):
    """The latest succeeded run of the lineage's latest published version (any policy, the
    newest first), with its evidence, or None."""
    try:
        version = pb.latest(conn, lineage)
    except KeyError:
        return None
    cur = conn.cursor()
    cur.execute("SELECT run_id FROM solve.run_status WHERE dataset_version_id = %s AND state = 'SUCCEEDED'"
                " ORDER BY finished_at DESC", (version,))
    for (run_id,) in cur.fetchall():
        try:
            return cmp.solved_run(conn, run_id)
        except (cmp.EvidenceMissing, ValueError):
            continue
    return None


def contract_costs(run):
    """{contract_id: {component: EUR}} for the responsibility costs in a run's ledger."""
    ledger = pd.read_csv(Path(run["dir"]) / "solution" / "cost_component_ledger.csv")
    ledger = ledger[(ledger["entity_type"] == "ROUTE") & ledger["cost_component"].isin(COSTED)]
    ledger = ledger.assign(contract=ledger["entity_id"].str.split("|").str[0])
    out = {}
    for (contract, comp), amount in ledger.groupby(["contract", "cost_component"])["amount_eur"].sum().items():
        out.setdefault(contract, {})[comp] = round(float(amount), 2)
    return out


def estimated_costs(run, contract_ids):
    """{contract_id: {component: EUR}}: what the buyer WOULD pay on the latest plan's shipments
    of these contracts if they carried every responsibility. Needed for a seller -> buyer move:
    the run's ledger holds nothing for a leg the seller paid (it was inside the seller's price),
    so the actual figure is 0 by construction. Computed the way the model charges each cost:
      freight   lane freight per unit x units + fixed shipment cost per shipment
      insurance lane insurance rate x goods value sent
      duty      import duty rule (origin country, destination country, material family, week)
                x goods value (+ freight when the rule's basis is GOODS_PLUS_FREIGHT)
    It ignores disruption multipliers and assumes the same shipments, so it is an estimate: with
    the cost moved, the solver may choose other routes."""
    d = Path(run["dir"])
    read = lambda t: pd.read_csv(d / "inputs" / "data" / f"{t}.csv")
    ship = pd.read_csv(d / "solution" / "shipments.csv")
    contracts = read("supply_contracts").set_index("contract_id")
    by_approval = {a: c for c, a in contracts["approval_id"].items() if c in contract_ids}
    ship = ship[ship["approval_id"].isin(by_approval) & (ship["quantity"] > 0)]
    if ship.empty:
        return {}
    lanes = read("shipping_lanes").set_index("lane_id")
    nodes = read("network_nodes").set_index("node_id")
    family = read("materials").set_index("material_id")["material_family"]
    duty = {}
    for r in read("import_duty_rates").itertuples():
        for t in sorted(ship["dispatch_period_id"].unique()):
            if r.effective_from_period <= t <= r.effective_to_period:
                duty[(r.origin_country_code, r.destination_country_code, r.material_family, t)] = \
                    (r.duty_rate, r.customs_value_basis)
    out = {}
    for s in ship.itertuples():
        lane = lanes.loc[s.lane_id]
        freight = s.quantity * lane["variable_freight_cost_per_unit"]
        rate, basis = duty.get((nodes.loc[lane["origin_node_id"], "country_code"],
                                nodes.loc[lane["destination_node_id"], "country_code"],
                                family[s.material_id], s.dispatch_period_id), (0.0, "GOODS"))
        c = out.setdefault(by_approval[s.approval_id], {})
        for comp, v in (("FREIGHT", freight), ("FIXED_SHIPMENT", lane["fixed_shipment_cost"]),
                        ("INSURANCE", lane["insurance_rate_pct_of_goods"] * s.dispatched_value_eur),
                        ("DUTY", rate * (s.dispatched_value_eur + (freight if basis == "GOODS_PLUS_FREIGHT" else 0)))):
            c[comp] = c.get(comp, 0.0) + float(v)
    return {k: {comp: round(v, 2) for comp, v in c.items()} for k, c in out.items()}


def detail(conn, lineage, code):
    versions = _versions(conn, lineage).get(code)
    if not versions:
        raise KeyError(f"No Incoterm {code} in {lineage}.")
    current = next((r for r in mr.current(conn, lineage, MASTER) if r["business_key"] == code), None)
    published = _published_members(conn, lineage)
    run = latest_run(conn, lineage)
    costs = contract_costs(run) if run else {}
    history = [{**v, "published_in": published.get(str(v["record_version_id"]), [])} for v in versions]
    draft = [c for c in drafts.pending(conn, lineage)["changes"]
             if (c["master_name"] == MASTER and c["business_key"] == code)
             or (c["master_name"] == "supply_contracts" and c["field_name"] == "incoterm_code"
                 and code in (c["old_value"], c["new_value"]))]
    return {"lineage_id": lineage, "code": code, "state": _state(versions, current),
            "current": current, "history": history, "draft_changes": draft,
            "contracts": _contract_rows(conn, lineage, code, costs),
            "cost_run": run["run_id"] if run else None,
            "responsibilities": _responsibility_labels(),
            "effects": effects(conn, lineage, code)}


def impact(conn, lineage, code, proposed):
    """What saving `proposed` as the new content of `code` would change. Nothing is written."""
    current = next((r for r in mr.current(conn, lineage, MASTER) if r["business_key"] == code), None)
    before = current["content"] if current else {}
    content = mr.typed_row(MASTER, {c: pb._cell(proposed.get(c, before.get(c))) for c in mr.row_schema(MASTER)["properties"]})
    fields = [{"field": f, "old": before.get(f), "new": content.get(f)}
              for f in mr.row_schema(MASTER)["properties"] if before.get(f) != content.get(f)]
    run = latest_run(conn, lineage)
    costs = contract_costs(run) if run else {}
    contracts = _contract_rows(conn, lineage, code, costs)
    active = [c for c in contracts if c["active"]]
    estimates = estimated_costs(run, {c["contract_id"] for c in active}) if run and active else {}
    shipped = bool(estimates)            # estimated_costs is empty when none of them shipped
    moves = []
    for f, label, comps in RESPONSIBILITIES:
        if before.get(f) == content.get(f) or f not in before:
            continue
        to_buyer = bool(content[f])
        if not comps:
            amount, basis, effect = None, None, NOT_COSTED
        elif not active:
            amount, basis, effect = None, None, "no active contract uses this rule, so nothing moves yet"
        elif not run:
            amount, basis, effect = None, None, "no solved run of the latest published version to price it on"
        elif not shipped:
            amount, basis = 0.0, "not shipped"
            effect = (f"these contracts ship nothing in the latest plan ({run['run_id']}), so nothing moves now; "
                      "the solver may start using them once the cost moves, which a new solve would show")
        elif to_buyer:
            # the run carried none of it (the seller paid inside its price): estimate what the buyer would pay
            amount = sum(estimates.get(c["contract_id"], {}).get(k, 0.0) for c in active for k in comps)
            basis = "estimate"
            effect = ("the plan starts carrying about this much on these contracts' shipments, if it keeps them; "
                      "the solver may switch to cheaper routes instead")
        else:
            amount = sum(c["costs"].get(k, 0.0) for c in active for k in comps)
            basis = "actual"
            effect = "the plan stops carrying this amount: it moves into the seller's price"
        moves.append({"field": f, "label": label, "now": "buyer" if before[f] else "seller",
                      "after": "buyer" if to_buyer else "seller", "components": comps,
                      "latest_run_eur": round(amount, 2) if amount is not None else None,
                      "basis": basis, "effect": effect})
    try:
        if current:
            mr._check(conn, lineage, MASTER, content, mr.horizon(conn, lineage), replacing_key=code)
        else:
            mr._check(conn, lineage, MASTER, content, mr.horizon(conn, lineage))
        errors = []
    except mr.ValidationFailed as e:
        errors = list(e.args[0]) if e.args and isinstance(e.args[0], list) else [str(e)]
    return {"code": code, "content": content, "fields": fields, "responsibility_moves": moves,
            "contracts": [c for c in contracts if c["active"]], "cost_run": run["run_id"] if run else None,
            "errors": errors, "blocked": bool(errors)}


def effects(conn, lineage, code):
    """After solving (CAP-F-009): each published version in which `code`, or a contract's
    choice of it, changed, with the latest runs of that version and its parent under the same
    policy, and how the responsibility costs and the plan moved."""
    cur = conn.cursor()
    cur.execute("SELECT dataset_version_id, parent_dataset_version_id FROM master.published_version"
                " WHERE lineage_id = %s AND parent_dataset_version_id IS NOT NULL ORDER BY version_number", (lineage,))
    out = []
    for version, parent in cur.fetchall():
        changes = [c for c in drafts.change_set(conn, parent, version)
                   if (c["master_name"] == MASTER and c["business_key"] == code)
                   or (c["master_name"] == "supply_contracts" and c["field_name"] == "incoterm_code"
                       and code in (c["old_value"], c["new_value"]))]
        if not changes:
            continue
        entry = {"version": version, "parent": parent, "changes": changes, "comparison": None}
        cur.execute("SELECT DISTINCT policy_configuration_id FROM solve.run_status"
                    " WHERE dataset_version_id = %s AND state = 'SUCCEEDED'", (version,))
        for (policy,) in cur.fetchall():
            try:
                base, comp = cmp.latest_run(conn, parent, policy), cmp.latest_run(conn, version, policy)
            except cmp.EvidenceMissing:
                continue
            bm, cm = cmp.RunData(base), cmp.RunData(comp)
            entry["comparison"] = {
                "policy": policy, "base_run": base["run_id"], "comparison_run": comp["run_id"],
                "service": [bm.metrics["service_rate"], cm.metrics["service_rate"]],
                "stage_2": [bm.metrics["resilience_metrics"]["stage_2_value_cost_eur"],
                            cm.metrics["resilience_metrics"]["stage_2_value_cost_eur"]],
                "components": {k: [bm.component(k), cm.component(k)] for k in COSTED},
                "active_contracts": [bm.metrics["resilience_metrics"]["active_contracts"],
                                     cm.metrics["resilience_metrics"]["active_contracts"]],
            }
            break
        out.append(entry)
    return out
