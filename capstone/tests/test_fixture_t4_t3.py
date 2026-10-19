import pyomo.environ as pyo
import pytest

from capstone.model.fixture_t4_t3 import EXPECTED, NEED, build_model, load_arcs, solve

def test_baseline_matches_spreadsheet():
    arcs = load_arcs()
    m = build_model(arcs, NEED)
    status = solve(m)
    assert status == pyo.TerminationCondition.optimal

    for lane, expected in EXPECTED.items():
        assert pyo.value(m.receipt_value[lane]) == pytest.approx(expected, abs=1e-3)

    assert pyo.value(m.landed_cost) == pytest.approx(sum(EXPECTED.values()), abs=1e-3)

def test_need_above_lane_capacity_is_infeasible():
    # NODE-0007 has one supplier, on a lane capped at 50, so a need of 60 can't be met
    need = dict(NEED)
    need["NODE-0007", "MAT-0002"] = 60

    m = build_model(load_arcs(), need)
    status = solve(m)

    assert status == pyo.TerminationCondition.infeasible

def test_tighter_share_cap_is_infeasible():
    # France maxes out at 80, the UK can only send 0 or 50, and 50 is 38% of 130, which is over the 30% cap
    arcs = load_arcs()
    arcs.loc["LANE-00005", "maximum_approved_share"] = 0.3

    m = build_model(arcs, NEED)
    status = solve(m)

    assert status == pyo.TerminationCondition.infeasible

def test_ddp_removes_buyer_paid_costs():
    # Under DDP the seller pays freight, insurance and duty; the buyer still pays
    # the goods (150) and the contract's fixed order cost (6), so lane 5 = 156
    # and the total drops by 16 to 1011
    arcs = load_arcs()
    arcs.loc['LANE-00005', ['pays_freight', 'pays_insurance', 'pays_duty']] = False

    m = build_model(arcs, NEED)
    status = solve(m)

    assert status == pyo.TerminationCondition.optimal
    assert pyo.value(m.receipt_value['LANE-00005']) == pytest.approx(156, abs= 1e-3)
    assert pyo.value(m.landed_cost) == pytest.approx(1011, abs= 1e-3)
