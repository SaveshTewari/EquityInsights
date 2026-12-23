"""Hand-verifiable tests for equity_insights.core.stress.

Base hand case used throughout (1 level "A", 2 periods):
  opening {"A": 100}; each period voluntary 0.10, recruitment {"A": 10}.
  Baseline forecast: P0 closing 100-10+10=100, P1 closing 100.
  Financials: salary A=1000, recruitment 100/hire, onboarding 10/hire,
  training 50/employee, replacement 200/exit, inflation 0.
  Baseline per period: remuneration 100*1000=100000, recruitment 1000,
  onboarding 100, training 5000, replacement 10*200=2000 -> 108100.
  Baseline total 216200; person-periods 200 -> cost/output 1081.
"""

from __future__ import annotations

import copy
from dataclasses import replace

import pytest

from equity_insights.core.financial import FinancialAssumptions
from equity_insights.core.stress import (
    STRESS_PRESETS,
    StressAssumptions,
    StressPeriodResult,
    StressReport,
    apply_stress,
    compare_stress_reports,
    run_stress_test,
)
from equity_insights.core.workforce import PeriodAssumptions, forecast_workforce


def _base_case():
    opening = {"A": 100.0}
    periods = [
        PeriodAssumptions(
            voluntary_turnover_rate=0.10,
            recruitment_by_level={"A": 10.0},
        )
        for _ in range(2)
    ]
    financial = FinancialAssumptions(
        salary_by_level={"A": 1000.0},
        recruitment_cost_per_hire=100.0,
        onboarding_cost_per_hire=10.0,
        training_cost_per_employee=50.0,
        replacement_cost_per_exit=200.0,
        inflation_rate_per_period=0.0,
    )
    return opening, periods, financial


def test_neutral_stress_equals_baseline_exactly():
    opening, periods, financial = _base_case()
    report = run_stress_test(opening, periods, financial, StressAssumptions())
    assert report.baseline_total == 216200.0
    assert report.stressed_total == 216200.0
    assert report.total_delta == 0.0
    assert report.delta_percent == 0.0
    assert report.budget_excess == 0.0
    assert report.shortfall_total == 0.0
    assert report.cost_per_output_baseline == 1081.0
    assert report.cost_per_output_stressed == 1081.0
    assert report.preset_name is None
    for period in report.periods:
        assert period.cost_delta == 0.0
        assert period.baseline_closing == period.stressed_closing == 100.0


def test_apply_stress_does_not_mutate_inputs():
    opening, periods, financial = _base_case()
    periods_before = copy.deepcopy(periods)
    financial_before = copy.deepcopy(financial)
    stress = StressAssumptions(
        inflation_shock=0.03,
        wage_escalation_shock=0.01,
        turnover_multiplier=2.0,
        hiring_freeze=True,
        training_budget_change_fraction=0.5,
    )
    stressed_periods, stressed_financial = apply_stress(periods, financial, stress)
    assert periods == periods_before
    assert financial == financial_before
    # Deep-ish copies: new objects / dicts, not aliases of the inputs.
    assert stressed_periods[0] is not periods[0]
    assert stressed_periods[0].recruitment_by_level is not periods[0].recruitment_by_level
    assert stressed_financial.salary_by_level is not financial.salary_by_level
    stressed_financial.salary_by_level["A"] = -1.0
    assert financial.salary_by_level["A"] == 1000.0
    # Transformed values: turnover x2, recruitment frozen to zero (keys kept).
    assert stressed_periods[0].voluntary_turnover_rate == pytest.approx(0.20)
    assert stressed_periods[0].recruitment_by_level == {"A": 0.0}


