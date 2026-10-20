"""Where the supplied data lives, relative to the repository root.

Every script imports its paths from here, so moving a file never breaks them.
"""
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

FIXTURE_INPUTS = REPO_ROOT / "data" / "miniature_fixture" / "inputs"
FIXTURE_CONTROL_TOTALS = (REPO_ROOT / "data" / "miniature_fixture"
                          / "expected_reconciliation" / "fixture_control_totals.csv")
DATASETS = REPO_ROOT / "data" / "datasets"

# The pack's written guides (DATA_DICTIONARY.md, COST_POLICY.md, ...), moved into briefs/
BRIEFS = REPO_ROOT / "briefs"
