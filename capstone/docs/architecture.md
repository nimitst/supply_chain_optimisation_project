# Software architecture

One Python code base, deployed as two processes (web and worker) next to one
PostgreSQL database. The browser, the command line and the worker all go through the
same service modules, so validation and authority checks live in one place, on the
server (CAP-D-008).

```mermaid
flowchart LR
    U[Browser<br/>server-rendered HTML + HTMX]
    CLI[Command line<br/>import, policies, admin]

    subgraph STACK["docker compose"]
        PROXY["HTTPS proxy<br/>(planned, week 5)"]

        subgraph WEB["web container"]
            APP[FastAPI + Jinja templates<br/>login, sessions, pages<br/>capstone/app]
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

    U --> PROXY --> APP
    APP --> AUTH & DATA & POL & RUNS
    CLI --> AUTH & DATA & POL & RUNS
    AUTH & DATA & POL & RUNS --> DB
    W --> RUNS
    W --> PIPE --> MODEL
    PIPE --> EVID --> ART
    PIPE --> VAL
    VAL --> ART
    APP -. reads results .-> ART
```

## Main design decisions

| Decision | Why |
|---|---|
| Server-rendered pages, not a separate API + JavaScript app | The browser only receives HTML; every rule runs on the server. Less to secure, and one place for validation and authority. |
| Solves run in a separate worker process, through a queue in PostgreSQL | A solve takes minutes of CPU; the web app stays responsive (CAP-N-005). Several workers can run safely (`FOR UPDATE SKIP LOCKED`). |
| Run state guarded by database triggers | Illegal transitions (e.g. FAILED back to RUNNING) are impossible, and every change is logged in `solve.run_event`. |
| Versioned master records and immutable published versions | History is never overwritten; every solve is pinned to an exact dataset and policy version, so results stay reproducible. |
| Validator is independent of the model | A modelling bug can't also hide itself in the check. A plan that fails validation is FAILED, never shown as valid. |
| One Docker image for web and worker | Same code and dependencies in both; HiGHS comes from a pip wheel, so no system packages. Secrets are passed in at run time, never stored in the image. |

## Database schemas

| Schema | Holds |
|---|---|
| `raw` | the supplied packages exactly as received, with file hashes |
| `master` | every version of every master record; published dataset versions |
| `governance` | roles, authority events (allowed and denied), policy configurations, login accounts |
| `solve` | runs, run events, and the `run_status` view (state + CURRENT/STALE) |
