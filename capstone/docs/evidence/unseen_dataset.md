# A dataset the product wasn't built around (CAP-F-005)

Package **ATLAS-2027**: the 25 BASE files with a new ID and these edits, which no code knows about
(the script checks that `capstone/` never mentions the ID), and a rebuilt manifest:

| Table | Edit | Rows changed |
|---|---|---:|
| terminal_demand | Birmingham (NODE-0035) demand +12% from P05 | 48 |
| shipping_lanes | sea freight per unit +20% on every sea lane | 74 |
| plants | Birmingham priority weight 1.1 → 1.5 | 1 |

## What happened

| Step | Result | Seconds |
|---|---|---:|
| Tampered copy (one file edited after the manifest) | refused: ATLAS-2027/plants.csv: SHA-256 differs from the manifest | 0.0 |
| Raw import, every file checked against the manifest | loaded 25 files | 0.1 |
| Master records (schema, keys, references) | imported 5564 records | 0.5 |
| Publish (all 25 masters validated together) | ATLAS-2027@v1 | 0.4 |
| Solve with DEFAULT@v1 (step 5a up to 120 s, 5b and 5c 30 s) and validate independently | feasible_time_limited; stage 2 4,427,035.92 EUR; validation passed | 185.8 |

The database work was one transaction, rolled back at the end, so nothing of ATLAS-2027 stays in the
database; the run's files are in `capstone/artifacts/RUN-ATLAS-2027-CHECK/`. The short time limit only
checks the path end to end; it says nothing about plan quality.