def test_apply_stress_financial_multipliers_hand_case():
    _, periods, financial = _base_case()
    financial.inflation_rate_per_period = 0.02
    stress = StressAssumptions(
        inflation_shock=0.03,
        wage_escalation_shock=0.01,
        recruitment_cost_multiplier=1.5,
        replacement_cost_multiplier=0.5,
        training_budget_change_fraction=0.5,
    )
    _, stressed_financial = apply_stress(periods, financial, stress)
    # 0.02 + 0.03 + 0.01 (wage escalation folded into inflation as a proxy).
    assert stressed_financial.inflation_rate_per_period == pytest.approx(0.06)
    assert stressed_financial.recruitment_cost_per_hire == 150.0
    assert stressed_financial.replacement_cost_per_exit == 100.0
    assert stressed_financial.training_cost_per_employee == 75.0
    assert stressed_financial.onboarding_cost_per_hire == 10.0  # unchanged
    assert stressed_financial.salary_by_level == {"A": 1000.0}


def test_hiring_freeze_hand_case_with_shortfall_cost():
    opening, periods, financial = _base_case()
    stress = StressAssumptions(
        hiring_freeze=True,
        staffing_shortfall_cost_per_vacancy=100.0,
    )
    report = run_stress_test(opening, periods, financial, stress)
    # Stressed closings: P0 100-10+0=90, P1 90-9+0=81 (hires zeroed).
    assert [p.stressed_closing for p in report.periods] == [90.0, 81.0]
    assert [p.baseline_closing for p in report.periods] == [100.0, 100.0]
    # Engine totals: P0 90000+4500+2000=96500; P1 81000+4050+1800=86850.
    assert [p.stressed_total_cost for p in report.periods] == [96500.0, 86850.0]
    assert report.stressed_total == 183350.0
    assert report.baseline_total == 216200.0
    assert report.total_delta == -32850.0
    assert report.delta_percent == pytest.approx(100.0 * -32850.0 / 216200.0)
    # Vacancies 10 and 19 at 100 each; headline totals exclude the proxy.
    assert [p.shortfall_cost for p in report.periods] == [1000.0, 1900.0]
    assert [p.stressed_total_with_shortfall for p in report.periods] == [97500.0, 88750.0]
    assert report.shortfall_total == 2900.0


def test_inflation_shock_raises_later_period_remuneration_monotonically():
    opening, periods, financial = _base_case()
    report = run_stress_test(
        opening, periods, financial, StressAssumptions(inflation_shock=0.10)
    )
    # Period 0 is uninflated in both runs; period 1 remuneration x1.10:
    # 110000 + 8100 other costs = 118100, above its own period 0 and baseline.
    assert report.periods[0].stressed_total_cost == 108100.0
    assert report.periods[1].stressed_total_cost == pytest.approx(118100.0)
    assert report.periods[1].stressed_total_cost > report.periods[0].stressed_total_cost
    assert report.periods[1].cost_delta == pytest.approx(10000.0)
    assert report.periods[1].cost_delta > report.periods[0].cost_delta == 0.0


def test_wage_escalation_is_remuneration_inflation_proxy():
    _, periods, financial = _base_case()
    _, stressed_financial = apply_stress(
        periods, financial, StressAssumptions(wage_escalation_shock=0.05)
    )
    assert stressed_financial.inflation_rate_per_period == pytest.approx(0.05)
    assert stressed_financial.salary_by_level == financial.salary_by_level


def test_budget_cap_excess_hand_case():
    opening, periods, financial = _base_case()
    # Inflation shock: stressed total 108100 + 118100 = 226200.
    # Budget reduction 0.10 -> cap 216200*0.9 = 194580, excess 31620.
    report = run_stress_test(
        opening,
        periods,
        financial,
        StressAssumptions(inflation_shock=0.10, budget_reduction_fraction=0.10),
    )
    assert report.stressed_total == 226200.0
    assert report.budget_baseline_total == 216200.0
    assert report.budget_stressed_total == pytest.approx(194580.0)  # the cap
    assert report.budget_excess == pytest.approx(31620.0)

    # Under the cap the excess floors at zero (freeze stressed total 183350).
    under = run_stress_test(
        opening,
        periods,
        financial,
        StressAssumptions(hiring_freeze=True, budget_reduction_fraction=0.10),
    )
    assert under.budget_excess == 0.0


