"""Tests for the workforce / financial / feasibility / scenario engine."""

import copy

import pytest

from equity_insights.core.feasibility import FeasibilityConstraints, assess_feasibility
from equity_insights.core.financial import FinancialAssumptions, project_financials
from equity_insights.core.scenarios import SCENARIO_NAMES, build_scenario
from equity_insights.core.workforce import (
    PeriodAssumptions,
    forecast_workforce,
    reconcile,
    representation_shares,
)
from equity_insights.synthetic import OCCUPATIONAL_LEVELS, hospitality_demo
from equity_insights.synthetic import test_datasets as make_test_datasets


def _hand_result():
    """2-level, 2-period case with hand-computed expected numbers.

    Opening A=100, B=50.
    Period 0: exit rates 0.10/0.05/0.05 (total 0.20)
      exits A: 10/5/5 = 20; exits B: 5/2.5/2.5 = 10. Post-exit A=80, B=40.
      Promotion A->B 10. Recruitment A=5, B=10.
      Closing A=75, B=60 (total 135).
    Period 1: voluntary 0.20 only.
      Exits A=15, B=12. Post-exit A=60, B=48.
      Promotion B->A 8. Recruitment A=0, B=5.
      Closing A=68, B=45 (total 113).
    """
    periods = [
        PeriodAssumptions(
            voluntary_turnover_rate=0.10,
            involuntary_turnover_rate=0.05,
            retirement_rate=0.05,
            recruitment_by_level={"A": 5.0, "B": 10.0},
            promotions={("A", "B"): 10.0},
        ),
        PeriodAssumptions(
            voluntary_turnover_rate=0.20,
            recruitment_by_level={"B": 5.0},
            promotions={("B", "A"): 8.0},
        ),
    ]
    return forecast_workforce({"A": 100.0, "B": 50.0}, periods)


# ---------------------------------------------------------------- workforce


def test_hand_computed_two_level_two_period():
    result = _hand_result()
    assert result.initial_opening == {"A": 100.0, "B": 50.0}
    assert len(result.records) == 2

    p0, p1 = result.records
    assert p0.index == 0
    assert p0.opening_by_level == pytest.approx({"A": 100.0, "B": 50.0})
    assert p0.voluntary_exits_by_level == pytest.approx({"A": 10.0, "B": 5.0})
    assert p0.involuntary_exits_by_level == pytest.approx({"A": 5.0, "B": 2.5})
    assert p0.retirement_exits_by_level == pytest.approx({"A": 5.0, "B": 2.5})
    assert p0.total_exits_by_level == pytest.approx({"A": 20.0, "B": 10.0})
    assert p0.promotion_out_by_level == pytest.approx({"A": 10.0, "B": 0.0})
    assert p0.promotion_in_by_level == pytest.approx({"A": 0.0, "B": 10.0})
    assert p0.hires_by_level == pytest.approx({"A": 5.0, "B": 10.0})
    assert p0.closing_by_level == pytest.approx({"A": 75.0, "B": 60.0})
    assert p0.opening_total == pytest.approx(150.0)
    assert p0.closing_total == pytest.approx(135.0)

    assert p1.index == 1
    assert p1.opening_by_level == pytest.approx({"A": 75.0, "B": 60.0})
    assert p1.voluntary_exits_by_level == pytest.approx({"A": 15.0, "B": 12.0})
    assert p1.total_exits_by_level == pytest.approx({"A": 15.0, "B": 12.0})
    assert p1.promotion_out_by_level == pytest.approx({"A": 0.0, "B": 8.0})
    assert p1.promotion_in_by_level == pytest.approx({"A": 8.0, "B": 0.0})
    assert p1.hires_by_level == pytest.approx({"A": 0.0, "B": 5.0})
    assert p1.closing_by_level == pytest.approx({"A": 68.0, "B": 45.0})
    assert p1.closing_total == pytest.approx(113.0)

    assert result.closing_by_level == pytest.approx({"A": 68.0, "B": 45.0})
    assert result.closing_total == pytest.approx(113.0)


