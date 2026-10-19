# CAP-001 work

Everything built for the capstone lives in this folder. The supplied candidate
pack (the `.md` guides, `data/`, `schemas/`, `reference/`) stays untouched in the
repository root.

```
capstone/
├── paths.py            where the supplied data lives (one place to change)
├── model/              the optimisation model
│   ├── fixture_model.py         full fixture: quantities (layer 1) + values (layer 2)
│   ├── fixture_t4_t3.py         first small model: Tier 4 -> Tier 3 lanes only
│   └── check_control_totals.py  compares the model with the 105 published control totals
├── tests/              automated tests (pytest)
├── learning/           practice scripts (MO-book example, table lookup)
└── planning/           4-week plan and requirements checklist (Notion imports)
```

## Running

Run everything from the repository root, with the virtual environment active:

```bash
python -m pytest -v                            # all tests
python -m capstone.model.fixture_model         # solve the fixture and compare with the spreadsheet
python -m capstone.model.check_control_totals  # check all 105 published control totals
python -m capstone.model.fixture_t4_t3         # the small Tier 4 -> Tier 3 model
```

The `python -m` form runs a file as part of the `capstone` package, so its
imports (`from capstone.model... import ...`) work.
