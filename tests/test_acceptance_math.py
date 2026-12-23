"""Independent acceptance examples, using fictional aggregate counts only."""
import math

import pytest

from equity_insights.core.transitions import apply_transitions, check_conservation
from equity_insights.core.workforce import PeriodAssumptions, forecast_workforce, reconcile, representation_shares
from equity_insights.stats.backtesting import backtest, calibration_diagnostics
from equity_insights.stats.calibration import prediction_interval_coverage, estimate_turnover_parameters
from equity_insights.stats.montecarlo import SimulationConfig, simulate_workforce, sensitivity_analysis
from equity_insights.stats.shocks import ShockConfig


def test_large_finite_statistics():
    assert representation_shares({"A": 1e308, "B": 1e308}) == {"A": .5, "B": .5}
    assert backtest([3e200, 4e200], [0, 0]).rmse == pytest.approx(5e200 / math.sqrt(2))
    assert backtest([1e-200], [0]).rmse == pytest.approx(1e-200, abs=0)
    assert not check_conservation({"A": 1e308, "B": 1e308}, 1)


def test_two_levels_growth_contraction_reconcile():
    period = PeriodAssumptions(voluntary_turnover_rate=.1, involuntary_turnover_rate=.05,
        retirement_rate=.05, promotions={("A", "B"): 7}, recruitment_by_level={"A": 10, "B": 4})
    result = forecast_workforce({"A": 100, "B": 20}, [period])
    # 100 - 20 - 7 + 10 = 83. 20 - 4 + 7 + 4 = 27.
    assert result.closing_by_level == {"A": 83, "B": 27}
    assert result.closing_total == 110 and reconcile(result)
    mass = apply_transitions({"A": 100, "B": 20}, {
        "A": {"A": .73, "B": .07, "EXIT": .2}, "B": {"B": .8, "EXIT": .2}})
    assert mass == {"A": 73, "B": 23, "EXIT": 24}
    assert check_conservation(120, mass)
    assert not check_conservation({"A": -1, "B": 2}, 1)


def test_probability_boundaries_shock_and_diagnostics():
    config = SimulationConfig(n_sims=50, n_periods=2, seed=0, turnover_sd=0,
        recruitment_sd_fraction=0, shock=ShockConfig(enabled=True, persistence=.4))
    base = PeriodAssumptions(recruitment_by_level={"A": 5})
    result = simulate_workforce({"A": 10}, base, config)
    assert result.periods[-1].closing_total_p5 == result.periods[-1].closing_total_p95 == 20
    assert result.probability_below(20) == 0 and result.probability_at_least(20) == 1
    assert result.probability_at_least(20.01) == 0
    assert sensitivity_analysis({"A": 10}, base, config)["retirement_rate"] == 0
    for fn in (result.probability_below, result.probability_at_least):
        with pytest.raises(ValueError):
            fn(math.nan)
    result.periods[-1].closing_total_p5 = 21
    with pytest.raises(ValueError):
        calibration_diagnostics(result, 20)


def test_pooled_rates_and_coverage():
    rows = [dict(opening=n, voluntary_exits=v, involuntary_exits=0, retirements=0, hires=h)
            for n, v, h in [(10, 4, 2), (90, 6, 3), (0, 0, 5)]]
    pooled = estimate_turnover_parameters(rows)
    assert pooled["voluntary_rate"] == pooled["hire_ratio"] == .1
    assert estimate_turnover_parameters(rows[-1:])["hire_ratio"] is None
    assert prediction_interval_coverage([1, 3, 9], [1, 2, 4], [3, 3, 7]) == {
        "coverage": 2/3, "n": 3, "misses_below": 0, "misses_above": 1, "mean_width": 2}


def test_reconciliation_rejects_nonfinite_totals_and_impossible_flows():
    result = forecast_workforce({"A": 1, "B": 1}, [PeriodAssumptions()])
    row = result.records[0]
    row.closing_total = math.inf
    assert not reconcile(result)
    row.closing_total = 2
    row.index = .2
    assert not reconcile(result)
    row.index = 0
    row.opening_by_level["A"] = None
    assert not reconcile(result)
    row.opening_by_level["A"] = 1
    # Circular transfers net to zero but both levels send more than they have.
    row.promotion_in_by_level = row.promotion_out_by_level = {"A": 2, "B": 2}
    assert not reconcile(result)


def test_forecast_and_cost_overflow_and_component_mismatch():
    from equity_insights.core.financial import project_financials, FinancialAssumptions
    with pytest.raises(ValueError):
        forecast_workforce({"A": 1e308, "B": 1e308}, [])
    with pytest.raises(ValueError):
        forecast_workforce({"A": 1e308}, [PeriodAssumptions(recruitment_by_level={"A": 1e308})])
    result = forecast_workforce({"A": 2}, [PeriodAssumptions()])
    with pytest.raises(ValueError):
        project_financials(result, FinancialAssumptions(salary_by_level={"A": 1e308}))
    result.records[0].closing_total = 3
    with pytest.raises(ValueError):
        project_financials(result, FinancialAssumptions(salary_by_level={"A": 40}, training_cost_per_employee=5))


def test_seasonal_multiple_origins_and_repeated_horizon():
    from equity_insights.stats.calibration import rolling_origin_backtest, seasonal_naive_forecast

    history = [3, 8, 5, 7, 4, 9, 2, 6, 1]
    result = rolling_origin_backtest(history, seasonal_naive_forecast, 3, 4, 2, season=2)
    # Origin 3 repeats 8,5 and origin 5 repeats 7,4. Score all eight pairs.
    assert [row["forecast"] for row in result["origins"]] == [[8, 5, 8, 5], [7, 4, 7, 4]]
    errors = [1, 1, -1, 3, -2, 2, 1, 3]
    assert result["metrics"]["bias"] == pytest.approx(sum(errors) / 8)
    assert result["metrics"]["rmse"] == pytest.approx(math.sqrt(sum(e**2 for e in errors) / 8))
    for invalid in (None, 0, True, 4):
        with pytest.raises(ValueError):
            rolling_origin_backtest(history, seasonal_naive_forecast, 3, season=invalid)


def test_skill_overflow_is_rejected():
    from equity_insights.stats.calibration import compare_to_naive

    with pytest.raises(ValueError):
        compare_to_naive({"rmse": 1e200}, {"rmse": 1e-200})
