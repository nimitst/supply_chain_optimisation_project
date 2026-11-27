"""What the HTML pages (main.py) and the JSON API (api.py) share: the database connection
per request, error wording, and the queries behind each screen. Keeping them here means
both front ends show the same data and refuse the same things in the same words."""
import json
import re
from pathlib import Path

from capstone.app import graph
from capstone.db import authority, drafts
from capstone.db import masters as mr
from capstone.db import publish as pb
from capstone.db.connection import connect
from capstone.jobs import runs


def get_conn():
    conn = connect(autocommit=True)
    try:
        yield conn
    finally:
        conn.close()


def explain(e):
    """An actionable sentence for every refusal the services can raise (CAP-N-004)."""
    if isinstance(e, authority.NotAuthorised):
        return f"Not allowed: {e}. Ask an administrator for the role if you need it."
    if isinstance(e, mr.StaleWrite):
        return "Someone changed this record after you opened it. Reload the page to see their change, then retry."
    if isinstance(e, mr.ValidationFailed):
        return "Not saved, the data failed validation: " + "; ".join(e.errors[:5])
    return f"Not done: {e}"


ERRORS = (authority.NotAuthorised, mr.StaleWrite, mr.ValidationFailed, ValueError, KeyError)


# =============================================================================
# Datasets and runs
# =============================================================================
def lineages(conn):
    rows = conn.execute("""
        SELECT r.lineage_id, max(r.source_package_id), count(*) FILTER (WHERE r.superseded_at IS NULL AND r.active_flag),
               count(*), max(r.recorded_at), sp.dataset_sha256, sp.loaded_at
        FROM master.record_version r LEFT JOIN raw.source_package sp ON sp.package_id = r.source_package_id
        GROUP BY r.lineage_id, sp.dataset_sha256, sp.loaded_at ORDER BY r.lineage_id""").fetchall()
    out = []
    for lineage, package, current, versions, last, sha, loaded in rows:
        published = conn.execute("SELECT dataset_version_id, withdrawn_at FROM master.published_version"
                                 " WHERE lineage_id = %s ORDER BY version_number DESC", (lineage,)).fetchall()
        out.append({"lineage_id": lineage, "package": package, "current": current, "versions": versions,
                    "last_change": last, "sha": sha, "loaded": loaded,
                    "latest": next((v for v, w in published if not w), None), "published": len(published)})
    return out


def run_choices(conn):
    """(published versions, policy configurations) a new solve may use."""
    versions = [r[0] for r in conn.execute("SELECT dataset_version_id FROM master.published_version"
                                           " WHERE withdrawn_at IS NULL ORDER BY lineage_id, version_number DESC")]
    policies = [r[0] for r in conn.execute("SELECT policy_configuration_id FROM governance.policy_configuration"
                                           " WHERE withdrawn_at IS NULL ORDER BY name, version_number DESC")]
    return versions, policies


def run_detail(conn, run_id):
    """A run with its state history and evaluation files. Raises KeyError for an unknown run."""
    run = runs.status(conn, run_id)
    events = conn.execute("SELECT occurred_at, from_state, to_state, message FROM solve.run_event"
                          " WHERE run_id = %s ORDER BY event_id", (run_id,)).fetchall()
    detail = {"run": run, "events": events, "evidence": [], "metrics": None, "bench": None, "exceptions": None,
              "solve": None}
    if run["artifact_dir"] and Path(run["artifact_dir"]).is_dir():
        d = Path(run["artifact_dir"])
        detail["evidence"] = sorted(str(p.relative_to(d)) for p in d.rglob("*")
                                    if p.is_file() and "inputs" not in p.parts)
        for name, key in (("metrics.json", "metrics"), ("base_benchmark_reproduction.json", "bench"),
                          ("policy_exceptions.json", "exceptions")):
            f = d / "evaluation" / name
            if f.exists():
                detail[key] = json.loads(f.read_text())
        meta = d / "evaluation" / "run_metadata.json"
        if meta.exists():
            policy = d / "inputs" / "policy_configuration.json"
            stages = d / "evaluation" / "solver_stages.json"      # runs since 20 Nov
            detail["solve"] = solve_story(json.loads(meta.read_text()),
                                          json.loads(policy.read_text()).get("content", {}) if policy.exists() else {},
                                          json.loads(stages.read_text()) if stages.exists() else None)
    return detail


STAGE_RE = re.compile(r"(\w+): (\w+) in ([\d.]+)s")


