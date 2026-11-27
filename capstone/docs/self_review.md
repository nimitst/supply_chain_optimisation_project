# Self-review against the requirements

Every requirement in [TASK_REQUIREMENTS.md](../../briefs/TASK_REQUIREMENTS.md), with its status and where to check it. Reviewed on 23 November 2026 against the code, the database and the evidence files in this submission.

- **Implemented**: works in the submitted product, and the evidence named shows it.
- **Partially implemented**: the capability is built, but part of the required evidence is missing. The gap is stated.
- **Not implemented**: not built.

## Summary

| Status | Requirements |
|---|---:|
| Implemented | 64 |
| Partially implemented | 6 |
| Not implemented | 0 |
| **Total** | **70** |

## What is still open

| Requirement | What is missing |
|---|---|
| CAP-F-016 Vary at least one meaningful within-stage objective parameter without changing code or data | Not yet loaded into the database or solved, so there is no run to compare with DEFAULT. |
| CAP-F-029 Solve and compare selected stress examples as complete planning realities | SCN-01, SCN-03 and SCN-04 were solved but their evidence files were lost; they must be re-solved (about 15 minutes each) before their results can be quoted. |
| CAP-F-030 Author, validate, publish, solve and compare at least one materially changed dataset (app-launched solve) | The DEMO changes are small (MOQ tweaks). The materially changed SUPPLIER-EXIT dataset still has to be published, solved from the app and compared. |
| CAP-D-002 Persistent master-data storage; sources, drafts, history, publication and run lineage survive restart | The database-server restart has not been recorded yet (needs administrator rights). |
| CAP-N-002 Committed changes survive restart; failed writes leave no partial published state | Same gap as CAP-D-002: the database-server restart is still to be recorded. |
| CAP-N-004 WCAG 2.2 AA on core journeys: keyboard, labels, visible focus, no colour-only meaning, clear errors | Automated checks cover only part of WCAG 2.2 AA. A manual keyboard and screen-reader pass is not recorded. |

## Every requirement

