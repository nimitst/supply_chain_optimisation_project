"""Incoterm journey through the JSON API (CAP-F-007..F-010, D-013): list every rule with its
contracts, preview a change's impact, create a new rule, revise, refuse a deactivation that
would strand active contracts, retire and keep history, publish. Rolled back; skipped without
a database."""
import pandas as pd
import pytest

from capstone.app.incoterms import contract_costs, estimated_costs
from capstone.paths import REPO_ROOT
from capstone.tests.test_api import client, conn, sign_in  # noqa: F401  (fixtures)

LIST = "/api/datasets/BASE/incoterms"
RECORDS = "/api/datasets/BASE/masters/incoterm_rules/records"
NEW = {"incoterm_code": "FCA-X", "description": "Test abstraction: FCA with seller-paid insurance.",
       "buyer_pays_origin_transport": False, "buyer_pays_main_carriage": True, "buyer_pays_insurance": False,
       "buyer_pays_import_duty": True, "risk_transfer_stage": "ORIGIN_HANDOVER", "active_flag": True,
       "legal_disclaimer": "This capstone Incoterm abstraction is not legal guidance."}


def used_code(client):
    rows = client.get(LIST).json()["incoterms"]
    return next(r for r in rows if r["active_contracts"] > 0)


def test_every_rule_listed_with_its_contracts(client):
    sign_in(client)
    r = client.get(LIST)
    assert r.status_code == 200, r.text
    rows = r.json()["incoterms"]
    assert {"EXW", "FCA", "CPT", "CIP", "DAP", "DDP"} <= {x["code"] for x in rows}
    assert sum(x["active_contracts"] for x in rows) > 0
    exw = client.get(f"{LIST}/EXW").json()
    assert exw["state"] == "ACTIVE" and exw["history"] and exw["contracts"]
    c = exw["contracts"][0]
    assert c["seller_name"] and c["buyer_name"] and c["material"]
    assert client.get(f"{LIST}/NOPE").status_code == 404


def test_impact_preview_shows_moves_and_blocks(client):
    sign_in(client)
    code = used_code(client)
    content = client.get(f"{LIST}/{code['code']}").json()["current"]["content"]
    flip = {**content, "buyer_pays_insurance": not content["buyer_pays_insurance"]}
    imp = client.post(f"{LIST}/{code['code']}/impact", json={"content": flip}).json()
    assert [f["field"] for f in imp["fields"]] == ["buyer_pays_insurance"]
    assert imp["responsibility_moves"][0]["components"] == ["INSURANCE"]
    assert imp["contracts"] and not imp["blocked"]

    off = client.post(f"{LIST}/{code['code']}/impact", json={"content": {**content, "active_flag": False}}).json()
    assert off["blocked"] and "still used by active contracts" in off["errors"][0]


def test_create_revise_deactivate_retire(client):
    sign_in(client)
    r = client.post(RECORDS, json={"content": NEW, "reason": "demo: new abstraction"})
    assert r.status_code == 201, r.text
    assert client.post(RECORDS, json={"content": NEW, "reason": "again"}).status_code == 422
    v1 = client.get(f"{LIST}/FCA-X").json()
    assert v1["state"] == "ACTIVE" and v1["contracts"] == [] and v1["draft_changes"]

    # deactivate (no contracts use it), then retire: history stays
    cur = v1["current"]
    r = client.post(f"{RECORDS}/FCA-X/versions", json={"expected_version_id": str(cur["record_version_id"]),
                                                        "content": {**cur["content"], "active_flag": False},
                                                        "reason": "not used"})
    assert r.status_code == 201, r.text
    cur = client.get(f"{LIST}/FCA-X").json()["current"]
    assert client.get(f"{LIST}/FCA-X").json()["state"] == "INACTIVE"
    r = client.post(f"{RECORDS}/FCA-X/retire", json={"expected_version_id": str(cur["record_version_id"]),
                                                     "reason": "withdrawn"})
    assert r.status_code == 200, r.text
    gone = client.get(f"{LIST}/FCA-X").json()
    assert gone["state"] == "RETIRED" and len(gone["history"]) >= 3
    assert "FCA-X" in {x["code"] for x in client.get(LIST).json()["incoterms"]}


