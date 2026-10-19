"""Compare the fixture model with the published control totals (CAP-V-002).

Reads data/miniature_fixture/expected_reconciliation/fixture_control_totals.csv,
works out the matching value from the solved model for each of its rows, and
checks it within the row's own tolerance. Exits with code 1 if any row fails.
"""
import re
import sys

import pandas as pd
import pyomo.environ as pyo

from capstone.paths import FIXTURE_CONTROL_TOTALS

from capstone.model.fixture_model import (CAPITALISED, NON_CAPITALISED, build_model, build_value_model,
                           cost_ledger, fixed_quantities, load_data, solve, solve_values)

CONTROL_TOTALS = FIXTURE_CONTROL_TOTALS


def run_fixture(d=None):
    """Solve both layers and return everything the checks need.

    Pass in modified data to check that a broken rule is caught.
    """
    d = load_data() if d is None else d
    m = build_model(d)
    if solve(m) != pyo.TerminationCondition.optimal:
        raise RuntimeError("Layer 1 (quantities) did not solve to optimality")
    q = fixed_quantities(d, m)
    v = build_value_model(d, q)
    if solve_values(v) != pyo.TerminationCondition.optimal:
        raise RuntimeError("Layer 2 (values) did not solve to optimality")
    return d, m, q, v


class Results:
    """Looks up model values in the same terms the control totals use."""

    def __init__(self, d, m, q, v):
        self.d, self.m, self.q, self.v = d, m, q, v
        self.ledger = cost_ledger(d, q, v)

    def filled_period(self, node, mat):
        """The period a pool is described at: the first period something flows into it.

        The answer key gives one figure per pool. NODE-0011 holds 10 modules in
        P01-P03 and 45 once its delivery arrives in P04; the key describes P04.
        """
        for t in self.d["periods"]:
            inflow = pyo.value(self.m.arrive[node, mat, t] + self.m.produce[node, mat, t]
                               + self.m.source[node, mat, t])
            if inflow > 1e-9:
                return t
        raise KeyError(f"Nothing ever flows into pool {node} {mat}")

    def pool(self, node, mat, measure):
        t = self.filled_period(node, mat)
        if measure == "quantity":
            return self.q["pool"][node, mat, t]
        if measure == "value":
            return pyo.value(self.v.pool_value[node, mat, t])
        return pyo.value(self.v.unit_cost[node, mat, t])

    def plant_material(self, plant):
        mats = {k for (n, k, _) in self.q["serve"] if n == plant}
        if len(mats) != 1:
            raise KeyError(f"{plant} serves {len(mats)} materials; the description doesn't say which")
        return mats.pop()

    def receipt(self, lane):
        return sum(pyo.value(self.v.receipt_value[l, t]) for (l, t) in self.v.SHIP if l == lane)

    def output(self, recipe, measure):
        value = sum(pyo.value(self.v.output_value[r, t]) for (r, t) in self.v.PROD if r == recipe)
        if measure == "value":
            return value
        qty = sum(self.q["out"][r, t] for (r, t) in self.v.PROD if r == recipe)
        return value / qty

    def served(self, plant, period=None):
        return sum(pyo.value(self.v.unit_cost[n, k, t]) * qty
                   for (n, k, t), qty in self.q["serve"].items()
                   if n == plant and (period is None or t == period))

    def closing(self, node, mat):
        return pyo.value(self.v.closing_value[node, mat, self.d["periods"][-1]])

    def served_total(self):
        return pyo.value(self.v.served_value)

    def closing_total(self):
        return pyo.value(self.v.terminal_closing_value)

    def non_capitalised(self):
        return sum(self.ledger[c] for c in NON_CAPITALISED)

    def capitalised(self):
        return sum(self.ledger[c] for c in CAPITALISED)


# Each pattern turns one wording in the answer key into a lookup on the results.
# Order matters: the first pattern that matches a description is used.
PATTERNS = [
    (r"^(NODE-\d+) boundary origination (quantity|value|unit cost)$",
     lambda r, node, measure: r.pool(node, r.d["arcs"].query("origin_node_id == @node")["material_id"].iloc[0], measure)),
    (r"^(LANE-\d+) .*receipt value",
     lambda r, lane: r.receipt(lane)),
    (r"^(NODE-\d+) .*input pool (quantity|value|unit cost) \((MAT-\d+)\)$",
     lambda r, node, measure, mat: r.pool(node, mat, measure)),
    (r"^NODE-\d+ .*transformation output (value|unit cost) \((RCP-\d+)\)$",
     lambda r, measure, recipe: r.output(recipe, measure)),
    (r"^(NODE-\d+) plant pool (quantity|value|unit cost)$",
     lambda r, plant, measure: r.pool(plant, r.plant_material(plant), measure)),
    (r"^(NODE-\d+) served value at (P\d+)$",
     lambda r, plant, period: r.served(plant, period)),
    (r"^(NODE-\d+) total served value",
     lambda r, plant: r.served(plant)),
    (r"^(NODE-\d+) terminal-period closing inventory value \((MAT-\d+)\)$",
     lambda r, node, mat: r.closing(node, mat)),
    (r"^Ledger total for (\w+)$",
     lambda r, component: r.ledger[component]),
    (r"^Total served value",
     lambda r: r.served_total()),
    (r"^Total terminal-period closing inventory value",
     lambda r: r.closing_total()),
    (r"^Total non-capitalised cost",
     lambda r: r.non_capitalised()),
    (r"^Stage-2 value before non-capitalised cost",
     lambda r: r.served_total() + r.closing_total()),
    (r"^Value-conservation identity",
     lambda r: r.capitalised() + sum(r.d["opening_value"].values())),
]


def model_value(results, description):
    for pattern, lookup in PATTERNS:
        match = re.match(pattern, description)
        if match:
            return lookup(results, *match.groups())
    raise KeyError(f"No pattern matches: {description!r}")


def check(results):
    """Return one row per control total with the model value and pass/fail."""
    rows = []
    for ct in pd.read_csv(CONTROL_TOTALS).itertuples():
        try:
            actual = model_value(results, ct.description)
        except KeyError as e:
            rows.append((ct.control_total_id, ct.description, ct.expected_value, None, False, str(e)))
            continue
        # Same tolerance convention as the walkthrough: max(absolute, relative x size)
        tolerance = max(ct.absolute_tolerance,
                        ct.relative_tolerance * max(abs(actual), abs(ct.expected_value)))
        ok = abs(actual - ct.expected_value) <= tolerance
        rows.append((ct.control_total_id, ct.description, ct.expected_value, actual, ok, ""))
    return rows


if __name__ == "__main__":
    rows = check(Results(*run_fixture()))
    failed = [r for r in rows if not r[4]]

    for ct_id, desc, expected, actual, ok, note in rows:
        if not ok:
            shown = "missing" if actual is None else f"{actual:.7g}"
            print(f"✗ {ct_id}  {desc}: expected {expected:g}, model {shown} {note}")

    print(f"\n{len(rows) - len(failed)} of {len(rows)} control totals match")
    sys.exit(1 if failed else 0)
