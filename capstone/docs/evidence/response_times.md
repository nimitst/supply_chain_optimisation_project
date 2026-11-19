# Response times (CAP-N-005)

Measured 2026-11-19 10:38 UTC against http://127.0.0.1:8001, 10 calls each, from the same machine, on the full
BASE data. Times are the server's answer to each call a screen makes; solves are not included
because they run in the background and the screen shows their progress.

**Result: every call answered within 2 seconds (slowest single call 0.14 s).**

| Screen call | Median (s) | 95th pct (s) | Max (s) |
|---|---:|---:|---:|
| Datasets | 0.013 | 0.031 | 0.031 |
| One dataset: draft and versions | 0.101 | 0.137 | 0.137 |
| Table search by name | 0.020 | 0.023 | 0.023 |
| Largest table (first 500) | 0.029 | 0.030 | 0.030 |
| Record and history | 0.020 | 0.021 | 0.021 |
| Policies | 0.018 | 0.018 | 0.018 |
| Incoterms | 0.092 | 0.131 | 0.131 |
| One Incoterm with effects | 0.102 | 0.133 | 0.133 |
| Incoterm impact preview | 0.084 | 0.103 | 0.103 |
| Supply graph | 0.018 | 0.020 | 0.020 |
| Solve runs | 0.002 | 0.002 | 0.002 |
| One run | 0.002 | 0.002 | 0.002 |
| Results: plan by week | 0.027 | 0.027 | 0.027 |
| Results: constraints and risk | 0.012 | 0.016 | 0.016 |
| Results: value trace | 0.004 | 0.004 | 0.004 |
| Comparison of two runs | 0.019 | 0.020 | 0.020 |
| Benchmark reproduction | 0.008 | 0.009 | 0.009 |
| Decision summary | 0.027 | 0.028 | 0.028 |
| Glossary | 0.001 | 0.001 | 0.001 |

Rerun: start `checks/serve_rollback.py`, then `python checks/timings.py`.
