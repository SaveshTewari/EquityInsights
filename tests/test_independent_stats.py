"""Independent tests for equity_insights.stats.montecarlo.

Deterministic expectations are hand-computed (binomial exits mean the
p50 is only *approximately* the deterministic closing when rates > 0 --
see the careful cases below; with all rates 0 the result is exact).
"""

from __future__ import annotations

import pytest

pytest.importorskip(
    "equity_insights.stats.montecarlo",
    reason="equity_insights.stats.montecarlo not yet available (teammate module)",
)
pytest.importorskip(
    "equity_insights.core.workforce",
    reason="equity_insights.core.workforce not yet available (needed for base assumptions)",
)

from equity_insights.core.workforce import PeriodAssumptions  # noqa: E402
from equity_insights.stats.montecarlo import (  # noqa: E402
    SimulationConfig,
    simulate_workforce,
)


def pa(vr=0.0, ir=0.0, rr=0.0, recruitment=None, promotions=None):
    return PeriodAssumptions(
        voluntary_turnover_rate=vr,
        involuntary_turnover_rate=ir,
        retirement_rate=rr,
        recruitment_by_level=dict(recruitment or {}),
        promotions=dict(promotions or {}),
    )


def cfg(n_sims=200, seed=42, turnover_sd=0.02, recruitment_sd_fraction=0.1,
        n_periods=3):
    return SimulationConfig(
        n_sims=n_sims,
        seed=seed,
        turnover_sd=turnover_sd,
        recruitment_sd_fraction=recruitment_sd_fraction,
        n_periods=n_periods,
    )


def periods_of(result):
    periods = getattr(result, "periods", None)
    if periods is None and isinstance(result, dict):
        periods = result.get("periods")
    if periods is None:
        periods = list(result)
    return list(periods)


_FIELD_ALIASES = {
    "mean": ("mean", "closing_total_mean"),
    "std": ("std", "closing_total_std"),
}


def pfield(period, name):
    for alias in _FIELD_ALIASES.get(name, (name,)):
        if isinstance(period, dict):
            if alias in period:
                return float(period[alias])
        elif hasattr(period, alias):
            return float(getattr(period, alias))
    raise AttributeError(f"period has no field {name!r} (tried {_FIELD_ALIASES.get(name, (name,))})")


def series(result, name):
    return [pfield(p, name) for p in periods_of(result)]


BASE = pa(vr=0.10, ir=0.02, rr=0.0, recruitment={"A": 20, "B": 5})


def test_same_seed_identical_results_exact():
    r1 = simulate_workforce({"A": 1000, "B": 500}, BASE, cfg(seed=42))
    r2 = simulate_workforce({"A": 1000, "B": 500}, BASE, cfg(seed=42))
    for name in ("closing_total_p5", "closing_total_p50", "closing_total_p95",
                 "mean", "std"):
        assert series(r1, name) == series(r2, name), name
    assert r1.probability_at_least(1400) == r2.probability_at_least(1400)


def test_percentile_ordering_every_period():
    result = simulate_workforce({"A": 1000, "B": 500}, BASE, cfg(n_periods=4))
    assert len(periods_of(result)) == 4
    for p5, p50, p95 in zip(series(result, "closing_total_p5"),
                            series(result, "closing_total_p50"),
                            series(result, "closing_total_p95")):
        assert p5 <= p50 <= p95


def test_mean_within_p5_p95_and_no_negatives():
    # Symmetric-ish large-n case: mean should sit inside [p5, p95].
    result = simulate_workforce({"A": 1000}, pa(vr=0.10, recruitment={"A": 50}),
                                cfg(n_sims=500, n_periods=3, seed=7))
    for name in ("closing_total_p5", "closing_total_p50", "closing_total_p95",
                 "mean"):
        assert all(v >= 0 for v in series(result, name)), name
    assert all(v >= 0 for v in series(result, "std"))
    for mean, p5, p95 in zip(series(result, "mean"),
                             series(result, "closing_total_p5"),
                             series(result, "closing_total_p95")):
        assert p5 <= mean <= p95


def test_zero_rates_zero_sds_exact_deterministic():
    # All rates 0, no promotion: exits deterministically 0, hires exact.
    # Opening total 150; +8/period -> 158, 166, 174. std must be exactly 0.
    base = pa(recruitment={"A": 5, "B": 3})
    result = simulate_workforce(
        {"A": 100, "B": 50}, base,
        cfg(n_sims=100, seed=1, turnover_sd=0.0, recruitment_sd_fraction=0.0,
            n_periods=3),
    )
    expected = [158.0, 166.0, 174.0]
    assert series(result, "closing_total_p50") == expected
    assert series(result, "closing_total_p5") == expected
    assert series(result, "closing_total_p95") == expected
    assert series(result, "mean") == expected
    assert series(result, "std") == [0.0, 0.0, 0.0]


