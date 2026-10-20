"""Primary keys and foreign keys of the 25 raw masters, read from the pack's DATA_DICTIONARY.md.

The dictionary states them in a fixed format:
    ### `supply_contracts.csv`
    Primary key: `contract_id`
    - `approval_id` → `material_flow_approvals.csv.approval_id`
Reading them from the supplied document keeps one source of truth instead of a
hand-typed copy.
"""
import re
from functools import lru_cache

from capstone.paths import BRIEFS

DICTIONARY = BRIEFS / "DATA_DICTIONARY.md"


@lru_cache
def raw_masters():
    """{master_name: {"key": [columns], "references": [(column, target_master, target_column, nullable)]}}"""
    text = DICTIONARY.read_text().split("## Required-output contracts")[0]
    masters = {}
    for section in re.split(r"^### `", text, flags=re.M)[1:]:
        name = section.split(".csv`", 1)[0]
        key = re.search(r"^Primary key: `([^`]+)`", section, flags=re.M)
        refs = re.findall(r"^- `(\w+)` → `(\w+)\.csv\.(\w+)`( \(nullable\))?", section, flags=re.M)
        masters[name] = {"key": [c.strip() for c in key.group(1).split(",")],
                         "references": [(col, tgt, tcol, bool(null)) for col, tgt, tcol, null in refs]}
    if len(masters) != 25:
        raise RuntimeError(f"Expected 25 masters in {DICTIONARY.name}, found {len(masters)}")
    return masters
