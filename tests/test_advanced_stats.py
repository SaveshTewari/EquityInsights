"""Tests for v0.2 advanced stats: distributions, backtesting, calibration.

Simulation counts are kept <= 500 (resource rule). The golden-value
test below locks the v0.1 RNG stream: with the new options at their
defaults the seeded output must be bit-identical to v0.1.0.
"""

import math

import pytest

from equity_insights.core.workforce import PeriodAssumptions
from equity_insights.stats.backtesting import (
    BacktestMetrics,
    backtest,
    calibration_diagnostics,
)
from equity_insights.stats.montecarlo import (
    PeriodDistribution,
    SimulationConfig,
    SimulationResult,
    sensitivity_ranking,
    simulate_workforce,
)

OPENING = {"junior": 200.0, "senior": 80.0}


def make_base(**overrides):
    kwargs = {
        "voluntary_turnover_rate": 0.08,
        "involuntary_turnover_rate": 0.02,
        "retirement_rate": 0.02,
        "recruitment_by_level": {"junior": 30.0, "senior": 5.0},
        "promotions": {("junior", "senior"): 10.0},
    }
    kwargs.update(overrides)
    return PeriodAssumptions(**kwargs)


def make_config(**overrides):
    kwargs = {
        "n_sims": 200,
        "seed": 42,
        "turnover_sd": 0.02,
        "recruitment_sd_fraction": 0.15,
        "n_periods": 12,
    }
    kwargs.update(overrides)
    return SimulationConfig(**kwargs)


# --------------------------------------------------------------------------
# RNG-stream compatibility with v0.1.0 (defaults preserve behaviour EXACTLY)
# --------------------------------------------------------------------------

# Captured from v0.1.0 code (before the v0.2 fields existed) for
# OPENING/make_base() with n_sims=200, seed=42, turnover_sd=0.02,
# recruitment_sd_fraction=0.15, n_periods=12.
_V01_GOLDEN = [
    # p5, p50, p95, mean, std per period
    (264.95, 281.0, 294.0, 280.54, 9.26112304205057),
    (265.0, 282.0, 302.04999999999995, 282.145, 11.919898279767324),
    (264.95, 283.0, 305.15, 284.41, 12.655113590956029),
    (261.95, 284.0, 308.04999999999995, 284.105, 13.844998194293849),
    (262.0, 286.0, 308.09999999999997, 285.765, 14.823959491310006),
    (265.0, 288.0, 312.0, 287.27, 14.63376574911598),
    (263.0, 289.0, 314.09999999999997, 288.165, 15.507990682225726),
    (262.0, 289.5, 314.0, 289.055, 15.753157619982098),
    (265.95, 291.5, 314.04999999999995, 290.59, 15.481986306672669),
    (263.0, 292.0, 319.0, 291.64, 16.298785230807848),
    (265.0, 293.0, 319.0, 291.84, 16.118759257461477),
    (263.85, 291.0, 320.0, 291.51, 16.87453406764169),
]


def test_default_config_reproduces_v01_rng_stream_exactly():
    result = simulate_workforce(dict(OPENING), make_base(), make_config())
    assert len(result.periods) == len(_V01_GOLDEN)
    for period, (p5, p50, p95, mean, std) in zip(result.periods, _V01_GOLDEN):
        assert period.closing_total_p5 == p5
        assert period.closing_total_p50 == p50
        assert period.closing_total_p95 == p95
        assert period.closing_total_mean == mean
        assert period.closing_total_std == std
    assert result.probability_at_least(250.0) == 0.995


def test_explicit_v02_defaults_match_implicit_defaults():
    implicit = simulate_workforce(dict(OPENING), make_base(), make_config(n_periods=3))
    explicit_cfg = make_config(
        n_periods=3,
        stochastic_promotions=False,
        promotion_sd_fraction=0.25,
        recruitment_distribution="gaussian",
        negbin_dispersion=2.0,
    )
    explicit = simulate_workforce(dict(OPENING), make_base(), explicit_cfg)
    assert [p.closing_total_mean for p in implicit.periods] == [
        p.closing_total_mean for p in explicit.periods
    ]
    assert [p.closing_total_std for p in implicit.periods] == [
        p.closing_total_std for p in explicit.periods
    ]


