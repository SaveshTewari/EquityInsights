"""Hand-checked tests for equity_insights.succession.planner.

Core hand case (used by several tests)
---------------------------------------
Opening: {"Senior management": 10, "Skilled technical": 40}.
Two identical periods: retirement_rate=0.10 (other exits 0), no hires,
promotions {("Skilled technical", "Senior management"): 2.0}.

By hand, per period (exits from opening, then promotions):

Period 1: retirements Senior 10*0.10=1.0, Skilled 40*0.10=4.0.
  Post-exit Senior 9.0, Skilled 36.0; promote 2 Skilled->Senior gives
  closing Senior 11.0, Skilled 34.0.

Period 2: retirements Senior 11*0.10=1.1, Skilled 34*0.10=3.4.
  Post-exit Senior 9.9, Skilled 30.6; promote 2 gives
  closing Senior 11.9, Skilled 28.6.

Cumulative over the horizon:
  Senior:  retirements 1.0+1.1=2.1, promotions_in 2+2=4.0,
           opening 10, closing 11.9.
  Skilled: retirements 4.0+3.4=7.4, promotions_in 0.0,
           opening 40, closing 28.6.

Coverage demand proxy per level is
``cumulative_retirements + max(0, opening-closing)``:
  Senior demand  = 2.1 + max(0, 10-11.9) = 2.1.
  Skilled demand = 7.4 + max(0, 40-28.6) = 7.4 + 11.4 = 18.8.
With promotion_readiness_rate=0.5: Senior pipeline = 4.0*0.5 = 2.0,
coverage = 2.0/2.1 ~= 0.952 (medium at threshold 1.0);
Skilled pipeline = 0.0, coverage = 0.0 (high, but not a leadership
level in this config, so not a bottleneck).
"""

import json

import pytest

from equity_insights.core.financial import FinancialAssumptions, project_financials
from equity_insights.core.workforce import PeriodAssumptions, forecast_workforce
from equity_insights.succession import (
    LevelSuccession,
    SuccessionConfig,
    SuccessionReport,
    assess_succession,
    retirement_exposure_by_level,
    succession_summary,
)


def _hand_result():
    period = PeriodAssumptions(
        voluntary_turnover_rate=0.0,
        involuntary_turnover_rate=0.0,
        retirement_rate=0.10,
        recruitment_by_level={},
        promotions={("Skilled technical", "Senior management"): 2.0},
    )
    return forecast_workforce(
        {"Senior management": 10.0, "Skilled technical": 40.0},
        [period, period],
    )


def _hand_config(**overrides):
    kwargs = {
        "leadership_levels": ("Senior management",),
        "critical_levels": (),  # resolves to leadership_levels
        "promotion_readiness_rate": 0.5,
        "readiness_window_periods": 2,
        "high_risk_coverage_threshold": 1.0,
        "training_cost_per_promotion": 1000.0,
    }
    kwargs.update(overrides)
    return SuccessionConfig(**kwargs)


def _by_level(report):
    return {entry.level: entry for entry in report.levels}


def test_hand_case_coverage_risk_and_totals():
    report = assess_succession(_hand_result(), _hand_config())
    levels = _by_level(report)
    assert set(levels) == {"Senior management", "Skilled technical"}

    senior = levels["Senior management"]
    assert senior.opening_headcount == pytest.approx(10.0)
    assert senior.closing_headcount == pytest.approx(11.9)
    assert senior.cumulative_retirements == pytest.approx(2.1)
    assert senior.retirement_exposure == pytest.approx(0.21)
    assert senior.promotions_in_total == pytest.approx(4.0)
    assert senior.pipeline_capacity == pytest.approx(2.0)
    assert senior.coverage_ratio == pytest.approx(2.0 / 2.1)
    assert senior.risk == "medium"  # 0.5 <= coverage < 1.0
    assert senior.bottleneck is False

    skilled = levels["Skilled technical"]
    assert skilled.opening_headcount == pytest.approx(40.0)
    assert skilled.closing_headcount == pytest.approx(28.6)
    assert skilled.cumulative_retirements == pytest.approx(7.4)
    assert skilled.retirement_exposure == pytest.approx(0.185)
    assert skilled.promotions_in_total == pytest.approx(0.0)
    assert skilled.pipeline_capacity == pytest.approx(0.0)
    assert skilled.coverage_ratio == pytest.approx(0.0)
    assert skilled.risk == "high"
    assert skilled.bottleneck is False  # high, but not leadership here

    # Critical levels resolve to ("Senior management",).
    assert report.assumptions["critical_levels"] == ["Senior management"]
    assert report.critical_vacancies_total == pytest.approx(0.0)
    assert report.internal_fill_capacity == pytest.approx(2.0)
    # max(0, (2.1 + 0) - 2.0)
    assert report.external_recruitment_required == pytest.approx(0.1)
    # Config training branch: all-level promotions_in (4.0) * 1000.
    assert report.training_investment_estimate == pytest.approx(4000.0)
    assert report.development_timeline_periods == 2

    # Zero-pipeline-with-retirements warning for Skilled; readiness
    # assumption warning always present; no closing-zero warning.
    assert any(
        "Skilled technical" in warning and "no ready successor pipeline" in warning
        for warning in report.warnings
    )
    assert any("Assumption" in warning for warning in report.warnings)
    assert not any("closes at zero" in warning for warning in report.warnings)


