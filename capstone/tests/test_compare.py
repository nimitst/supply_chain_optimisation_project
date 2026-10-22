"""Dataset comparison (CAP-F-024, CAP-F-029)."""
import json

import jsonschema
import pytest

from capstone.analysis import compare as cmp
from capstone.model import network_model as nm
from capstone.paths import REPO_ROOT
from capstone.tests.conftest import grant_test_roles

COMMITTED_RUN = REPO_ROOT / "capstone" / "artifacts" / "RUN-BASE-v1-20261020T101404Z"


def fake_run():
    return {"run_id": "RUN-BASE-v1-20261020T101404Z", "dir": COMMITTED_RUN, "freshness": "CURRENT",
            "stage_1_status": "optimal"}


@pytest.mark.skipif(not COMMITTED_RUN.exists(), reason="committed BASE@v1 run not present")
def test_a_run_compared_with_itself_changes_nothing():
    run = cmp.RunData(fake_run())
    rows = []
    for name, unit, f, text in cmp.METRICS:
        v = float(f(run))
        rows.append({"comparison_id": "CMP-self", "base_run_id": "r", "comparison_run_id": "r",
                     "base_dataset_version_id": "BASE@v1", "comparison_dataset_version_id": "BASE@v1",
                     "policy_configuration_id": "P", "metric_name": name, "base_value": v, "comparison_value": v,
                     "absolute_change": 0.0, "unit": unit,
                     "business_interpretation": cmp.interpretation(name, unit, v, v, text)})
    jsonschema.validate(rows, json.loads(cmp.SCHEMA.read_text()))
    by_name = {r["metric_name"]: r for r in rows}
    assert by_name["service_rate"]["base_value"] == 1.0
    assert by_name["stage_2_value_cost_eur"]["base_value"] == pytest.approx(4416877.52, abs=0.01)
    assert all(r["business_interpretation"].startswith("Unchanged") for r in rows)


def test_interpretation_states_direction_and_size():
    text = cmp.interpretation("cost_freight_eur", "EUR", 1000.0, 1250.0, "Freight.")
    assert text.startswith("up 250.00 EUR (+25.0%)")


psycopg = pytest.importorskip("psycopg")
from capstone.db import policy as pol  # noqa: E402
from capstone.db import publish as pb  # noqa: E402
from capstone.db.connection import connect  # noqa: E402
from capstone.jobs import runs, worker  # noqa: E402


@pytest.fixture()
def conn():
    try:
        c = connect()
    except (RuntimeError, psycopg.OperationalError) as e:
        pytest.skip(f"no database: {e}")
    with c.transaction(force_rollback=True):
        grant_test_roles(c)
        yield c
    c.close()


def test_run_without_evidence_files_is_refused(conn, tmp_path):
    version = pb.publish(conn, "BASE", "a", "compare test")
    policy = pol.create(conn, {**nm.default_policy(), "name": "CMPTEST"}, "a", "compare test")
    run_id = runs.submit(conn, version, policy, "a", "test")
    job = runs.claim(conn, "w", run_id)
    empty = tmp_path / "deleted-run"
    empty.mkdir()
    worker.process(conn, job, heartbeat=False, runner=lambda job, log: {
        "run_dir": empty, "status": "best_found", "method_classification": "HEURISTIC", "stage_1_status": "optimal",
        "stage_1_shortage": 0.0, "stage_2_value_cost": 1.0, "validation_pass": True, "benchmark_pass": None,
        "failures": [], "schema_errors": {}})
    with pytest.raises(cmp.EvidenceMissing, match="no evidence files"):
        cmp.latest_run(conn, version, policy)
