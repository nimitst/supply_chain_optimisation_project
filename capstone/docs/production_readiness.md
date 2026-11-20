# Production readiness: what it would take to run this for Asterion

The product is a capstone prototype. This document says what would be needed to operate it
responsibly, starting from what actually went wrong or showed a gap while building and running it.
It ends with a bounded deployment path, and what planners do when no trustworthy plan is
available.

## 1. What the prototype already does well enough to build on

- **Governed data.** Every change to the 25 master tables is an append-only, dated record with an
  actor and a reason. PostgreSQL itself blocks overlapping versions and edits to history.
  Published versions are immutable, and identified by a content hash that reproduces exactly on a
  new server ([evidence/export_restore.md](evidence/export_restore.md)).
- **Honest results.** A run is never shown as valid when it is stale, failed, infeasible,
  interrupted, unproven on service or missing its evidence. Every plan is re-checked by an
  independent validator (33,455 checks on BASE).
- **Authority.** Eight roles, every allowed and denied action logged, and an exception can't be
  approved by its author.
- **Reproducible install.** A fresh clone, environment and database server to a running app with
  139 passing tests in about a minute ([evidence/clean_install.md](evidence/clean_install.md)).
- **Responsive.** Every screen call answers in under 0.15 s on the full BASE data
  ([evidence/response_times.md](evidence/response_times.md)). Solves run in the background.

## 2. What was observed, and what operation would need

| # | Observed in the prototype | Consideration | What a responsible deployment needs |
|---|---|---|---|
| 1 | Two solves were marked INTERRUPTED when the worker process stopped (5 Nov, 23 Oct). The 10-minute heartbeat timeout caught both, and they had to be resubmitted by hand. | Failure recovery | Run the worker as a supervised service that restarts on crash. Optionally resubmit an interrupted run once, automatically, with the original pins. Alert the requester. |
| 2 | One solve under CPU contention took 66 min instead of about 13, and its cost came out 54 EUR different. Halving the time limits raised BASE's cost by about 1 %. | Scale and solver capacity | A dedicated solve machine, sized so solves don't compete, with one worker per core group. Fix the method settings per decision type, so runs being compared are like for like. Record the machine on every run (done). |
| 3 | Six runs from 20 Oct lost their evidence folders (the folders are local and not backed up) and still looked like valid results until the label was fixed on 20 Nov. | Backup, retention, audit | Keep run evidence in durable storage (object store or a backed-up volume) with a retention period that matches decision records. The database row and its evidence must be backed up together. The EVIDENCE MISSING label stays as the safety net. |
| 4 | Restoring an export onto a clean server worked, but exporting again from it failed, because it looked for the original package store. Fixed on 20 Nov. | Backup and restore | Schedule `pg_dump` backups of the database. Run the export/restore check regularly, as a restore drill, not only once. |
| 5 | Installing needs one superuser step (`CREATE EXTENSION btree_gist`) that the app's role can't do. | Release and change control | A database provisioning script owned by the platform team. The app role keeps no superuser or create-database rights (as now). |
| 6 | Policy exceptions name their approver, but the approver never signs in to approve. The F-017 demo uses a stand-in, `approver:procurement-lead`. | Identity and authority | Single sign-on against Asterion's directory, and roles mapped from directory groups. An exception should be approved by its approver signing in, not by name. |
| 7 | Sessions use a random secret if none is configured, so everyone is signed out when the app restarts. Cookies are not HTTPS-only. | Secrets and security | Secrets in a secret manager, not `.env`. HTTPS only, with `https_only` cookies. A periodic dependency and vulnerability scan (versions are pinned, which helps). |
| 8 | On a dataset the product wasn't built around (ATLAS-2027), stage 1 stopped on its time limit, so the unmet demand is not proven minimal. The run says so. | Solver operations | Longer stage-1 limits for decision runs, and a rule that a run with unproven service can't be the recommended plan without sign-off. |
| 9 | A queued run failed when its dataset version was withdrawn before it started. The run was refused and explained correctly. | Concurrent editing | Already safe: stale or conflicting writes are refused, and pinned versions can't change. Needed: notify people who queued runs on a version that gets withdrawn. |
| 10 | Policy RESILIENT@v1 on BASE was infeasible: SOFT safety stock enforced from P01 is impossible with BASE's lead times. The solver said so. | Operational fallback | An infeasible or failed run never replaces the current plan (as now). Planners need a documented fallback (section 4). |
| 11 | One worker solves one run at a time, about 13–16 minutes each. Two scenarios take half an hour. | Scale | Two to four workers for scenario days. The queue and claim already use row locks, so several workers can share the queue. Add a test that proves it. |
| 12 | Source data comes from the supplied CSV packages only. | Source integration and data quality | Scheduled loads from Asterion's ERP and procurement systems into the same draft → validate → publish path, so imported data gets the same checks as edits. Reject a load whose file hashes or schema don't match, as the raw importer does now. |

## 3. Observability today and needed

- **Today:** every worker log line carries its run ID; every run keeps its state history,
  heartbeat and progress; `checks/trace_run.py` follows one run back to the data changes, people
  and log lines that produced it.
- **Needed:** central log collection; alerts on interrupted, failed and infeasible runs, on solves
  slower than twice their usual time, and on validation failures; a dashboard of queue length and
  solve times.

## 4. When there is no trustworthy plan

The product never shows an invalid result as a plan. Operating it needs the human side of that rule:

1. **Keep the last good plan.** The most recent CURRENT, validated run for the same dataset and
   policy stays the plan of record until a better one passes validation.
2. **If that plan is STALE** because the data changed: re-solve with the method settings that
   produced it. If the new solve fails or is infeasible, planners use the stale plan for no more
   than one planning week, and flag it in the planning meeting.
3. **If no plan exists at all** (new network, infeasible data): planners fall back to the current
   manual process for that week. The constraint report and the infeasibility message say which rule
   can't be met, for example a HARD safety stock that lead times can't reach, so the data owner can
   fix the cause.
4. **Never** act on a run labelled failed, infeasible, interrupted, or missing its evidence.

## 5. A bounded deployment path

| Phase | Scope | Exit criterion |
|---|---|---|
| 1. Pilot (4–6 weeks) | One planning team, read-only copies of real data loaded weekly, plans used **alongside** the manual plan, not instead of it | Validated plans every week; planners agree with the explanations; no unexplained difference above an agreed threshold |
| 2. Controlled use | Single sign-on, secrets manager, backed-up evidence storage, supervised worker on a dedicated machine, alerts | Restore drill and failover test pass; exceptions approved by signed-in approvers |
| 3. Decision support | Plans of record for the pilot network, with the fallback rules above and a named product owner | Two months of plans of record without a fallback caused by the product |

Each phase keeps the current rule that an unvalidated result is never a plan.

## 6. What is not claimed

The prototype has not been load-tested with many simultaneous users, penetration-tested, or run
against real ERP data. Its solver method is a declared heuristic with no global optimality claim
([method_report.md](method_report.md)).