def solve_story(meta, policy, stage_report=None):
    """How the solver reached this plan, from run_metadata.json: the three lexicographic
    stages in order with each one's result, solver status and time, the value-estimate
    loop, and the final gap. The screen turns this into plain words."""
    stages = {name: {"status": status, "seconds": float(sec)}
              for name, status, sec in STAGE_RE.findall(meta.get("termination_message") or "")}
    objective = policy.get("objective", {})
    # Each stage's proven gap, from the kept iteration (solver_stages.json, CAP-M-006)
    kept = next((it for it in (stage_report or {}).get("iterations", []) if it["selected"]), None)
    for s in (kept or {}).get("stages", []):
        if s["stage"] in stages and s["relative_gap"] is not None:
            stages[s["stage"]]["gap"] = s["relative_gap"]
    return {
        "stages": [
            {"key": "WEIGHTED_SHORTAGE", "value": meta.get("stage_1_shortage"), **stages.get("WEIGHTED_SHORTAGE", {})},
            {"key": "REALISED_COST_PROXY", "value": meta.get("stage_2_value_cost"),
             **stages.get("REALISED_COST_PROXY", {})},
            {"key": "SURPLUS_AND_ACTIVATION_TIEBREAK", "value": meta.get("stage_3_tiebreak"),
             **stages.get("SURPLUS_AND_ACTIVATION_TIEBREAK", {})},
        ],
        "stage_2_lock_relative": objective.get("stage_2_lock_relative"),
        "tiebreak_weights": objective.get("tiebreak_weights"),
        "iterations": meta.get("number_of_starts"),
        "selected_iteration": meta.get("selected_start"),
        "incumbent": meta.get("incumbent_primal_objective"),
        "bound": meta.get("best_bound"),
        "relative_gap": meta.get("relative_gap"),
        "status": meta.get("status"),
        "classification": meta.get("formulation_classification"),
        "solver": f"{meta.get('solver_name', '')} {meta.get('solver_version', '')}".strip(),
        "runtime_seconds": meta.get("runtime_seconds"),
    }


# =============================================================================
# Supply graph
# =============================================================================
_graphs = {}            # published versions never change, so their graphs are built once


class GraphUnavailable(LookupError):
    pass


def graph_for(conn, source):
    """(SupplyGraph, lineage, draft changes) for 'BASE@v1' or 'draft:BASE'."""
    if source.startswith("draft:"):
        lineage = source.split(":", 1)[1]
        return graph.SupplyGraph(mr.MasterLineage(lineage, conn)), lineage, drafts.pending(conn, lineage)["changes"]
    if source not in _graphs:
        _graphs[source] = graph.SupplyGraph(pb.PublishedVersion(source, conn, allow_withdrawn=True))
    return _graphs[source], pb.get_version(conn, source)["lineage_id"], []


def graph_context(conn, source="", q="", material="", run="", period=""):
    """Everything the graph screen shows. Raises GraphUnavailable when there is nothing to draw.
    `period` (P01..P12) narrows the solved flows to what is dispatched in that planning week."""
    versions = run_choices(conn)[0]
    all_lineages = [r[0] for r in conn.execute("SELECT DISTINCT lineage_id FROM master.record_version ORDER BY 1")]
    solved = [r for r in runs.recent(conn, 50) if r["state"] == "SUCCEEDED"]
    chosen_run, flows, error = None, None, None
    if run:
        try:
            chosen_run = runs.status(conn, run)
        except KeyError as e:
            error = str(e)
        else:
            source = chosen_run["dataset_version_id"]      # a result is shown on the data it was solved with
    source = source or (versions[0] if versions else "")
    if not source:
        raise GraphUnavailable("Publish a dataset version first; the graph shows a published version or a draft.")
    try:
        g, lineage, changes = graph_for(conn, source)
    except (KeyError, mr.ValidationFailed) as e:
        raise GraphUnavailable(f"Can't show {source}: {e}") from e

    found = g.resolve(q) if q else None
    if q and not found:
        error = f"Nothing called “{q}” in {source}. Try an ID such as NODE-0001, a supplier or a material name."
    material = material if material in g.materials else ""
    if found and found[0] == "material":
        material = found[1]
    focus = g.focus_nodes(*found) if found else set()
    period = period if period in {p["id"] for p in g.periods} else ""
    if chosen_run:
        flows = g.flows(chosen_run["artifact_dir"] or "", period or None)
        if flows is None:
            error = f"{run} has no shipments file in {chosen_run['artifact_dir']}, so its flows can't be shown."
    changed = g.affected(changes) if changes else (set(), set())
    facts = g.node_facts(found[1]) if found and found[0] == "node" else None
    node_flows = None
    if facts and flows:
        node_flows = {"in": sorted(((s, round(f["quantity"], 2)) for (s, b), f in flows.items() if b == found[1])),
                      "out": sorted(((b, round(f["quantity"], 2)) for (s, b), f in flows.items() if s == found[1]))}
    return {"g": g, "view": g.view(focus, material or None, flows, changed, period or None), "period": period, "source": source, "lineage": lineage,
            "versions": versions, "lineages": all_lineages, "solved": solved, "run": chosen_run, "q": q,
            "found": found, "material": material, "facts": facts, "node_flows": node_flows, "changes": changes,
            "changed": changed, "error": error}