def test_reconciliation_identity_and_tamper_detection():
    result = _hand_result()
    assert reconcile(result) is True

    tampered = copy.deepcopy(result)
    tampered.records[0].closing_by_level["A"] += 1.0
    tampered.records[0].closing_total += 1.0
    assert reconcile(tampered) is False

    tampered2 = copy.deepcopy(result)
    tampered2.records[1].promotion_in_by_level["A"] += 1.0
    assert reconcile(tampered2) is False


def test_representation_shares():
    assert representation_shares({"A": 75.0, "B": 25.0}) == pytest.approx({"A": 0.75, "B": 0.25})
    assert representation_shares({"A": 0.0, "B": 0.0}) == {"A": 0.0, "B": 0.0}
    assert representation_shares({}) == {}


def test_empty_periods_returns_initial_as_closing():
    result = forecast_workforce({"A": 10.0, "B": 5.0}, [])
    assert result.records == []
    assert result.closing_by_level == {"A": 10.0, "B": 5.0}
    assert result.closing_total == pytest.approx(15.0)
    assert reconcile(result) is True


def test_zero_opening_and_recruitment_introduces_level():
    result = forecast_workforce({}, [PeriodAssumptions(recruitment_by_level={"New": 3.0})])
    record = result.records[0]
    assert record.opening_by_level == pytest.approx({"New": 0.0})
    assert record.total_exits_by_level == pytest.approx({"New": 0.0})
    assert record.closing_by_level == pytest.approx({"New": 3.0})
    assert reconcile(result) is True


def test_zero_turnover_no_exits():
    period = PeriodAssumptions(recruitment_by_level={"A": 2.0})
    result = forecast_workforce({"A": 10.0}, [period, period])
    assert result.records[0].total_exits_by_level == {"A": 0.0}
    assert result.closing_by_level == pytest.approx({"A": 14.0})
    assert reconcile(result) is True


def test_freeze_scenario_no_recruitment():
    periods = build_scenario("hiring_freeze", {"A": 100.0}, {"A": 10.0}, n_periods=3)
    assert all(p.recruitment_by_level.get("A", 0.0) == 0.0 for p in periods)
    result = forecast_workforce({"A": 100.0}, periods)
    assert result.closing_total < 100.0  # exits only
    assert reconcile(result) is True


def test_invalid_promotion_exceeding_available_raises():
    # Post-exit pool is 100 * (1 - 0.5) = 50; promoting 60 must raise.
    periods = [
        PeriodAssumptions(
            voluntary_turnover_rate=0.5,
            promotions={("A", "B"): 60.0},
        )
    ]
    with pytest.raises(ValueError, match="promotion outflow"):
        forecast_workforce({"A": 100.0, "B": 0.0}, periods)


def test_promotion_to_self_raises():
    with pytest.raises(ValueError, match="itself"):
        forecast_workforce({"A": 10.0}, [PeriodAssumptions(promotions={("A", "A"): 1.0})])


def test_sum_of_exit_rates_over_one_raises():
    periods = [
        PeriodAssumptions(
            voluntary_turnover_rate=0.6,
            involuntary_turnover_rate=0.3,
            retirement_rate=0.2,
        )
    ]
    with pytest.raises(ValueError, match="sum of exit rates"):
        forecast_workforce({"A": 10.0}, periods)


def test_rate_sum_within_tolerance_allowed():
    # Sum = 1 + 5e-10, within the 1e-9 tolerance: must not raise.
    periods = [
        PeriodAssumptions(
            voluntary_turnover_rate=0.5,
            involuntary_turnover_rate=0.5 + 5e-10,
        )
    ]
    result = forecast_workforce({"A": 10.0}, periods)
    assert result.records[0].closing_total == pytest.approx(0.0, abs=1e-6)