def test_productivity_cost_per_output_hand_arithmetic():
    opening, periods, financial = _base_case()
    report = run_stress_test(
        opening, periods, financial, StressAssumptions(productivity_index=2.0)
    )
    # Productivity touches only this metric: totals and closings unchanged.
    assert report.stressed_total == report.baseline_total == 216200.0
    assert report.total_delta == 0.0
    # CPO stressed = 216200 / ((100+100) * 2.0) = 540.5; baseline /200 = 1081.
    assert report.cost_per_output_baseline == 1081.0
    assert report.cost_per_output_stressed == pytest.approx(540.5)


def test_turnover_multiplier_clipping_and_rescale():
    opening = {"A": 100.0}
    periods = [
        PeriodAssumptions(
            voluntary_turnover_rate=0.6,
            involuntary_turnover_rate=0.3,
            retirement_rate=0.05,
        )
    ]
    financial = FinancialAssumptions(salary_by_level={"A": 1000.0})
    stressed_periods, _ = apply_stress(
        periods, financial, StressAssumptions(turnover_multiplier=2.0)
    )
    p = stressed_periods[0]
    # Raw 1.2/0.6/0.05 -> clip voluntary to 1.0 -> sum 1.65 -> scale by 1/1.65.
    assert p.voluntary_turnover_rate == pytest.approx(1.0 / 1.65)
    assert p.involuntary_turnover_rate == pytest.approx(0.6 / 1.65)
    assert p.retirement_rate == pytest.approx(0.05 / 1.65)
    rate_sum = (
        p.voluntary_turnover_rate + p.involuntary_turnover_rate + p.retirement_rate
    )
    assert rate_sum <= 1.0 + 1e-12
    # The forecast engine accepts the rescaled triple without raising.
    result = forecast_workforce(opening, stressed_periods)
    assert result.closing_total == pytest.approx(0.0)


def test_turnover_multiplier_zero_zeroes_voluntary_and_involuntary():
    periods = [
        PeriodAssumptions(
            voluntary_turnover_rate=0.10,
            involuntary_turnover_rate=0.02,
            retirement_rate=0.01,
        )
    ]
    financial = FinancialAssumptions(salary_by_level={"A": 1000.0})
    stressed_periods, _ = apply_stress(
        periods, financial, StressAssumptions(turnover_multiplier=0.0)
    )
    assert stressed_periods[0].voluntary_turnover_rate == 0.0
    assert stressed_periods[0].involuntary_turnover_rate == 0.0
    assert stressed_periods[0].retirement_rate == pytest.approx(0.01)


def test_presets_all_construct_valid_and_directional():
    assert set(STRESS_PRESETS) == {
        "downturn",
        "high_inflation",
        "wage_pressure",
        "hiring_freeze",
        "expansion",
        "austerity",
    }
    for preset in STRESS_PRESETS.values():
        assert isinstance(preset, StressAssumptions)
        # replace() re-runs construction/validation on equal values.
        assert replace(preset) == preset
    assert STRESS_PRESETS["high_inflation"].inflation_shock > 0.0
    assert STRESS_PRESETS["wage_pressure"].wage_escalation_shock > 0.0
    assert STRESS_PRESETS["hiring_freeze"].hiring_freeze is True
    assert STRESS_PRESETS["austerity"].budget_reduction_fraction > 0.0
    assert STRESS_PRESETS["downturn"].turnover_multiplier > 1.0
    assert STRESS_PRESETS["expansion"].productivity_index > 1.0