### Functional

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| CAP-F-001 | Import a complete 25-table dataset, inspect its identity and validation state, select a published version with no fallback to another package | Implemented | Datasets screen: package identity, hash, validation state, version picker; README 'Published dataset versions'; test_publish.py |
| CAP-F-002 | Distinguish source imports, current/historical master records, drafts, published versions, policy configs and solve runs | Implemented | Datasets screen separates imports, current/history records, drafts, published versions; Policies and Solve runs screens; test_drafts.py |
| CAP-F-003 | Inspect changes between a draft/successor and its parent: records, fields, references, graph relationships, periods | Implemented | Draft change set against its parent (records, fields, periods, reasons) in drafts.change_set; changed sites and lanes marked on the supply graph |
| CAP-F-004 | Resolve blocking validation errors and publish a complete immutable dataset version | Implemented | Validation errors listed on the draft and block publishing; atomic publish (publish.py); test_invalid_selection_publishes_nothing |
| CAP-F-005 | Accept another complete schema-valid dataset whose ID and changes were not built into the product | Implemented | ATLAS-2027 package the product wasn't built around: imported, validated, solved, 0 validator failures in 33,438 checks (docs/evidence/unseen_dataset.md) |
| CAP-F-006 | Create valid changes to forward cost, capacity, demand, logistics, contract/approval availability and opening inventory | Implemented | Create, revise, end-date and retire any master record in a draft (API /datasets/{lineage}/masters/...); used for DEMO@v2..v5 |
| CAP-F-007 | View every current and historical Incoterm: code, description, responsibility fields, risk-transfer stage, state, affected contracts | Implemented | Incoterms screen: every current and historical rule with responsibilities, risk transfer and state; test_incoterms.py |
| CAP-F-008 | Create, inspect, revise, activate, deactivate and retire Incoterms with authority, history and referential validation | Implemented | Incoterm create, revise, activate/deactivate (revise active flag) and retire through the versioned-record API, with authority and history |
| CAP-F-009 | See which contracts and costs an Incoterm change affects before publishing; see its effect on the plan after solving | Implemented | Impact preview before publishing (incoterms.impact: contracts and estimated costs affected) and effect on the plan after solving (incoterms.effects) |
| CAP-F-010 | Cannot erase a referenced Incoterm's history or leave a contract on an inactive/ineffective rule | Implemented | History can't be erased; retiring a referenced Incoterm is refused (masters.py; test_drafts.py) |
| CAP-F-011 | Explore published or draft data as an intuitive visual supply graph | Implemented | Supply graph screen for published or draft data, lane details per planning week; test_graph.py |
| CAP-F-012 | Locate a supplier, node, plant, material or demand point and traverse upstream/downstream | Implemented | Supply graph search for any supplier, site, plant or material; upstream and downstream highlighted; a plant's demand table traces each part back to its sources |
| CAP-F-013 | Inspect entity facts and connect authored changes and solve results to affected graph elements | Implemented | Supply graph: entity facts, draft changes marked, shipped quantities and disruptions from a run on the arcs |
| CAP-F-014 | Select and inspect a versioned policy configuration independently of the dataset version | Implemented | Policies screen; policy chosen separately from the dataset for every solve; test_governance.py |
| CAP-F-015 | Define and compare at least one quantitative resilience intervention without rewriting the dataset | Implemented | RESILIENT@v2 (soft safety stock at Dortmund) compared with DEFAULT on BASE: +9,809 EUR, service unchanged (validation_report.md section 8) |
| CAP-F-016 | Vary at least one meaningful within-stage objective parameter without changing code or data | Partially implemented | PLANT-PRIORITY policy file ready (capstone/config/policy_plant_priority.json); the formulation and model support the weighting **Missing:** Not yet loaded into the database or solved, so there is no run to compare with DEFAULT. |
| CAP-F-017 | Exceptions take effect only with original rule, effective rule, reason, authority, config version and affected result recorded | Implemented | DUAL-SOURCE-WAIVER@v1: exception on APR-00112 with original and effective value, reason, approver (a second person, not the author) and policy version; solved on BASE and compared |
| CAP-F-018 | Request or retrieve a P01-P12 plan or an honest explanation of why no valid plan was produced | Implemented | Solve runs screen: request, queue, progress, retrieve; failed and infeasible runs give the reason; test_jobs.py |
| CAP-F-019 | Plan respects approvals, periods, lead times, capacity, recipes, yield, shared resources, MOQ/multiples, setup, inventory, storage, service, logistics, commercial policy | Implemented | Model constraints (network_model.py) and the independent validator re-checking each of them: 33,455 checks, 0 failures on BASE |
| CAP-F-020 | Compare submitted BASE result with the published reference at service, objective, aggregate-plan and validation grain | Implemented | Compare screen: submitted BASE against the published reference at service, objective, aggregate-plan and validation grain |
| CAP-F-021 | Inspect sourcing, orders, shipments, transformations, inventory and service over the full window | Implemented | Results screen, Plan by week and detail tables; test_results.py |
| CAP-F-022 | Identify material constraints, bottlenecks, approval gates and demand at risk | Implemented | Results screen, Constraints and risk: limits at or near capacity, approval gates, demand at risk |
| CAP-F-023 | Trace material and recursive value from demand and closing inventory back to external sources | Implemented | Results screen, Value trace from served demand or closing stock back to external sources; parts add up to pool value (tested on every pool) |
| CAP-F-024 | Compare parent vs successor datasets or two policy configs at a consistent grain | Implemented | Compare screen for parent vs successor dataset and for two policies, one changed input at a time; test_compare.py |
| CAP-F-025 | Distinguish a valid current result from draft, queued, running, stale, infeasible, interrupted, failed, local, approximate or time-limited | Implemented | One run label everywhere (runs.label): queued, running, succeeded, stale, infeasible, interrupted, failed, evidence missing; test_jobs.py |
| CAP-F-026 | Produce a decision summary linking versions, changes, plan, validation, trade-offs, recommendation, authority and limitations | Implemented | Decision summary screen and Markdown download: versions, changes, plan, validation, trade-off, recommendation with the reasons for it, authority, limitations |
| CAP-F-027 | All six supplied packages import and validate through the same capability | Implemented | All six supplied packages (BASE, SCN-01..05) imported, validated and published through the same import |
| CAP-F-028 | Reproduce BASE through the submitted recursive-value route without using the reference as input | Implemented | BASE reproduced through the recursive-value route; reference read only by the comparison (validation_report.md section 4) |
| CAP-F-029 | Solve and compare selected stress examples as complete planning realities | Partially implemented | SCN-02 and SCN-05 solved and compared with BASE (validation_report.md section 8) **Missing:** SCN-01, SCN-03 and SCN-04 were solved but their evidence files were lost; they must be re-solved (about 15 minutes each) before their results can be quoted. |
| CAP-F-030 | Author, validate, publish, solve and compare at least one materially changed dataset (app-launched solve) | Partially implemented | The authoring journey works end to end in the app (DEMO lineage, app-launched solves on DEMO@v5 and comparison with v4); SUPPLIER-EXIT scenario designed and dry-run checked **Missing:** The DEMO changes are small (MOQ tweaks). The materially changed SUPPLIER-EXIT dataset still has to be published, solved from the app and compared. |
| CAP-F-031 | Apply a policy intervention to an unchanged dataset and distinguish it from a data change | Implemented | RESILIENT@v2 and DUAL-SOURCE-WAIVER@v1 on unchanged BASE; the comparison labels it a policy change, not a data change |