def test_deactivating_a_used_rule_is_refused(client):
    sign_in(client)
    code = used_code(client)["code"]
    cur = client.get(f"{LIST}/{code}").json()["current"]
    r = client.post(f"{RECORDS}/{code}/versions", json={"expected_version_id": str(cur["record_version_id"]),
                                                       "content": {**cur["content"], "active_flag": False},
                                                       "reason": "try"})
    assert r.status_code == 422 and "still used by active contracts" in r.json()["detail"]


def test_retiring_a_referenced_rule_is_refused(client):
    sign_in(client)
    code = used_code(client)["code"]
    cur = client.get(f"{LIST}/{code}").json()["current"]
    r = client.post(f"{RECORDS}/{code}/retire", json={"expected_version_id": str(cur["record_version_id"]),
                                                      "reason": "try"})
    assert r.status_code == 422, r.text


def test_publish_shows_which_version_holds_the_change(client):
    sign_in(client)
    cur = client.get(f"{LIST}/DDP").json()["current"]
    r = client.post(f"{RECORDS}/DDP/versions", json={"expected_version_id": str(cur["record_version_id"]),
                                                    "content": {**cur["content"], "description": "Revised wording."},
                                                    "reason": "clearer wording"})
    assert r.status_code == 201, r.text
    version = client.post("/api/datasets/BASE/versions", json={"purpose": "Incoterm wording"}).json()["dataset_version_id"]
    ddp = client.get(f"{LIST}/DDP").json()
    assert version in ddp["history"][-1]["published_in"]
    assert any(e["version"] == version for e in ddp["effects"])


RUN = REPO_ROOT / "capstone" / "artifacts" / "RUN-BASE-v1-20261020T101404Z"


@pytest.mark.skipif(not (RUN / "solution" / "shipments.csv").exists(), reason="committed BASE run not present")
def test_estimate_equals_what_the_model_charged_where_the_buyer_already_pays():
    """EXW: the buyer pays every leg, so the run's ledger is the truth the estimate must match."""
    run = {"dir": RUN, "run_id": RUN.name}
    contracts = pd.read_csv(RUN / "inputs" / "data" / "supply_contracts.csv")
    exw = set(contracts.loc[contracts["incoterm_code"] == "EXW", "contract_id"])
    estimate, actual = estimated_costs(run, exw), contract_costs(run)
    assert estimate
    for contract, costs in estimate.items():
        for comp in ("FREIGHT", "FIXED_SHIPMENT", "INSURANCE", "DUTY"):
            assert costs.get(comp, 0.0) == pytest.approx(actual.get(contract, {}).get(comp, 0.0), abs=0.01)


def test_moving_a_cost_to_the_buyer_is_priced_not_shown_as_zero(client):
    sign_in(client)
    cpt = client.get(f"{LIST}/CPT").json()                 # seller pays main carriage; 4 BASE contracts
    imp = client.post(f"{LIST}/CPT/impact", json={"content": {**cpt["current"]["content"],
                                                              "buyer_pays_main_carriage": True}}).json()
    move = imp["responsibility_moves"][0]
    if imp["cost_run"]:     # CPT contracts ship nothing in the BASE plan: said in words, not a bare 0
        assert move["basis"] in ("estimate", "not shipped")
        assert move["latest_run_eur"] > 0 if move["basis"] == "estimate" else "ship nothing" in move["effect"]
    unused = next(r["code"] for r in client.get(LIST).json()["incoterms"] if r["active_contracts"] == 0)
    content = client.get(f"{LIST}/{unused}").json()["current"]["content"]
    imp = client.post(f"{LIST}/{unused}/impact", json={"content": {**content,
                                                                   "buyer_pays_insurance": not content["buyer_pays_insurance"]}}).json()
    assert imp["responsibility_moves"][0]["latest_run_eur"] is None
    assert "no active contract" in imp["responsibility_moves"][0]["effect"]