def test_zero_opening_zero_recruitment_stays_zero_exact():
    result = simulate_workforce(
        {"A": 0, "B": 0}, pa(),
        cfg(n_sims=50, seed=3, turnover_sd=0.0, recruitment_sd_fraction=0.0,
            n_periods=2),
    )
    assert series(result, "closing_total_p50") == [0.0, 0.0]
    assert series(result, "std") == [0.0, 0.0]


def test_binomial_rates_p50_approx_deterministic_within_3pct():
    # CAREFUL: with turnover_sd=0 exits are still Binomial(1000, 0.10)
    # draws (sd ~= 9.5), so p50/mean are only APPROXIMATELY the
    # deterministic closing 900.  3% of 900 = 27 (~2.8 sd of the median
    # of 500 sims, itself much tighter) -- a very safe independent bound.
    base = pa(vr=0.10)
    result = simulate_workforce(
        {"A": 1000}, base,
        cfg(n_sims=500, seed=11, turnover_sd=0.0, recruitment_sd_fraction=0.0,
            n_periods=1),
    )
    p50 = series(result, "closing_total_p50")[0]
    mean = series(result, "mean")[0]
    assert abs(p50 - 900) <= 27
    assert abs(mean - 900) <= 27
    # Binomial spread must show up: p95 > p5 and std > 0.
    assert series(result, "closing_total_p95")[0] > series(result, "closing_total_p5")[0]
    assert series(result, "std")[0] > 0


def test_extreme_turnover_rate_one_closing_equals_hires_only():
    # Total exit rate 1.0 (0.6+0.4): everyone exits each period, then
    # hires A7+B3=10 arrive -> closing total exactly 10 every period.
    base = pa(vr=0.6, ir=0.4, recruitment={"A": 7, "B": 3})
    result = simulate_workforce(
        {"A": 100, "B": 50}, base,
        cfg(n_sims=100, seed=5, turnover_sd=0.0, recruitment_sd_fraction=0.0,
            n_periods=3),
    )
    assert series(result, "closing_total_p50") == [10.0, 10.0, 10.0]
    assert series(result, "closing_total_p5") == [10.0, 10.0, 10.0]
    assert series(result, "closing_total_p95") == [10.0, 10.0, 10.0]


def test_probability_at_least_zero_is_one():
    result = simulate_workforce({"A": 1000, "B": 500}, BASE, cfg(seed=42))
    assert result.probability_at_least(0) == 1.0


def test_probability_at_least_bounds_and_monotonic():
    result = simulate_workforce({"A": 1000, "B": 500}, BASE, cfg(seed=42))
    p_low = result.probability_at_least(0)
    p_mid = result.probability_at_least(1200)
    p_high = result.probability_at_least(10**9)
    assert 0.0 <= p_mid <= 1.0
    assert p_low >= p_mid >= p_high
    assert p_high == 0.0


def test_std_positive_when_turnover_sd_positive():
    result = simulate_workforce(
        {"A": 500}, pa(vr=0.12, recruitment={"A": 20}),
        cfg(n_sims=200, seed=9, turnover_sd=0.05, recruitment_sd_fraction=0.2,
            n_periods=2),
    )
    assert all(s > 0 for s in series(result, "std"))


def test_n_sims_cap_raises():
    # Hard cap is 10,000 per ARCHITECTURE.md; 999999 must be refused at
    # config construction or at simulate time (either is acceptable).
    with pytest.raises(ValueError):
        config = cfg(n_sims=999999)
        simulate_workforce({"A": 100}, pa(), config)


def test_n_sims_zero_or_negative_raises():
    with pytest.raises(ValueError):
        config = cfg(n_sims=0)
        simulate_workforce({"A": 100}, pa(), config)


def test_negative_turnover_sd_raises():
    with pytest.raises(ValueError):
        config = cfg(turnover_sd=-0.1)
        simulate_workforce({"A": 100}, pa(), config)


def test_negative_recruitment_sd_fraction_raises():
    with pytest.raises(ValueError):
        config = cfg(recruitment_sd_fraction=-0.1)
        simulate_workforce({"A": 100}, pa(), config)


def test_negative_opening_raises():
    with pytest.raises(ValueError):
        simulate_workforce({"A": -10}, pa(), cfg())