### Formulation

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| CAP-M-001 | Decision method is an explicit algebraic MILP or MINLP formulation | Implemented | capstone/docs/formulation.md: sets, parameters, variables, constraints and objectives in algebra |
| CAP-M-002 | Recursive-value route reproduces the BASE service and objective-quality controls; reference not used as input | Implemented | BASE: service 100 % (reference 100 %), cost 4,416,877.52 EUR, 1.1 % below the reference and under the ceiling: pass |
| CAP-M-003 | Represents bounded recursive weighted-average quantity/value pools and exactly-once cost treatment | Implemented | Recursive weighted-average pools and exactly-once costs in the model; 105 of 105 fixture control totals match |
| CAP-M-004 | Lexicographic objective: weighted shortage; served + closing value + non-capitalised cost; surplus/activation tie-break | Implemented | Three locked steps: weighted shortage, then total plan cost, then tie-break (formulation.md, process_flow.md, run screen) |
| CAP-M-005 | All material variables and nonlinear/integer relationships have finite justified bounds | Implemented | Finite bounds on every variable and on the nonlinear terms, with reasons (formulation.md) |
| CAP-M-006 | Honest classification of formulation and method; report incumbent, bound, gap and limitations | Implemented | Declared HEURISTIC; incumbent, bound and gap for every step of every pass (solver_stages.json) shown on the run and decision screens; method_report.md |
| CAP-M-007 | Exact/relaxed/approximate/heuristic workflows allowed when departures are identified and independently validated | Implemented | method_report.md names each departure from an exact MINLP; every plan is checked by the independent validator |

### Data handling

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| CAP-D-001 | Preserve supplied CSVs unchanged; record package identity, schema version and hash | Implemented | Supplied CSVs stored unchanged with package ID, schema version and SHA-256 (raw schema); CHECKSUMS verified |
| CAP-D-002 | Persistent master-data storage; sources, drafts, history, publication and run lineage survive restart | Partially implemented | PostgreSQL storage; app restart check: every table identical (docs/evidence/restart.md) **Missing:** The database-server restart has not been recorded yet (needs administrator rights). |
| CAP-D-003 | Each record has business key, immutable version ID, effective interval, audit times, author, reason, predecessor, source/schema, validation state | Implemented | Each record version has business key, version ID, effective interval, audit time, author, reason, predecessor; test_masters.py |
| CAP-D-004 | effective_from inclusive and effective_to exclusive; missing end is open; audit timestamps in UTC | Implemented | Effective intervals stored as [from, to) ranges, open end allowed; audit times in UTC (migration 001) |
| CAP-D-005 | Separate business-valid time from audit time; no overlapping current intervals; superseded versions kept | Implemented | Business time separate from audit time; PostgreSQL refuses overlapping current versions; superseded versions kept |
| CAP-D-006 | CRUD preserves versions: update by successor and delete by retirement or end-dating | Implemented | Update creates a successor; delete is retire or end-date; nothing is overwritten (masters.py) |
| CAP-D-007 | Successors name their predecessor; stale or conflicting writes are rejected | Implemented | Successors name their predecessor; a write against an out-of-date version is refused |
| CAP-D-008 | Schema, referential, temporal and authority validation enforced server-side | Implemented | Schema, reference, time and authority checks run on the server; test_masters.py, test_governance.py |
| CAP-D-009 | Atomic publish of an immutable complete version with parent, author, time, purpose, validation, resolved versions and content hash | Implemented | Atomic publish with parent, author, time, purpose, validation and resolved versions; test_publish.py |
| CAP-D-010 | Published version can be withdrawn from future selection without rewriting it | Implemented | Withdraw a version without changing it (DEMO@v1..v4); queuing on a withdrawn version is refused |
| CAP-D-011 | Every solve pinned to dataset version, resolved record versions, policy version and method settings | Implemented | Every run pins dataset version, resolved record versions, policy version and method settings, with hashes in run_metadata.json |
| CAP-D-012 | Export enough data and lineage for a clean instance to reproduce the same published version | Implemented | Export and restore on a brand-new PostgreSQL server: same content hash, 5,564 of 5,564 records (docs/evidence/export_restore.md) |
| CAP-D-013 | Explicit active state per Incoterm; contract eligible only when it and its Incoterm are active; retire not erase | Implemented | Active state per Incoterm; a contract is eligible only when it and its Incoterm are active; retire, never erase |
| CAP-D-014 | Cost data is leg-local only; all intermediate and end-to-end values derived inside the formulation | Implemented | Only leg-local costs are read; every intermediate and end-to-end value is built inside the model, and the validator rebuilds them leg by leg |

