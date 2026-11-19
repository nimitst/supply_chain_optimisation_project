"""JSON API for the JavaScript front end (CAP-N-001). Same services, same authority checks
and same wording as the HTML pages; interactive documentation at /api/docs.

Authentication is the same signed session cookie as the pages (SameSite=Strict). Every
request that changes something must be sent as application/json: a browser can't send
that cross-site without a CORS preflight, which this API never grants, so another site
can't make a signed-in user's browser change data (CSRF).

Errors come back as {"detail": "<actionable sentence>"} with
  401 not signed in · 403 role missing · 404 unknown · 409 someone changed it first ·
  422 validation failed · 400 any other refusal
"""
import json
import math
from datetime import date, datetime, time, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg.types.range import Range
from pydantic import BaseModel, Field

from capstone.analysis import compare as cmp
from capstone.analysis import decision, results
from capstone.app import common, graph, incoterms, labels
from capstone.app.common import ERRORS, GraphUnavailable, explain, get_conn
from capstone.db import authority, drafts
from capstone.db import masters as mr
from capstone.db import policy as pol
from capstone.db import publish as pb
from capstone.db import users
from capstone.db.dictionary import raw_masters
from capstone.jobs import runs


def plain(value):
    """Database and graph values as JSON: dates as ISO strings, ranges as {lower, upper},
    sets and tuples as lists, NaN as null."""
    if isinstance(value, dict):
        return {str(k) if not isinstance(k, tuple) else "|".join(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [plain(v) for v in value]
        return sorted(items, key=str) if isinstance(value, (set, frozenset)) else items
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Range):
        return {"lower": plain(value.lower), "upper": plain(value.upper)}
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


STATUS = {authority.NotAuthorised: 403, mr.StaleWrite: 409, mr.ValidationFailed: 422, KeyError: 404}


def refuse(e):
    status = next((code for kind, code in STATUS.items() if isinstance(e, kind)), 400)
    return HTTPException(status, explain(e) if status != 404 else str(e).strip("'\""))


def api_actor(request: Request):
    who = request.session.get("actor")
    if not who:
        raise HTTPException(401, "Sign in first.")
    return who


def json_only(request: Request):
    """CSRF defence for changes: only same-origin JavaScript can send application/json."""
    if not request.headers.get("content-type", "").startswith("application/json"):
        raise HTTPException(415, "Send changes as application/json.")


router = APIRouter(prefix="/api")
writes = [Depends(json_only)]


# =============================================================================
# Glossary (lead review: plain terms everywhere)
# =============================================================================
@router.get("/glossary")
def glossary(who=Depends(api_actor)):
    """Every metric's plain label and explanation, and the method's terms, for every screen."""
    return {"metrics": labels.GLOSSARY, "terms": [{"term": t, "explain": e} for t, e in labels.TERMS]}


# =============================================================================
# Session
# =============================================================================
class Login(BaseModel):
    actor_id: str
    password: str


def _me(conn, who):
    return {"actor": who, "roles": sorted(authority.roles_of(conn, who))}


@router.get("/session")
def session(conn=Depends(get_conn), who=Depends(api_actor)):
    return _me(conn, who)


@router.post("/session", dependencies=writes)
def sign_in(body: Login, request: Request, conn=Depends(get_conn)):
    who = users.authenticate(conn, body.actor_id.strip(), body.password)
    if not who:
        raise HTTPException(401, "That user name and password don't match an active account.")
    request.session.clear()
    request.session["actor"] = who
    return _me(conn, who)


@router.delete("/session", status_code=204)
def sign_out(request: Request):
    request.session.clear()


# =============================================================================
# Datasets, records and the draft (CAP-F-001..F-004, D-003..D-012)
# =============================================================================
@router.get("/datasets")
def dataset_list(conn=Depends(get_conn), who=Depends(api_actor)):
    return plain(common.lineages(conn))


def _names(conn, lineage):
    """Plain names for the IDs in this lineage's current records (lead review: names, not IDs)."""
    return labels.Names(mr.MasterLineage(lineage, conn))


def _name_map(names, values):
    """{id: plain name} for every known ID in `values`, including each part of a composite key."""
    out = {}
    for v in values:
        if not isinstance(v, str):
            continue
        for part in [v, *v.split("|")]:
            if part not in out and (n := names.one(part)):
                out[part] = n
    return out


@router.get("/packages")
def packages(conn=Depends(get_conn), who=Depends(api_actor)):
    """Supplied source packages in raw storage, each checked against its manifest on import."""
    rows = conn.execute("SELECT package_id, dataset_sha256, loaded_at FROM raw.source_package ORDER BY 1").fetchall()
    return plain([{"package_id": p, "sha": h, "loaded": t} for p, h, t in rows])


class NewDataset(BaseModel):
    lineage_id: str = Field(pattern=r"^[A-Z][A-Z0-9-]{1,29}$")
    package_id: str
    reason: str = Field(min_length=3)


@router.post("/datasets", status_code=201, dependencies=writes)
def new_dataset(body: NewDataset, conn=Depends(get_conn), who=Depends(api_actor)):
    """Start a new dataset (lineage) from a supplied package (CAP-F-030): the first version of
    every record, then edit its draft and publish. It shares nothing with other datasets."""
    if conn.execute("SELECT 1 FROM master.record_version WHERE lineage_id = %s LIMIT 1", (body.lineage_id,)).fetchone():
        raise HTTPException(409, f"A dataset called {body.lineage_id} already exists; choose another name.")
    try:
        _, message = mr.import_package(conn, body.package_id, body.lineage_id, who, body.reason)
    except ERRORS as e:
        raise refuse(e)
    return {"lineage_id": body.lineage_id, "package_id": body.package_id, "result": message}


@router.get("/datasets/{lineage}")
def dataset(lineage: str, conn=Depends(get_conn), who=Depends(api_actor)):
    versions = conn.execute(f"SELECT {', '.join(pb.VERSION_COLUMNS)} FROM master.published_version"
                            " WHERE lineage_id = %s ORDER BY version_number DESC", (lineage,)).fetchall()
    counts = dict(conn.execute("SELECT master_name, count(*) FROM master.record_version WHERE lineage_id = %s"
                               " AND superseded_at IS NULL AND active_flag GROUP BY 1", (lineage,)).fetchall())
    if not versions and not counts:
        raise HTTPException(404, f"No dataset called {lineage}.")
    draft = drafts.pending(conn, lineage)
    names = _names(conn, lineage)
    for c in draft["changes"]:
        c["record_name"] = names.key(c["business_key"])
    draft["names"] = _name_map(names, [x for c in draft["changes"] for x in (c["old_value"], c["new_value"])])
    return plain({"lineage_id": lineage, "versions": [dict(zip(pb.VERSION_COLUMNS, v)) for v in versions],
                  "draft": draft,
                  "masters": [{"name": m, "current_records": counts.get(m, 0)} for m in sorted(raw_masters())]})


class Publish(BaseModel):
    purpose: str = Field(min_length=3)


@router.post("/datasets/{lineage}/versions", status_code=201, dependencies=writes)
def publish(lineage: str, body: Publish, conn=Depends(get_conn), who=Depends(api_actor)):
    try:
        return {"dataset_version_id": pb.publish(conn, lineage, who, body.purpose)}
    except ERRORS as e:
        raise refuse(e)


class Withdraw(BaseModel):
    reason: str = Field(min_length=3)


@router.post("/dataset-versions/{version_id}/withdraw", dependencies=writes)
def withdraw(version_id: str, body: Withdraw, conn=Depends(get_conn), who=Depends(api_actor)):
    try:
        pb.withdraw(conn, version_id, who, body.reason)
    except ERRORS as e:
        raise refuse(e)
    return {"dataset_version_id": version_id, "withdrawn": True}


def _master(master):
    if master not in raw_masters():
        raise HTTPException(404, f"No master called {master}.")


@router.get("/datasets/{lineage}/masters/{master}")
def records(lineage: str, master: str, q: str = "", limit: int = 200, conn=Depends(get_conn),
            who=Depends(api_actor)):
    _master(master)
    names = _names(conn, lineage)
    needle = q.lower()       # the key or its names: "Dortmund" finds NODE-0036 records
    rows = []
    for r in mr.current(conn, lineage, master):
        r["name"] = names.key(r["business_key"])
        if needle in r["business_key"].lower() or needle in r["name"].lower():
            rows.append(r)
    shown = rows[:max(1, min(limit, 1000))]
    return plain({"lineage_id": lineage, "master": master, "key": raw_masters()[master]["key"],
                  "columns": list(mr.row_schema(master)["properties"]), "total": len(rows), "records": shown,
                  "names": _name_map(names, [v for r in shown for v in r["content"].values()])})


@router.get("/datasets/{lineage}/masters/{master}/records/{key:path}")
def record(lineage: str, master: str, key: str, conn=Depends(get_conn), who=Depends(api_actor)):
    _master(master)
    current = [r for r in mr.current(conn, lineage, master) if r["business_key"] == key]
    history = mr.history(conn, lineage, master, key)
    if not current and not history:
        raise HTTPException(404, f"No {master} record {key} in {lineage}.")
    schema = mr.row_schema(master)["properties"]
    fields = [{"name": n, "type": spec["type"], "enum": spec.get("enum"), "key": n in raw_masters()[master]["key"]}
              for n, spec in schema.items()]
    names = _names(conn, lineage)
    return plain({"current": current[0] if current else None, "history": history, "fields": fields,
                  "name": names.key(key),
                  "names": _name_map(names, [v for h in history for v in h["content"].values()])})


class Revise(BaseModel):
    expected_version_id: str
    content: dict
    reason: str = Field(min_length=3)
    effective_from: date | None = None


@router.post("/datasets/{lineage}/masters/{master}/records/{key:path}/versions", status_code=201,
             dependencies=writes)
def revise(lineage: str, master: str, key: str, body: Revise, conn=Depends(get_conn), who=Depends(api_actor)):
    """Save a new version of a record into the draft. `expected_version_id` is the version the
    user edited; if someone saved a newer one meanwhile, the answer is 409."""
    _master(master)
    try:
        content = mr.typed_row(master, {c: pb._cell(body.content.get(c)) for c in mr.row_schema(master)["properties"]})
        start = datetime.combine(body.effective_from, time.min, timezone.utc) if body.effective_from else None
        mr.update(conn, body.expected_version_id, content, who, body.reason, effective_from=start)
    except ERRORS as e:
        raise refuse(e)
    return plain([r for r in mr.current(conn, lineage, master) if r["business_key"] == key][:1] or [None])[0]


class Retire(BaseModel):
    expected_version_id: str
    reason: str = Field(min_length=3)


@router.post("/datasets/{lineage}/masters/{master}/records/{key:path}/retire", dependencies=writes)
def retire(lineage: str, master: str, key: str, body: Retire, conn=Depends(get_conn), who=Depends(api_actor)):
    _master(master)
    try:
        mr.retire(conn, body.expected_version_id, who, body.reason)
    except ERRORS as e:
        raise refuse(e)
    return {"business_key": key, "retired": True}


class Create(BaseModel):
    content: dict
    reason: str = Field(min_length=3)
    effective_from: date | None = None


@router.post("/datasets/{lineage}/masters/{master}/records", status_code=201, dependencies=writes)
def create_record(lineage: str, master: str, body: Create, conn=Depends(get_conn), who=Depends(api_actor)):
    """A new record in the draft, valid from `effective_from` (default: the horizon start).
    Schema, reference, Incoterm and authority checks apply as for a revision."""
    _master(master)
    try:
        content = mr.typed_row(master, {c: pb._cell(body.content.get(c)) for c in mr.row_schema(master)["properties"]})
        start = (datetime.combine(body.effective_from, time.min, timezone.utc) if body.effective_from
                 else mr.horizon(conn, lineage))
        key = mr.business_key(master, content)
        if any(r["business_key"] == key for r in mr.current(conn, lineage, master)):
            raise mr.ValidationFailed([f"{master} {key} already exists; revise it instead"])
        mr.create(conn, lineage, master, content, start, who, body.reason)
    except ERRORS as e:
        raise refuse(e)
    return plain([r for r in mr.current(conn, lineage, master, start) if r["business_key"] == key][:1] or [None])[0]


class EndDate(BaseModel):
    expected_version_id: str
    effective_to: date
    reason: str = Field(min_length=3)


@router.post("/datasets/{lineage}/masters/{master}/records/{key:path}/end-date", dependencies=writes)
def end_date(lineage: str, master: str, key: str, body: EndDate, conn=Depends(get_conn), who=Depends(api_actor)):
    """The record stops being valid on `effective_to` (exclusive); its history is kept."""
    _master(master)
    try:
        mr.end_date(conn, body.expected_version_id, datetime.combine(body.effective_to, time.min, timezone.utc),
                    who, body.reason)
    except ERRORS as e:
        raise refuse(e)
    return {"business_key": key, "effective_to": body.effective_to.isoformat()}


# =============================================================================
# Incoterms (CAP-F-007..F-010, D-013)
# =============================================================================
@router.get("/datasets/{lineage}/incoterms")
def incoterm_list(lineage: str, conn=Depends(get_conn), who=Depends(api_actor)):
    """Every Incoterm of the lineage, current and historical, with the contracts using it."""
    try:
        return plain(incoterms.overview(conn, lineage))
    except KeyError as e:
        raise refuse(e)


@router.get("/datasets/{lineage}/incoterms/{code}")
def incoterm(lineage: str, code: str, conn=Depends(get_conn), who=Depends(api_actor)):
    """One Incoterm: versions and the published versions holding them, contracts with the
    responsibility costs the latest run carried, pending draft changes, and its effect after solving."""
    try:
        return plain(incoterms.detail(conn, lineage, code))
    except KeyError as e:
        raise refuse(e)


class Proposed(BaseModel):
    content: dict


@router.post("/datasets/{lineage}/incoterms/{code}/impact", dependencies=writes)
def incoterm_impact(lineage: str, code: str, body: Proposed, conn=Depends(get_conn), who=Depends(api_actor)):
    """Preview a change before saving it: changed fields, cost responsibilities that move,
    contracts affected and validation errors. Nothing is written."""
    try:
        return plain(incoterms.impact(conn, lineage, code, body.content))
    except ERRORS as e:
        raise refuse(e)


# =============================================================================
# Policies and solve runs (CAP-F-014, F-018, F-025, N-005)
# =============================================================================
@router.get("/policies")
def policies(conn=Depends(get_conn), who=Depends(api_actor)):
    rows = [dict(zip(pol.COLUMNS, r)) for r in conn.execute(
        f"SELECT {', '.join(pol.COLUMNS)} FROM governance.policy_configuration"
        " ORDER BY name, version_number DESC").fetchall()]
    # A policy isn't tied to one dataset: name the IDs it mentions from BASE's current records
    names = _names(conn, "BASE")
    for r in rows:
        c = r["content"]
        ids = [e["business_key"] for e in c.get("exceptions", [])]
        ids += [x for pool in c.get("resilience", {}).get("soft_safety_stock_pools", []) for x in pool.split("/")]
        r["names"] = _name_map(names, ids)
    return plain(rows)


def _run(r):
    return {**r, "label": runs.label(r)}


@router.get("/runs")
def run_list(limit: int = 30, conn=Depends(get_conn), who=Depends(api_actor)):
    versions, policy_ids = common.run_choices(conn)
    return plain({"runs": [_run(r) for r in runs.recent(conn, max(1, min(limit, 200)))],
                  "can_solve": {"dataset_versions": versions, "policies": policy_ids}})


class Submit(BaseModel):
    version_id: str
    policy_id: str
    purpose: str = Field(min_length=3)


@router.post("/runs", status_code=202, dependencies=writes)
def submit(body: Submit, conn=Depends(get_conn), who=Depends(api_actor)):
    """Queue a solve. 202: the worker picks it up; poll GET /api/runs/{run_id} for progress."""
    try:
        run_id = runs.submit(conn, body.version_id, body.policy_id, who, body.purpose)
    except ERRORS as e:
        raise refuse(e)
    return plain(_run(runs.status(conn, run_id)))


@router.get("/runs/{run_id}")
def run(run_id: str, conn=Depends(get_conn), who=Depends(api_actor)):
    try:
        d = common.run_detail(conn, run_id)
    except KeyError as e:
        raise refuse(e)
    d["run"] = _run(d["run"])
    d["events"] = [dict(zip(("occurred_at", "from_state", "to_state", "message"), e)) for e in d["events"]]
    return plain(d)


class Cancel(BaseModel):
    reason: str = Field(min_length=3)


@router.post("/runs/{run_id}/cancel", dependencies=writes)
def cancel(run_id: str, body: Cancel, conn=Depends(get_conn), who=Depends(api_actor)):
    try:
        runs.cancel(conn, run_id, who, body.reason)
    except ERRORS as e:
        raise refuse(e)
    return plain(_run(runs.status(conn, run_id)))


# =============================================================================
# Comparisons (CAP-F-020, F-024, F-029, F-031)
# =============================================================================
@router.get("/comparisons")
def comparison(base: str, compare: str, conn=Depends(get_conn), who=Depends(api_actor)):
    """Two succeeded runs that differ in exactly one input: `kind` is 'dataset' (same policy,
    a data effect) or 'configuration' (same dataset, a policy effect). Runs that differ in
    both, or whose evidence files are missing, are refused with 400."""
    try:
        return plain(cmp.explain_runs(conn, base, compare))
    except (*ERRORS, cmp.EvidenceMissing) as e:
        raise refuse(e)


@router.get("/runs/{run_id}/benchmark")
def run_benchmark(run_id: str, conn=Depends(get_conn), who=Depends(api_actor)):
    """An unedited BASE run against the published reference benchmark, grain by grain."""
    try:
        return plain(cmp.benchmark(conn, run_id))
    except (*ERRORS, cmp.EvidenceMissing) as e:
        raise refuse(e)


# =============================================================================
# Results of one run (CAP-F-021..F-023)
# =============================================================================
def _results(conn, run_id):
    try:
        return results.for_run(str(cmp.solved_run(conn, run_id)["dir"]))
    except (*ERRORS, cmp.EvidenceMissing) as e:
        raise refuse(e)


@router.get("/runs/{run_id}/results/plan")
def results_plan(run_id: str, conn=Depends(get_conn), who=Depends(api_actor)):
    """Orders and boundary purchases, shipments, production, inventory and service, week by
    week, with a weekly summary (CAP-F-021)."""
    return plain(_results(conn, run_id).plan())


@router.get("/runs/{run_id}/results/constraints")
def results_constraints(run_id: str, conn=Depends(get_conn), who=Depends(api_actor)):
    """What limits the plan: limits reached or nearly reached, MOQs setting the lot, safety
    stock at its floor, SOFT buffers not met, approval gates and demand at risk (CAP-F-022)."""
    return plain(_results(conn, run_id).constraints())


@router.get("/runs/{run_id}/results/trace")
def results_trace(run_id: str, node: str = "", material: str = "", period: str = "",
                  conn=Depends(get_conn), who=Depends(api_actor)):
    """Without a pool: where a trace can start. With one: where its value comes from, one step
    back, each part linking to the pool it came from (CAP-F-023). For served demand, `lineage`
    is the run's flat end-to-end cost_lineage.csv answer."""
    r = _results(conn, run_id)
    if not node:
        return plain(r.trace_starts())
    try:
        out = r.trace(node, material, period)
    except KeyError as e:
        raise refuse(e)
    out["lineage"] = r.lineage_of(node, material, period) if out["uses"]["served"] > 0 else []
    return plain(out)


# =============================================================================
# Decision summary (CAP-F-026)
# =============================================================================
@router.get("/runs/{run_id}/decision")
def decision_summary(run_id: str, baseline: str | None = None, conn=Depends(get_conn), who=Depends(api_actor)):
    """The decision summary of a succeeded run against a baseline run that differs in one
    input (chosen automatically when omitted; 'none' for no baseline). `markdown` is the
    same summary as a document."""
    try:
        s = decision.build(conn, run_id, "" if baseline == "none" else baseline)
    except (*ERRORS, cmp.EvidenceMissing) as e:
        raise refuse(e)
    return JSONResponse(json.loads(json.dumps(plain({**s, "markdown": decision.markdown(s)}), default=str)))


# =============================================================================
# Supply graph (CAP-F-011..F-013)
# =============================================================================
@router.get("/graph")
def supply_graph(source: str = "", q: str = "", material: str = "", run: str = "", period: str = "",
                 conn=Depends(get_conn),
                 who=Depends(api_actor)):
    """The network laid out in tier columns, with the trace of `q` (optionally following one
    `material`), solved flows of `run` (only those dispatched in `period`, when given), lane
    facts per planning week, and draft changes when `source` is 'draft:<lineage>'."""
    try:
        ctx = common.graph_context(conn, source, q, material, run, period)
    except GraphUnavailable as e:
        raise HTTPException(404, str(e))
    g = ctx.pop("g")
    ctx["run"] = _run(ctx["run"]) if ctx["run"] else None
    ctx["solved"] = [{"run_id": r["run_id"], "label": runs.label(r), "dataset_version_id": r["dataset_version_id"],
                      "policy_configuration_id": r["policy_configuration_id"], "finished_at": r["finished_at"]}
                     for r in ctx["solved"]]
    ctx["changed"] = {"nodes": ctx["changed"][0], "arcs": [list(a) for a in ctx["changed"][1]]}
    ctx["found"] = {"kind": ctx["found"][0], "id": ctx["found"][1]} if ctx["found"] else None
    ctx["tiers"] = graph.TIER_LABELS
    ctx["entities"] = [{"id": i, "label": label} for i, label in g.entities()]
    ctx["materials"] = [{"id": m, "name": r["material_name"]} for m, r in sorted(g.materials.items())]
    if ctx["found"] and ctx["found"]["kind"] == "supplier":
        ctx["supplier"] = {**g.suppliers[ctx["found"]["id"]],
                           "sites": sorted(g.focus_nodes("supplier", ctx["found"]["id"]))}
    if ctx["found"] and ctx["found"]["kind"] == "material":
        ctx["material_facts"] = g.materials[ctx["found"]["id"]]
    ctx["node_names"] = {n: r["node_name"] for n, r in g.nodes.items()}
    return JSONResponse(json.loads(json.dumps(plain(ctx), default=str)))
