# Consistency of reports, exports and app views (CAP-V-007)

Run on 20 Nov 2026 10:55 UTC with `python checks/consistency.py`.
Result: **PASS**, 197 of 197 checks.

Each run's own evidence files (`run_metadata.json`, `metrics.json`) are the source of truth. The
check compares them with the database row the app lists, the API the screens read (run page, plan
by week, decision summary), every committed comparison export, and the numbers quoted in the
write-ups. Status words are checked against the evidence: a run is labelled TIME-LIMITED exactly
when a stage stopped on its limit, and SHORTAGE NOT PROVEN MINIMAL exactly when stage 1 did.

Not yet covered: the slides, which don't exist yet. Add their numbers to `QUOTES` and re-run
before submission.

| Area | Pass | Fail |
|---|---:|---:|
| run | 33 | 0 |
| status words | 39 | 0 |
| app: run page | 22 | 0 |
| app: plan by week | 55 | 0 |
| decision summary | 22 | 0 |
| comparison export | 6 | 0 |
| write-ups | 20 | 0 |

## Failures

| Area | Subject | Check | Detail |
|---|---|---|---|
| | | none | |

<details><summary>Every check</summary>

| Area | Subject | Check | Result | Detail |
|---|---|---|---|---|
| run | RUN-BASE-v1-20261022T091739Z-5c8612 | stage 2: database = run_metadata = metrics | pass | 4,416,877.52 / 4,416,877.52 / 4,416,877.52 |
| run | RUN-BASE-v1-20261022T091739Z-5c8612 | weighted shortage: database = run_metadata = metrics | pass | 0.000000 / 0.000000 / 0.000000 |
| run | RUN-BASE-v1-20261022T091739Z-5c8612 | solver status: database = run_metadata | pass | feasible_time_limited / feasible_time_limited |
| status words | RUN-BASE-v1-20261022T091739Z-5c8612 | TIME-LIMITED shown exactly when a stage stopped on its limit | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', status feasible_time_limited |
| status words | RUN-BASE-v1-20261022T091739Z-5c8612 | SHORTAGE NOT PROVEN MINIMAL shown exactly when stage 1 is unproven | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', stage 1 optimal |
| status words | RUN-BASE-v1-20261022T091739Z-5c8612 | HEURISTIC shown, as classified | pass | CURRENT / TIME-LIMITED / HEURISTIC |
| app: run page | RUN-BASE-v1-20261022T091739Z-5c8612 | metrics shown = metrics.json | pass |  |
| app: run page | RUN-BASE-v1-20261022T091739Z-5c8612 | stage 2 shown = database | pass |  |
| app: plan by week | RUN-BASE-v1-20261022T091739Z-5c8612 | sum of weekly demand = metrics demand_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-BASE-v1-20261022T091739Z-5c8612 | sum of weekly served = metrics served_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-BASE-v1-20261022T091739Z-5c8612 | sum of weekly short = metrics shortage_quantity | pass | 0.00 vs 0.00 |
| app: plan by week | RUN-BASE-v1-20261022T091739Z-5c8612 | P12 closing stock = metrics | pass | 6,153.34 vs 6,153.34 |
| app: plan by week | RUN-BASE-v1-20261022T091739Z-5c8612 | P12 closing value = metrics | pass | 792,609.50 vs 792,609.50 |
| decision summary | RUN-BASE-v1-20261022T091739Z-5c8612 | quotes stage 2 to the cent | pass | 4,416,877.52 |
| decision summary | RUN-BASE-v1-20261022T091739Z-5c8612 | quotes service rate | pass | 100.00% |
| run | RUN-BASE-v1-20261023T114712Z-73f774 | stage 2: database = run_metadata = metrics | pass | 4,416,877.52 / 4,416,877.52 / 4,416,877.52 |
| run | RUN-BASE-v1-20261023T114712Z-73f774 | weighted shortage: database = run_metadata = metrics | pass | 0.000000 / 0.000000 / 0.000000 |
| run | RUN-BASE-v1-20261023T114712Z-73f774 | solver status: database = run_metadata | pass | feasible_time_limited / feasible_time_limited |
| status words | RUN-BASE-v1-20261023T114712Z-73f774 | TIME-LIMITED shown exactly when a stage stopped on its limit | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', status feasible_time_limited |
| status words | RUN-BASE-v1-20261023T114712Z-73f774 | SHORTAGE NOT PROVEN MINIMAL shown exactly when stage 1 is unproven | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', stage 1 optimal |
| status words | RUN-BASE-v1-20261023T114712Z-73f774 | HEURISTIC shown, as classified | pass | CURRENT / TIME-LIMITED / HEURISTIC |
| app: run page | RUN-BASE-v1-20261023T114712Z-73f774 | metrics shown = metrics.json | pass |  |
| app: run page | RUN-BASE-v1-20261023T114712Z-73f774 | stage 2 shown = database | pass |  |
| app: plan by week | RUN-BASE-v1-20261023T114712Z-73f774 | sum of weekly demand = metrics demand_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-BASE-v1-20261023T114712Z-73f774 | sum of weekly served = metrics served_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-BASE-v1-20261023T114712Z-73f774 | sum of weekly short = metrics shortage_quantity | pass | 0.00 vs 0.00 |
| app: plan by week | RUN-BASE-v1-20261023T114712Z-73f774 | P12 closing stock = metrics | pass | 6,153.34 vs 6,153.34 |
| app: plan by week | RUN-BASE-v1-20261023T114712Z-73f774 | P12 closing value = metrics | pass | 792,609.50 vs 792,609.50 |
| decision summary | RUN-BASE-v1-20261023T114712Z-73f774 | quotes stage 2 to the cent | pass | 4,416,877.52 |
| decision summary | RUN-BASE-v1-20261023T114712Z-73f774 | quotes service rate | pass | 100.00% |
| run | RUN-BASE-v1-20261105T114909Z-10c5e2 | stage 2: database = run_metadata = metrics | pass | 4,426,686.64 / 4,426,686.64 / 4,426,686.64 |
| run | RUN-BASE-v1-20261105T114909Z-10c5e2 | weighted shortage: database = run_metadata = metrics | pass | 0.000000 / 0.000000 / 0.000000 |
| run | RUN-BASE-v1-20261105T114909Z-10c5e2 | solver status: database = run_metadata | pass | feasible_time_limited / feasible_time_limited |
| status words | RUN-BASE-v1-20261105T114909Z-10c5e2 | TIME-LIMITED shown exactly when a stage stopped on its limit | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', status feasible_time_limited |
| status words | RUN-BASE-v1-20261105T114909Z-10c5e2 | SHORTAGE NOT PROVEN MINIMAL shown exactly when stage 1 is unproven | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', stage 1 optimal |
| status words | RUN-BASE-v1-20261105T114909Z-10c5e2 | HEURISTIC shown, as classified | pass | CURRENT / TIME-LIMITED / HEURISTIC |
| app: run page | RUN-BASE-v1-20261105T114909Z-10c5e2 | metrics shown = metrics.json | pass |  |
| app: run page | RUN-BASE-v1-20261105T114909Z-10c5e2 | stage 2 shown = database | pass |  |
| app: plan by week | RUN-BASE-v1-20261105T114909Z-10c5e2 | sum of weekly demand = metrics demand_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-BASE-v1-20261105T114909Z-10c5e2 | sum of weekly served = metrics served_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-BASE-v1-20261105T114909Z-10c5e2 | sum of weekly short = metrics shortage_quantity | pass | 0.00 vs 0.00 |
| app: plan by week | RUN-BASE-v1-20261105T114909Z-10c5e2 | P12 closing stock = metrics | pass | 6,159.56 vs 6,159.56 |
| app: plan by week | RUN-BASE-v1-20261105T114909Z-10c5e2 | P12 closing value = metrics | pass | 820,904.76 vs 820,904.76 |
| decision summary | RUN-BASE-v1-20261105T114909Z-10c5e2 | quotes stage 2 to the cent | pass | 4,426,686.64 |
| decision summary | RUN-BASE-v1-20261105T114909Z-10c5e2 | quotes service rate | pass | 100.00% |
| run | RUN-BASE-v1-20261106T120940Z-0e70ee | stage 2: database = run_metadata = metrics | pass | 4,416,877.52 / 4,416,877.52 / 4,416,877.52 |
| run | RUN-BASE-v1-20261106T120940Z-0e70ee | weighted shortage: database = run_metadata = metrics | pass | 0.000000 / 0.000000 / 0.000000 |
| run | RUN-BASE-v1-20261106T120940Z-0e70ee | solver status: database = run_metadata | pass | feasible_time_limited / feasible_time_limited |
| status words | RUN-BASE-v1-20261106T120940Z-0e70ee | TIME-LIMITED shown exactly when a stage stopped on its limit | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', status feasible_time_limited |
| status words | RUN-BASE-v1-20261106T120940Z-0e70ee | SHORTAGE NOT PROVEN MINIMAL shown exactly when stage 1 is unproven | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', stage 1 optimal |
| status words | RUN-BASE-v1-20261106T120940Z-0e70ee | HEURISTIC shown, as classified | pass | CURRENT / TIME-LIMITED / HEURISTIC |
| app: run page | RUN-BASE-v1-20261106T120940Z-0e70ee | metrics shown = metrics.json | pass |  |
| app: run page | RUN-BASE-v1-20261106T120940Z-0e70ee | stage 2 shown = database | pass |  |
| app: plan by week | RUN-BASE-v1-20261106T120940Z-0e70ee | sum of weekly demand = metrics demand_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-BASE-v1-20261106T120940Z-0e70ee | sum of weekly served = metrics served_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-BASE-v1-20261106T120940Z-0e70ee | sum of weekly short = metrics shortage_quantity | pass | 0.00 vs 0.00 |
| app: plan by week | RUN-BASE-v1-20261106T120940Z-0e70ee | P12 closing stock = metrics | pass | 6,153.34 vs 6,153.34 |
| app: plan by week | RUN-BASE-v1-20261106T120940Z-0e70ee | P12 closing value = metrics | pass | 792,609.50 vs 792,609.50 |
| decision summary | RUN-BASE-v1-20261106T120940Z-0e70ee | quotes stage 2 to the cent | pass | 4,416,877.52 |
| decision summary | RUN-BASE-v1-20261106T120940Z-0e70ee | quotes service rate | pass | 100.00% |
| run | RUN-DEMO-v4-20261028T144352Z-d25eb7 | stage 2: database = run_metadata = metrics | pass | 4,463,911.16 / 4,463,911.16 / 4,463,911.16 |
| run | RUN-DEMO-v4-20261028T144352Z-d25eb7 | weighted shortage: database = run_metadata = metrics | pass | 0.000000 / 0.000000 / 0.000000 |
| run | RUN-DEMO-v4-20261028T144352Z-d25eb7 | solver status: database = run_metadata | pass | feasible_time_limited / feasible_time_limited |
| status words | RUN-DEMO-v4-20261028T144352Z-d25eb7 | TIME-LIMITED shown exactly when a stage stopped on its limit | pass | label 'STALE / TIME-LIMITED / HEURISTIC', status feasible_time_limited |
| status words | RUN-DEMO-v4-20261028T144352Z-d25eb7 | SHORTAGE NOT PROVEN MINIMAL shown exactly when stage 1 is unproven | pass | label 'STALE / TIME-LIMITED / HEURISTIC', stage 1 optimal |
| status words | RUN-DEMO-v4-20261028T144352Z-d25eb7 | HEURISTIC shown, as classified | pass | STALE / TIME-LIMITED / HEURISTIC |
| app: run page | RUN-DEMO-v4-20261028T144352Z-d25eb7 | metrics shown = metrics.json | pass |  |
| app: run page | RUN-DEMO-v4-20261028T144352Z-d25eb7 | stage 2 shown = database | pass |  |
| app: plan by week | RUN-DEMO-v4-20261028T144352Z-d25eb7 | sum of weekly demand = metrics demand_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-DEMO-v4-20261028T144352Z-d25eb7 | sum of weekly served = metrics served_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-DEMO-v4-20261028T144352Z-d25eb7 | sum of weekly short = metrics shortage_quantity | pass | 0.00 vs 0.00 |
| app: plan by week | RUN-DEMO-v4-20261028T144352Z-d25eb7 | P12 closing stock = metrics | pass | 5,678.64 vs 5,678.64 |
| app: plan by week | RUN-DEMO-v4-20261028T144352Z-d25eb7 | P12 closing value = metrics | pass | 725,105.38 vs 725,105.38 |
| decision summary | RUN-DEMO-v4-20261028T144352Z-d25eb7 | quotes stage 2 to the cent | pass | 4,463,911.16 |
| decision summary | RUN-DEMO-v4-20261028T144352Z-d25eb7 | quotes service rate | pass | 100.00% |
| run | RUN-DEMO-v5-20261029T151425Z-f99e9e | stage 2: database = run_metadata = metrics | pass | 4,415,998.34 / 4,415,998.34 / 4,415,998.34 |
| run | RUN-DEMO-v5-20261029T151425Z-f99e9e | weighted shortage: database = run_metadata = metrics | pass | 0.000000 / 0.000000 / 0.000000 |
| run | RUN-DEMO-v5-20261029T151425Z-f99e9e | solver status: database = run_metadata | pass | feasible_time_limited / feasible_time_limited |
| status words | RUN-DEMO-v5-20261029T151425Z-f99e9e | TIME-LIMITED shown exactly when a stage stopped on its limit | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', status feasible_time_limited |
| status words | RUN-DEMO-v5-20261029T151425Z-f99e9e | SHORTAGE NOT PROVEN MINIMAL shown exactly when stage 1 is unproven | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', stage 1 optimal |
| status words | RUN-DEMO-v5-20261029T151425Z-f99e9e | HEURISTIC shown, as classified | pass | CURRENT / TIME-LIMITED / HEURISTIC |
| app: run page | RUN-DEMO-v5-20261029T151425Z-f99e9e | metrics shown = metrics.json | pass |  |
| app: run page | RUN-DEMO-v5-20261029T151425Z-f99e9e | stage 2 shown = database | pass |  |
| app: plan by week | RUN-DEMO-v5-20261029T151425Z-f99e9e | sum of weekly demand = metrics demand_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-DEMO-v5-20261029T151425Z-f99e9e | sum of weekly served = metrics served_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-DEMO-v5-20261029T151425Z-f99e9e | sum of weekly short = metrics shortage_quantity | pass | 0.00 vs 0.00 |
| app: plan by week | RUN-DEMO-v5-20261029T151425Z-f99e9e | P12 closing stock = metrics | pass | 6,153.34 vs 6,153.34 |
| app: plan by week | RUN-DEMO-v5-20261029T151425Z-f99e9e | P12 closing value = metrics | pass | 787,984.68 vs 787,984.68 |
| decision summary | RUN-DEMO-v5-20261029T151425Z-f99e9e | quotes stage 2 to the cent | pass | 4,415,998.34 |
| decision summary | RUN-DEMO-v5-20261029T151425Z-f99e9e | quotes service rate | pass | 100.00% |
| run | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | stage 2: database = run_metadata = metrics | pass | 4,415,998.34 / 4,415,998.34 / 4,415,998.34 |
| run | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | weighted shortage: database = run_metadata = metrics | pass | 0.000000 / 0.000000 / 0.000000 |
| run | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | solver status: database = run_metadata | pass | feasible_time_limited / feasible_time_limited |
| status words | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | TIME-LIMITED shown exactly when a stage stopped on its limit | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', status feasible_time_limited |
| status words | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | SHORTAGE NOT PROVEN MINIMAL shown exactly when stage 1 is unproven | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', stage 1 optimal |
| status words | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | HEURISTIC shown, as classified | pass | CURRENT / TIME-LIMITED / HEURISTIC |
| app: run page | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | metrics shown = metrics.json | pass |  |
| app: run page | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | stage 2 shown = database | pass |  |
| app: plan by week | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | sum of weekly demand = metrics demand_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | sum of weekly served = metrics served_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | sum of weekly short = metrics shortage_quantity | pass | 0.00 vs 0.00 |
| app: plan by week | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | P12 closing stock = metrics | pass | 6,153.34 vs 6,153.34 |
| app: plan by week | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | P12 closing value = metrics | pass | 787,984.68 vs 787,984.68 |
| decision summary | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | quotes stage 2 to the cent | pass | 4,415,998.34 |
| decision summary | RUN-DEMO-v5-20261106T105926Z-4ab5c0 | quotes service rate | pass | 100.00% |
| run | RUN-DEMO-v5-20261106T123707Z-0591fa | stage 2: database = run_metadata = metrics | pass | 4,415,998.34 / 4,415,998.34 / 4,415,998.34 |
| run | RUN-DEMO-v5-20261106T123707Z-0591fa | weighted shortage: database = run_metadata = metrics | pass | 0.000000 / 0.000000 / 0.000000 |
| run | RUN-DEMO-v5-20261106T123707Z-0591fa | solver status: database = run_metadata | pass | feasible_time_limited / feasible_time_limited |
| status words | RUN-DEMO-v5-20261106T123707Z-0591fa | TIME-LIMITED shown exactly when a stage stopped on its limit | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', status feasible_time_limited |
| status words | RUN-DEMO-v5-20261106T123707Z-0591fa | SHORTAGE NOT PROVEN MINIMAL shown exactly when stage 1 is unproven | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', stage 1 optimal |
| status words | RUN-DEMO-v5-20261106T123707Z-0591fa | HEURISTIC shown, as classified | pass | CURRENT / TIME-LIMITED / HEURISTIC |
| app: run page | RUN-DEMO-v5-20261106T123707Z-0591fa | metrics shown = metrics.json | pass |  |
| app: run page | RUN-DEMO-v5-20261106T123707Z-0591fa | stage 2 shown = database | pass |  |
| app: plan by week | RUN-DEMO-v5-20261106T123707Z-0591fa | sum of weekly demand = metrics demand_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-DEMO-v5-20261106T123707Z-0591fa | sum of weekly served = metrics served_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-DEMO-v5-20261106T123707Z-0591fa | sum of weekly short = metrics shortage_quantity | pass | 0.00 vs 0.00 |
| app: plan by week | RUN-DEMO-v5-20261106T123707Z-0591fa | P12 closing stock = metrics | pass | 6,153.34 vs 6,153.34 |
| app: plan by week | RUN-DEMO-v5-20261106T123707Z-0591fa | P12 closing value = metrics | pass | 787,984.68 vs 787,984.68 |
| decision summary | RUN-DEMO-v5-20261106T123707Z-0591fa | quotes stage 2 to the cent | pass | 4,415,998.34 |
| decision summary | RUN-DEMO-v5-20261106T123707Z-0591fa | quotes service rate | pass | 100.00% |
| status words | RUN-SCN-01-v1-20261020T123925Z-69887f | evidence files gone, and the label says EVIDENCE MISSING | pass | label 'CURRENT / EVIDENCE MISSING / TIME-LIMITED / HEURISTIC' |
| status words | RUN-SCN-02-v1-20261020T123925Z-5e6360 | evidence files gone, and the label says EVIDENCE MISSING | pass | label 'CURRENT / EVIDENCE MISSING / TIME-LIMITED / HEURISTIC' |
| status words | RUN-SCN-02-v1-20261020T143924Z-7505df | evidence files gone, and the label says EVIDENCE MISSING | pass | label 'CURRENT / EVIDENCE MISSING / TIME-LIMITED / HEURISTIC' |
| run | RUN-SCN-02-v1-20261022T091739Z-982151 | stage 2: database = run_metadata = metrics | pass | 4,449,937.13 / 4,449,937.13 / 4,449,937.13 |
| run | RUN-SCN-02-v1-20261022T091739Z-982151 | weighted shortage: database = run_metadata = metrics | pass | 0.000000 / 0.000000 / 0.000000 |
| run | RUN-SCN-02-v1-20261022T091739Z-982151 | solver status: database = run_metadata | pass | feasible_time_limited / feasible_time_limited |
| status words | RUN-SCN-02-v1-20261022T091739Z-982151 | TIME-LIMITED shown exactly when a stage stopped on its limit | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', status feasible_time_limited |
| status words | RUN-SCN-02-v1-20261022T091739Z-982151 | SHORTAGE NOT PROVEN MINIMAL shown exactly when stage 1 is unproven | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', stage 1 optimal |
| status words | RUN-SCN-02-v1-20261022T091739Z-982151 | HEURISTIC shown, as classified | pass | CURRENT / TIME-LIMITED / HEURISTIC |
| app: run page | RUN-SCN-02-v1-20261022T091739Z-982151 | metrics shown = metrics.json | pass |  |
| app: run page | RUN-SCN-02-v1-20261022T091739Z-982151 | stage 2 shown = database | pass |  |
| app: plan by week | RUN-SCN-02-v1-20261022T091739Z-982151 | sum of weekly demand = metrics demand_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-SCN-02-v1-20261022T091739Z-982151 | sum of weekly served = metrics served_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-SCN-02-v1-20261022T091739Z-982151 | sum of weekly short = metrics shortage_quantity | pass | 0.00 vs 0.00 |
| app: plan by week | RUN-SCN-02-v1-20261022T091739Z-982151 | P12 closing stock = metrics | pass | 6,160.97 vs 6,160.97 |
| app: plan by week | RUN-SCN-02-v1-20261022T091739Z-982151 | P12 closing value = metrics | pass | 787,684.75 vs 787,684.75 |
| decision summary | RUN-SCN-02-v1-20261022T091739Z-982151 | quotes stage 2 to the cent | pass | 4,449,937.13 |
| decision summary | RUN-SCN-02-v1-20261022T091739Z-982151 | quotes service rate | pass | 100.00% |
| run | RUN-SCN-02-v1-20261023T114712Z-836de6 | stage 2: database = run_metadata = metrics | pass | 4,449,991.51 / 4,449,991.51 / 4,449,991.51 |
| run | RUN-SCN-02-v1-20261023T114712Z-836de6 | weighted shortage: database = run_metadata = metrics | pass | 0.000000 / 0.000000 / 0.000000 |
| run | RUN-SCN-02-v1-20261023T114712Z-836de6 | solver status: database = run_metadata | pass | feasible_time_limited / feasible_time_limited |
| status words | RUN-SCN-02-v1-20261023T114712Z-836de6 | TIME-LIMITED shown exactly when a stage stopped on its limit | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', status feasible_time_limited |
| status words | RUN-SCN-02-v1-20261023T114712Z-836de6 | SHORTAGE NOT PROVEN MINIMAL shown exactly when stage 1 is unproven | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', stage 1 optimal |
| status words | RUN-SCN-02-v1-20261023T114712Z-836de6 | HEURISTIC shown, as classified | pass | CURRENT / TIME-LIMITED / HEURISTIC |
| app: run page | RUN-SCN-02-v1-20261023T114712Z-836de6 | metrics shown = metrics.json | pass |  |
| app: run page | RUN-SCN-02-v1-20261023T114712Z-836de6 | stage 2 shown = database | pass |  |
| app: plan by week | RUN-SCN-02-v1-20261023T114712Z-836de6 | sum of weekly demand = metrics demand_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-SCN-02-v1-20261023T114712Z-836de6 | sum of weekly served = metrics served_quantity | pass | 9,301.80 vs 9,301.80 |
| app: plan by week | RUN-SCN-02-v1-20261023T114712Z-836de6 | sum of weekly short = metrics shortage_quantity | pass | 0.00 vs 0.00 |
| app: plan by week | RUN-SCN-02-v1-20261023T114712Z-836de6 | P12 closing stock = metrics | pass | 6,160.97 vs 6,160.97 |
| app: plan by week | RUN-SCN-02-v1-20261023T114712Z-836de6 | P12 closing value = metrics | pass | 786,692.81 vs 786,692.81 |
| decision summary | RUN-SCN-02-v1-20261023T114712Z-836de6 | quotes stage 2 to the cent | pass | 4,449,991.51 |
| decision summary | RUN-SCN-02-v1-20261023T114712Z-836de6 | quotes service rate | pass | 100.00% |
| status words | RUN-SCN-03-v1-20261020T123925Z-bfb2c3 | evidence files gone, and the label says EVIDENCE MISSING | pass | label 'CURRENT / EVIDENCE MISSING / TIME-LIMITED / HEURISTIC' |
| status words | RUN-SCN-04-v1-20261020T123925Z-86def4 | evidence files gone, and the label says EVIDENCE MISSING | pass | label 'CURRENT / EVIDENCE MISSING / TIME-LIMITED / HEURISTIC' |
| status words | RUN-SCN-05-v1-20261020T123925Z-5b2c5d | evidence files gone, and the label says EVIDENCE MISSING | pass | label 'CURRENT / EVIDENCE MISSING / TIME-LIMITED / HEURISTIC' |
| run | RUN-SCN-05-v1-20261022T091740Z-a28a67 | stage 2: database = run_metadata = metrics | pass | 4,495,626.55 / 4,495,626.55 / 4,495,626.55 |
| run | RUN-SCN-05-v1-20261022T091740Z-a28a67 | weighted shortage: database = run_metadata = metrics | pass | 0.000000 / 0.000000 / 0.000000 |
| run | RUN-SCN-05-v1-20261022T091740Z-a28a67 | solver status: database = run_metadata | pass | feasible_time_limited / feasible_time_limited |
| status words | RUN-SCN-05-v1-20261022T091740Z-a28a67 | TIME-LIMITED shown exactly when a stage stopped on its limit | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', status feasible_time_limited |
| status words | RUN-SCN-05-v1-20261022T091740Z-a28a67 | SHORTAGE NOT PROVEN MINIMAL shown exactly when stage 1 is unproven | pass | label 'CURRENT / TIME-LIMITED / HEURISTIC', stage 1 optimal |
| status words | RUN-SCN-05-v1-20261022T091740Z-a28a67 | HEURISTIC shown, as classified | pass | CURRENT / TIME-LIMITED / HEURISTIC |
| app: run page | RUN-SCN-05-v1-20261022T091740Z-a28a67 | metrics shown = metrics.json | pass |  |
| app: run page | RUN-SCN-05-v1-20261022T091740Z-a28a67 | stage 2 shown = database | pass |  |
| app: plan by week | RUN-SCN-05-v1-20261022T091740Z-a28a67 | sum of weekly demand = metrics demand_quantity | pass | 9,551.29 vs 9,551.29 |
| app: plan by week | RUN-SCN-05-v1-20261022T091740Z-a28a67 | sum of weekly served = metrics served_quantity | pass | 9,551.29 vs 9,551.29 |
| app: plan by week | RUN-SCN-05-v1-20261022T091740Z-a28a67 | sum of weekly short = metrics shortage_quantity | pass | 0.00 vs 0.00 |
| app: plan by week | RUN-SCN-05-v1-20261022T091740Z-a28a67 | P12 closing stock = metrics | pass | 5,957.30 vs 5,957.30 |
| app: plan by week | RUN-SCN-05-v1-20261022T091740Z-a28a67 | P12 closing value = metrics | pass | 764,679.25 vs 764,679.25 |
| decision summary | RUN-SCN-05-v1-20261022T091740Z-a28a67 | quotes stage 2 to the cent | pass | 4,495,626.55 |
| decision summary | RUN-SCN-05-v1-20261022T091740Z-a28a67 | quotes service rate | pass | 100.00% |
| comparison export | CFG-BASE-v1-DEFAULT-v1-vs-RESILIENT-v2 | 31 exported metrics = what the Compare screen shows now | pass |  |
| comparison export | CFG-BASE-v1-DEFAULT-v1-vs-RESILIENT-v2 | summary.md quotes both runs' stage 2 | pass | 4,416,877.52 -> 4,426,686.64 |
| comparison export | CMP-BASE-v1-vs-SCN-02-v1-DEFAULT-v1 | 31 exported metrics = what the Compare screen shows now | pass |  |
| comparison export | CMP-BASE-v1-vs-SCN-02-v1-DEFAULT-v1 | summary.md quotes both runs' stage 2 | pass | 4,416,877.52 -> 4,449,937.13 |
| comparison export | CMP-BASE-v1-vs-SCN-05-v1-DEFAULT-v1 | 31 exported metrics = what the Compare screen shows now | pass |  |
| comparison export | CMP-BASE-v1-vs-SCN-05-v1-DEFAULT-v1 | summary.md quotes both runs' stage 2 | pass | 4,416,877.52 -> 4,495,626.55 |
| write-ups | method_report.md | quotes 4,416,877.52 | pass | RUN-BASE-v1-20261106T120940Z-0e70ee run_metadata stage 2 |
| write-ups | method_report.md | quotes 4,466,380.63 | pass | BASE reference stage 2 (benchmark file) |
| write-ups | method_report.md | quotes 4,511,044.88 | pass | benchmark ceiling |
| write-ups | method_report.md | quotes 6,523.34 | pass | stage 3 tie-break |
| write-ups | method_report.md | quotes 5,168.19 | pass | stage 3 bound |
| write-ups | method_report.md | quotes 20.8 % | pass | stage 3 relative gap |
| write-ups | method_report.md | quotes 33,455 | pass | validator checks (reconciliation_summary) |
| write-ups | method_report.md | quotes 20,592 quantity | pass | quantity checks |
| write-ups | method_report.md | quotes 9,301.8 | pass | BASE demand |
| write-ups | method_report.md | quotes 6,153.3 units | pass | units left at P12 |
| write-ups | method_report.md | quotes 799 s | pass | run time |
| write-ups | validation_report.md | quotes 33,455 checks | pass | validator checks |
| write-ups | validation_report.md | quotes 4,416,877.52 | pass | BASE stage 2 |
| write-ups | validation_report.md | quotes 4,466,380.63 | pass | BASE reference |
| write-ups | validation_report.md | quotes 4,511,044.88 | pass | benchmark ceiling |
| write-ups | validation_report.md | quotes 4,449,937.13 | pass | RUN-SCN-02-v1-20261022T091739Z-982151 |
| write-ups | validation_report.md | quotes 4,495,626.55 | pass | RUN-SCN-05-v1-20261022T091740Z-a28a67 |
| write-ups | validation_report.md | quotes 4,426,686.64 | pass | RUN-BASE-v1-20261105T114909Z-10c5e2 |
| write-ups | validation_report.md | quotes 4,427,035.92 | pass | RUN-ATLAS-2027-CHECK |
| write-ups | validation_report.md | quotes 33,438 checks | pass | ATLAS-2027 validator checks |

</details>
