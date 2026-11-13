"""CAP-001 web application (CAP-N-001): datasets, record history, draft editing,
publishing, policies and background solves, all through the same services the
command line uses. Authority is enforced in those services, on the server (CAP-D-008).

Run:  uvicorn capstone.app.main:app --reload      then open http://127.0.0.1:8000
      (this also starts the background solve worker; see lifespan below)
"""
import json
import os
import secrets
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timezone
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from capstone.app import graph
from capstone.app.common import ERRORS, GraphUnavailable, explain, get_conn
from capstone.app import api, common, labels
from capstone.db import authority, drafts
from capstone.db import masters as mr
from capstone.db import policy as pol
from capstone.db import publish as pb
from capstone.db import users
from capstone.db.dictionary import raw_masters
from capstone.jobs import runs
from capstone.validation.validate_run import TOL

HERE = Path(__file__).parent
REACT_BUILD = HERE.parent.parent / "frontend" / "dist"     # npm run build in frontend/
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters["q"] = lambda s: quote(str(s), safe="")
templates.env.filters["money"] = lambda v: "-" if v is None else f"{v:,.2f}"
templates.env.filters["when"] = lambda t: t.strftime("%Y-%m-%d %H:%M:%S") if t else ""
templates.env.globals["label"] = runs.label
# Column and table names as words: "demand_quantity" -> "Demand quantity" (lead review: plain terms)
templates.env.globals["metric_label"] = labels.label
# One main menu for the server pages and the React screens (lead review: every tab on every page)
templates.env.globals["nav"] = json.loads((HERE.parent.parent / "frontend" / "src" / "nav.json").read_text())["items"]
templates.env.filters["human"] = lambda s: str(s).replace("_", " ").capitalize()


def _shortage(v):
    """Weighted shortage as a planner reads it: solver rounding noise (e.g. 2e-13) is 0, using the
    validator's quantity tolerance, so 'zero shortage' means the same here as in validation."""
    if v is None:
        return "—"
    if abs(v) <= TOL["quantity"][0]:
        return "0"
    return f"{v:,.2f}" if abs(v) >= 1 else f"{v:.3g}"


templates.env.filters["shortage"] = _shortage


def _session_secret():
    """From CAP001_SESSION_SECRET (env or .env); otherwise a random one, so sessions end on restart."""
    from capstone.paths import REPO_ROOT
    if os.environ.get("CAP001_SESSION_SECRET"):
        return os.environ["CAP001_SESSION_SECRET"]
    env = REPO_ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("CAP001_SESSION_SECRET="):
                return line.split("=", 1)[1].strip()
    return secrets.token_hex(32)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start the solve worker with the app, so queued runs are picked up without a second terminal.

    A separate process, not a thread: a solve is heavy CPU work and must not block the UI (CAP-N-005).
    Set CAP001_START_WORKER=0 to run the worker yourself instead.
    """
    worker = None
    if os.environ.get("CAP001_START_WORKER", "1") != "0":
        worker = subprocess.Popen([sys.executable, "-m", "capstone.jobs.worker"])
    yield
    if worker:
        worker.terminate()
        try:
            worker.wait(timeout=5)
        except subprocess.TimeoutExpired:
            worker.kill()


app = FastAPI(title="CAP-001 supply planning", lifespan=lifespan,
              docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
app.add_middleware(SessionMiddleware, secret_key=_session_secret(), same_site="strict", https_only=False)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
app.include_router(api.router)


# =============================================================================
# Plumbing: connection per request, login, page rendering, errors
# =============================================================================
class LoginRequired(Exception):
    pass


@app.exception_handler(LoginRequired)
async def _to_login(request, exc):
    return RedirectResponse(f"/login?next={quote(str(request.url.path))}", status_code=303)


def actor(request: Request):
    who = request.session.get("actor")
    if not who:
        raise LoginRequired()
    return who


def page(request, name, conn, who, status=200, **ctx):
    ctx.update(request=request, actor=who, roles=sorted(authority.roles_of(conn, who)) if who else [],
               message=request.session.pop("message", None), error=ctx.get("error"))
    return templates.TemplateResponse(request, name, ctx, status_code=status)


def done(request, url, message):
    request.session["message"] = message
    return RedirectResponse(url, status_code=303)


# =============================================================================
# Login
# =============================================================================
@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request, next: str = "/", conn=Depends(get_conn)):
    return page(request, "login.html", conn, None, next=next)


@app.post("/login")
def login(request: Request, actor_id: str = Form(...), password: str = Form(...), next: str = Form("/"),
          conn=Depends(get_conn)):
    who = users.authenticate(conn, actor_id.strip(), password)
    if not who:
        return page(request, "login.html", conn, None, status=401, next=next,
                    error="That user name and password don't match an active account.")
    request.session.clear()
    request.session["actor"] = who
    return RedirectResponse(next if next.startswith("/") else "/", status_code=303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


# =============================================================================
# Home
# =============================================================================
@app.get("/", response_class=HTMLResponse)
def home(request: Request, conn=Depends(get_conn), who=Depends(actor)):
    return page(request, "home.html", conn, who, runs=runs.recent(conn, 5), lineages=_lineages(conn))


# =============================================================================
# Datasets (CAP-F-001, F-002, F-027)
# =============================================================================
_lineages = common.lineages


@app.get("/datasets", response_class=HTMLResponse)
def datasets(request: Request, conn=Depends(get_conn), who=Depends(actor)):
    return page(request, "datasets.html", conn, who, lineages=_lineages(conn))


@app.get("/datasets/{lineage}", response_class=HTMLResponse)
def lineage_page(request: Request, lineage: str, conn=Depends(get_conn), who=Depends(actor), error: str = None):
    versions = conn.execute(f"SELECT {', '.join(pb.VERSION_COLUMNS)} FROM master.published_version"
                            " WHERE lineage_id = %s ORDER BY version_number DESC", (lineage,)).fetchall()
    counts = dict(conn.execute("SELECT master_name, count(*) FROM master.record_version WHERE lineage_id = %s"
                               " AND superseded_at IS NULL AND active_flag GROUP BY 1", (lineage,)).fetchall())
    return page(request, "lineage.html", conn, who, lineage=lineage, error=error, names=names_for(conn, lineage),
                versions=[dict(zip(pb.VERSION_COLUMNS, v)) for v in versions],
                draft=drafts.pending(conn, lineage), masters=sorted(raw_masters()), counts=counts)


@app.post("/datasets/{lineage}/publish")
def publish(request: Request, lineage: str, purpose: str = Form(...), conn=Depends(get_conn), who=Depends(actor)):
    try:
        vid = pb.publish(conn, lineage, who, purpose)
    except ERRORS as e:
        return lineage_page(request, lineage, conn, who, error=explain(e))
    return done(request, f"/datasets/{quote(lineage)}", f"Published {vid}.")


@app.post("/datasets/{lineage}/withdraw")
def withdraw(request: Request, lineage: str, version_id: str = Form(...), reason: str = Form(...),
             conn=Depends(get_conn), who=Depends(actor)):
    try:
        pb.withdraw(conn, version_id, who, reason)
    except ERRORS as e:
        return lineage_page(request, lineage, conn, who, error=explain(e))
    return done(request, f"/datasets/{quote(lineage)}", f"Withdrew {version_id}. Runs that used it now show as stale.")


def names_for(conn, lineage):
    """Plain names for the IDs in this lineage's current records (sites, materials, contracts...)."""
    return labels.Names(mr.MasterLineage(lineage, conn))