# --------------------------------------------------------------------------
# Poisson / negative-binomial recruitment
# --------------------------------------------------------------------------

def _recruitment_only_result(distribution, **config_overrides):
    """Zero exits: opening 0 + Poisson/NegBin hires of mean 20 x 4 periods."""
    base = PeriodAssumptions(recruitment_by_level={"A": 20.0})
    kwargs = {
        "n_sims": 500,
        "seed": 42,
        "turnover_sd": 0.0,
        "recruitment_sd_fraction": 0.0,
        "n_periods": 4,
        "recruitment_distribution": distribution,
    }
    kwargs.update(config_overrides)
    return simulate_workforce({"A": 0.0}, base, SimulationConfig(**kwargs))


def test_poisson_recruitment_mean_approximates_deterministic():
    result = _recruitment_only_result("poisson")
    assert result.deterministic_closing_total == 80.0  # 20 hires x 4 periods
    final = result.periods[-1]
    # Final total is ~Poisson(80): sd ~8.9, SE of the 500-sim mean ~0.4,
    # so a +-5 band is >10 SE -- a sane band, not a fitted one.
    assert abs(final.closing_total_mean - result.deterministic_closing_total) <= 5.0
    assert final.closing_total_std > 0.0
    assert final.closing_total_p5 < final.closing_total_p50 < final.closing_total_p95


def test_poisson_recruitment_reproducible_same_seed():
    first = _recruitment_only_result("poisson")
    second = _recruitment_only_result("poisson")
    assert first.periods[-1].closing_total_mean == second.periods[-1].closing_total_mean
    assert first.periods[-1].closing_total_std == second.periods[-1].closing_total_std


def test_negbin_recruitment_is_overdispersed_relative_to_poisson():
    poisson = _recruitment_only_result("poisson")
    negbin = _recruitment_only_result("negbin")
    # Same seed/config otherwise. Theory: Poisson final var = 80 (sd ~8.9);
    # NegBin (dispersion 2) per-period var = 20 + 20^2/2 = 220, final
    # var = 880 (sd ~29.7) -- a >3x sd ratio, so >2x is a safe bound.
    assert negbin.periods[-1].closing_total_std > 2.0 * poisson.periods[-1].closing_total_std
    # Both preserve the mean (planned hires).
    assert abs(poisson.periods[-1].closing_total_mean - 80.0) <= 5.0
    assert abs(negbin.periods[-1].closing_total_mean - 80.0) <= 10.0


def test_negbin_zero_base_hire_stays_zero():
    base = PeriodAssumptions(recruitment_by_level={"A": 0.0})
    config = SimulationConfig(
        n_sims=50, seed=42, turnover_sd=0.0, recruitment_sd_fraction=0.0,
        n_periods=3, recruitment_distribution="negbin",
    )
    result = simulate_workforce({"A": 100.0}, base, config)
    for period in result.periods:
        assert period.closing_total_mean == 100.0
        assert period.closing_total_std == 0.0


def test_invalid_recruitment_distribution_raises_before_drawing():
    for bad in ("normal", "bogus", "", "POISSON", None, 42):
        with pytest.raises(ValueError):
            simulate_workforce(
                dict(OPENING), make_base(),
                make_config(n_sims=10, n_periods=2, recruitment_distribution=bad),
            )
    # Validation happens even when there is nothing to recruit into.
    with pytest.raises(ValueError):
        simulate_workforce(
            {"A": 10.0},
            PeriodAssumptions(recruitment_by_level={}),
            make_config(n_sims=10, n_periods=2, recruitment_distribution="bogus"),
        )