def test_preset_name_detection_and_override():
    opening, periods, financial = _base_case()
    detected = run_stress_test(opening, periods, financial, STRESS_PRESETS["high_inflation"])
    assert detected.preset_name == "high_inflation"
    neutral = run_stress_test(opening, periods, financial, StressAssumptions())
    assert neutral.preset_name is None
    explicit = run_stress_test(
        opening, periods, financial, StressAssumptions(), preset_name="custom_label"
    )
    assert explicit.preset_name == "custom_label"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"recruitment_cost_multiplier": 0.0},
        {"recruitment_cost_multiplier": -1.0},
        {"replacement_cost_multiplier": 0.0},
        {"productivity_index": 0.0},
        {"productivity_index": -2.0},
        {"turnover_multiplier": -0.5},
        {"budget_reduction_fraction": -0.01},
        {"budget_reduction_fraction": 0.96},
        {"training_budget_change_fraction": -0.91},
        {"training_budget_change_fraction": 2.01},
        {"staffing_shortfall_cost_per_vacancy": -1.0},
        {"inflation_shock": float("inf")},
        {"wage_escalation_shock": float("nan")},
        {"hiring_freeze": "yes"},
        {"recruitment_cost_multiplier": True},
    ],
)
def test_invalid_stress_assumptions_raise(kwargs):
    with pytest.raises(ValueError):
        StressAssumptions(**kwargs)


def test_mutated_invalid_stress_still_raises_in_apply_stress():
    _, periods, financial = _base_case()
    stress = StressAssumptions()
    stress.recruitment_cost_multiplier = 0.0  # bypasses __post_init__
    with pytest.raises(ValueError):
        apply_stress(periods, financial, stress)


def test_negative_stressed_inflation_raises():
    _, periods, financial = _base_case()
    financial.inflation_rate_per_period = 0.05
    with pytest.raises(ValueError):
        apply_stress(
            periods, financial, StressAssumptions(inflation_shock=-0.10)
        )


def test_compare_stress_reports_hand_case():
    baseline = StressReport(
        periods=[
            StressPeriodResult(index=0, baseline_total_cost=100.0, stressed_total_cost=100.0),
            StressPeriodResult(index=1, baseline_total_cost=100.0, stressed_total_cost=100.0),
        ],
        baseline_total=200.0,
        stressed_total=200.0,
    )
    stressed = StressReport(
        periods=[
            StressPeriodResult(
                index=0,
                baseline_total_cost=100.0,
                stressed_total_cost=120.0,
                cost_delta=20.0,
                shortfall_cost=5.0,
                stressed_total_with_shortfall=125.0,
            ),
            StressPeriodResult(
                index=1,
                baseline_total_cost=100.0,
                stressed_total_cost=90.0,
                cost_delta=-10.0,
                shortfall_cost=0.0,
                stressed_total_with_shortfall=90.0,
            ),
        ],
        baseline_total=200.0,
        stressed_total=210.0,
    )
    result = compare_stress_reports(baseline, stressed)
    # total_delta = 210 - 200 = 10; percent 5.0; worst period index 0 (+20).
    assert result == {
        "total_delta": 10.0,
        "delta_percent": 5.0,
        "worst_period_index": 0,
        "shortfall_total": 5.0,
    }


def test_compare_stress_reports_empty_periods():
    result = compare_stress_reports(StressReport(), StressReport())
    assert result["worst_period_index"] is None
    assert result["total_delta"] == 0.0
    assert result["delta_percent"] == 0.0
    assert result["shortfall_total"] == 0.0


def test_empty_periods_report_is_zeroed():
    financial = FinancialAssumptions(salary_by_level={"A": 1000.0})
    report = run_stress_test({"A": 100.0}, [], financial, StressAssumptions())
    assert report.periods == []
    assert report.baseline_total == 0.0
    assert report.stressed_total == 0.0
    assert report.delta_percent == 0.0
    assert report.budget_excess == 0.0
    assert report.cost_per_output_baseline == 0.0
    assert report.cost_per_output_stressed == 0.0
