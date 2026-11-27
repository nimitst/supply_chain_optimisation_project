# Validation report

What evidence shows that the plans are physically possible, valued correctly, cost-complete and
reproducible, how the product behaves when something is wrong, and how sensitive the results are.
It covers CAP-V-001 to CAP-V-008 and the benchmark requirements CAP-M-002 and CAP-M-003. The model
is in [formulation.md](formulation.md) and the method in [method_report.md](method_report.md).

## 1. Summary

| Claim | Evidence | Result |
|---|---|---|
| The model reproduces the miniature fixture | `check_control_totals`, `test_all_control_totals_match` | 105 of 105 published control totals match |
| Every BASE plan is physically feasible, correctly valued and cost-complete | independent validator on `RUN-BASE-v1-20261106T120940Z-0e70ee` | 33,455 checks, 0 failures |
| BASE matches the published benchmark | `base_benchmark_reproduction.json` | service 100 %; cost 4,416,877.52 EUR, 1.1 % below the reference and under the ceiling: **pass** |
| It works on data it wasn't built around | ATLAS-2027 ([evidence/unseen_dataset.md](evidence/unseen_dataset.md)) | 0 failures in 33,438 checks |
| Broken evidence is caught | 8 adversarial validator tests (section 6) | each break caught |
| Wrong or unsafe states are never shown as a valid plan | 20+ refusal tests, and four real failures handled (section 7) | safe in every case |
| Every result can be traced and reproduced | run lineage (section 5), export/restore on a new server | same content hash |
| Reports, exports and screens agree | [evidence/consistency.md](evidence/consistency.md) | 188 of 188 checks |

## 2. Data validation (CAP-V-001)

Every write and every publication is checked against the supplied schemas and data dictionary:
schema and type, business keys, domains, periods, effective-date overlaps (enforced by PostgreSQL
itself) and cross-table references. Errors block saving or publishing, are shown on the dataset and
record pages, and nothing is half-written: `test_invalid_selection_publishes_nothing`,
`test_schema_violation_is_rejected`, `test_broken_reference_is_rejected`,
`test_database_rejects_overlapping_current_versions`. A package whose files don't match their
manifest is refused before loading: the ATLAS-2027 check edits one file after the manifest was
built and the import refuses it.

## 3. The independent validator (CAP-V-003, V-004, V-005)

`capstone/validation/validate_run.py` reads **only** the input CSVs and a run's output files and
imports nothing from the model, so a mistake in the model can't hide by being repeated in the check.
It recomputes:

- **Physical** (V-003): each pool's roll-forward; flow totals across files; lead-time timing; whole
  lots and order multiples; MOQ; lane, recipe, shared and source capacity; exclusive recipes;
  storage; HARD safety stock; approval share caps; served ≤ demand and shortage = demand − served.
- **Value** (V-004): receipt value from leg-local facts (goods at the seller pool's unit cost plus
  only the costs the Incoterm gives the buyer); transformation value with markup once; pool value;
  **one unit cost per pool and period = pool value ÷ pool quantity**; every outflow at that unit
  cost; closing and served value.
- **Exactly-once cost** (V-005): one ledger row per component, entity and period; ledger totals
  equal the recomputed totals; each component's capitalisation matches the cost policy; **value
  conservation**: opening book value + capitalised cost = served value + closing value; the cost
  lineage of every served demand adds up to its served value. No precomputed, cumulative or
  end-to-end cost enters valuation: values are rebuilt leg by leg.
- **Stages**: stage 1 and stage 2 recomputed from the files, and the benchmark when the data is BASE.

On the BASE run: 20,592 quantity, 10,627 value and 2,236 unit-cost checks, 0 failures. The largest
residuals were 5.7 × 10⁻¹⁴ units, 9.3 × 10⁻¹⁰ EUR and 1.2 × 10⁻¹¹ EUR per unit, within the
benchmark contract's tolerances. A run that fails validation is recorded as FAILED and never shown as
a plan (`test_failed_validation_is_never_a_valid_result`).

## 4. Fixture and benchmark (CAP-V-002, CAP-M-002, CAP-M-003)

- **Miniature fixture.** `python -m capstone.model.check_control_totals`: all 105 published
  physical and recursive-value control totals match within tolerance. The first small model
  (Tier 4 → Tier 3 lanes only) also matches the hand-built spreadsheet. Tests show it becomes
  infeasible when demand exceeds lane capacity or a share cap is tightened, and that a DDP Incoterm
  removes the buyer-paid costs. Ignoring DDP is caught (`test_ignoring_ddp_is_caught`).
- **BASE benchmark.** Service 100 % (reference 100 %). Stage 2 4,416,877.52 EUR against the
  reference 4,466,380.63 EUR and the ceiling 4,511,044.88 EUR: **pass**, with 94,167 EUR headroom.
  The largest component differences against the reference are freight (−15,327 EUR), fixed
  shipment (−9,097) and duty (−7,964): a different allocation, independently valid. The reference
  solution is never read by the model, only by the comparison.

## 5. Lineage and reproducibility (CAP-V-006)

