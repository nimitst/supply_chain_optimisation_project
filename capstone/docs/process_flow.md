# Process flow

How a dataset goes from a supplied package to a planning decision, who does each step,
and where the application refuses bad data. Every refusal is explained to the user and
nothing partial is saved. Every allowed or denied action is written to
`governance.authority_event`.

Status of each step today: **app** = in the web application, **CLI** = command line
only, **planned** = later in the plan (week shown).

```mermaid
flowchart TD
    subgraph IMPORT["1 · Import (IMPORTER, CLI)"]
        A[Supplied package<br/>25 CSV files] --> A1{File hashes match<br/>the manifest?}
        A1 -- no --> AX[Package rejected<br/>nothing loaded]
        A1 -- yes --> A2[Original files kept as source evidence<br/>records become version 1 of each master]
    end

    subgraph EDIT["2 · Edit the draft (DATA_EDITOR or COMMERCIAL_DATA_OWNER, app)"]
        B[Create, revise, end-date<br/>or retire a record] --> B1{Allowed role?<br/>Schema, references and<br/>effective dates valid?<br/>Nobody changed it meanwhile?}
        B1 -- no --> BX[Refused with the reason<br/>nothing saved]
        B1 -- yes --> B2[New record version in the draft<br/>old version kept in history]
        B2 --> B3[Review the change set<br/>against the last published version]
    end

    subgraph PUBLISH["3 · Publish (PUBLISHER, app)"]
        C{Complete dataset valid?<br/>all 25 masters}
        C -- no --> CX[Nothing published<br/>fix the draft]
        C -- yes --> C1[Immutable version, e.g. BASE@v2<br/>with content hash]
        C1 -. later .-> C2[Withdraw: no new solves<br/>existing results marked STALE]
    end

    subgraph POLICY["4 · Policy (POLICY_OWNER, CLI)"]
        P[Policy configuration<br/>shortage weights, resilience lever] --> P1{Exceptions approved by an<br/>EXCEPTION_APPROVER who is<br/>not the author?}
        P1 -- no --> PX[Policy refused]
        P1 -- yes --> P2[Immutable policy version, e.g. DEFAULT@v1]
    end

    subgraph SOLVE["5 · Solve (PLANNER, app; background worker)"]
        S[Choose published dataset<br/>+ policy version] --> S1[Run QUEUED]
        S1 --> S2[Worker solves: shortage first,<br/>then value and cost, then tie-break]
        S2 --> S3[Evidence files written]
        S3 --> S4{Independent validator<br/>recomputes balances and values}
        S4 -- fails --> SX[FAILED<br/>never shown as a valid plan]
        S2 -- no feasible plan --> SI[INFEASIBLE<br/>with the solver's explanation]
        S4 -- passes --> S5[SUCCEEDED<br/>CURRENT until its dataset or policy changes]
    end

    subgraph DECIDE["6 · Compare and decide"]
        D1[Compare runs: stress scenario vs BASE,<br/>or policy vs policy<br/>CLI today, app in week 5]
        D1 --> D2[Decision summary for the procurement manager<br/>planned, week 6]
    end

    A2 --> B
    B3 --> C
    C1 --> S
    P2 --> S
    S5 --> D1
    D2 -. what-if: change the data .-> B
```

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