def test_invalid_negbin_dispersion_raises():
    for bad in (0.0, -1.0, float("inf")):
        with pytest.raises(ValueError):
            simulate_workforce(
                dict(OPENING), make_base(),
                make_config(
                    n_sims=10, n_periods=2,
                    recruitment_distribution="negbin", negbin_dispersion=bad,
                ),
            )


# --------------------------------------------------------------------------
# Stochastic promotions
# --------------------------------------------------------------------------

def test_stochastic_promotions_reproducible_and_non_negative():
    config = make_config(n_sims=200, n_periods=6, stochastic_promotions=True)
    first = simulate_workforce(dict(OPENING), make_base(), config)
    second = simulate_workforce(dict(OPENING), make_base(), config)
    assert [p.closing_total_mean for p in first.periods] == [
        p.closing_total_mean for p in second.periods
    ]
    assert [p.by_level_p50 for p in first.periods] == [
        p.by_level_p50 for p in second.periods
    ]
    for period in first.periods:
        assert period.closing_total_p5 >= 0.0
        assert period.closing_total_mean >= 0.0
        for level in OPENING:
            assert period.by_level_p5[level] >= 0.0
            assert period.by_level_p50[level] >= 0.0
    # A different seed changes the draws (seeded, deterministic check).
    other = simulate_workforce(
        dict(OPENING), make_base(),
        make_config(n_sims=200, n_periods=6, seed=99, stochastic_promotions=True),
    )
    assert [p.closing_total_mean for p in other.periods] != [
        p.closing_total_mean for p in first.periods
    ]


def test_stochastic_promotions_zero_sd_matches_deterministic_promotions():
    # No other noise sources draw, so sd=0 stochastic == deterministic here.
    base = make_base(
        voluntary_turnover_rate=0.0, involuntary_turnover_rate=0.0,
        retirement_rate=0.0, recruitment_by_level={"junior": 30.0, "senior": 5.0},
    )
    quiet = {"turnover_sd": 0.0, "recruitment_sd_fraction": 0.0, "n_periods": 3, "n_sims": 50}
    deterministic = simulate_workforce(dict(OPENING), base, make_config(**quiet))
    stochastic = simulate_workforce(
        dict(OPENING), base,
        make_config(stochastic_promotions=True, promotion_sd_fraction=0.0, **quiet),
    )
    assert [p.closing_total_mean for p in stochastic.periods] == [
        p.closing_total_mean for p in deterministic.periods
    ]
    assert stochastic.periods[-1].by_level_p50 == deterministic.periods[-1].by_level_p50


def test_stochastic_promotions_clipped_to_availability():
    base = make_base(promotions={("junior", "senior"): 99999.0})
    result = simulate_workforce(
        {"junior": 50.0, "senior": 10.0}, base,
        make_config(n_sims=100, n_periods=3, stochastic_promotions=True),
    )
    for period in result.periods:
        assert period.by_level_p5["junior"] >= 0.0
        assert period.by_level_p5["senior"] >= 0.0
        assert period.closing_total_mean >= 0.0


def test_invalid_promotion_sd_fraction_raises_when_stochastic():
    with pytest.raises(ValueError):
        simulate_workforce(
            dict(OPENING), make_base(),
            make_config(n_sims=10, n_periods=2, stochastic_promotions=True,
                        promotion_sd_fraction=-0.1),
        )


# --------------------------------------------------------------------------
# probability_below
# --------------------------------------------------------------------------

def test_probability_below_bounds_monotonic_and_complement():
    result = simulate_workforce(dict(OPENING), make_base(), make_config(n_sims=200, n_periods=6))
    thresholds = [0.0, 200.0, 250.0, 300.0, 1e9]
    probabilities = [result.probability_below(t) for t in thresholds]
    assert all(0.0 <= p <= 1.0 for p in probabilities)
    assert probabilities == sorted(probabilities)  # non-decreasing in threshold
    assert result.probability_below(0.0) == 0.0
    assert result.probability_below(1e9) == 1.0
    # Partition: below(t) + at_least(t) == 1.
    for t in (200.0, 250.0, 300.0):
        assert result.probability_below(t) + result.probability_at_least(t) == pytest.approx(1.0)
    assert result.probability_below(250.0) == result.probability_below(
        250.0, period_index=result.n_periods - 1
    )
    assert result.probability_below(250.0, period_index=0) == pytest.approx(
        result.probability_below(250.0, 0)
    )


