"""The fixture model must match all 105 published control totals (CAP-V-002),
and the check must catch a deliberately broken accounting rule (CAP-V-008)."""
from capstone.model.check_control_totals import Results, check, run_fixture
from capstone.model.fixture_model import load_data


def failed_ids(rows):
    return {ct_id for ct_id, _, _, _, ok, _ in rows if not ok}


def test_all_control_totals_match():
    rows = check(Results(*run_fixture()))
    assert len(rows) == 105
    assert failed_ids(rows) == set()


def test_ignoring_ddp_is_caught():
    # Lane 12 is DDP, so the seller pays its 25 EUR fixed shipment cost.
    # Charging it to the buyer instead must break the Dortmund figures and the ledger.
    d = load_data()
    d["arcs"].loc["LANE-00012", "pays_freight"] = True
    failed = failed_ids(check(Results(*run_fixture(d))))
    assert "CT-062" in failed      # lane 12 receipt value: 683.50 instead of 658.50
    assert "CT-068" in failed      # Dortmund plant pool unit cost
    assert "CT-092" in failed      # FIXED_SHIPMENT ledger total: 145 instead of 120