def test_explicit_critical_levels_drive_totals():
    report = assess_succession(
        _hand_result(), _hand_config(critical_levels=("Skilled technical",))
    )
    assert report.assumptions["critical_levels"] == ["Skilled technical"]
    # Skilled: vacancies proxy 40-28.6=11.4; demand 7.4+11.4=18.8.
    assert report.critical_vacancies_total == pytest.approx(11.4)
    assert report.internal_fill_capacity == pytest.approx(0.0)
    assert report.external_recruitment_required == pytest.approx(18.8)


def test_zero_retirements_coverage_99_low_risk():
    # No retirements; 2 promotions Skilled->Senior offset by 2 Skilled
    # hires, so both levels close at/above opening: demand proxy is 0.
    period = PeriodAssumptions(
        retirement_rate=0.0,
        recruitment_by_level={"Skilled technical": 2.0},
        promotions={("Skilled technical", "Senior management"): 2.0},
    )
    result = forecast_workforce(
        {"Senior management": 10.0, "Skilled technical": 40.0}, [period]
    )
    report = assess_succession(result, _hand_config())
    senior = _by_level(report)["Senior management"]
    assert senior.cumulative_retirements == pytest.approx(0.0)
    assert senior.pipeline_capacity == pytest.approx(1.0)
    assert senior.coverage_ratio == 99.0
    assert senior.risk == "low"
    assert senior.bottleneck is False


def test_coverage_at_threshold_is_low():
    # One period: Senior retirements 1.0, promotions_in 2.0 -> pipeline
    # 1.0 at readiness 0.5; closing Senior 11 >= opening 10 so demand
    # is exactly the 1.0 retirement and coverage is exactly 1.0.
    period = PeriodAssumptions(
        retirement_rate=0.10,
        promotions={("Skilled technical", "Senior management"): 2.0},
    )
    result = forecast_workforce(
        {"Senior management": 10.0, "Skilled technical": 40.0}, [period]
    )
    senior = _by_level(assess_succession(result, _hand_config()))[
        "Senior management"
    ]
    assert senior.coverage_ratio == pytest.approx(1.0)
    assert senior.risk == "low"


def test_zero_pipeline_with_retirements_high_risk_and_external():
    period = PeriodAssumptions(retirement_rate=0.10)
    result = forecast_workforce(
        {"Senior management": 10.0, "Skilled technical": 40.0}, [period]
    )
    report = assess_succession(result, _hand_config())
    senior = _by_level(report)["Senior management"]
    # Senior: retirements 1.0, closing 9.0, pipeline 0.0,
    # demand 1.0 + max(0, 10-9)=2.0, coverage 0 -> high + bottleneck.
    assert senior.cumulative_retirements == pytest.approx(1.0)
    assert senior.pipeline_capacity == pytest.approx(0.0)
    assert senior.coverage_ratio == pytest.approx(0.0)
    assert senior.risk == "high"
    assert senior.bottleneck is True
    assert report.external_recruitment_required == pytest.approx(2.0)
    assert report.external_recruitment_required > 0.0
    assert report.internal_fill_capacity == pytest.approx(0.0)
    assert any(
        "Senior management" in warning and "no ready successor pipeline" in warning
        for warning in report.warnings
    )


def test_training_estimate_financial_branch():
    result = _hand_result()
    financial = project_financials(
        result,
        FinancialAssumptions(
            salary_by_level={},
            training_cost_per_employee=100.0,
        ),
    )
    # Financial training per period = closing_total * 100:
    # period 1 closing total 45.0 -> 4500; period 2 total 40.5 -> 4050.
    report = assess_succession(
        result, _hand_config(), financial_result=financial
    )
    assert report.training_investment_estimate == pytest.approx(8550.0)
    assert (
        report.assumptions["training_source"] == "financial_result.training_cost"
    )


def test_retirement_exposure_by_level_helper():
    exposure = retirement_exposure_by_level(_hand_result())
    assert exposure["Senior management"] == pytest.approx(0.21)
    assert exposure["Skilled technical"] == pytest.approx(0.185)

    # Level introduced by recruitment has initial opening 0 -> 0.0.
    period = PeriodAssumptions(recruitment_by_level={"Skilled technical": 5.0})
    result = forecast_workforce({"Senior management": 10.0}, [period])
    exposure = retirement_exposure_by_level(result)
    assert exposure["Senior management"] == pytest.approx(0.0)
    assert exposure["Skilled technical"] == 0.0