@pytest.mark.parametrize(
    "opening,periods",
    [
        ({"A": -1.0}, []),
        ({"A": 10.0}, [PeriodAssumptions(recruitment_by_level={"A": -1.0})]),
        ({"A": 10.0}, [PeriodAssumptions(promotions={("A", "B"): -1.0})]),
        ({"A": 10.0}, [PeriodAssumptions(voluntary_turnover_rate=-0.1)]),
        ({"A": 10.0}, [PeriodAssumptions(voluntary_turnover_rate=1.1)]),
        ({"A": float("inf")}, []),
        ({"A": 10.0}, [PeriodAssumptions(retirement_rate=float("nan"))]),
        ({"A": 10.0}, [PeriodAssumptions(recruitment_by_level={"A": float("inf")})]),
    ],
)
def test_negative_and_invalid_values_raise(opening, periods):
    with pytest.raises(ValueError):
        forecast_workforce(opening, periods)


def test_representation_shares_invalid_raises():
    with pytest.raises(ValueError):
        representation_shares({"A": -1.0})


# ----------------------------------------------------------------- financial


def test_financial_hand_check():
    result = _hand_result()
    assumptions = FinancialAssumptions(
        salary_by_level={"A": 1000.0, "B": 2000.0},
        recruitment_cost_per_hire=100.0,
        onboarding_cost_per_hire=50.0,
        training_cost_per_employee=20.0,
        replacement_cost_per_exit=200.0,
        inflation_rate_per_period=0.10,
    )
    financial = project_financials(result, assumptions)
    assert financial.currency == "ZAR"
    assert len(financial.periods) == 2

    p0, p1 = financial.periods
    # Period 0: pay 75*1000 + 60*2000 = 195000 (no inflation yet);
    # hires 15, exits 30, closing 135.
    assert p0.index == 0
    assert p0.remuneration == pytest.approx(195_000.0)
    assert p0.recruitment_cost == pytest.approx(1_500.0)
    assert p0.onboarding_cost == pytest.approx(750.0)
    assert p0.training_cost == pytest.approx(2_700.0)
    assert p0.replacement_cost == pytest.approx(6_000.0)
    assert p0.total == pytest.approx(195_000.0 + 1_500.0 + 750.0 + 2_700.0 + 6_000.0)

    # Period 1: pay (68*1000 + 45*2000) * 1.1 = 173800; hires 5, exits 27, closing 113.
    assert p1.index == 1
    assert p1.remuneration == pytest.approx(173_800.0)
    assert p1.recruitment_cost == pytest.approx(500.0)
    assert p1.onboarding_cost == pytest.approx(250.0)
    assert p1.training_cost == pytest.approx(2_260.0)
    assert p1.replacement_cost == pytest.approx(5_400.0)
    assert p1.total == pytest.approx(173_800.0 + 500.0 + 250.0 + 2_260.0 + 5_400.0)

    assert financial.total_cost == pytest.approx(p0.total + p1.total)


def test_financial_missing_salary_level_is_zero():
    result = forecast_workforce({"A": 10.0, "Unpaid": 5.0}, [PeriodAssumptions()])
    financial = project_financials(result, FinancialAssumptions(salary_by_level={"A": 100.0}))
    # Only A is paid: 10 * 100 = 1000; "Unpaid" contributes 0.
    assert financial.periods[0].remuneration == pytest.approx(1_000.0)


def test_financial_negative_assumptions_raise():
    result = _hand_result()
    with pytest.raises(ValueError):
        project_financials(result, FinancialAssumptions(salary_by_level={"A": -1.0}))
    with pytest.raises(ValueError):
        project_financials(
            result,
            FinancialAssumptions(salary_by_level={"A": 1.0}, recruitment_cost_per_hire=-5.0),
        )
    with pytest.raises(ValueError):
        project_financials(
            result,
            FinancialAssumptions(salary_by_level={"A": 1.0}, inflation_rate_per_period=-0.01),
        )


