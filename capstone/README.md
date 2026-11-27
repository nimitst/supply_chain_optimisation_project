# CAP-001 work

Everything built for the capstone lives in this folder. The supplied candidate
pack stays unchanged in the repository root: `data/`, `schemas/` and `reference/`,
with the `.md` guides moved as-is into `briefs/`. `CHECKSUMS.sha256` still lists the
guides by their original root paths.

```
capstone/
├── paths.py            where the supplied data lives (one place to change)
├── pipeline.py         one run end to end: model -> evidence files -> validator -> benchmark
├── config/
│   ├── policy_configuration.json  declared objective order, locks and data interpretations (DEFAULT)
│   └── policy_resilient.json      RESILIENT: DEFAULT plus a SOFT buffer at the Dortmund plant (F-015, F-031)
├── model/              the optimisation model
│   ├── network_model.py         general model for any complete dataset (BASE, SCN-xx, authored)
│   ├── fixture_model.py         full fixture: quantities (layer 1) + values (layer 2)
│   ├── fixture_t4_t3.py         first small model: Tier 4 -> Tier 3 lanes only
│   └── check_control_totals.py  compares the fixture model with the 105 published control totals
├── docs/               process flow and software architecture (Mermaid diagrams)
├── evidence/
│   └── writer.py                writes the per-run output files
├── validation/
│   └── validate_run.py          independent validator (imports nothing from model/)
├── artifacts/          run directories: <run_id>/solution/*.csv, <run_id>/evaluation/*
├── tests/              automated tests (pytest)
├── learning/           practice scripts (MO-book example, table lookup)
└── planning/           4-week plan and requirements checklist (Notion imports)
```

## Running

Run everything from the repository root, with the virtual environment active
(`pip install -r requirements.txt`):

```bash
python -m pytest -v                            # all tests
python -m capstone.pipeline BASE               # solve BASE, write the 11 files, validate, compare with benchmark
python -m capstone.validation.validate_run capstone/artifacts/<run_id> BASE   # re-validate a run
python -m capstone.model.fixture_model         # solve the fixture and compare with the spreadsheet
python -m capstone.model.check_control_totals  # check all 105 published control totals
```

`pipeline.py` options: `--time-limit` seconds per MILP stage (default 120),
`--iterations` (default 3), `--mip-gap` (default 1e-4), `--from-db` (read the
dataset from PostgreSQL instead of the CSV folder).

## PostgreSQL

1. Install PostgreSQL 18 (EDB installer from postgresql.org) and, as the `postgres`
   superuser (pgAdmin Query Tool):
   ```sql
   CREATE ROLE cap001_app LOGIN PASSWORD '...';
   CREATE DATABASE cap001 OWNER cap001_app;
   -- then, connected to cap001:
   CREATE EXTENSION IF NOT EXISTS btree_gist;
   ```
2. Put the connection in `.env` in the repository root (ignored by git):
   `CAP001_DATABASE_URL=postgresql://cap001_app:...@localhost:5432/cap001`
3. Load the supplied packages, unchanged, into the `raw` schema:
   ```bash
   python -m capstone.db.raw              # all six datasets (or name them: BASE SCN-01)
   ```
   Each package loads in one transaction, its file hashes are checked against the
   manifest first, and loading it again does nothing. `raw.source_file` keeps the
   original bytes and SHA-256 of every CSV.

4. Create the versioned master-record tables and import the packages as first versions:
   ```bash
   python -m capstone.db.migrate          # applies capstone/db/migrations/*.sql once each
   python -m capstone.db.masters          # all loaded packages (or name them)
   ```

### Restoring the submitted database (instead of steps 3 and 4)

The submission zip includes `submission/cap001_database.dump`: every dataset version, policy,
authored change and solve run as submitted, with their evidence in `capstone/artifacts/`. After
steps 1 and 2, into the empty `cap001` database:

