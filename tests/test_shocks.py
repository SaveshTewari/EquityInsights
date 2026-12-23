"""Tests for v0.3 correlated shocks (equity_insights.stats.shocks).

Simulation counts are kept <= 500 (resource rule).  The compatibility
tests lock the pre-v0.3 RNG stream: with shocks off (``shock=None``,
``enabled=False``, or enabled with all SDs 0) results must be
bit-identical to the defaults already locked by ``test_advanced_stats``.
"""

from types import SimpleNamespace

import numpy as np
import pytest

from equity_insights.core.workforce import PeriodAssumptions
from equity_insights.stats.montecarlo import SimulationConfig, simulate_workforce
from equity_insights.stats.shocks import (
    ShockConfig,
    draw_shock_path,
    validate_shock_config,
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


def quiet_config(**overrides):
    """No idiosyncratic rate/recruitment noise: isolates the shock effect."""
    kwargs = {
        "n_sims": 300,
        "seed": 42,
        "turnover_sd": 0.0,
        "recruitment_sd_fraction": 0.0,
        "n_periods": 12,
    }
    kwargs.update(overrides)
    return SimulationConfig(**kwargs)


def means(result):
    return [p.closing_total_mean for p in result.periods]


def final_mean(result):
    return result.periods[-1].closing_total_mean


def lag1_autocorr(series):
    values = np.asarray(series, dtype=float)
    return float(np.corrcoef(values[:-1], values[1:])[0, 1])


# --------------------------------------------------------------------------
# RNG-stream compatibility: disabled == None == golden (v0.1/v0.2 stream)
# --------------------------------------------------------------------------

def test_default_shock_is_none_and_default_shock_config_valid():
    assert SimulationConfig().shock is None
    assert validate_shock_config(ShockConfig()) == []
    assert ShockConfig().enabled is False


def test_disabled_shock_bit_identical_to_none_and_golden():
    cfg_none = make_config(shock=None)
    cfg_disabled_plain = make_config(shock=ShockConfig(enabled=False))
    # Even with positive SDs, enabled=False must consume zero draws.
    cfg_disabled_active = make_config(
        shock=ShockConfig(
            enabled=False,
            turnover_shock_sd=0.5,
            recruitment_shock_sd_fraction=0.8,
            retirement_shock_sd=0.2,
            persistence=0.8,
            cross_level_correlation=0.9,
        )
    )
    # Enabled with all SDs 0 is a no-op and also consumes zero draws.
    cfg_enabled_zero = make_config(shock=ShockConfig(enabled=True))

    base = make_base()
    r_none = simulate_workforce(dict(OPENING), base, cfg_none)
    for cfg in (cfg_disabled_plain, cfg_disabled_active, cfg_enabled_zero):
        result = simulate_workforce(dict(OPENING), base, cfg)
        assert means(result) == means(r_none)
        assert [p.closing_total_std for p in result.periods] == [
            p.closing_total_std for p in r_none.periods
        ]

    # Golden v0.1 values (same lock as test_advanced_stats.py).
    first = r_none.periods[0]
    assert first.closing_total_p5 == 264.95
    assert first.closing_total_p50 == 281.0
    assert first.closing_total_p95 == 294.0
    assert first.closing_total_mean == 280.54
    assert first.closing_total_std == 9.26112304205057
    assert r_none.periods[-1].closing_total_mean == 291.51


def test_duck_typed_config_without_shock_field_matches_default():
    duck = SimpleNamespace(
        n_sims=150, seed=42, turnover_sd=0.02,
        recruitment_sd_fraction=0.15, n_periods=6,
    )
    expected = simulate_workforce(
        dict(OPENING), make_base(), make_config(n_sims=150, n_periods=6)
    )
    result = simulate_workforce(dict(OPENING), make_base(), duck)
    assert means(result) == means(expected)


# --------------------------------------------------------------------------
# draw_shock_path: AR(1), rho, duration
# --------------------------------------------------------------------------

def test_draw_shock_path_shapes_reproducible_and_int_seed():
    config = ShockConfig(enabled=True, persistence=0.5, cross_level_correlation=0.5)
    first = draw_shock_path(
        np.random.default_rng(99), 24, config, levels=["junior", "senior"]
    )
    second = draw_shock_path(
        np.random.default_rng(99), 24, config, levels=["junior", "senior"]
    )
    assert first == second
    assert len(first["common"]) == 24
    assert set(first["by_level"]) == {"junior", "senior"}
    assert all(len(path) == 24 for path in first["by_level"].values())
    # Integer-seed form is reproducible and honours seed_offset.
    by_seed = draw_shock_path(7, 5, ShockConfig(persistence=0.3), levels=["A"])
    by_seed_again = draw_shock_path(7, 5, ShockConfig(persistence=0.3), levels=["A"])
    offset = draw_shock_path(
        7, 5, ShockConfig(persistence=0.3, seed_offset=1), levels=["A"]
    )
    assert by_seed == by_seed_again
    assert by_seed["common"] != offset["common"]
    # Alternative argument ordering (rng, levels, n_periods, config).
    alt = draw_shock_path(
        np.random.default_rng(99), ["junior", "senior"], 24, config
    )
    assert alt == first


def test_ar1_persistence_increases_lag1_autocorrelation():
    phi0 = draw_shock_path(
        np.random.default_rng(123), 2000,
        ShockConfig(enabled=True, persistence=0.0), levels=["A"],
    )
    phi8 = draw_shock_path(
        np.random.default_rng(123), 2000,
        ShockConfig(enabled=True, persistence=0.8), levels=["A"],
    )
    ac0 = lag1_autocorr(phi0["common"])
    ac8 = lag1_autocorr(phi8["common"])
    # Theory: lag-1 ~= phi; n=2000 gives SE ~0.02, so loose bands are safe.
    assert abs(ac0) < 0.15
    assert ac8 > 0.6
    assert ac8 > ac0 + 0.4
    # Stationary variance stays ~1 for both.
    assert 0.8 < float(np.var(phi8["common"])) < 1.25


def test_rho1_level_paths_identical_exactly_and_equal_common():
    path = draw_shock_path(
        np.random.default_rng(1), 50,
        ShockConfig(enabled=True, persistence=0.7, cross_level_correlation=1.0),
        levels=["A", "B", "C"],
    )
    assert path["by_level"]["A"] == path["by_level"]["B"] == path["by_level"]["C"]
    assert path["by_level"]["A"] == path["common"]
    # rho=0: levels are independent draws, paths differ.
    independent = draw_shock_path(
        np.random.default_rng(1), 50,
        ShockConfig(enabled=True, cross_level_correlation=0.0),
        levels=["A", "B"],
    )
    assert independent["by_level"]["A"] != independent["by_level"]["B"]


def test_cross_level_correlation_increases_with_rho():
    def corr(rho):
        path = draw_shock_path(
            np.random.default_rng(7), 2000,
            ShockConfig(enabled=True, cross_level_correlation=rho),
            levels=["A", "B"],
        )
        return float(np.corrcoef(path["by_level"]["A"], path["by_level"]["B"])[0, 1])

    assert abs(corr(0.0)) < 0.2
    assert corr(0.9) > 0.7


def test_duration_zeroes_by_level_tail_but_common_is_raw():
    path = draw_shock_path(
        np.random.default_rng(1), 6,
        ShockConfig(enabled=True, persistence=0.5, duration_periods=2),
        levels=["A", "B"],
    )
    for level in ("A", "B"):
        assert path["by_level"][level][2:] == [0.0, 0.0, 0.0, 0.0]
    # The raw common AR path is not masked.
    assert any(value != 0.0 for value in path["common"][2:])


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------

def test_validate_shock_config_collects_errors():
    assert validate_shock_config(None) != []
    valid = ShockConfig(
        enabled=True, turnover_shock_sd=0.1, recruitment_shock_sd_fraction=0.2,
        retirement_shock_sd=0.05, persistence=0.95, duration_periods=1,
        cross_level_correlation=1.0, seed_offset=-5,
    )
    assert validate_shock_config(valid) == []

    bad_cases = [
        ({"turnover_shock_sd": -0.1}, "turnover_shock_sd"),
        ({"recruitment_shock_sd_fraction": -0.1}, "recruitment_shock_sd_fraction"),
        ({"retirement_shock_sd": float("inf")}, "retirement_shock_sd"),
        ({"persistence": -0.1}, "persistence"),
        ({"persistence": 0.96}, "persistence"),
        ({"persistence": float("nan")}, "persistence"),
        ({"cross_level_correlation": -0.1}, "cross_level_correlation"),
        ({"cross_level_correlation": 1.01}, "cross_level_correlation"),
        ({"duration_periods": 0}, "duration_periods"),
        ({"duration_periods": -2}, "duration_periods"),
        ({"duration_periods": 1.5}, "duration_periods"),
        ({"seed_offset": 1.5}, "seed_offset"),
        ({"seed_offset": True}, "seed_offset"),
        ({"enabled": "yes"}, "enabled"),
    ]
    for kwargs, field in bad_cases:
        errors = validate_shock_config(ShockConfig(**kwargs))
        assert errors, kwargs
        assert any(field in error for error in errors), (kwargs, errors)

    # Multiple problems are collected at once.
    many = validate_shock_config(
        ShockConfig(turnover_shock_sd=-1.0, persistence=2.0,
                    cross_level_correlation=-1.0, duration_periods=0)
    )
    assert len(many) >= 4


def test_draw_shock_path_invalid_config_raises():
    with pytest.raises(ValueError):
        draw_shock_path(
            np.random.default_rng(0), 10,
            ShockConfig(persistence=2.0), levels=["A"],
        )
    with pytest.raises(ValueError):
        draw_shock_path(
            np.random.default_rng(0), -1, ShockConfig(), levels=["A"]
        )


def test_simulate_invalid_shock_config_raises():
    bad_shocks = [
        ShockConfig(enabled=True, persistence=0.99),
        ShockConfig(enabled=True, cross_level_correlation=1.5),
        ShockConfig(enabled=True, duration_periods=0),
        ShockConfig(enabled=True, turnover_shock_sd=-0.1),
        ShockConfig(enabled=True, recruitment_shock_sd_fraction=float("inf")),
        ShockConfig(enabled=True, retirement_shock_sd=-1.0),
    ]
    for shock in bad_shocks:
        with pytest.raises(ValueError):
            simulate_workforce(
                dict(OPENING), make_base(),
                make_config(n_sims=50, n_periods=2, shock=shock),
            )


# --------------------------------------------------------------------------
# Enabled shocks in simulate_workforce: direction, duration, conservation
# --------------------------------------------------------------------------

def test_enabled_shocks_reproducible_same_seed():
    shock = ShockConfig(
        enabled=True, turnover_shock_sd=0.3, recruitment_shock_sd_fraction=0.4,
        retirement_shock_sd=0.1, persistence=0.6, cross_level_correlation=0.5,
    )
    config = quiet_config(n_sims=200, n_periods=6, shock=shock)
    first = simulate_workforce(dict(OPENING), make_base(), config)
    second = simulate_workforce(dict(OPENING), make_base(), config)
    assert means(first) == means(second)
    assert [p.closing_total_std for p in first.periods] == [
        p.closing_total_std for p in second.periods
    ]
    other = simulate_workforce(
        dict(OPENING), make_base(),
        quiet_config(n_sims=200, n_periods=6, seed=43, shock=shock),
    )
    assert means(other) != means(first)


def test_strong_turnover_shock_lowers_mean_closing():
    baseline = simulate_workforce(dict(OPENING), make_base(), quiet_config())
    shocked = simulate_workforce(
        dict(OPENING), make_base(),
        quiet_config(shock=ShockConfig(enabled=True, turnover_shock_sd=1.0)),
    )
    # Symmetric but huge additive shock on a 0.12 base rate: clipping to
    # [0, 1] makes the mean exit rate far above base, so closing falls.
    assert final_mean(shocked) < final_mean(baseline)


def test_recruitment_shock_raises_mean_closing():
    baseline = simulate_workforce(dict(OPENING), make_base(), quiet_config())
    shocked = simulate_workforce(
        dict(OPENING), make_base(),
        quiet_config(
            shock=ShockConfig(enabled=True, recruitment_shock_sd_fraction=1.0)
        ),
    )
    # Multiplier exp(sd*s) has mean > 1 (lognormal), so mean hires rise.
    assert final_mean(shocked) > final_mean(baseline)


def test_retirement_shock_lowers_mean_closing():
    baseline = simulate_workforce(dict(OPENING), make_base(), quiet_config())
    shocked = simulate_workforce(
        dict(OPENING), make_base(),
        quiet_config(shock=ShockConfig(enabled=True, retirement_shock_sd=1.0)),
    )
    assert final_mean(shocked) < final_mean(baseline)


def test_recruitment_shock_applies_to_all_distributions():
    base = PeriodAssumptions(recruitment_by_level={"A": 20.0})
    shock = ShockConfig(enabled=True, recruitment_shock_sd_fraction=1.0)
    for distribution in ("gaussian", "poisson", "negbin"):
        def run(with_shock):
            return simulate_workforce(
                {"A": 0.0}, base,
                SimulationConfig(
                    n_sims=300, seed=42, turnover_sd=0.0,
                    recruitment_sd_fraction=0.0, n_periods=4,
                    recruitment_distribution=distribution,
                    shock=shock if with_shock else None,
                ),
            )

        assert final_mean(run(True)) > final_mean(run(False))


def test_duration_limits_turnover_shock_effect():
    baseline = simulate_workforce(dict(OPENING), make_base(), quiet_config())
    limited = simulate_workforce(
        dict(OPENING), make_base(),
        quiet_config(
            shock=ShockConfig(
                enabled=True, turnover_shock_sd=1.0, duration_periods=1
            )
        ),
    )
    full = simulate_workforce(
        dict(OPENING), make_base(),
        quiet_config(shock=ShockConfig(enabled=True, turnover_shock_sd=1.0)),
    )
    # One shocked period still lowers the final mean, but far less than
    # shocking every period: baseline > duration-limited > full.
    assert final_mean(limited) < final_mean(baseline)
    assert final_mean(limited) > final_mean(full)


def test_shocks_conserve_and_never_negative():
    shock = ShockConfig(
        enabled=True, turnover_shock_sd=0.3, recruitment_shock_sd_fraction=0.8,
        retirement_shock_sd=0.1, persistence=0.5, cross_level_correlation=0.5,
    )
    result = simulate_workforce(
        dict(OPENING), make_base(), quiet_config(n_sims=200, shock=shock)
    )
    raw_totals = result._closing_totals  # per-period, per-simulation totals
    opening_total = sum(OPENING.values())
    max_hires_per_period = 3.0 * 35.0  # multiplier capped at 3; base hires 30+5
    for period_index, row in enumerate(raw_totals):
        # Exits/promotions cannot raise the total; hires are the only
        # inflow and are capped, so closing <= opening + capped hires.
        bound = opening_total + (period_index + 1) * max_hires_per_period
        assert all(0.0 <= value <= bound for value in row)
    for period in result.periods:
        assert period.closing_total_p5 >= 0.0
        assert period.closing_total_mean >= 0.0
        for level in OPENING:
            assert period.by_level_p5[level] >= 0.0


def test_zero_planned_hire_stays_zero_under_recruitment_shock():
    base = PeriodAssumptions(
        voluntary_turnover_rate=0.0, involuntary_turnover_rate=0.0,
        retirement_rate=0.0, recruitment_by_level={"A": 0.0}, promotions={},
    )
    result = simulate_workforce(
        {"A": 100.0}, base,
        quiet_config(
            n_sims=100, n_periods=4,
            shock=ShockConfig(enabled=True, recruitment_shock_sd_fraction=1.0),
        ),
    )
    assert all(period.closing_total_mean == 100.0 for period in result.periods)


def test_zero_base_exit_sum_turnover_shock_can_create_exits():
    # Documented extension: with an active exit shock the centre can go
    # positive even when every base exit rate is 0 (legacy guard only).
    base = PeriodAssumptions(
        voluntary_turnover_rate=0.0, involuntary_turnover_rate=0.0,
        retirement_rate=0.0, recruitment_by_level={}, promotions={},
    )
    config = quiet_config(n_sims=200, n_periods=6)
    baseline = simulate_workforce({"A": 100.0}, base, config)
    shocked = simulate_workforce(
        {"A": 100.0}, base,
        quiet_config(
            n_sims=200, n_periods=6,
            shock=ShockConfig(enabled=True, turnover_shock_sd=1.0),
        ),
    )
    assert final_mean(baseline) == 100.0
    assert final_mean(shocked) < 100.0


def test_seed_offset_dedicated_stream_reproducible_and_checked():
    def run(offset):
        return simulate_workforce(
            dict(OPENING), make_base(),
            quiet_config(
                n_sims=100, n_periods=6,
                shock=ShockConfig(
                    enabled=True, turnover_shock_sd=0.3, seed_offset=offset
                ),
            ),
        )

    assert means(run(1000)) == means(run(1000))
    assert final_mean(run(1000)) != final_mean(run(0))
    # seed + seed_offset < 0 is rejected for the dedicated stream.
    with pytest.raises(ValueError):
        simulate_workforce(
            dict(OPENING), make_base(),
            quiet_config(
                n_sims=50, n_periods=2,
                shock=ShockConfig(
                    enabled=True, turnover_shock_sd=0.3, seed_offset=-100
                ),
            ),
        )