def test_financial_empty_forecast():
    result = forecast_workforce({"A": 10.0}, [])
    financial = project_financials(result, FinancialAssumptions(salary_by_level={"A": 100.0}))
    assert financial.periods == []
    assert financial.total_cost == pytest.approx(0.0)


# --------------------------------------------------------------- feasibility


def _financial_for(result):
    return project_financials(
        result,
        FinancialAssumptions(
            salary_by_level={"A": 1000.0, "B": 2000.0},
            recruitment_cost_per_hire=100.0,
        ),
    )


def _all_passing_constraints(result, financial):
    max_hires = max(sum(r.hires_by_level.values()) for r in result.records)
    max_promo = max(sum(r.promotion_in_by_level.values()) for r in result.records)
    max_budget = max(p.total for p in financial.periods)
    closing_totals = [r.closing_total for r in result.records]
    return FeasibilityConstraints(
        max_recruitment_per_period=max_hires,
        max_promotions_per_period=max_promo,
        max_budget_per_period=max_budget,
        min_total_headcount=min(closing_totals),
        max_total_headcount=max(closing_totals),
        training_capacity_per_period=max_promo,
    )


def test_feasibility_feasible():
    result = _hand_result()
    financial = _financial_for(result)
    report = assess_feasibility(result, _all_passing_constraints(result, financial), financial)
    assert report.status == "feasible"
    assert report.binding_constraints == []
    assert len(report.checks) == 6
    assert all(check["passed"] for check in report.checks)


def test_feasibility_conditionally_feasible_partial_constraints():
    result = _hand_result()
    report = assess_feasibility(result, FeasibilityConstraints(max_recruitment_per_period=1000.0))
    assert report.status == "conditionally_feasible"
    assert report.binding_constraints == []


def test_feasibility_budget_without_financials_is_conditional():
    result = _hand_result()
    financial = _financial_for(result)
    constraints = _all_passing_constraints(result, financial)
    report = assess_feasibility(result, constraints, financial_result=None)
    assert report.status == "conditionally_feasible"
    budget_checks = [c for c in report.checks if c["name"] == "max_budget_per_period"]
    assert budget_checks and budget_checks[0]["status"] == "insufficient_information"
    assert budget_checks[0]["passed"] is None


def test_feasibility_infeasible_names_binding_constraint():
    result = _hand_result()
    report = assess_feasibility(result, FeasibilityConstraints(max_recruitment_per_period=1.0))
    assert report.status == "infeasible"
    assert report.binding_constraints == ["max_recruitment_per_period"]
    assert any("max_recruitment_per_period" in text for text in report.explanations)


def test_feasibility_infeasible_when_min_headcount_missed():
    result = _hand_result()
    report = assess_feasibility(result, FeasibilityConstraints(min_total_headcount=10_000.0))
    assert report.status == "infeasible"
    assert "min_total_headcount" in report.binding_constraints


def test_feasibility_insufficient_information_no_constraints():
    result = _hand_result()
    report = assess_feasibility(result, FeasibilityConstraints())
    assert report.status == "insufficient_information"
    assert report.binding_constraints == []
    assert report.checks == []
    assert report.explanations  # non-empty


def test_feasibility_negative_limit_raises():
    result = _hand_result()
    with pytest.raises(ValueError):
        assess_feasibility(result, FeasibilityConstraints(max_recruitment_per_period=-1.0))


# ----------------------------------------------------------------- scenarios


def test_scenario_names_constant():
    assert SCENARIO_NAMES == [
        "baseline",
        "hiring_freeze",
        "accelerated_growth",
        "contraction",
        "increased_turnover",
        "reduced_turnover",
        "retirement_wave",
        "promotion_expansion",
        "custom",
    ]