```bash
python checks/restore_database.py              # restores, and points runs at this copy's capstone/artifacts
python -m capstone.db.users set-password nimit   # choose any password; this account holds every role
```

Login accounts are not in the dump. `submission/runs_in_dump.txt` lists every run it contains.
The zip itself is built with `bash checks/make_submission.sh` from a clean commit.

### Versioned master records (CAP-D-003 .. D-008)

`master.record_version` holds every version of every record of all 25 masters. The
business fields are JSONB (`content`). Each row also stores the business key,
effective interval `[from, to)`, recorded and superseded audit timestamps, active
flag, predecessor, actor, reason, source package and content hash. A dataset reality
(BASE, SCN-01, ...) is a `lineage_id`.

| Guarantee | Enforced by |
|---|---|
| no two current versions of a record overlap in business time | PostgreSQL `EXCLUDE` constraint |
| history is append-only (no edit, no delete) | PostgreSQL trigger |
| stale or conflicting writes are rejected | conditional `UPDATE ... WHERE superseded_at IS NULL` |
| content matches the pack's `schemas/raw_data` | `jsonschema`, before every insert |
| foreign keys point at existing records | `capstone/db/masters.py`, from `DATA_DICTIONARY.md` |
| every change has an actor and a reason | `capstone/db/masters.py` |

`capstone/db/masters.py` provides `import_package`, `create`, `update`
(optionally from an effective date), `end_date`, `retire`, the `current` / `as_of`
(bitemporal) / `history` reads, `export_versions` (the
`master_record_versions.csv` evidence) and `MasterLineage`, a model data source.

### Published dataset versions (CAP-D-009 .. D-012)

```bash
python -m capstone.db.publish BASE --by <your name> --purpose "BASE benchmark reproduction"
python -m capstone.pipeline --version BASE@v1        # solve pinned to that version
```

Publishing runs in one REPEATABLE READ transaction. It selects the current version of
every record of all 25 masters, validates the complete set (schema and references),
and stores the selection as `BASE@vN`. The stored row records author, purpose, parent,
business time, `resolved_record_versions_hash` (the member version IDs) and
`dataset_content_hash` (the member contents only, so identical data hashes
identically on any instance). If validation fails, nothing is written. Triggers make
a published version and its members immutable; `withdraw()` is the one permitted
change, and it only stops the version being selected for new solves.

`export_version()` writes the 25 CSVs plus `published_dataset_version.json`,
`record_versions.csv` and `dataset_manifest.json`. For an unedited package the CSVs
are byte-identical to the supplied files. `restore()` rebuilds an export as a new
lineage and fails unless the content hash matches. A pinned solve exports its version
into `<run>/inputs/`, and the independent validator checks against those files.

### Authority and policy configurations (CAP-N-003, D-008, F-014..F-017)

```bash
python -m capstone.db.authority bootstrap nimit                       # first ADMIN, once
python -m capstone.db.authority grant nimit PUBLISHER POLICY_OWNER PLANNER --by nimit --reason "..."
python -m capstone.db.policy create capstone/config/policy_configuration.json --by nimit --reason "..."
python -m capstone.pipeline --version BASE@v1 --policy DEFAULT@v1 --actor nimit
```

Every write calls `authority.require()` before its transaction opens. The decision,
ALLOWED or DENIED, goes to `governance.authority_event`, which is append-only.
Commercial masters (contracts, Incoterms, prices, duty, FX, cost rules) need
COMMERCIAL_DATA_OWNER; other masters need DATA_EDITOR. LIMITATION: the actor ID is
supplied by the caller until the interface adds login.

A policy configuration (`capstone/config/policy.schema.json`) is versioned and
immutable in `governance.policy_configuration`, and every field changes the model:

| Field | Effect |
|---|---|
| `objective.shortage_weights` | stage-1 weights: service weight, optionally x plant priority, per-class override |
| `objective.stage_2_lock_relative` | stage-2 cost slack (0-5%) the stage-3 tie-break may spend |
| `objective.tiebreak_weights` | within-stage-3 balance of terminal surplus against activations (F-016) |
| `resilience.*` | enforce SOFT safety stock (x multiplier) from a chosen period, at every SOFT pool or only the listed `soft_safety_stock_pools` (F-015) |
| `exceptions[]` | approval/eligibility overrides with original value, effective value, reason, approver (F-017) |

An exception is accepted only if its approver holds EXCEPTION_APPROVER and isn't the
policy's author. The model refuses a stale exception (the dataset no longer holds the
approved original value). Each run writes `evaluation/policy_exceptions.json` with the
shipments every exception made possible. The run's policy is saved in
`inputs/policy_configuration.json`, and the independent validator applies it too.

### Background solve runs (CAP-F-018, F-025, N-005, N-006)

```bash
python -m capstone.jobs.worker &                                    # leave running
python -m capstone.jobs.runs submit --version BASE@v1 --policy DEFAULT@v1 --actor nimit --purpose "..."
python -m capstone.jobs.runs list                                   # state, freshness, progress
```

`solve.run` pins the dataset version, policy version and method settings when a run is
requested. The worker claims queued runs with `FOR UPDATE SKIP LOCKED` (several workers
never take the same run) and sends a heartbeat with progress while solving. A run ends
in one of these states:

| State | Meaning |
|---|---|
| SUCCEEDED | a plan that passed independent validation |
| INFEASIBLE | no plan satisfies the hard constraints; the solver's explanation is kept |
| FAILED | a crash, or a plan that failed validation (never shown as valid) |
| INTERRUPTED | the worker stopped sending heartbeats; resubmit to retry |
| CANCELLED | withdrawn before it started |

The database refuses any other transition, any change to a run's pinned inputs, and
any deletion. Every transition is logged in `solve.run_event`. The `solve.run_status`
view adds freshness: CURRENT, or STALE when the dataset or policy version was
withdrawn or a newer one exists. `runs.label()` combines this with TIME-LIMITED and
HEURISTIC, so a stale or time-limited result can't pass for a current optimal one.

### Disruption impacts (stress scenarios)

The supplied SCN packages are BASE plus `disruption_impacts.csv`, and the capacity,
lane and demand tables are unchanged. `capstone/model/impacts.py` applies the impacts
per period: capacity multipliers and availability (source and transformation,
optionally for one material), lane capacity, transit days (before the conversion to
weeks) and freight, demand, and cost multipliers on scenario-sensitive prices and
conversion costs. The validator reads the impacts with its own code. Replacement
impacts aren't supported yet and are refused with an error.

### Web application (CAP-N-001)

```bash
python -m capstone.db.users set-password nimit       # once per user (needs migration 006)
uvicorn capstone.app.main:app --reload               # then open http://127.0.0.1:8000
```

The app starts the solve worker itself and stops it on shutdown. To run the worker
separately instead, start the app with `CAP001_START_WORKER=0`.

### React app and JSON API

