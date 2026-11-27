"""The general network model and the independent validator, tested on the fixture.

1. The model built for BASE must still reproduce the fixture's published totals.
2. The validator must pass the model's own evidence files.
3. The validator must catch deliberately broken evidence (CAP-V-008).
"""
import json
import pandas as pd
import pytest

from capstone.evidence import writer
from capstone.model import network_model as nm
from capstone.paths import DATASETS, FIXTURE_CONTROL_TOTALS, FIXTURE_INPUTS
from capstone.validation import validate_run


@pytest.fixture(scope="module")
def fixture_run():
    return nm.run(FIXTURE_INPUTS, iterations=1, time_limit=30, log=lambda *a: None)


@pytest.fixture()
def run_dir(fixture_run, tmp_path):
    writer.write_solution(fixture_run, tmp_path, "RUN-TEST", "FIXTURE@test")
    (tmp_path / "evaluation").mkdir(exist_ok=True)
    return tmp_path


def expected(description):
    ct = pd.read_csv(FIXTURE_CONTROL_TOTALS).set_index("description")
    return ct.loc[description, "expected_value"]


def test_fixture_totals_reproduced(fixture_run):
    for comp, total in fixture_run.totals.items():
        assert total == pytest.approx(expected(f"Ledger total for {comp}"), abs=1e-3), comp
    assert fixture_run.stage1 == pytest.approx(0, abs=1e-6)
    assert fixture_run.stage2 == pytest.approx(expected("Stage-2 value before non-capitalised cost"), abs=1e-3)


def test_validator_passes_clean_run(run_dir):
    summary, extra = validate_run.write_validation(run_dir, FIXTURE_INPUTS)
    assert extra["failures"] == []
    assert summary["reconciliation_pass_flag"]
    errors = validate_run.check_schemas(run_dir, names=[f for f in validate_run.FILES if f.startswith("solution")]
                                       + ["evaluation/constraint_report.csv", "evaluation/reconciliation_summary.json"])
    assert errors == {}


def tamper(run_dir, name, row, column, change):
    path = run_dir / "solution" / name
    df = pd.read_csv(path)
    df.loc[row, column] = change(df.loc[row, column])
    df.to_csv(path, index=False)


def failures(run_dir):
    _summary, extra = validate_run.write_validation(run_dir, FIXTURE_INPUTS)
    return extra["failures"]


def test_inflated_receipt_value_is_caught(run_dir):
    # double-counting a cost on one shipment must break the receipt and pool checks
    tamper(run_dir, "shipments.csv", 0, "receipt_value_eur", lambda x: x + 25)
    assert any("receipt value" in f for f in failures(run_dir))


def test_markup_on_freight_is_caught(run_dir):
    tamper(run_dir, "production.csv", 0, "markup_eur", lambda x: x * 1.1)
    assert any("markup" in f for f in failures(run_dir))


def test_lost_quantity_is_caught(run_dir):
    # a shipment that silently drops units breaks the physical balance
    tamper(run_dir, "shipments.csv", 0, "quantity", lambda x: x - 10)
    assert any(f.startswith(("quantity", "integrality", "bound")) for f in failures(run_dir))


def test_unit_cost_not_weighted_average_is_caught(run_dir):
    tamper(run_dir, "inventory_cost_rollforward.csv", 5, "pool_unit_cost_eur", lambda x: x + 0.5)
    assert any(f.startswith("unit_cost") for f in failures(run_dir))


def edit_pool(run_dir, pick, change):
    """Change one roll-forward row chosen by `pick(df) -> index`, with `change(row) -> dict`."""
    path = run_dir / "solution" / "inventory_cost_rollforward.csv"
    df = pd.read_csv(path)
    i = pick(df)
    for col, val in change(df.loc[i]).items():
        df.loc[i, col] = val
    df.to_csv(path, index=False)
    return df.loc[i]


def test_value_in_an_empty_pool_is_caught(run_dir):
    # CAP-V-004 zero pool: an empty pool can't hold value (or a unit cost) to pass on
    edit_pool(run_dir, lambda df: df.index[df.pool_quantity == 0][0],
              lambda r: {"pool_value_eur": 100.0, "pool_unit_cost_eur": 1.0})
    assert any(f.startswith(("value", "unit_cost")) for f in failures(run_dir))


def test_outflow_at_a_different_unit_cost_is_caught(run_dir):
    # CAP-V-004 common outflow cost: every unit leaving a pool in a period carries the pool's
    # one unit cost; a shipment valued cheaper than its pool is an error
    path = run_dir / "solution" / "shipments.csv"
    df = pd.read_csv(path)
    df.loc[0, "source_pool_unit_cost_eur"] *= 0.8
    df.loc[0, "dispatched_value_eur"] = df.loc[0, "quantity"] * df.loc[0, "source_pool_unit_cost_eur"]
    df.to_csv(path, index=False)
    assert any(f.startswith(("value", "unit_cost")) for f in failures(run_dir))


def test_artificial_dilution_is_caught(run_dir):
    # CAP-V-004 artificial dilution: phantom units in a pool lower its unit cost even when the
    # file's own value / quantity arithmetic is made consistent
    edit_pool(run_dir, lambda df: df.index[df.pool_quantity > 0][0],
              lambda r: {"pool_quantity": r.pool_quantity + 50,
                         "pool_unit_cost_eur": r.pool_value_eur / (r.pool_quantity + 50)})
    assert any(f.startswith(("quantity", "unit_cost")) for f in failures(run_dir))


BASE_DATA = DATASETS / "BASE" / "data"


@pytest.mark.skipif(not BASE_DATA.exists(), reason="BASE package not present")
def test_soft_safety_stock_only_at_the_listed_pools():
    """CAP-F-015: a policy can enforce SOFT safety stock at chosen pools only, and a pool
    the dataset doesn't hold as SOFT is refused rather than silently ignored."""
    policy = nm.default_policy()
    policy["resilience"] = {**policy["resilience"], "enforce_safety_stock": ["HARD", "SOFT"],
                            "soft_safety_stock_pools": ["NODE-0036/MAT-0033"]}
    d = nm.load_data(BASE_DATA, nm.check_policy(policy))
    soft = {(n, k) for n, k, _t in d["safety_floor"] if (n, k) not in d["hard_safety"]}
    assert soft == {("NODE-0036", "MAT-0033")}
    assert min(t for n, k, t in d["safety_floor"] if (n, k) == ("NODE-0036", "MAT-0033")) == "P04"

    policy["resilience"]["soft_safety_stock_pools"] = ["NODE-0001/MAT-0001"]
    with pytest.raises(nm.PolicyError, match="no SOFT safety stock"):
        nm.load_data(BASE_DATA, policy)


def test_solver_stages_report_incumbent_bound_and_gap(fixture_run, run_dir):
    # CAP-M-006: every stage of every iteration, with the kept iteration marked
    writer.write_solver_stages(fixture_run, run_dir, "RUN-TEST")
    report = json.loads((run_dir / "evaluation" / "solver_stages.json").read_text())
    assert [it["selected"] for it in report["iterations"]].count(True) == 1
    stages = report["iterations"][0]["stages"]
    assert [s["stage"] for s in stages] == ["WEIGHTED_SHORTAGE", "REALISED_COST_PROXY", "SURPLUS_AND_ACTIVATION_TIEBREAK"]
    for s in stages:
        assert s["incumbent"] is not None and s["bound"] is not None
        assert s["relative_gap"] >= 0
