"""Tests for equity_insights.stats.montecarlo.

The real core module (equity_insights.core.workforce) is present in this
worktree, so these tests run against it directly; ``importorskip`` only
guards the case where the core module has not landed yet (the whole
module is then skipped rather than erroring at collection time).
"""

import threading

import pytest

pytest.importorskip("equity_insights.core.workforce")

from equity_insights.core.workforce import PeriodAssumptions, forecast_workforce  # noqa: E402
from equity_insights.stats.montecarlo import (  # noqa: E402
    SimulationCancelled,
    SimulationConfig,
    sensitivity_analysis,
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


def test_reproducibility_same_seed_identical():
    base = make_base()
    config = make_config(n_sims=150, n_periods=6)
    first = simulate_workforce(dict(OPENING), base, config)
    second = simulate_workforce(dict(OPENING), base, config)

    assert [p.closing_total_p50 for p in first.periods] == [
        p.closing_total_p50 for p in second.periods
    ]
    assert [p.closing_total_mean for p in first.periods] == [
        p.closing_total_mean for p in second.periods
    ]
    assert [p.closing_total_p95 for p in first.periods] == [
        p.closing_total_p95 for p in second.periods
    ]
    assert [p.closing_total_std for p in first.periods] == [
        p.closing_total_std for p in second.periods
    ]
    assert first.periods[-1].by_level_p50 == second.periods[-1].by_level_p50


def test_different_seed_changes_distribution():
    base = make_base()
    config_a = make_config(n_sims=300, seed=42, n_periods=12)
    config_b = make_config(n_sims=300, seed=1234, n_periods=12)
    result_a = simulate_workforce(dict(OPENING), base, config_a)
    result_b = simulate_workforce(dict(OPENING), base, config_b)

    std_a = [p.closing_total_std for p in result_a.periods]
    std_b = [p.closing_total_std for p in result_b.periods]
    p95_a = [p.closing_total_p95 for p in result_a.periods]
    p95_b = [p.closing_total_p95 for p in result_b.periods]
    assert std_a != std_b or p95_a != p95_b


def test_percentile_ordering_all_periods_and_levels():
    result = simulate_workforce(dict(OPENING), make_base(), make_config(n_sims=200))
    assert len(result.periods) == 12
    for period in result.periods:
        assert period.closing_total_p5 <= period.closing_total_p50 <= period.closing_total_p95
        assert set(period.by_level_p5) == set(OPENING)
        for level in OPENING:
            assert (
                period.by_level_p5[level]
                <= period.by_level_p50[level]
                <= period.by_level_p95[level]
            )


def test_no_negative_headcounts():
    result = simulate_workforce(dict(OPENING), make_base(), make_config())
    for period in result.periods:
        assert period.closing_total_p5 >= 0.0
        assert period.closing_total_mean >= 0.0
        for level in OPENING:
            assert period.by_level_p5[level] >= 0.0
            assert period.by_level_p50[level] >= 0.0


def test_zero_opening_zero_recruitment_stays_zero():
    base = make_base(
        voluntary_turnover_rate=0.10,
        recruitment_by_level={},
        promotions={},
    )
    result = simulate_workforce(
        {"junior": 0.0, "senior": 0.0}, base, make_config(n_sims=100, n_periods=12)
    )
    for period in result.periods:
        assert period.closing_total_p5 == 0.0
        assert period.closing_total_p50 == 0.0
        assert period.closing_total_p95 == 0.0
        assert period.closing_total_mean == 0.0
        assert period.closing_total_std == 0.0
        assert all(value == 0.0 for value in period.by_level_p50.values())


def test_zero_opening_empty_recruitment_and_no_opening_levels():
    base = make_base(recruitment_by_level={}, promotions={})
    result = simulate_workforce({}, base, make_config(n_sims=50, n_periods=3))
    assert result.deterministic_closing_total == 0.0
    for period in result.periods:
        assert period.closing_total_mean == 0.0
        assert period.closing_total_p95 == 0.0


def test_low_noise_approximates_deterministic():
    opening = {"junior": 200.0, "senior": 80.0}
    base = make_base()
    config = make_config(
        n_sims=400,
        turnover_sd=0.0,
        recruitment_sd_fraction=0.01,
        n_periods=12,
    )
    result = simulate_workforce(opening, base, config)

    # Deterministic fields must match the core engine exactly.
    core = forecast_workforce(dict(opening), [base] * config.n_periods)
    assert core.closing_total == pytest.approx(result.deterministic_closing_total)
    for level in opening:
        assert result.deterministic_closing_by_level[level] == pytest.approx(
            core.closing_by_level[level]
        )

    # With (almost) no rate/recruitment noise the Monte Carlo mean/median
    # final total should approximate the deterministic final total.
    # Tolerance allows for Binomial sampling noise (400 sims) and for the
    # integer rounding of simulated headcounts vs the core's floats.
    deterministic_total = result.deterministic_closing_total
    tolerance = max(5.0, 0.10 * deterministic_total)
    final = result.periods[-1]
    assert abs(final.closing_total_mean - deterministic_total) <= tolerance
    assert abs(final.closing_total_p50 - deterministic_total) <= tolerance


def test_invalid_n_sims_raises():
    base = make_base()
    for bad_n_sims in (0, 10001, -1):
        with pytest.raises(ValueError):
            simulate_workforce(dict(OPENING), base, make_config(n_sims=bad_n_sims))


def test_invalid_n_periods_and_negative_sd_raise():
    base = make_base()
    with pytest.raises(ValueError):
        simulate_workforce(dict(OPENING), base, make_config(n_periods=0))
    with pytest.raises(ValueError):
        simulate_workforce(dict(OPENING), base, make_config(n_periods=121))
    with pytest.raises(ValueError):
        simulate_workforce(dict(OPENING), base, make_config(turnover_sd=-0.01))
    with pytest.raises(ValueError):
        simulate_workforce(dict(OPENING), base, make_config(recruitment_sd_fraction=-0.1))


def test_invalid_opening_and_rates_raise():
    base = make_base()
    with pytest.raises(ValueError):
        simulate_workforce({"junior": -5.0}, base, make_config())
    with pytest.raises(ValueError):
        simulate_workforce({"junior": float("inf")}, base, make_config())
    with pytest.raises(ValueError):
        simulate_workforce(
            dict(OPENING), make_base(voluntary_turnover_rate=1.5), make_config()
        )
    with pytest.raises(ValueError):
        simulate_workforce(
            dict(OPENING), make_base(retirement_rate=-0.01), make_config()
        )


def test_probability_at_least_bounds_and_extremes():
    result = simulate_workforce(dict(OPENING), make_base(), make_config(n_sims=200, n_periods=12))
    for target in (0.0, 100.0, 250.0, 1000.0):
        probability = result.probability_at_least(target)
        assert 0.0 <= probability <= 1.0
    assert result.probability_at_least(0.0) == 1.0
    assert result.probability_at_least(0.0, period_index=0) == 1.0
    # An unattainably large target has probability 0; probability is
    # non-increasing in the target.
    assert result.probability_at_least(1e9) == 0.0
    targets = [0.0, 150.0, 250.0, 350.0, 1e9]
    probabilities = [result.probability_at_least(t) for t in targets]
    assert probabilities == sorted(probabilities, reverse=True)
    # -1 (default) is the last period.
    assert result.probability_at_least(250.0) == result.probability_at_least(
        250.0, period_index=result.n_periods - 1
    )


def test_cancellation_pre_set_event_raises():
    event = threading.Event()
    event.set()
    with pytest.raises(SimulationCancelled):
        simulate_workforce(
            dict(OPENING), make_base(), make_config(n_sims=200), cancel_event=event
        )
    # Also raises for a run shorter than the 50-sim polling interval,
    # because the event is checked before the first simulation.
    with pytest.raises(SimulationCancelled):
        simulate_workforce(
            dict(OPENING), make_base(), make_config(n_sims=10), cancel_event=event
        )


def test_unset_or_absent_cancel_event_does_not_raise():
    event = threading.Event()
    result = simulate_workforce(
        dict(OPENING), make_base(), make_config(n_sims=60, n_periods=3), cancel_event=event
    )
    assert result.n_sims == 60
    assert len(result.periods) == 3


def test_result_metadata():
    config = make_config(n_sims=120, seed=7, n_periods=5)
    result = simulate_workforce(dict(OPENING), make_base(), config)
    assert result.n_sims == 120
    assert result.seed == 7
    assert result.n_periods == 5
    assert [period.index for period in result.periods] == [0, 1, 2, 3, 4]
    assert result.deterministic_closing_total >= 0.0
    assert sum(result.deterministic_closing_by_level.values()) == pytest.approx(
        result.deterministic_closing_total
    )


def test_oversized_promotions_are_clipped_not_fatal():
    # MC layer clips promotion counts to post-exit availability. The
    # deterministic core would reject this outflow, so this also exercises
    # the documented clipped-deterministic fallback.
    base = make_base(promotions={("junior", "senior"): 99999.0})
    result = simulate_workforce(
        {"junior": 50.0, "senior": 10.0}, base, make_config(n_sims=100, n_periods=6)
    )
    for period in result.periods:
        assert period.closing_total_p5 >= 0.0
        assert period.by_level_p5["junior"] >= 0.0
        assert period.closing_total_mean >= 0.0


def test_sensitivity_analysis_signs_and_keys():
    config = make_config(n_sims=300, n_periods=12)
    deltas = sensitivity_analysis(dict(OPENING), make_base(), config)
    assert set(deltas) == {"voluntary_turnover_rate", "retirement_rate"}
    # +20% turnover / retirement (same seed) should reduce mean final total.
    assert deltas["voluntary_turnover_rate"] < 0.0
    assert deltas["retirement_rate"] < 0.0


def test_sensitivity_analysis_is_reproducible():
    config = make_config(n_sims=200, n_periods=6)
    first = sensitivity_analysis(dict(OPENING), make_base(), config)
    second = sensitivity_analysis(dict(OPENING), make_base(), config)
    assert first == second


def test_sensitivity_analysis_rejects_unknown_param():
    with pytest.raises(ValueError):
        sensitivity_analysis(
            dict(OPENING),
            make_base(),
            make_config(n_sims=50, n_periods=2),
            param_names=("not_a_parameter",),
        )