@app.get("/datasets/{lineage}/{master}", response_class=HTMLResponse)
def master_page(request: Request, lineage: str, master: str, q: str = "", conn=Depends(get_conn),
                who=Depends(actor)):
    if master not in raw_masters():
        return page(request, "message.html", conn, who, status=404, error=f"No master called {master}.")
    names = names_for(conn, lineage)
    needle = q.lower()       # search the key and its names: "Dortmund" finds NODE-0036 records
    rows = [r for r in mr.current(conn, lineage, master)
            if needle in r["business_key"].lower() or needle in names.key(r["business_key"]).lower()]
    columns = [c for c in mr.row_schema(master)["properties"] if c not in raw_masters()[master]["key"]][:6]
    return page(request, "master.html", conn, who, lineage=lineage, master=master, q=q, total=len(rows),
                rows=rows[:200], columns=columns, names=names_for(conn, lineage))


# =============================================================================
# Record history and the draft editor (CAP-D-003..D-007)
# =============================================================================
def _record_ctx(conn, lineage, master, key):
    current = [r for r in mr.current(conn, lineage, master) if r["business_key"] == key]
    schema = mr.row_schema(master)["properties"]
    fields = []
    for name, spec in schema.items():
        types = spec["type"] if isinstance(spec["type"], list) else [spec["type"]]
        value = current[0]["content"].get(name) if current else None
        fields.append({"name": name, "boolean": "boolean" in types, "nullable": "null" in types,
                       "key": name in raw_masters()[master]["key"], "enum": spec.get("enum"),
                       "value": pb._cell(value)})
    return {"lineage": lineage, "master": master, "key": key, "current": current[0] if current else None,
            "names": names_for(conn, lineage),
            "history": mr.history(conn, lineage, master, key), "fields": fields}


@app.get("/datasets/{lineage}/{master}/{key:path}", response_class=HTMLResponse)
def record_page(request: Request, lineage: str, master: str, key: str, conn=Depends(get_conn), who=Depends(actor),
                error: str = None):
    return page(request, "record.html", conn, who, error=error, **_record_ctx(conn, lineage, master, key))


@app.post("/datasets/{lineage}/{master}/{key:path}/edit")
async def edit_record(request: Request, lineage: str, master: str, key: str, conn=Depends(get_conn),
                      who=Depends(actor)):
    form = await request.form()
    try:
        content = mr.typed_row(master, {c: form.get(f"f_{c}", "") for c in mr.row_schema(master)["properties"]})
        start = None
        if form.get("effective_from"):
            start = datetime.combine(date.fromisoformat(form["effective_from"]), time.min, timezone.utc)
        mr.update(conn, form["expected_version_id"], content, who, form.get("reason", ""), effective_from=start)
    except ERRORS as e:
        return record_page(request, lineage, master, key, conn, who, error=explain(e))
    return done(request, f"/datasets/{quote(lineage)}/{master}/{quote(key, safe='')}",
                "Saved as a new version. It is part of the draft until the dataset is published.")


