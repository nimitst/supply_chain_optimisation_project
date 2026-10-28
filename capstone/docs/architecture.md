# Software architecture

A React single-page app in the browser, talking to a JSON API. One Python code base
behind it, deployed as two processes (web and worker) next to one PostgreSQL database.
The API, the remaining server pages, the command line and the worker all go through the
same service modules, so validation and authority checks live in one place, on the
server (CAP-D-008). The browser is never trusted to enforce a rule.

```mermaid
flowchart LR
    U[Browser<br/>React app, TypeScript<br/>frontend/]
    CLI[Command line<br/>import, policies, admin]

    subgraph STACK["docker compose"]
        PROXY["HTTPS proxy<br/>(planned, week 5)"]

        subgraph WEB["web container: FastAPI"]
            SPA[built React files<br/>served at /app/]
            API[JSON API /api<br/>session, datasets, records,<br/>publish, policies, runs, graph<br/>capstone/app/api.py]
            PAGES[server pages<br/>being replaced, week 7]
            COMMON[shared queries and wording<br/>capstone/app/common.py]
        end

        subgraph SERVICES["service modules (shared code)"]
            AUTH[authority, users<br/>roles, passwords]
            DATA[masters, drafts, publish<br/>versioned records, change sets]
            POL[policy<br/>policy configurations]
            RUNS[jobs.runs<br/>queue, claim, finish]
        end

        subgraph WORKER["worker container"]
            W[jobs.worker<br/>claims queued runs, heartbeat]
            PIPE[pipeline]
            MODEL[model<br/>Pyomo MILP + HiGHS]
            EVID[evidence writer]
            VAL[independent validator<br/>imports nothing from model]
        end

        DB[(PostgreSQL 18<br/>raw · master · governance · solve)]
        ART[(artifacts volume<br/>per-run CSV and JSON evidence)]
    end

    U --> PROXY
    PROXY -- "page load" --> SPA
    PROXY -- "fetch, JSON" --> API
    PROXY -. "not yet moved" .-> PAGES
    API --> COMMON
    PAGES --> COMMON
    COMMON --> AUTH & DATA & POL & RUNS
    CLI --> AUTH & DATA & POL & RUNS
    AUTH & DATA & POL & RUNS --> DB
    W --> RUNS
    W --> PIPE --> MODEL
    PIPE --> EVID --> ART
    PIPE --> VAL
    VAL --> ART
    COMMON -. reads results .-> ART
```

## How a screen works

1. The browser loads the React app once from `/app/`: static HTML, JavaScript and CSS.
2. Each screen asks the API for data with `fetch`, for example
   `GET /api/graph?q=Dortmund&material=MAT-0029`, and draws it.
3. A change (edit a record, publish, queue a solve) is a `POST` with a JSON body. The
   API checks the user's role and the data, then answers with the result or with
   `{"detail": "<why not, and what to do>"}` and a status code: 401 not signed in,
   403 missing role, 409 someone changed it first, 422 validation failed.
4. A solve answers 202 straight away; the screen polls `GET /api/runs/{run_id}` while
   the worker solves it.

The full API is described at `/api/docs` (generated from the code, so it can't drift).

## Moving from server pages to React

The interface moves in stages so the application works end to end every day:

| Stage | Screens | When |
|---|---|---|
| 1 | JSON API for every existing screen | week 4 (done) |
| 2 | React app: sign-in, layout, supply graph | week 4 (done) |
| 3 | Runs, comparisons | week 5 |
| 4 | Datasets, record editor, draft and publish; decision summary | week 6 |
| 5 | Server pages removed | week 7 |

Until a screen moves, the React app links to its server page. Both use the same session
and the same shared code, so they show the same data and refuse the same things.

## Main design decisions

| Decision | Why |
|---|---|
| React app + JSON API, served from the same origin | The interface is a separate JavaScript app (project lead's choice), but the browser still sees one site: the app at `/app/`, the API at `/api/`. So the API needs no CORS, and sign-in uses the existing session cookie instead of tokens kept in the browser. |
| Session cookie (signed, HttpOnly, SameSite=Strict) and JSON-only changes | JavaScript can't read the cookie, and another site can't make a signed-in user's browser change data: a cross-site request can't carry the cookie, and can't send JSON without a CORS preflight the API never grants (CSRF). |
| All rules on the server, in the service modules | The React app only displays and asks; the API enforces roles, schema, references and stale writes, exactly as for the command line. |
| The selection is in the URL (`/app/graph?q=…&material=…&run=…`) | Any view can be bookmarked or shared, and the browser's back button works. |
| Solves run in a separate worker process, through a queue in PostgreSQL | A solve takes minutes of CPU; the web app stays responsive (CAP-N-005). Several workers can run safely (`FOR UPDATE SKIP LOCKED`). |
| Run state guarded by database triggers | Illegal transitions (e.g. FAILED back to RUNNING) are impossible, and every change is logged in `solve.run_event`. |
| Versioned master records and immutable published versions | History is never overwritten; every solve is pinned to an exact dataset and policy version, so results stay reproducible. |
| Validator is independent of the model | A modelling bug can't also hide itself in the check. A plan that fails validation is FAILED, never shown as valid. |
| One Docker image for web and worker, React built in a separate stage | Same code and dependencies in both; Node is used only to build the React files, so it isn't in the running image. HiGHS comes from a pip wheel, so no system packages. Secrets are passed in at run time, never stored in the image. |

## Code layout

| Path | Holds |
|---|---|
| `frontend/src/` | React app: `api.ts` (calls to the API), `session.tsx` (who is signed in), `pages/` (one file per screen) |
| `capstone/app/api.py` | JSON API |
| `capstone/app/common.py` | queries and error wording shared by the API and the server pages |
| `capstone/app/graph.py` | supply graph: layout, search, trace, facts, flows, draft changes |
| `capstone/db/`, `capstone/jobs/` | service modules: records, drafts, publishing, policies, authority, runs |
| `capstone/model/`, `capstone/validation/` | optimisation model and the independent validator |

## Database schemas

| Schema | Holds |
|---|---|
| `raw` | the supplied packages exactly as received, with file hashes |
| `master` | every version of every master record; published dataset versions |
| `governance` | roles, authority events (allowed and denied), policy configurations, login accounts |
| `solve` | runs, run events, and the `run_status` view (state + CURRENT/STALE) |
