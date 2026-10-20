"""Disruption impacts change the model's inputs exactly as the scenario rows say.

The supplied stress packages are BASE plus disruption_impacts.csv, so without these the
model would solve every scenario as BASE.
"""
import pytest

from capstone.model import network_model as nm
from capstone.paths import DATASETS


@pytest.fixture(scope="module")
def data():
    return {s: nm.load_data(DATASETS / s / "data") for s in ("BASE", "SCN-01", "SCN-02", "SCN-03", "SCN-05")}


def test_base_has_no_impacts(data):
    assert data["BASE"]["impacts"] == []


def test_source_capacity_multiplier_and_recovery(data):
    base, scn = data["BASE"]["source"], data["SCN-01"]["source"]
    for t, factor in (("P01", 0.07), ("P04", 0.5), ("P06", 1.0)):
        key = ("NODE-0005", "MAT-0005", t)
        assert scn[key]["regular"] == pytest.approx(base[key]["regular"] * factor)
    # narrowed to MAT-0005: the node's other material is untouched
    assert scn["NODE-0005", "MAT-0012", "P01"]["regular"] == base["NODE-0005", "MAT-0012", "P01"]["regular"]


def test_lane_capacity_transit_and_freight(data):
    base, scn = data["BASE"], data["SCN-02"]
    b, s = base["lane_period"]["LANE-00081", "P03"], scn["lane_period"]["LANE-00081", "P03"]
    assert s["capacity"] == pytest.approx(b["capacity"] * 0.75)
    assert s["transit_days"] == pytest.approx(b["transit_days"] * 1.75)
    assert s["freight"] == pytest.approx(b["freight"] * 1.4)
    assert s["fixed"] == b["fixed"]                                   # impact names FREIGHT only
    assert scn["lane_period"]["LANE-00081", "P09"] == base["lane_period"]["LANE-00081", "P09"]   # recovered
    late = {t: a for (c, l, t), a in scn["arrival"].items() if l == "LANE-00081"}
    early = {t: a for (c, l, t), a in base["arrival"].items() if l == "LANE-00081"}
    assert late["P03"] > early["P03"]


def test_site_outage_removes_production(data):
    def runs_at(d, t):
        return [r for (r, tt) in d["prod"] if tt == t and d["recipes"].loc[r, "node_id"] == "NODE-0030"]
    assert runs_at(data["BASE"], "P04") and not runs_at(data["SCN-03"], "P04")
    assert runs_at(data["SCN-03"], "P06")


def test_demand_multiplier(data):
    base, scn = data["BASE"]["demand"], data["SCN-05"]["demand"]
    assert scn["NODE-0035", "MAT-0032", "P07"] == pytest.approx(base["NODE-0035", "MAT-0032", "P07"] * 1.15)
    assert scn["NODE-0035", "MAT-0032", "P11"] == base["NODE-0035", "MAT-0032", "P11"]
    assert sum(scn.values()) > sum(base.values())


def test_replacement_impacts_are_refused():
    import pandas as pd
    from capstone.model.impacts import ImpactError, Impacts
    rows = pd.read_csv(DATASETS / "SCN-03" / "data" / "disruption_impacts.csv", dtype={"replacement_field": "object"})
    rows.loc[0, "replacement_field"], rows.loc[0, "replacement_value"] = "regular_output_capacity", 10.0
    folder = DATASETS / "SCN-03" / "data"
    with pytest.raises(ImpactError, match="replacement"):
        Impacts(rows, pd.read_csv(folder / "disruption_scenarios.csv"),
                pd.read_csv(folder / "network_nodes.csv").set_index("node_id"),
                pd.read_csv(folder / "supplier_organisations.csv").set_index("supplier_id"), ["P01"])
