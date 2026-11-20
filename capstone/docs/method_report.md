# Method report: how the model is solved, and what is claimed

This report covers CAP-M-006 (honest classification, with incumbent, bound, gap and limitations)
and CAP-M-007 (where the method departs from the exact formulation, and how each departure is
checked independently). The model itself is in [formulation.md](formulation.md).

## 1. Classification

| | |
|---|---|
| Formulation | **MINLP**: a mixed-integer quantity model with bilinear recursive-value equations |
| Solution method | **HEURISTIC**: successive linearisation of the goods-value costs, around exact MILP and LP solves |
| Approximation identifier | `SUCCESSIVE_LINEARISATION_OF_GOODS_VALUE_COSTS` |
| Solver | HiGHS 1.15.1 (MIT licence, `highspy` from PyPI), for both the MILP stages and the value LP |
| Optimality claimed | **None globally.** A stage is called optimal only when HiGHS proves it, and only for that stage's model |

Every run writes this classification to `evaluation/run_metadata.json`, and the run page shows it
in words.

## 2. The method, step by step

`capstone/model/network_model.py: run()`

```
estimate unit values ĉ for every pool              (opening book cost, else the same material
                                                     elsewhere, else its source price)
repeat N times (N = 3 by default):
    build the quantity MILP, pricing insurance, duty and markup with ĉ
    Stage 1: minimise weighted shortage            → lock it (solved once, then reused)
    Stage 2: minimise the linear cost proxy        → lock it (relative tolerance λ)
    Stage 3: minimise the tie-break                (warm-started from stage 2's plan)
    polish: fix every integer at its rounded value, re-solve the three stages as an LP
    value LP: with the plan fixed, solve the exact recursive value equations
    exact stage 2 = served value + closing value + activation + holding
    keep this plan if its exact stage 2 is the lowest so far
    update ĉ to the average unit cost each pool actually had
return the kept plan
```

Default settings (`capstone/jobs/runs.py: DEFAULT_METHOD`): 3 passes; stage 1 limit 600 s;
stage 2 and stage 3 limits 120 s each; MIP gap $10^{-4}$. The stage-2 lock $\lambda$ comes from the
policy (DEFAULT $10^{-7}$).

**Why stage 2 can be a MILP.** Section 7.1 of the formulation shows that stage 2 equals total
realised cost plus a constant. Every cost is linear in the plan except three that are charged on a
goods value the plan itself sets: insurance and duty (on the value of goods shipped) and markup (on
the value of inputs consumed). Pricing those three at an estimated unit value $\hat c$ makes the
whole of stage 2 linear. When $\hat c$ equals the plan's true unit costs, the proxy equals the
exact stage 2. The loop moves $\hat c$ towards them.

**Why stage 1 is solved only once.** Neither the stage-1 objective nor any quantity constraint uses
$\hat c$, so the best weighted shortage is the same in every pass. Later passes reuse it; the run
page says so instead of showing 0 seconds.

## 3. What the solver reports, and where

| Evidence | File | Shown on |
|---|---|---|
| Status per stage, time, raw termination condition | `run_metadata.json` (`termination_message`, `raw_termination_condition`) | run page, "How this plan was solved" |
| Incumbent, bound and gap of the last MILP stage | `run_metadata.json` (`incumbent_primal_objective`, `best_bound`, `relative_gap`) | run page |
| **Incumbent, bound and gap of every stage of every pass, plus proxy vs exact stage 2** | `evaluation/solver_stages.json` (runs from 20 Nov 2026) | run page: "proven within x %" under each time-limited stage |
| Which pass was kept | `run_metadata.json` (`selected_start`) | run page |
| Overall label | `status` = `best_found` only if every stage proved optimal, else `feasible_time_limited` | run tag: "valid plan, not proven best" |
| "Shortage not proven minimal" | stage 1 stopped on its limit | run tag and an explicit warning |

`run_metadata.json` follows the supplied schema, which is closed and has room for one
incumbent/bound/gap. The full per-stage table therefore goes in `solver_stages.json`
(`test_solver_stages_report_incumbent_bound_and_gap`).

**What a stage-2 gap means.** It is the gap of the *proxy* MILP: how far the cost found could be
from the cheapest plan **under the current estimates**. It is not a bound on the exact MINLP,
because the proxy is exact only at the true unit costs. No valid lower bound for the exact stage 2
is computed, which is why no global claim is made.

## 4. Evidence from the solved runs

### 4.1 BASE@v1 with DEFAULT@v1 (`RUN-BASE-v1-20261106T120940Z-0e70ee`)

| Stage | Result | Status |
|---|---|---|
| 1. weighted shortage | 0 (all 9,301.8 units of demand served) | optimal (proved in pass 1, reused) |
| 2. total plan cost | 4,416,877.52 EUR (exact, from the value LP) | stopped at 120 s with a feasible plan |
| 3. tie-break | 6,523.34 (6,153.3 units left at P12 + 370 activations); bound 5,168.19; gap 20.8 % | stopped at 120 s with a feasible plan |

Kept pass: 3 of 3. Run time 799 s; peak memory 754 MB; Apple arm64, Python 3.14.7.

The 20.8 % gap is on the **tie-break only**. Service and cost are already locked, so a better
tie-break could only mean less leftover stock or fewer activations at the same cost. It could not
change service or cost by more than the 0.44 EUR stage-2 tolerance.