def _manual_result():
    period = PeriodDistribution(
        index=0,
        closing_total_p5=80.0,
        closing_total_p50=100.0,
        closing_total_p95=120.0,
        closing_total_mean=100.0,
        closing_total_std=10.0,
        by_level_p5={"A": 80.0},
        by_level_p50={"A": 100.0},
        by_level_p95={"A": 120.0},
    )
    return SimulationResult(
        n_sims=100,
        seed=0,
        n_periods=1,
        periods=[period],
        deterministic_closing_by_level={"A": 100.0},
        deterministic_closing_total=100.0,
    )


def test_probability_below_fallback_mean_compare_without_raw_totals():
    result = _manual_result()  # no raw totals stored
    assert result.probability_below(50.0) == 0.0
    assert result.probability_below(150.0) == 1.0
    assert result.probability_below(100.0) == 0.0  # mean (100) is not < 100
    assert result.probability_at_least(100.0) == 1.0


# --------------------------------------------------------------------------
# sensitivity_ranking
# --------------------------------------------------------------------------

def test_sensitivity_ranking_sorted_signed_and_keys():
    config = make_config(n_sims=300, n_periods=12)
    ranking = sensitivity_ranking(dict(OPENING), make_base(), config)
    assert [entry["param"] for entry in ranking] == [
        "voluntary_turnover_rate",
        "involuntary_turnover_rate",
        "retirement_rate",
    ]
    for entry in ranking:
        assert set(entry) == {"param", "delta_mean_final"}
        # +20% of any exit rate (same seed) reduces mean final total.
        assert entry["delta_mean_final"] < 0.0
    magnitudes = [abs(entry["delta_mean_final"]) for entry in ranking]
    assert magnitudes == sorted(magnitudes, reverse=True)
    # Voluntary base rate (0.08) is 4x the others (0.02): largest effect.
    assert ranking[0]["param"] == "voluntary_turnover_rate"


def test_sensitivity_ranking_subset_alias_and_reproducibility():
    config = make_config(n_sims=100, n_periods=3)
    single = sensitivity_ranking(
        dict(OPENING), make_base(), config, params=("retirement_rate",)
    )
    assert len(single) == 1
    assert single[0]["param"] == "retirement_rate"
    assert single[0]["delta_mean_final"] < 0.0
    # param_names alias (as in sensitivity_analysis) also works.
    aliased = sensitivity_ranking(
        dict(OPENING), make_base(), config, param_names=("voluntary_turnover_rate",)
    )
    assert [e["param"] for e in aliased] == ["voluntary_turnover_rate"]
    again = sensitivity_ranking(
        dict(OPENING), make_base(), config, params=("retirement_rate",)
    )
    assert again == single


def test_sensitivity_ranking_rejects_unknown_param():
    with pytest.raises(ValueError):
        sensitivity_ranking(
            dict(OPENING), make_base(), make_config(n_sims=50, n_periods=2),
            params=("not_a_parameter",),
        )


# --------------------------------------------------------------------------
# backtest
# --------------------------------------------------------------------------

def test_backtest_hand_metrics():
    metrics = backtest([100.0, 110.0], [100.0, 100.0])
    assert isinstance(metrics, BacktestMetrics)
    assert metrics.mae == pytest.approx(5.0)
    assert metrics.rmse == pytest.approx(math.sqrt(50.0))
    assert metrics.mape == pytest.approx(0.05)
    assert metrics.bias == pytest.approx(5.0)
    assert metrics.n == 2