def test_empty_forecast_no_periods_zeros_no_crash():
    result = forecast_workforce(
        {"Senior management": 10.0, "Skilled technical": 40.0}, []
    )
    report = assess_succession(result, _hand_config())
    levels = _by_level(report)
    assert levels["Senior management"].opening_headcount == pytest.approx(10.0)
    assert levels["Senior management"].closing_headcount == pytest.approx(10.0)
    assert levels["Skilled technical"].closing_headcount == pytest.approx(40.0)
    for entry in report.levels:
        assert entry.cumulative_retirements == 0.0
        assert entry.promotions_in_total == 0.0
        assert entry.pipeline_capacity == 0.0
        assert entry.coverage_ratio == 99.0
        assert entry.risk == "low"
        assert entry.bottleneck is False
    assert report.critical_vacancies_total == 0.0
    assert report.internal_fill_capacity == 0.0
    assert report.external_recruitment_required == 0.0
    assert report.training_investment_estimate == 0.0
    json.dumps(succession_summary(report), allow_nan=False)

    # Completely empty opening with the default config also must not crash.
    empty = assess_succession(forecast_workforce({}, []))
    assert empty.critical_vacancies_total == 0.0
    assert empty.external_recruitment_required == 0.0
    assert all(entry.opening_headcount == 0.0 for entry in empty.levels)
    json.dumps(succession_summary(empty), allow_nan=False)


def test_missing_leadership_level_included_with_zero_warning():
    # Default config leadership includes "Top management", absent here.
    result = forecast_workforce({"Senior management": 10.0}, [])
    report = assess_succession(result)
    levels = _by_level(report)
    assert "Top management" in levels
    assert levels["Top management"].opening_headcount == 0.0
    assert levels["Top management"].closing_headcount == 0.0
    assert any(
        "Top management" in warning and "closes at zero" in warning
        for warning in report.warnings
    )
    assert report.assumptions["critical_levels"] == [
        "Top management",
        "Senior management",
    ]


def test_succession_summary_json_serializable_and_inf_capped():
    report = assess_succession(_hand_result(), _hand_config())
    summary = succession_summary(report)
    encoded = json.dumps(summary, allow_nan=False)
    decoded = json.loads(encoded)
    assert decoded["development_timeline_periods"] == 2
    senior = {e["level"]: e for e in decoded["levels"]}["Senior management"]
    assert senior["coverage_ratio"] == pytest.approx(2.0 / 2.1)
    assert senior["critical_vacancies"] == pytest.approx(0.0)
    skilled = {e["level"]: e for e in decoded["levels"]}["Skilled technical"]
    assert skilled["critical_vacancies"] == pytest.approx(11.4)
    assert decoded["assumptions"]["critical_levels"] == ["Senior management"]

    # Manually built report with inf coverage: summary caps it at 99.0.
    manual = SuccessionReport(
        levels=[
            LevelSuccession(
                level="Senior management",
                opening_headcount=10.0,
                closing_headcount=9.0,
                cumulative_retirements=1.0,
                retirement_exposure=0.1,
                promotions_in_total=0.0,
                pipeline_capacity=0.0,
                coverage_ratio=float("inf"),
                risk="high",
                bottleneck=True,
            )
        ],
        critical_vacancies_total=1.0,
        internal_fill_capacity=0.0,
        external_recruitment_required=2.0,
        training_investment_estimate=0.0,
        development_timeline_periods=1,
        warnings=[],
        assumptions={"leadership_levels": ("Senior management",)},
    )
    manual_summary = succession_summary(manual)
    assert manual_summary["levels"][0]["coverage_ratio"] == 99.0
    assert manual_summary["levels"][0]["critical_vacancies"] == pytest.approx(1.0)
    json.dumps(manual_summary, allow_nan=False)


@pytest.mark.parametrize(
    "overrides",
    [
        {"promotion_readiness_rate": -0.1},
        {"promotion_readiness_rate": 1.5},
        {"promotion_readiness_rate": float("nan")},
        {"high_risk_coverage_threshold": -1.0},
        {"training_cost_per_promotion": -5.0},
        {"readiness_window_periods": -1},
        {"readiness_window_periods": 1.5},
        {"leadership_levels": "Senior management"},
        {"leadership_levels": ("Senior management", 123)},
        {"critical_levels": ("",)},
    ],
)
def test_invalid_config_raises(overrides):
    config = _hand_config(**overrides)
    with pytest.raises(ValueError):
        assess_succession(_hand_result(), config)


def test_none_result_and_config_raise():
    with pytest.raises(ValueError):
        assess_succession(None, _hand_config())
    with pytest.raises(ValueError):
        assess_succession(_hand_result(), None)
    with pytest.raises(ValueError):
        retirement_exposure_by_level(None)
    with pytest.raises(ValueError):
        succession_summary(None)
