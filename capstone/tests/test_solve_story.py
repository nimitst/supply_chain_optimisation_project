"""The run screen's "How this plan was solved" section reads run_metadata.json (lead review:
explain the solver process and the tie-break). No database needed."""
from capstone.app.common import solve_story

META = {
    "termination_message": "WEIGHTED_SHORTAGE: optimal in 0.0s; REALISED_COST_PROXY: feasible_time_limited in 120.3s; "
                           "SURPLUS_AND_ACTIVATION_TIEBREAK: feasible_time_limited in 120.3s",
    "stage_1_shortage": 0.0, "stage_2_value_cost": 4416877.52, "stage_3_tiebreak": 6523.34,
    "number_of_starts": 3, "selected_start": 3, "incumbent_primal_objective": 6523.34, "best_bound": 5168.19,
    "relative_gap": 0.2077, "status": "feasible_time_limited", "formulation_classification": "HEURISTIC",
    "solver_name": "HiGHS", "solver_version": "1.15.1", "runtime_seconds": 798.8,
}
POLICY = {"objective": {"stage_2_lock_relative": 1e-7,
                        "tiebreak_weights": {"terminal_surplus_per_unit": 1.0, "per_activation": 1.0}}}


def test_three_stages_in_lexicographic_order_with_status_and_time():
    s = solve_story(META, POLICY)
    assert [st["key"] for st in s["stages"]] == ["WEIGHTED_SHORTAGE", "REALISED_COST_PROXY",
                                                 "SURPLUS_AND_ACTIVATION_TIEBREAK"]
    assert [st["value"] for st in s["stages"]] == [0.0, 4416877.52, 6523.34]
    assert s["stages"][1] | {} == {"key": "REALISED_COST_PROXY", "value": 4416877.52,
                                   "status": "feasible_time_limited", "seconds": 120.3}
    assert s["tiebreak_weights"]["per_activation"] == 1.0 and s["stage_2_lock_relative"] == 1e-7
    assert (s["iterations"], s["selected_iteration"]) == (3, 3)


def test_old_runs_without_stage_details_still_explain():
    s = solve_story({"stage_1_shortage": 0.0}, {})
    assert s["stages"][0] == {"key": "WEIGHTED_SHORTAGE", "value": 0.0}
    assert s["tiebreak_weights"] is None