def test_backtest_mape_uses_nonzero_actuals_only():
    # Errors 10 (actual 0, excluded from MAPE) and 0 (actual 20).
    metrics = backtest([10.0, 20.0], [0.0, 20.0])
    assert metrics.mae == pytest.approx(5.0)
    assert metrics.rmse == pytest.approx(math.sqrt(50.0))
    assert metrics.mape == pytest.approx(0.0)
    assert metrics.bias == pytest.approx(5.0)
    assert metrics.n == 2


def test_backtest_mape_none_when_all_actuals_zero():
    metrics = backtest([5.0, 7.0], [0.0, 0.0])
    assert metrics.mape is None
    assert metrics.mae == pytest.approx(6.0)
    assert metrics.bias == pytest.approx(6.0)
    assert metrics.n == 2


def test_backtest_length_mismatch_and_empty_raise():
    with pytest.raises(ValueError):
        backtest([100.0], [100.0, 110.0])
    with pytest.raises(ValueError):
        backtest([], [])
    with pytest.raises(ValueError):
        backtest([100.0, float("inf")], [100.0, 100.0])


# --------------------------------------------------------------------------
# calibration_diagnostics
# --------------------------------------------------------------------------

def test_calibration_within_band_at_median():
    result = simulate_workforce(dict(OPENING), make_base(), make_config(n_sims=200, n_periods=6))
    final = result.periods[-1]
    diag = calibration_diagnostics(result, final.closing_total_p50)
    assert set(diag) == {
        "actual", "p5", "p50", "p95",
        "within_p5_p95", "percentile_rank", "deterministic_close",
    }
    assert diag["actual"] == final.closing_total_p50
    assert diag["p5"] == final.closing_total_p5
    assert diag["p50"] == final.closing_total_p50
    assert diag["p95"] == final.closing_total_p95
    assert diag["within_p5_p95"] is True
    # Empirical rank at the reported median is ~0.5 (discreteness aside).
    assert 0.35 <= diag["percentile_rank"] <= 0.65


def test_calibration_below_and_above_band():
    result = simulate_workforce(dict(OPENING), make_base(), make_config(n_sims=200, n_periods=6))
    final = result.periods[-1]
    below = calibration_diagnostics(result, final.closing_total_p5 - 50.0)
    assert below["within_p5_p95"] is False
    assert below["percentile_rank"] < 0.10
    above = calibration_diagnostics(result, final.closing_total_p95 + 50.0)
    assert above["within_p5_p95"] is False
    assert above["percentile_rank"] > 0.90


def test_calibration_deterministic_close():
    result = simulate_workforce(dict(OPENING), make_base(), make_config(n_sims=200, n_periods=6))
    final = result.periods[-1]
    assert final.closing_total_std > 0.0
    at_det = calibration_diagnostics(result, result.deterministic_closing_total)
    assert at_det["deterministic_close"] is True
    far = calibration_diagnostics(
        result, result.deterministic_closing_total + 5.0 * final.closing_total_std + 10.0
    )
    assert far["deterministic_close"] is False


def test_calibration_fallback_percentile_from_p50_without_raw():
    result = _manual_result()  # p5=80, p50=100, p95=120, no raw totals
    at_median = calibration_diagnostics(result, 100.0)
    assert at_median["percentile_rank"] == pytest.approx(0.5)
    assert at_median["within_p5_p95"] is True
    assert at_median["deterministic_close"] is True  # |100-100| <= std 10
    assert calibration_diagnostics(result, 80.0)["percentile_rank"] == pytest.approx(0.05)
    assert calibration_diagnostics(result, 120.0)["percentile_rank"] == pytest.approx(0.95)
    # Linear interpolation between anchors: 90 is halfway p5->p50.
    assert calibration_diagnostics(result, 90.0)["percentile_rank"] == pytest.approx(0.275)
    outside = calibration_diagnostics(result, 79.0)
    assert outside["within_p5_p95"] is False
    assert 0.0 <= outside["percentile_rank"] <= 1.0