### Non-functional

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| CAP-N-001 | Runs end to end with interactive UI, persistent data and integrated solving | Implemented | React app over FastAPI and PostgreSQL with a background solve worker; test_app.py |
| CAP-N-002 | Committed changes survive restart; failed writes leave no partial published state | Partially implemented | App restart: all state identical; failed writes leave nothing half-written (refusal tests) **Missing:** Same gap as CAP-D-002: the database-server restart is still to be recorded. |
| CAP-N-003 | Authority enforced on mutation, publish and overrides; no secrets in source, exports or logs | Implemented | Roles checked on every change, publish and exception, refusals logged as DENIED; passwords hashed, no secrets in the repo; test_governance.py |
| CAP-N-004 | WCAG 2.2 AA on core journeys: keyboard, labels, visible focus, no colour-only meaning, clear errors | Partially implemented | axe-core WCAG 2.0/2.1/2.2 A and AA rules on the sign-in page and 15 core screens; keyboard focus and labels (docs/evidence/accessibility.md) **Missing:** Automated checks cover only part of WCAG 2.2 AA. A manual keyboard and screen-reader pass is not recorded. |
| CAP-N-005 | Non-solver interactions respond within 2 seconds; long work is non-blocking with progress | Implemented | Non-solver responses timed under 2 s (docs/evidence/response_times.md); solves run in a background worker with progress |
| CAP-N-006 | Invalid, stale, infeasible, interrupted and failed states can't be mistaken for a valid result; recovery without data loss | Implemented | Invalid, stale, infeasible, interrupted and failed runs are labelled and never shown as a plan; resubmit to recover; test_jobs.py |
| CAP-N-007 | Changes, publications, policy changes and runs record actor, time, inputs and outcome; logs share run IDs | Implemented | Actor, time, inputs and outcome stored for every change, publish, policy and run; checks/trace_run.py follows a run back to its changes and log lines |
| CAP-N-008 | Fresh environment can install, initialise, import, test and run with declared commands and locked dependencies | Implemented | checks/clean_install.sh on a fresh environment: PASS, 20 Nov 2026 (docs/evidence/clean_install.md) |
| CAP-N-009 | Backup/export and restore/import reproduce a published version and its lineage | Implemented | Export and restore of a published version and its lineage: PASS (docs/evidence/export_restore.md) |
| CAP-N-010 | Core journeys work in current Chromium desktop at 1280x720 | Implemented | Core journeys checked in Chrome at 1280x720 (docs/evidence/accessibility.md) |

### Validation

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| CAP-V-001 | Determine whether a dataset satisfies schema, key, domain, unit, currency, period, temporal and cross-table integrity | Implemented | Schema, key, domain, period, time-overlap and cross-table checks on every write and publish (validation_report.md section 2) |
| CAP-V-002 | Reproduce the miniature fixture's physical and recursive-value controls within tolerance | Implemented | 105 of 105 fixture control totals within tolerance; test_control_totals.py |
| CAP-V-003 | Independent evidence reconciles physical balance, timing, capacity, approvals, MOQ, storage and service | Implemented | Independent validator (validate_run.py) reconciles balances, timing, capacity, approvals, MOQ, storage and service |
| CAP-V-004 | Reconcile quantity, value and unit cost at every pool; detect zero-pool, common-outflow-cost and dilution failures | Implemented | Quantity, value and unit cost reconciled at every pool; zero-pool, common-outflow-cost and dilution breaks caught (adversarial tests) |
| CAP-V-005 | Every cost classified exactly once, markup eligibility respected, no precomputed intermediate costs | Implemented | One ledger row per cost, capitalisation checked against the cost policy, value conservation (validation_report.md section 3) |
| CAP-V-006 | Dataset, policy, method and run lineage complete enough to reproduce every claimed result | Implemented | Run lineage with hashes, trace_run.py, export/restore with the same hash (validation_report.md section 5) |
| CAP-V-007 | Reports, exports and app views agree at a consistent grain with evidence-supported solver-status language | Implemented | 188 of 188 consistency checks across database, API, exports and write-ups (docs/evidence/consistency.md) |
| CAP-V-008 | At least one deliberately invalid or adversarial case fails safely | Implemented | 8 adversarial validator tests plus refusal tests, each break caught (validation_report.md section 6) |

## How to check a claim

- Tests: `pytest` (142 tests).
- Evidence files: [capstone/docs/evidence/](evidence/), and the summary in [validation_report.md](validation_report.md).
- Method and solver results: [formulation.md](formulation.md) and [method_report.md](method_report.md).
- In the app: the screen named in the Evidence column. Install and start-up steps are in [capstone/README.md](../README.md).