def test_scenario_transformations():
    opening = {"A": 100.0}
    recruitment = {"A": 10.0}

    baseline = build_scenario("baseline", opening, recruitment, n_periods=2)
    assert baseline[0].recruitment_by_level == {"A": 10.0}
    assert baseline[0].voluntary_turnover_rate == pytest.approx(0.10)

    growth = build_scenario("accelerated_growth", opening, recruitment, n_periods=1)
    assert growth[0].recruitment_by_level["A"] == pytest.approx(15.0)

    contraction = build_scenario("contraction", opening, recruitment, n_periods=1)
    assert contraction[0].recruitment_by_level["A"] == pytest.approx(5.0)
    assert contraction[0].involuntary_turnover_rate == pytest.approx(0.04)

    increased = build_scenario("increased_turnover", opening, recruitment, base_voluntary=0.6, n_periods=1)
    assert increased[0].voluntary_turnover_rate == pytest.approx(0.9)  # capped

    reduced = build_scenario("reduced_turnover", opening, recruitment, n_periods=1)
    assert reduced[0].voluntary_turnover_rate == pytest.approx(0.05)

    wave = build_scenario("retirement_wave", opening, recruitment, n_periods=5)
    assert [p.retirement_rate for p in wave] == pytest.approx([0.03, 0.03, 0.03, 0.015, 0.015])


def test_scenario_rate_sum_guard_scales_down():
    # voluntary 0.9 (x1.8 capped) + involuntary 0.08*2 is not used here;
    # force a sum > 1 via contraction-like rates through custom bases.
    periods = build_scenario(
        "custom",
        {"A": 100.0},
        {"A": 1.0},
        base_voluntary=0.8,
        base_involuntary=0.8,
        base_retirement=0.8,
        n_periods=1,
    )
    total = (
        periods[0].voluntary_turnover_rate
        + periods[0].involuntary_turnover_rate
        + periods[0].retirement_rate
    )
    assert total == pytest.approx(1.0)
    # Proportional scaling preserves equality of the three rates.
    assert periods[0].voluntary_turnover_rate == pytest.approx(periods[0].involuntary_turnover_rate)


def test_scenario_promotion_expansion_reconciles_and_is_clipped():
    opening = {level: 100.0 for level in OCCUPATIONAL_LEVELS}
    recruitment = {level: 1.0 for level in OCCUPATIONAL_LEVELS}
    periods = build_scenario("promotion_expansion", opening, recruitment, n_periods=3)
    result = forecast_workforce(opening, periods)
    assert reconcile(result) is True
    total_promotions = sum(
        amount for period in periods for amount in period.promotions.values()
    )
    assert total_promotions > 0.0
    # Promotions go to the next higher level: Unskilled is the lowest
    # level (never a destination) and Top management the highest (never
    # a source).
    assert ("Unskilled", "Semi-skilled") in periods[0].promotions
    for period in periods:
        assert all(dst != "Unskilled" for _src, dst in period.promotions)
        assert all(src != "Top management" for src, _dst in period.promotions)


def test_scenario_custom_uses_overrides():
    periods = build_scenario(
        "custom",
        {"A": 100.0, "B": 10.0},
        {"A": 1.0},
        n_periods=2,
        voluntary_turnover_rate=0.25,
        recruitment_by_level={"A": 4.0, "B": 2.0},
        promotions={("B", "A"): 1.0},
    )
    assert all(p.voluntary_turnover_rate == pytest.approx(0.25) for p in periods)
    assert all(p.recruitment_by_level == {"A": 4.0, "B": 2.0} for p in periods)
    assert all(p.promotions == {("B", "A"): 1.0} for p in periods)


def test_scenario_custom_nested_overrides_dict():
    periods = build_scenario(
        "custom",
        {"A": 100.0},
        {"A": 1.0},
        n_periods=1,
        overrides={"voluntary_turnover_rate": 0.3, "recruitment_by_level": {"A": 7.0}},
    )
    assert periods[0].voluntary_turnover_rate == pytest.approx(0.3)
    assert periods[0].recruitment_by_level == {"A": 7.0}