**Against the published BASE benchmark** (`base_benchmark_reproduction.json`): service rate 1.0
(reference 1.0); stage 2 4,416,877.52 EUR against the reference 4,466,380.63 EUR and the ceiling
4,511,044.88 EUR: **49,503 EUR (1.1 %) below the reference, and a pass.** The reference is used only
for this comparison and never as a model input.

### 4.2 Repeatability and sensitivity to the time limit

| Runs | Stage 2 (EUR) | What it shows |
|---|---:|---|
| BASE@v1, DEFAULT@v1, 22 Oct, 23 Oct, 6 Nov (three runs, three code versions) | 4,416,877.52 each time | deterministic on the same machine and settings |
| BASE files, stage 2 and 3 limits cut to 60 s, one pass (19 Nov experiment) | 4,460,609.94 | **+43,732 EUR (+0.99 %)**: the result depends on the time allowed |
| SCN-02@v1, DEFAULT@v1, 22 Oct vs 23 Oct (second run competed with other solves, 66 min) | 4,449,937.13 vs 4,449,991.51 | 54 EUR apart: under CPU contention the time limit cuts the search at a different point |
| ATLAS-2027 (unseen dataset, 30 s / 120 s limits) | 4,427,035.92 | stage 1 stopped at its limit, so the run is labelled **shortage not proven minimal** |

So a comparison between two runs is reliable when both were solved under the same method
settings, and a difference of under about 1 % on cost should be read with the time-limit
sensitivity in mind. The comparison screen shows both runs' status labels for that reason.

## 5. Departures from the exact formulation (CAP-M-007), and how each is checked

| # | Departure | Why | Independent check |
|---|---|---|---|
| 1 | Insurance, duty and markup priced at estimated unit values in the MILP | makes stage 2 linear (section 2) | Every kept plan is re-valued by the **exact** value LP; the reported stage 2 is the exact one. `validate_run.py` recomputes every value from the input CSVs and the output files alone. |
| 2 | Integers rounded after the MILP, then the continuous part re-solved | HiGHS accepts integers within ~10⁻⁶; rounding without re-solving could leave a pool slightly negative | validator: integrality residual 0; quantity residual 5.7 × 10⁻¹⁴ |
| 3 | Stages stop at a time limit and keep the incumbent | the full MILP doesn't prove optimal within minutes | status `feasible_time_limited` on the run, its tag and every report; never shown as optimal |
| 4 | Stage 1 solved once, reused in later passes | its result can't depend on the estimates | identical lock in every pass; recorded as "reused" |
| 5 | Locks have small tolerances ($\varepsilon_1 = 10^{-8}$; stage 2 $\max(10^{-3}, \lambda\lvert\Phi_2^*\rvert)$) | exact equality locks make the next stage numerically infeasible | tolerances are in the policy and the run record; on BASE the stage-2 slack is 0.44 EUR |
| 6 | If stage 3 fails, the stage-2 plan is kept | a tie-break must never lose a valid plan | status `skipped_kept_stage_2` is recorded |
| 7 | Data-pack interpretations (formulation section 9) | the pack leaves them open | each written in the policy file or code and calibrated against the BASE reference, which is never a model input |

**The independent validator** (`capstone/validation/validate_run.py`) re-implements the rules of
the specification. It reads only the input CSVs and the output files, not the model. On the BASE
run it made 33,455 checks (20,592 quantity, 10,627 value, 2,236 unit cost) with **0 failures**:
largest value residual 9.3 × 10⁻¹⁰ EUR, largest unit-cost residual 1.2 × 10⁻¹¹ EUR/unit. Tests
break the evidence on purpose and require the validator to catch each break:
`test_inflated_receipt_value_is_caught`, `test_markup_on_freight_is_caught`,
`test_lost_quantity_is_caught` and `test_unit_cost_not_weighted_average_is_caught`. The same check
passed on an unseen dataset (ATLAS-2027: 0 failures in 33,438 checks;
[evidence/unseen_dataset.md](evidence/unseen_dataset.md)).

## 6. Limitations

1. **No global optimality.** Stage 2 and stage 3 stop on time limits, and the successive
   linearisation has no convergence guarantee. A cheaper plan may exist.
2. **No valid bound on the exact cost.** Stage 2's gap holds for the proxy under the current
   estimates, not for the MINLP.
3. **Time-limit sensitivity.** Halving the time limits raised BASE's cost by about 1 %, and heavy
   CPU load moved SCN-02's cost by 54 EUR. Compare runs solved under the same settings.
4. **Three passes, fixed.** The loop stops after the configured passes, not on convergence. On BASE
   the last pass was the one kept, so more passes might still save a little.
5. **Stage 1 may be unproven on harder data.** When stage 1 hits its limit the run says
   "shortage not proven minimal" and the cost comparison should be read with that.
6. **Weekly lead times are rounded up** to whole periods, as in the reference. Sub-week timing is
   not modelled.
7. **SOFT safety stock is not enforced by default**, only reported. The RESILIENT policies enforce
   it from a chosen period, as a policy intervention.
8. **The stage-2 bound was not recorded before 20 Nov 2026.** Runs solved before then report only
   the last stage's incumbent, bound and gap. Runs from then on also write `solver_stages.json`.

## 7. Files

- Model and loop: `capstone/model/network_model.py`
- Run pipeline and evidence writer: `capstone/pipeline.py`, `capstone/evidence/writer.py`
- Independent validator: `capstone/validation/validate_run.py`
- Per-run evidence: `capstone/artifacts/<run>/evaluation/` (`run_metadata.json`,
  `solver_stages.json`, `reconciliation_summary.json`, `base_benchmark_reproduction.json`)