@app.post("/datasets/{lineage}/{master}/{key:path}/retire")
def retire_record(request: Request, lineage: str, master: str, key: str, expected_version_id: str = Form(...),
                  reason: str = Form(...), conn=Depends(get_conn), who=Depends(actor)):
    try:
        mr.retire(conn, expected_version_id, who, reason)
    except ERRORS as e:
        return record_page(request, lineage, master, key, conn, who, error=explain(e))
    return done(request, f"/datasets/{quote(lineage)}/{master}",
                f"{key} retired. Its history is kept; it leaves the dataset when the draft is published.")


# =============================================================================
# Policies (CAP-F-014)
# =============================================================================
@app.get("/policies", response_class=HTMLResponse)
def policies(request: Request, conn=Depends(get_conn), who=Depends(actor)):
    rows = conn.execute(f"SELECT {', '.join(pol.COLUMNS)} FROM governance.policy_configuration"
                        " ORDER BY name, version_number DESC").fetchall()
    items = [dict(zip(pol.COLUMNS, r)) for r in rows]
    for p in items:
        p["pretty"] = json.dumps(p["content"], indent=2)
    return page(request, "policies.html", conn, who, policies=items)


# =============================================================================
# Solve runs (CAP-F-018, F-025, N-005): launched here, solved by the background worker
# =============================================================================
_choices = common.run_choices


@app.get("/runs", response_class=HTMLResponse)
def runs_page(request: Request, conn=Depends(get_conn), who=Depends(actor), error: str = None):
    versions, policies_ = _choices(conn)
    return page(request, "runs.html", conn, who, error=error, versions=versions, policies=policies_,
                runs=runs.recent(conn, 30))


@app.get("/runs/table", response_class=HTMLResponse)
def runs_table(request: Request, conn=Depends(get_conn), who=Depends(actor)):
    return page(request, "runs_table.html", conn, who, runs=runs.recent(conn, 30))


@app.post("/runs")
def submit_run(request: Request, version_id: str = Form(...), policy_id: str = Form(...), purpose: str = Form(...),
               conn=Depends(get_conn), who=Depends(actor)):
    try:
        run_id = runs.submit(conn, version_id, policy_id, who, purpose)
    except ERRORS as e:
        return runs_page(request, conn, who, error=explain(e))
    return done(request, "/runs", f"Queued {run_id}. The worker will pick it up; this page updates on its own.")


@app.post("/runs/{run_id}/cancel")
def cancel_run(request: Request, run_id: str, reason: str = Form(...), conn=Depends(get_conn), who=Depends(actor)):
    try:
        runs.cancel(conn, run_id, who, reason)
    except ERRORS as e:
        return runs_page(request, conn, who, error=explain(e))
    return done(request, "/runs", f"Cancelled {run_id}.")


@app.get("/runs/{run_id}", response_class=HTMLResponse)
def run_page(request: Request, run_id: str, conn=Depends(get_conn), who=Depends(actor)):
    try:
        detail = common.run_detail(conn, run_id)
    except KeyError as e:
        return page(request, "message.html", conn, who, status=404, error=str(e))
    return page(request, "run.html", conn, who, **detail)


# =============================================================================
# Supply graph (CAP-F-011, F-012, F-013)
# =============================================================================
@app.get("/graph", response_class=HTMLResponse)
def graph_page(request: Request, source: str = "", q: str = "", material: str = "", run: str = "",
               conn=Depends(get_conn), who=Depends(actor)):
    try:
        ctx = common.graph_context(conn, source, q, material, run)
    except GraphUnavailable as e:
        return page(request, "message.html", conn, who, status=404, error=str(e))
    return page(request, "graph.html", conn, who, tiers=graph.TIER_LABELS, **ctx)



# =============================================================================
# React app (frontend/), moving screens over in stages: served at /app/
# =============================================================================
@app.get("/app")
def react_root():
    return RedirectResponse("/app/", status_code=307)


@app.get("/app/{path:path}")
def react_app(path: str):
    """A built file if it exists, otherwise index.html, so React's own routes (/app/graph)
    load the app on refresh or from a bookmark."""
    target = (REACT_BUILD / path).resolve()
    if path and target.is_file() and REACT_BUILD.resolve() in target.parents:
        return FileResponse(target)
    if not (REACT_BUILD / "index.html").exists():
        return HTMLResponse("The React app isn't built yet: run <code>npm run build</code> in frontend/.", 404)
    return FileResponse(REACT_BUILD / "index.html")

# The API documentation (/api/docs) lists the JSON API only, not these pages.
for _route in app.routes:
    if not getattr(_route, "path", "/api").startswith("/api"):
        _route.include_in_schema = False
