# Process flow

How a dataset goes from a supplied package to a planning decision, who does each step,
and where the application refuses bad data. Every refusal is explained to the user and
nothing partial is saved. Every allowed or denied action is written to
`governance.authority_event`.

Status of each step today: **app** = in the web application, **CLI** = command line
only, **planned** = later in the plan (week shown).

```mermaid
flowchart TD
    A["<b>1 · Import</b> the supplied package<br/>IMPORTER · CLI"] --> A1{file hashes match<br/>the manifest?}
    A1 -- no --> AX[rejected<br/>nothing loaded]
    A1 -- yes --> B["<b>2 · Edit</b> records in the draft<br/>DATA_EDITOR, or COMMERCIAL_DATA_OWNER for<br/>contracts, Incoterms, prices, duty, FX · app"]
    B --> B1{allowed role? schema, references<br/>and dates valid? nobody<br/>changed it meanwhile?}
    B1 -- no --> BX[refused with the reason<br/>nothing saved]
    B1 -- yes --> C["<b>3 · Publish</b> the dataset, e.g. BASE@v2<br/>PUBLISHER · app"]
    C --> C1{all 25 masters<br/>valid together?}
    C1 -- no --> CX[nothing published<br/>fix the draft]
    C1 -- yes --> S["<b>5 · Solve</b>: queue a run on the<br/>published dataset + a policy<br/>PLANNER · app"]
    P["<b>4 · Policy</b> configuration, e.g. DEFAULT@v1<br/>POLICY_OWNER · CLI<br/>exceptions approved by a second person"] --> S
    S --> W1["<b>5a · Serve customers</b><br/>find the smallest possible unmet demand,<br/>high-priority customers counted more"]
    W1 -- "kept fixed: never trade<br/>customers for savings" --> W2["<b>5b · Lowest total cost</b><br/>among plans with that unmet demand,<br/>the cheapest (goods value + costs)"]
    W2 -- "kept fixed: cost stays<br/>at that level" --> W3["<b>5c · Choose among equals</b><br/>if several plans are still equally good,<br/>take the one with the least leftover stock<br/>and fewest contracts, shipments and runs"]
    S -- no feasible plan --> SI[INFEASIBLE<br/>with the solver's explanation]
    W3 --> S2{independent validator<br/>agrees?}
    S2 -- no --> SX[FAILED<br/>never shown as a valid plan]
    S2 -- yes --> S3[SUCCEEDED<br/>CURRENT until its dataset<br/>or policy changes]
    S3 --> D["<b>6 · Compare and decide</b><br/>stress scenario vs BASE, then the<br/>decision summary · weeks 5–6"]
    D -. what-if: change the data .-> B

    classDef refused stroke:#cf222e,stroke-width:2px,stroke-dasharray:4 3
    class AX,BX,CX,SI,SX refused
```

**Why the solve has three steps in this order (5a → 5b → 5c).** The task sets the
priority (CAP-M-004): customers first, then money, then tidiness.

- **5a first** because a missed delivery matters more than any cost saving. Once the
  smallest unmet demand is found it is kept fixed, so 5b can never buy a cheaper plan
  by letting customers go short.
- **5b** then looks only at plans that serve customers that well, and picks the one with
  the lowest total cost.
- **5c, the "tie-break"**, is needed because many plans often have the same unmet demand
  *and* the same cost. A tie-break is just the rule for choosing between them: prefer
  the plan that leaves the least stock sitting unused at the end of week 12 and opens
  the fewest contracts, shipments and production runs, i.e. the simplest plan to run.
  Cost is held at the 5b level (the policy may allow a small slack, at most 5%; the
  default allows none).

Dashed red boxes are refusals. Withdrawing a published version (PUBLISHER) stops new
solves on it and marks results that used it STALE.

## Lifecycle of a solve run

A run's inputs (dataset version, policy version, method) are fixed when it is queued.
The database only allows the transitions below and keeps every change in
`solve.run_event`.

```mermaid
stateDiagram-v2
    [*] --> QUEUED: planner launches
    QUEUED --> RUNNING: worker claims it
    QUEUED --> CANCELLED: planner cancels
    RUNNING --> SUCCEEDED: plan passed validation
    RUNNING --> FAILED: error, or plan failed validation
    RUNNING --> INFEASIBLE: no plan meets the hard constraints
    RUNNING --> INTERRUPTED: worker stopped sending heartbeats
    SUCCEEDED --> [*]
    FAILED --> [*]
    INFEASIBLE --> [*]
    INTERRUPTED --> [*]
    CANCELLED --> [*]
```

A SUCCEEDED run is shown as **CURRENT**, or as **STALE** once its dataset or policy
version is withdrawn or a newer one is published (`solve.run_status`).