Every run pins its dataset version, policy version and method settings, and writes their hashes,
the resolved record-version hash, the git commit, the solver version and the input and output file
hashes to `run_metadata.json`. `checks/trace_run.py` follows a run back to the record changes,
who made them and why, the publication, the solve request and the worker's log lines. An exported
version restored on a brand-new PostgreSQL server has the same content hash and the same
record-level hashes ([evidence/export_restore.md](evidence/export_restore.md)). Three BASE runs
on three code versions gave the identical stage 2 (4,416,877.52 EUR).

## 6. Adversarial evidence (CAP-V-008)

Each test breaks one thing on purpose and requires the control to catch it.

**Broken plan evidence, caught by the validator:**

| Test | What is broken | Caught as |
|---|---|---|
| `test_inflated_receipt_value_is_caught` | 25 EUR added to one shipment's receipt value | receipt value mismatch |
| `test_markup_on_freight_is_caught` | markup raised 10 % on one production run | markup mismatch |
| `test_lost_quantity_is_caught` | 10 units dropped from a shipment | quantity / lot failure |
| `test_unit_cost_not_weighted_average_is_caught` | a pool's unit cost moved off its weighted average | unit-cost failure |
| `test_value_in_an_empty_pool_is_caught` | an empty pool given value and a unit cost (**zero pool**) | value / unit-cost failure |
| `test_outflow_at_a_different_unit_cost_is_caught` | one shipment valued 20 % below its pool's unit cost (**common outflow cost**) | unit-cost / value failure |
| `test_artificial_dilution_is_caught` | 50 phantom units added to a pool, its unit cost lowered to match (**artificial dilution**) | quantity / unit-cost failure |
| `test_ignoring_ddp_is_caught` | buyer-paid costs kept under DDP | control-total mismatch |

**Unsafe data, authority and state changes, refused:** editing history, overlapping versions,
stale writes, broken references, retiring a referenced record or Incoterm, changing a published
version or policy, edits and exceptions without authority (each logged as DENIED), an exception
whose original value no longer matches the data, queuing on a withdrawn version, illegal run state
changes in the database, and comparing a run whose evidence is missing.

## 7. Failure handling observed in the product

These happened during the project, not only in tests:

| Run | What happened | How the product handled it |
|---|---|---|
| `RUN-BASE-v1-20261105T110653Z-5e9e4d` | RESILIENT@v1 on BASE: SOFT safety stock from P01 is unreachable with BASE's lead times | INFEASIBLE, with the solver's reason; no plan shown |
| `RUN-DEMO-v2-20261023T102817Z-d77331` | its dataset version was withdrawn after it was queued | FAILED with the reason; nothing solved on withdrawn data |
| two runs on 23 Oct and 5 Nov | the worker stopped mid-solve | marked INTERRUPTED after 10 minutes without a heartbeat; resubmitted |
| six SCN runs from 20 Oct | their evidence folders were deleted | found by the consistency check on 20 Nov; now labelled **Evidence files missing** |

## 8. Sensitivities

All with service at 100 % unless stated. Each comparison changes one input only.

| Change | Stage 2 (EUR) | Change | Kind |
|---|---:|---:|---|
| BASE@v1, DEFAULT@v1 | 4,416,877.52 | | baseline |
| SCN-02 Asia-Europe logistics delay | 4,449,937.13 | +33,059.61 (+0.75 %), mostly freight (+26,839) | data effect |
| SCN-05 combined supply, logistics and demand pressure | 4,495,626.55 | +78,749.03 (+1.78 %) | data effect |
| RESILIENT@v2 (SOFT buffer at the Dortmund plant) | 4,426,686.64 | +9,809.12 (+0.22 %) | policy effect |
| Stage 2 and 3 time limits halved (60 s), one pass | 4,460,609.94 | +43,732 (+0.99 %) | method sensitivity |
| SUPPLIER-EXIT@v3: Highland Site 21 stops supplying Feedback Sensor Assembly to Clearwater Site 34 after P04 (authored in the product, F-030) | 4,415,452.75 | -1,424.77 (-0.03 %): the 435 units BASE ships in P05 are shipped in P04 instead; no unmet demand | data effect (within the method's sensitivity) |
| ATLAS-2027 (Birmingham demand +12 %, sea freight +20 %) | 4,427,035.92 | not comparable: short solve, unmet demand 179.8 weighted units, not proven minimal | unseen data |

So the network absorbs both stress scenarios without losing service, at up to 1.8 % more cost. The
method's own time-limit sensitivity is about 1 %, which is as large as some scenario effects. Read
cost differences under about 1 % with that in mind, and compare runs solved under the same settings.

**Gap:** SCN-01 (polymer-resin source constraint), SCN-03 (Tier-1 site outage) and SCN-04
(correlated central-European constraints) were solved on 20 Oct, but their evidence was lost, so
their results can't be quoted. They need re-solving (about 15 minutes each).

## 9. What this validation does not show

- That the plan is the cheapest possible: the method is a declared heuristic (see method report).
- Behaviour on Asterion's real data or at production scale (see [production_readiness.md](production_readiness.md)).
- Formal accessibility conformance: the automated check covers part of WCAG 2.2 AA, and a manual
  keyboard and screen-reader pass is still to be recorded.
