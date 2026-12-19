"""End-to-end model reference cases. No real employee information."""
import pytest


def test_seasonal_vs_baseline(client):
    body = {"history": [10, 20, 10, 20, 10], "min_train": 2, "season": 2}
    r = client.post("/api/backtest", json=body).json()
    assert r["rmse"] == 0 and r["naive"]["rmse"] == 10
    assert r["out_of_sample"]["skill_score"] == 1
    assert r["naive"]["forecasts"] == [20, 10, 20]
    body["season"] = 3
    assert client.post("/api/backtest", json=body).status_code == 422


def test_expected_transitions(client):
    data = {"counts": {"A": 50, "B": 10}, "matrix": {
        "A": {"A": .6, "B": .3, "EXIT": .1}, "B": {"B": .8, "EXIT": .2}}}
    r = client.post("/api/transitions", json=data).json()
    assert r["expected"] == {"A": 30, "B": 23, "EXIT": 7}
    assert r["conserved"] is True and r["retained"] == 53
    data["matrix"]["A"]["A"] = .9
    assert client.post("/api/transitions", json=data).status_code == 422


def test_optional_simulation_diagnostics(client):
    args = {"opening_by_level": {"A": 20}, "n_periods": 2, "n_sims": 10,
            "seed": 0, "target_total": 20, "sensitivity": True, "turnover_sd": 0}
    r = client.post("/api/simulate", json=args).json()
    assert r["probability_at_least_target"] == 1
    assert r["sensitivity"] == {"voluntary_turnover_rate": 0, "retirement_rate": 0}
    args["assumptions"] = {"promotions": [{"from_level": "A", "to_level": "B", "count": 30}]}
    clipped = client.post("/api/simulate", json=args).json()
    assert clipped["deterministic_closing_total"] == 20 and clipped["baseline_adjusted"]
    assert clipped["periods"][-1]["by_level_p50"] == {"A": 0, "B": 20}


def test_reject_coercions_before_calculation(client):
    cases = [
        ("forecast", {"opening_by_level": {"A": True}}),
        ("forecast", {"periods": [{"voluntary_turnover_rate": "0.3"}]}),
        ("forecast", {"periods": [{"recruitment_by_level": {"A": False}}]}),
        ("financials", {"financial_assumptions": {"salary_by_level": {"A": True}}}),
        ("simulate", {"seed": False, "n_sims": 1}),
        ("backtest", {"history": [10, 11, 12], "min_train": True}),
        ("ee/analysis", {"representation": {"A": {"One": "10", "Two": 20}}}),
    ]
    for route, data in cases:
        assert client.post("/api/" + route, json=data).status_code == 422, route
    # A JSON number may be written as 20.0. It still denotes exactly 20 people.
    r = client.post("/api/forecast", json={"opening_by_level": {"A": 20.0}})
    assert r.json()["closing_total"] == 20
    r = client.post("/api/forecast", content='{"periods":[{"retirement_rate":1e999}]}',
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 422 and "retirement_rate" in r.text