def test_scenario_unknown_name_raises():
    with pytest.raises(ValueError, match="Unknown scenario"):
        build_scenario("moonshot", {"A": 1.0}, {"A": 1.0})


def test_scenario_zero_periods():
    assert build_scenario("baseline", {"A": 1.0}, {"A": 1.0}, n_periods=0) == []


# ----------------------------------------------------------------- synthetic


def test_synthetic_hospitality_demo():
    demo = hospitality_demo()
    assert demo["label"] == "Synthetic demonstration data — fictional organisation, not real employees"
    total = sum(demo["opening_by_level"].values())
    assert 330 <= total <= 370
    assert list(demo["opening_by_level"].keys()) == OCCUPATIONAL_LEVELS
    assert len(demo["history"]) == 36
    for record in demo["history"]:
        assert set(record) >= {"period", "opening_total", "closing_total", "hires", "exits"}
        assert record["closing_total"] == pytest.approx(
            record["opening_total"] - record["exits"] + record["hires"]
        )
    # Deterministic: a second call reproduces the same history.
    assert hospitality_demo()["history"] == demo["history"]
    # Salaries ascend with seniority.
    salaries = [demo["salary_by_level"][level] for level in OCCUPATIONAL_LEVELS]
    assert salaries == sorted(salaries, reverse=True)
    assert demo["departments"] and all("name" in d and "property" in d for d in demo["departments"])
    assert demo["properties"]
    assert {"voluntary_turnover_rate", "involuntary_turnover_rate", "retirement_rate"} <= set(
        demo["assumptions"]
    )


def test_synthetic_test_datasets():
    datasets = make_test_datasets()
    assert set(datasets) == {
        "small",
        "large",
        "zero_growth",
        "high_turnover",
        "contraction",
        "constrained_promotions",
    }
    for dataset in datasets.values():
        assert set(dataset) >= {
            "label",
            "opening_by_level",
            "salary_by_level",
            "base_recruitment_by_level",
            "assumptions",
        }
    assert sum(datasets["small"]["opening_by_level"].values()) == pytest.approx(25.0, abs=5.0)
    assert sum(datasets["large"]["opening_by_level"].values()) == pytest.approx(2500.0, abs=250.0)

    # Zero-growth: recruitment exactly offsets expected exits per level.
    zero = datasets["zero_growth"]
    rates = zero["assumptions"]
    expected_recruitment = {
        level: count
        * (
            rates["voluntary_turnover_rate"]
            + rates["involuntary_turnover_rate"]
            + rates["retirement_rate"]
        )
        for level, count in zero["opening_by_level"].items()
    }
    assert zero["base_recruitment_by_level"] == pytest.approx(expected_recruitment)

    # The zero-growth dataset really is flat under the engine.
    periods = [
        PeriodAssumptions(
            voluntary_turnover_rate=rates["voluntary_turnover_rate"],
            involuntary_turnover_rate=rates["involuntary_turnover_rate"],
            retirement_rate=rates["retirement_rate"],
            recruitment_by_level=dict(zero["base_recruitment_by_level"]),
        )
    ]
    result = forecast_workforce(zero["opening_by_level"], periods)
    assert result.closing_by_level == pytest.approx(zero["opening_by_level"])


def test_demo_and_datasets_run_through_engine():
    demo = hospitality_demo()
    periods = build_scenario(
        "baseline",
        demo["opening_by_level"],
        demo["base_recruitment_by_level"],
        base_voluntary=demo["assumptions"]["voluntary_turnover_rate"],
        base_involuntary=demo["assumptions"]["involuntary_turnover_rate"],
        base_retirement=demo["assumptions"]["retirement_rate"],
        n_periods=12,
    )
    result = forecast_workforce(demo["opening_by_level"], periods)
    assert reconcile(result) is True
    financial = project_financials(
        result,
        FinancialAssumptions(salary_by_level=demo["salary_by_level"], inflation_rate_per_period=0.02),
    )
    assert financial.total_cost > 0.0