The interface is a React app (`frontend/`, served at http://127.0.0.1:8000/app/). It talks to the
JSON API under `/api` (documentation at http://127.0.0.1:8000/api/docs), which calls the same
services as the older server pages. The submission zip includes the built app (`frontend/dist`).

```bash
cd frontend && npm install          # once
npm run dev                         # http://localhost:5173/app/ (FastAPI must be running on :8000)
npm run build                       # FastAPI then serves it at http://127.0.0.1:8000/app/
npm run lint
```

### Docker

`docker-compose.yml` runs PostgreSQL, the migrations, the web app and the worker as
separate containers. Run output goes to a shared `artifacts` volume, and the database is
reachable only from the other containers. Copy `.env.example` to `.env` and set
`CAP001_DB_PASSWORD` and `CAP001_SESSION_SECRET`, then:

```bash
docker compose up -d --build                         # then open http://127.0.0.1:8000
# first time only: load data, roles, policy and a login, inside the web container
docker compose run --rm web python -m capstone.db.raw BASE
docker compose run --rm web python -m capstone.db.masters BASE
docker compose run --rm web python -m capstone.db.authority bootstrap nimit
docker compose run --rm web python -m capstone.db.authority grant nimit PUBLISHER POLICY_OWNER PLANNER --by nimit --reason "..."
docker compose run --rm web python -m capstone.db.policy create capstone/config/policy_configuration.json --by nimit --reason "..."
docker compose run --rm web python -m capstone.db.publish BASE --by nimit --purpose "..."
docker compose run --rm -it web python -m capstone.db.users set-password nimit
docker compose down                                  # stop; add -v to also delete the data
```

FastAPI with server-rendered pages (Jinja) and HTMX for the live run table. Pages:

- **datasets**: identity, package hash, current and versioned record counts, latest version
- **dataset**: the draft (pending field-level changes), publish, the published versions with hashes, and withdraw
- **master list and record**: search by key, current content, full history, the draft editor (new version, optional effective date, required reason) and retire
- **policies**: the versioned configurations and their exceptions
- **solve runs**: launch a solve from a published version and a policy; the table refreshes every 5 s with honest labels
- **run**: state history, metrics, benchmark, exceptions applied and evidence files (a missing-evidence warning when files are gone)

Login uses `governance.app_user` (scrypt hashes). The signed-in user is the actor for
every authority check, so the earlier "caller-supplied actor" limitation no longer
applies in the app. Set `CAP001_SESSION_SECRET` in `.env` to keep sessions across
restarts. Accessibility (N-004): skip link, visible focus, a label on every field, and
status given in words (never colour alone), with errors and confirmations in an
`aria-live` region.

### Drafts and change sets (CAP-F-002, dataset_change_set.csv)

`python -m capstone.db.drafts pending BASE` lists the lineage's draft: every field
created, revised, activated or deactivated, or retired since its latest published
version. `... export BASE@v1 BASE@v2 out.csv` writes the schema-valid change set.
CAP-F-010: an Incoterm used by active contracts can't be deactivated, and a contract
can't move to an inactive Incoterm.

### Results of a run (CAP-F-021..F-023)

In the app: a succeeded run's **Results** (`/app/runs/<run>/results`), read from the run's own
files by `capstone/analysis/results.py`:

- **Plan by week** (F-021): a weekly summary (demand, served, short, ordered, shipped,
  received, produced, stock, cost added), then the detail behind it: orders and boundary
  purchases, shipments (from site to site), transformations, every stock pool and service,
  filterable by week and text
- **Constraints and risk** (F-022): plain-language findings first, then the limits at or
  near capacity (90% or more used, approval share caps included), the busiest constraint of
  each kind, demand at risk, approval gates in the data (approvals not approved, inactive
  contracts, contracts on an inactive Incoterm), SOFT buffers below target, orders at
  exactly their MOQ, HARD buffers at their floor, and every constraint family. The plan is a
  MILP, so there are no dual values; "at its limit" means no slack in this plan
- **Value trace** (F-023): start from served demand or stock left at P12. A pool's value is
  split into its parts: opening book value or stock carried from last week, each receipt
  (the pool it was sent from, plus freight, duty, insurance and fixed shipment cost),
  boundary purchases, and each transformation (its input pools, plus conversion, setup,
  overhead and markup). Every part links to the pool it came from, back to the external
  sources. The parts add up to the pool value (tested on every pool, within 0.001 EUR). For
  served demand, the run's flat `cost_lineage.csv` answer is shown too

### Incoterms (CAP-F-007..F-010, D-013)

In the app: **Incoterms** (`/app/incoterms`). For a dataset lineage's draft:

- **list**: every rule, retired ones included: code, description, who pays each leg, where
  risk passes, state (ACTIVE, INACTIVE, END-DATED, RETIRED), contracts using it, versions,
  and whether the draft holds an unpublished change
- **rule page**: its facts, the contracts on it (seller → buyer, material, and the freight,
  insurance and duty the latest run charged on them), every version with the published
  versions that hold it, unpublished draft changes with a Publish button, and the **effect
  after solving**: for each published version that changed the rule (or moved a contract onto
  or off it), the latest runs of that version and its parent under the same policy, with
  service, stage-2 cost, freight/insurance/duty and active contracts side by side
- **create, revise, activate/deactivate, end-date, retire**: through the same versioned
  records, authority (COMMERCIAL_DATA_OWNER) and validation as every master. While the form
  is edited, an **impact preview** (`POST /api/datasets/{lineage}/incoterms/{code}/impact`,
  nothing written) lists the fields that change, the cost responsibilities that move between
  buyer and seller with what they cost on the affected contracts in the latest run, the
  contracts affected, and any validation error, such as deactivating a rule active contracts
  still use. A refused change can't be saved.

How the model uses a rule: when the buyer pays main carriage, insurance or import duty, the
plan carries that cost on the contract's shipments; when the seller pays, it is in the
seller's price. Origin transport is recorded but not costed (the data has no origin-leg cost).

### Decision summary (CAP-F-026)

In the app: **Decision summary** (`/app/decision?run=<run>`), also linked from each run.
For a succeeded run it shows the dataset, policy and run versions with authors and hashes,
what changed (field changes against the parent version, disruptions, or policy settings), the
plan, the trade-off against a baseline run that differs in exactly one input (chosen
automatically, or picked), demand at risk, validation, who has decided so far and which roles
must act, and the limitations. The recommendation (ACT / ACT WITH CAUTION / DO NOT ACT) is a
fixed-rule reading of that evidence and is labelled as such. The planner adds their own
recommendation, then downloads the summary as Markdown or prints it. From the command line:

```bash
python -m capstone.analysis.decision <run_id> [--baseline <run_id>]   # capstone/artifacts/decisions/<run_id>.md
```

### Comparisons (CAP-F-020, F-024, F-029, F-031)

In the app: **Compare** (`/app/compare`). Pick two succeeded runs that differ in exactly
one input:

- **dataset comparison**: same policy, different dataset version (a stress scenario or an
  edited dataset against its parent). Every difference is a data effect.
- **configuration comparison**: same dataset version, different policy. Every difference
  is a policy effect.

Runs that differ in both are refused, because a difference couldn't be put down to
either. So are runs whose evidence files are missing. The screen shows the headline
(service, shortage, stage 2), the plan changes, the cost components that moved, the lanes
whose flow changed most (named from site to site, not by lane ID), and what differs in the
data (disruptions) or the policy (settings). Every results table has a **Download CSV**
button that saves exactly what the table shows.

The **run** screen explains how the plan was solved, from the run's `run_metadata.json`:
the three stages in order (protect service, lowest total cost, tie-break), each one's result,
solver status and time, the value-estimate passes, and the final gap. The tie-break picks,
among plans equally good on service and cost, the one with the least stock left at P12 and
the fewest activations, so the plan is chosen deliberately rather than by solver chance.

The **supply graph** has a planning-week selector (all 12 weeks, or one dispatch week),
zoom, and flow labels on the lines. Selecting a line opens its lanes week by week: capacity,
transit days and freight after the disruption impacts, units shipped and capacity used. **BASE vs published benchmark** (`/app/compare/benchmark`) sets an unedited
BASE run against the reference controls at the service, objective, aggregate-plan and
validation grain. Plan differences are explained, not counted as failures.

The same comparisons from the command line, saved as evidence:

```bash
python -m capstone.analysis.compare --base BASE@v1 --compare SCN-02@v1 SCN-05@v1 --policy DEFAULT@v1
python -m capstone.analysis.compare --runs <base_run_id> <comparison_run_id>
```

Each writes `capstone/artifacts/comparisons/<id>/dataset_comparison.csv` or
`configuration_comparison.csv` (validated against its schema), plus `summary.md`.

Chosen stress examples: **SCN-05** (combined source, logistics and demand pressure;
largest cost of protecting service, +1.8%) and **SCN-02** (Asia-Europe lane delay;
largest single-mechanism effect, +0.75%, and contained in SCN-05, so its share of
SCN-05's increase can be separated). In SCN-01 and SCN-03, opening stock absorbs the
disruption almost for free (+0.005% and +0.01%), so they don't change the decision.

Business time defaults to the start of the planning horizon (P01, 2027-01-04), not
today, because the datasets describe 2027 planning weeks. ASSUMPTION: a solve reads
the masters as valid at the horizon start. Changes that vary across periods belong in
the period fields of the content (for example capacity rows per period).

## The BASE method (what to say in the defence)

The full write-ups: [docs/formulation.md](docs/formulation.md) (sets, variables, constraints,
bounds, objective) and [docs/method_report.md](docs/method_report.md) (method, incumbent/bound/gap,
departures and how each is validated, limitations).

**Formulation (MINLP).** Layer 1 is a MILP over routes (contract × lane × period):
integer lots, MOQ, shared lane capacity, contract activation, horizon approval
share caps, regular and surge production with shared capacity groups, EXCLUSIVE
recipe groups, minimum runs, boundary supply, storage, HARD safety stock and the
pool balance. Layer 2 is the recursive weighted-average valuation: receipt value,
transformation value with markup applied once, pool value, one unit cost per pool
and period, closing and served value. Together they are a MINLP, because value =
unit cost × quantity and unit cost depends on the plan.

**Objective (lexicographic, CAP-M-004).**
1. weighted shortage;
2. served value + terminal closing value + non-capitalised cost (activation + holding);
3. tie-break: terminal surplus stock + number of activations.

**Why Stage 2 can be optimised as a MILP.** Value is conserved through every pool, so
served value + closing value = opening book value + every capitalised cost. Opening
book value is a constant, so Stage 2 is the total realised cost. All of that cost is
linear in the plan except insurance, duty and markup. Those three are charged on a
goods value that the plan itself sets, so they are priced with estimated pool unit
values. The loop runs: solve the MILP, fix the integers, polish the continuous LP,
solve the exact value LP, update the estimates, repeat. Every candidate is scored by
its exact Stage 2, and the best one is kept.

**Classification (CAP-M-006).** HEURISTIC. The MILP stages report incumbent, bound
and gap. A stage that stops on the time limit is labelled `feasible_time_limited`.
No global optimality is claimed.

**Interpretations the pack doesn't state** (all in `config/policy_configuration.json`):

| Rule | Choice | Evidence |
|---|---|---|
| Lead time | ceil((handling + transit days) / 7) | reproduces every BASE reference pool balance exactly |
| Boundary source value | mean EUR price of the active boundary contracts for that pool and period | reproduces reference EXTERNAL_PURCHASE exactly |
| Approval share cap | over the horizon, not per period | the reference breaks the per-period version 67 times |
| Safety stock | HARD enforced; SOFT and REPORT_ONLY reported | the reference respects HARD, not SOFT |
| Setup cost | only when `setup_required_flag` is true | one non-setup recipe carries a 21.9M "setup" |
| Activation FX | P01 rate | 129 EUR (0.1%) below the reference total; the exact rule isn't recoverable |
| Surge premium currency | source EUR; transformation in the conversion-cost currency | the tables have no currency column; BASE uses no surge |

These were checked against the reference solution as **calibration evidence only**.
The reference is never read by the model.

**Independent validation.** `validation/validate_run.py` re-implements every rule from
the specification and reads only the input CSVs and the output files. The tests
show it catches an inflated receipt, a wrong markup, lost quantity and a
non-weighted-average unit cost.
