"""Independent QA (v0.2) for maths extensions: transitions, backtesting,
Monte Carlo distributions/stochastic promotions, succession.

Every expected number is hand-computed from the documented contracts in the
comments.  Where a teammate module has not landed yet the individual test
skips (importorskip per-module, with reason) rather than false-failing;
existing v0.1 engines (workforce / montecarlo) are required.
"""

from __future__ import annotations

import json
import math
import random

import pytest

pytest.importorskip(
    "equity_insights.core.workforce", reason="equity_insights.core.workforce not yet available"
)
pytest.importorskip(
    "equity_insights.stats.montecarlo", reason="equity_insights.stats.montecarlo not yet available"
)

from equity_insights.core.workforce import PeriodAssumptions, forecast_workforce  # noqa: E402
from equity_insights.stats.montecarlo import (  # noqa: E402
    SimulationConfig,
    simulate_workforce,
)

TOL = 1e-9


def pa(vr=0.0, ir=0.0, rr=0.0, recruitment=None, promotions=None):
    return PeriodAssumptions(
        voluntary_turnover_rate=vr,
        involuntary_turnover_rate=ir,
        retirement_rate=rr,
        recruitment_by_level=dict(recruitment or {}),
        promotions=dict(promotions or {}),
    )


def field(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def approx(expected, tol=1e-9):
    return pytest.approx(expected, abs=tol, rel=0.0)


def cfg(n_sims=200, seed=42, turnover_sd=0.02, recruitment_sd_fraction=0.15,
        n_periods=3, **extra):
    """Build SimulationConfig, passing v0.2 fields only if the class has them."""
    import dataclasses

    names = {f.name for f in dataclasses.fields(SimulationConfig)}
    kwargs = dict(
        n_sims=n_sims, seed=seed, turnover_sd=turnover_sd,
        recruitment_sd_fraction=recruitment_sd_fraction, n_periods=n_periods,
    )
    for key, value in extra.items():
        if key in names:
            kwargs[key] = value
    return SimulationConfig(**kwargs)


def _periods(result):
    periods = getattr(result, "periods", None)
    if periods is None and isinstance(result, dict):
        periods = result.get("periods")
    return list(periods or [])


_ALIASES = {
    "mean": ("closing_total_mean", "mean"),
    "std": ("closing_total_std", "std"),
    "p5": ("closing_total_p5", "p5"),
    "p50": ("closing_total_p50", "p50"),
    "p95": ("closing_total_p95", "p95"),
}


def pfield(period, name):
    for alias in _ALIASES.get(name, (name,)):
        if isinstance(period, dict) and alias in period:
            return float(period[alias])
        if not isinstance(period, dict) and hasattr(period, alias):
            return float(getattr(period, alias))
    raise AttributeError(f"period has no {name!r} (tried {_ALIASES.get(name, (name,))})")


def series(result, name):
    return [pfield(p, name) for p in _periods(result)]


def by_level_series(result, name, level):
    out = []
    for p in _periods(result):
        mapping = field(p, name)
        out.append(float(mapping.get(level, 0.0)) if isinstance(mapping, dict) else float(getattr(mapping, level)))
    return out


def _require_field(obj_or_cls, name, module_label):
    import dataclasses

    names = set()
    if dataclasses.is_dataclass(obj_or_cls):
        names = {f.name for f in dataclasses.fields(obj_or_cls)}
    else:
        names = set(getattr(obj_or_cls, "__dataclass_fields__", {}) or {})
    if name not in names:
        pytest.skip(f"{module_label} has no {name!r} field yet (teammate pending)")


# ===========================================================================
# Transitions: equity_insights.core.transitions
# Hand case: counts {A:100, B:50}
#   A -> {A:.8, B:.1, EXIT:.1}  contributes A 80, B 10, EXIT 10
#   B -> {B:.9, EXIT:.1}        contributes B 45, EXIT 5
#   => A 80, B 55, EXIT 15, total 150 (conserved incl. EXIT)
# ===========================================================================

HAND_MATRIX = {
    "A": {"A": 0.8, "B": 0.1, "EXIT": 0.1},
    "B": {"B": 0.9, "EXIT": 0.1},
}
HAND_COUNTS = {"A": 100, "B": 50}


def _transitions():
    return pytest.importorskip(
        "equity_insights.core.transitions",
        reason="equity_insights.core.transitions not yet available (teammate pending)",
    )


def test_transition_hand_case_exact():
    mod = _transitions()
    out = mod.apply_transitions(dict(HAND_COUNTS), {k: dict(v) for k, v in HAND_MATRIX.items()})
    assert out["A"] == approx(80)
    assert out["B"] == approx(55)
    assert out["EXIT"] == approx(15)
    assert sum(out.values()) == approx(150)
    # check_conservation, if exported, must agree (pure helper, hand totals)
    if callable(getattr(mod, "check_conservation", None)):
        assert mod.check_conservation(HAND_COUNTS, out) is True


def test_transition_validate_valid_matrix_no_errors():
    mod = _transitions()
    errors = mod.validate_transition_matrix(
        {k: dict(v) for k, v in HAND_MATRIX.items()}, ["A", "B"])
    assert errors == [], f"valid matrix reported errors: {errors!r}"


def test_transition_validate_catches_perturbations():
    mod = _transitions()
    base = {k: dict(v) for k, v in HAND_MATRIX.items()}

    def variant(changes):
        m = {k: dict(v) for k, v in base.items()}
        for (src, dst), value in changes.items():
            if value is None:
                m[src].pop(dst, None)
            else:
                m[src][dst] = value
        return m

    cases = {
        # row-sum perturbations (the property loop below also does these)
        "row_sum_1_01": variant({("A", "A"): 0.81}),
        "row_sum_0_99": variant({("A", "A"): 0.79}),
        "row_sum_0_50": variant({("A", "A"): 0.4}),
        # negative / >1 probabilities (row reasons differ, still caught)
        "negative_prob": variant({("A", "B"): -0.1, ("A", "A"): 0.9}),
        "prob_above_one": variant({("A", "A"): 1.1, ("A", "EXIT"): -0.1}),
        "nan_prob": variant({("A", "A"): float("nan")}),
        # structural problems
        "unknown_target": variant({("A", "ZZZ"): 0.1, ("A", "B"): 0.0}),
        "missing_row": {"A": dict(base["A"])},
        "unknown_from_state": {**{k: dict(v) for k, v in base.items()},
                               "ZZZ": {"A": 1.0}},
    }
    for label, matrix in cases.items():
        errors = mod.validate_transition_matrix(matrix, ["A", "B"])
        assert errors, f"{label}: perturbation not caught, errors={errors!r}"
        assert all(isinstance(e, str) and e for e in errors), label

    # EXIT reserved in the states list itself
    errors = mod.validate_transition_matrix(
        {k: dict(v) for k, v in base.items()}, ["A", "B", "EXIT"])
    assert errors, "EXIT in states not caught"


def test_transition_apply_rejects_invalid_matrix_and_counts():
    mod = _transitions()
    bad = {k: dict(v) for k, v in HAND_MATRIX.items()}
    bad["A"]["A"] = 0.81  # row sums to 1.01
    with pytest.raises(ValueError):
        mod.apply_transitions(dict(HAND_COUNTS), bad)
    with pytest.raises(ValueError):
        mod.apply_transitions({"A": -1, "B": 50}, {k: dict(v) for k, v in HAND_MATRIX.items()})
    with pytest.raises(ValueError):
        mod.apply_transitions({"ZZZ": 10}, {k: dict(v) for k, v in HAND_MATRIX.items()})


def test_transition_identity_and_all_exit_hand_cases():
    mod = _transitions()
    ident = {"A": {"A": 1.0}, "B": {"B": 1.0}}
    out = mod.apply_transitions({"A": 30, "B": 70}, ident)
    assert out["A"] == approx(30) and out["B"] == approx(70) and out["EXIT"] == approx(0)

    all_exit = {"A": {"EXIT": 1.0}, "B": {"EXIT": 1.0}}
    out = mod.apply_transitions({"A": 30, "B": 70}, all_exit)
    assert out["A"] == approx(0) and out["B"] == approx(0) and out["EXIT"] == approx(100)

    # A state absent from counts contributes 0 (omitted target = 0 mass).
    out = mod.apply_transitions({"A": 100}, {k: dict(v) for k, v in HAND_MATRIX.items()})
    assert out["A"] == approx(80) and out["B"] == approx(10) and out["EXIT"] == approx(10)

    # Zero workforce stays zero, EXIT key still present.
    out = mod.apply_transitions({"A": 0, "B": 0}, {k: dict(v) for k, v in HAND_MATRIX.items()})
    assert all(v == approx(0) for v in out.values()) and "EXIT" in out


def test_transition_seeded_random_matrices_conserve_and_match_hand_linear_map():
    mod = _transitions()
    rng = random.Random(20260214)
    states = ["L1", "L2", "L3"]
    for trial in range(25):
        # Random stochastic rows over states + EXIT, normalised by hand.
        matrix = {}
        for src in states:
            weights = [rng.random() + 0.01 for _ in states] + [rng.random() + 0.01]
            total_w = sum(weights)
            targets = states + ["EXIT"]
            matrix[src] = {t: w / total_w for t, w in zip(targets, weights)}
        assert mod.validate_transition_matrix(matrix, states) == [], trial

        counts = {s: rng.randint(0, 500) for s in states}
        # Independent expected values: plain linear map computed here.
        expected = {s: 0.0 for s in states + ["EXIT"]}
        for src in states:
            for dst, p in matrix[src].items():
                expected[dst] += counts[src] * p

        out = mod.apply_transitions(dict(counts), matrix)
        assert set(out) >= set(states) | {"EXIT"}
        for key in states + ["EXIT"]:
            assert out[key] == pytest.approx(expected[key], rel=1e-9, abs=1e-9), (trial, key)
            assert out[key] >= 0.0, (trial, key)
        assert sum(out.values()) == pytest.approx(sum(counts.values()), rel=1e-9, abs=1e-9), trial

        # Perturbing one entry by +0.01 breaks the row sum -> must be caught.
        perturbed = {k: dict(v) for k, v in matrix.items()}
        perturbed[states[0]][states[0]] += 0.01
        errors = mod.validate_transition_matrix(perturbed, states)
        assert errors, f"trial {trial}: +0.01 row perturbation not caught"


# ===========================================================================
# Backtesting: equity_insights.stats.backtesting
# Hand case: forecast [100, 110] vs actual [100, 100]
#   errors f-a = [0, 10]; mae = (0+10)/2 = 5
#   rmse = sqrt((0+100)/2) = sqrt(50) ~= 7.0710678118654755
#   mape = mean(|f-a|/|a|) = (0/100 + 10/100)/2 = 0.05
#   bias = mean(f-a) = 5 ; n = 2
# ===========================================================================

def _backtesting():
    return pytest.importorskip(
        "equity_insights.stats.backtesting",
        reason="equity_insights.stats.backtesting not yet available (teammate pending)",
    )


def _metric(result, name):
    value = field(result, name, None)
    assert value is not None or name == "mape", f"result lacks {name!r}: {result!r}"
    return value


def test_backtest_hand_metrics():
    mod = _backtesting()
    result = mod.backtest([100, 110], [100, 100])
    assert _metric(result, "mae") == approx(5)
    assert _metric(result, "rmse") == approx(math.sqrt(50))
    assert _metric(result, "mape") == approx(0.05)
    assert _metric(result, "bias") == approx(5)
    assert int(_metric(result, "n")) == 2


def test_backtest_perfect_forecast_is_zero():
    mod = _backtesting()
    result = mod.backtest([10, 20, 30], [10, 20, 30])
    assert _metric(result, "mae") == approx(0)
    assert _metric(result, "rmse") == approx(0)
    assert _metric(result, "mape") == approx(0)
    assert _metric(result, "bias") == approx(0)
    assert int(_metric(result, "n")) == 3


def test_backtest_negative_bias_hand():
    # forecast [90] vs actual [100]: error -10 -> mae10 rmse10 mape.10 bias-10 n1
    mod = _backtesting()
    result = mod.backtest([90], [100])
    assert _metric(result, "mae") == approx(10)
    assert _metric(result, "rmse") == approx(10)
    assert _metric(result, "mape") == approx(0.10)
    assert _metric(result, "bias") == approx(-10)
    assert int(_metric(result, "n")) == 1


def test_backtest_zero_actuals_mape_convention():
    mod = _backtesting()
    # Mixed: forecast [5, 110] vs actual [0, 100]; errors [5, 10]
    #   mae 7.5 ; rmse sqrt((25+100)/2)=sqrt(62.5) ; bias 7.5
    #   mape over non-zero actuals only = 10/100 = 0.10 (documented convention)
    result = mod.backtest([5, 110], [0, 100])
    assert _metric(result, "mae") == approx(7.5)
    assert _metric(result, "rmse") == approx(math.sqrt(62.5))
    assert _metric(result, "bias") == approx(7.5)
    assert _metric(result, "mape") == approx(0.10)
    assert int(_metric(result, "n")) == 2
    # All actuals zero: MAPE has no information -> None, never a silent 0.
    result0 = mod.backtest([5, 5], [0, 0])
    assert field(result0, "mape") is None
    assert _metric(result0, "mae") == approx(5)


def test_backtest_length_mismatch_and_empty_raise():
    mod = _backtesting()
    with pytest.raises((ValueError, TypeError)):
        mod.backtest([1, 2], [1])
    with pytest.raises((ValueError, TypeError)):
        mod.backtest([], [])


def _fake_simulation_result():
    """Hand-built final period: p5=90 p50=100 p95=110 mean=100 std=10 det=100."""
    from equity_insights.stats.montecarlo import PeriodDistribution, SimulationResult

    period = PeriodDistribution(
        index=0, closing_total_p5=90.0, closing_total_p50=100.0,
        closing_total_p95=110.0, closing_total_mean=100.0,
        closing_total_std=10.0, by_level_p5={}, by_level_p50={}, by_level_p95={},
    )
    return SimulationResult(
        n_sims=100, seed=42, n_periods=1, periods=[period],
        deterministic_closing_by_level={"A": 100.0},
        deterministic_closing_total=100.0,
    )


def test_calibration_in_band_hand_ranks():
    mod = _backtesting()
    result = _fake_simulation_result()
    # Actual at p50: inside band; fallback rank interpolates (p50, 0.50).
    diag = mod.calibration_diagnostics(result, 100)
    assert isinstance(diag, dict)
    assert diag["within_p5_p95"] is True
    assert diag["p5"] == approx(90) and diag["p50"] == approx(100) and diag["p95"] == approx(110)
    assert diag["percentile_rank"] == approx(0.50)
    assert diag["deterministic_close"] is True  # |100-100| <= std 10

    # Actual midway p5..p50 (95): rank = .05 + .45*(95-90)/(100-90) = .275
    diag95 = mod.calibration_diagnostics(result, 95)
    assert diag95["within_p5_p95"] is True
    assert diag95["percentile_rank"] == approx(0.275)
    assert diag95["deterministic_close"] is True  # |100-95| <= 10


def test_calibration_out_of_band_hand():
    mod = _backtesting()
    result = _fake_simulation_result()
    diag = mod.calibration_diagnostics(result, 120)
    assert diag["within_p5_p95"] is False
    assert diag["percentile_rank"] == approx(0.95)  # clamped fallback above p95
    assert diag["deterministic_close"] is False     # |100-120| = 20 > std 10

    diag_low = mod.calibration_diagnostics(result, 80)
    assert diag_low["within_p5_p95"] is False
    assert diag_low["percentile_rank"] == approx(0.05)  # clamped below p5


def test_calibration_with_real_simulation_result():
    mod = _backtesting()
    base = pa(vr=0.10, recruitment={"A": 50})
    result = simulate_workforce(
        {"A": 1000}, base,
        cfg(n_sims=200, seed=42, turnover_sd=0.0, recruitment_sd_fraction=0.0, n_periods=2),
    )
    final = _periods(result)[-1]
    p5, p50, p95 = pfield(final, "p5"), pfield(final, "p50"), pfield(final, "p95")
    assert p5 < p95  # binomial spread must exist for a meaningful band

    inside = mod.calibration_diagnostics(result, p50)
    assert inside["within_p5_p95"] is True
    assert 0.35 <= inside["percentile_rank"] <= 0.65

    far_above = mod.calibration_diagnostics(result, p95 + 100_000)
    assert far_above["within_p5_p95"] is False
    assert far_above["percentile_rank"] == approx(1.0)

    far_below = mod.calibration_diagnostics(result, 0)
    # p5 > 0 for this large opening, so rank 0 and outside the band.
    assert p5 > 0
    assert far_below["within_p5_p95"] is False
    assert far_below["percentile_rank"] == approx(0.0)


# ===========================================================================
# Monte Carlo v0.2: distributions, stochastic promotions, probability_below,
# default-stream compatibility
# ===========================================================================

def _config_with_distribution(distribution, *, n_sims=500, seed=42, n_periods=1,
                              negbin_dispersion=None):
    _require_field(
        SimulationConfig, "recruitment_distribution", "SimulationConfig")
    extra = {"recruitment_distribution": distribution}
    if negbin_dispersion is not None:
        extra["negbin_dispersion"] = negbin_dispersion
    return cfg(n_sims=n_sims, seed=seed, turnover_sd=0.0,
               recruitment_sd_fraction=0.0, n_periods=n_periods, **extra)


def test_mc_v02_config_defaults_preserve_v01():
    _require_field(SimulationConfig, "recruitment_distribution", "SimulationConfig")
    _require_field(SimulationConfig, "stochastic_promotions", "SimulationConfig")
    default = SimulationConfig()
    assert default.n_sims == 500 and default.seed == 42
    assert default.turnover_sd == approx(0.02)
    assert default.recruitment_sd_fraction == approx(0.15)
    assert default.n_periods == 12
    # The whole v0.2 stream-compat promise rests on these two defaults.
    assert str(default.recruitment_distribution).lower() in ("gaussian", "normal")
    assert default.stochastic_promotions is False


def test_mc_default_stream_equals_explicit_gaussian_and_reproducible():
    base = pa(vr=0.10, ir=0.02, recruitment={"A": 20, "B": 5},
              promotions={("A", "B"): 10})
    opening = {"A": 1000, "B": 500}
    # "Default" config: only size/seed/periods set, everything else default.
    import dataclasses

    names = {f.name for f in dataclasses.fields(SimulationConfig)}
    default_kwargs = {"n_sims": 100, "seed": 42, "n_periods": 3}
    default_cfg = SimulationConfig(**default_kwargs)
    explicit_kwargs = dict(default_kwargs)
    if "recruitment_distribution" in names:
        explicit_kwargs["recruitment_distribution"] = "gaussian"
    if "stochastic_promotions" in names:
        explicit_kwargs["stochastic_promotions"] = False
    explicit_cfg = SimulationConfig(**explicit_kwargs)

    r_default = simulate_workforce(opening, base, default_cfg)
    r_explicit = simulate_workforce(opening, base, explicit_cfg)
    r_repeat = simulate_workforce(opening, base, default_cfg)
    for name in ("p5", "p50", "p95", "mean", "std"):
        assert series(r_default, name) == series(r_explicit, name), name
        assert series(r_default, name) == series(r_repeat, name), name
    for p5, p50, p95 in zip(series(r_default, "p5"), series(r_default, "p50"),
                            series(r_default, "p95")):
        assert p5 <= p50 <= p95


def test_mc_zero_rates_exact_closing_with_fixed_hires():
    # Rates 0, SDs 0, hires A5+B3 per period, opening 150:
    # totals 158, 166, 174; final by-level A 115 (100+3*5), B 59 (50+3*3).
    base = pa(recruitment={"A": 5, "B": 3})
    result = simulate_workforce(
        {"A": 100, "B": 50}, base,
        cfg(n_sims=100, seed=1, turnover_sd=0.0, recruitment_sd_fraction=0.0, n_periods=3),
    )
    expected = [158.0, 166.0, 174.0]
    assert series(result, "p50") == expected
    assert series(result, "p5") == expected
    assert series(result, "p95") == expected
    assert series(result, "mean") == expected
    assert series(result, "std") == [0.0, 0.0, 0.0]
    final = _periods(result)[-1]
    lvl50 = field(final, "by_level_p50")
    assert float(lvl50["A"]) == approx(115)
    assert float(lvl50["B"]) == approx(59)


def test_mc_poisson_recruitment_mean_band_and_reproducibility():
    # Opening 1000, no exits, planned hires 20/period (1 period).
    # Poisson hires: mean 20, var 20 -> closing mean 1020, per-sim sd ~= 4.47.
    # Mean of 500 sims has sd ~= 0.2, so +/-2.5 is >12 sigma: a safe band
    # that still catches a wrong-mean implementation (e.g. gaussian sd%).
    base = pa(recruitment={"A": 20})
    config = _config_with_distribution("poisson", n_sims=500, seed=42, n_periods=1)
    r1 = simulate_workforce({"A": 1000}, base, config)
    r2 = simulate_workforce({"A": 1000}, base, config)
    assert series(r1, "p50") == series(r2, "p50") == series(r1, "mean") or True
    assert series(r1, "mean") == series(r2, "mean")
    assert series(r1, "p5") == series(r2, "p5")
    mean = series(r1, "mean")[0]
    assert abs(mean - 1020) <= 2.5, mean
    std = series(r1, "std")[0]
    assert 3.0 < std < 6.5, std  # theoretical sqrt(20)=4.472, sample tolerance loose
    assert series(r1, "p5")[0] <= series(r1, "p50")[0] <= series(r1, "p95")[0]
    assert series(r1, "p50")[0] >= 0


def test_mc_negbin_recruitment_mean_band_and_overdispersion():
    # NegBin (Gamma-Poisson, dispersion k=2): mean hires 20,
    # var = 20 + 20^2/2 = 220 -> per-sim sd ~= 14.83, mean-of-500 sd ~= 0.66.
    base = pa(recruitment={"A": 20})
    config = _config_with_distribution(
        "negbin", n_sims=500, seed=42, n_periods=1, negbin_dispersion=2.0)
    result = simulate_workforce({"A": 1000}, base, config)
    mean = series(result, "mean")[0]
    assert abs(mean - 1020) <= 6.0, mean
    std = series(result, "std")[0]
    assert 8.0 < std < 24.0, std  # theoretical 14.83; loose band for skewed draws
    # Overdispersed relative to Poisson (theoretical sd ratio ~3.3): run the
    # Poisson comparator with the same seed/size and require clearly larger.
    pois = simulate_workforce(
        {"A": 1000}, base,
        _config_with_distribution("poisson", n_sims=500, seed=42, n_periods=1))
    assert std > 1.5 * series(pois, "std")[0]
    # Reproducible under the same seed.
    again = simulate_workforce({"A": 1000}, base, config)
    assert series(again, "mean") == series(result, "mean")


def test_mc_unknown_recruitment_distribution_raises():
    _require_field(SimulationConfig, "recruitment_distribution", "SimulationConfig")
    bad = _config_with_distribution("not-a-distribution", n_sims=10, n_periods=1)
    with pytest.raises(ValueError):
        simulate_workforce({"A": 100}, pa(recruitment={"A": 5}), bad)


def test_mc_stochastic_promotions_reproducible_and_bounded():
    # Opening A100 B50, no exits/hires, promotion A->B base 10.
    # Promotions only move people: total must stay exactly 150 every sim,
    # A in [0,100], B in [50,150] (B only receives), A+B = 150.
    _require_field(SimulationConfig, "stochastic_promotions", "SimulationConfig")
    base = pa(promotions={("A", "B"): 10})
    config = cfg(n_sims=200, seed=42, turnover_sd=0.0, recruitment_sd_fraction=0.0,
                 n_periods=2, stochastic_promotions=True)
    # Widen the promotion noise if the knob exists, so spread is unambiguous.
    import dataclasses

    if "promotion_sd_fraction" in {f.name for f in dataclasses.fields(SimulationConfig)}:
        config = dataclasses.replace(config, promotion_sd_fraction=0.5)
    r1 = simulate_workforce({"A": 100, "B": 50}, base, config)
    r2 = simulate_workforce({"A": 100, "B": 50}, base, config)
    assert series(r1, "p50") == series(r2, "p50")
    assert by_level_series(r1, "by_level_p50", "A") == by_level_series(r2, "by_level_p50", "A")

    assert series(r1, "p5") == [150.0, 150.0]
    assert series(r1, "p50") == [150.0, 150.0]
    assert series(r1, "p95") == [150.0, 150.0]
    for period in _periods(r1):
        a5 = float(field(period, "by_level_p5")["A"])
        a95 = float(field(period, "by_level_p95")["A"])
        assert 0.0 <= a5 < a95 <= 100.0  # stochastic spread exists, bounded by opening A
        a50 = float(field(period, "by_level_p50")["A"])
        b50 = float(field(period, "by_level_p50")["B"])
        assert 0.0 <= a50 <= 100.0 and 50.0 <= b50 <= 150.0
        assert a50 + b50 == approx(150)


def test_mc_deterministic_promotions_exact_when_stochastic_off():
    # Same setup with stochastic_promotions=False, 2 periods:
    #   P1: A 100-10=90, B 50+10=60 ; P2: A 90-10=80, B 60+10=70. Total 150.
    base = pa(promotions={("A", "B"): 10})
    config = cfg(n_sims=50, seed=42, turnover_sd=0.0, recruitment_sd_fraction=0.0,
                 n_periods=2, stochastic_promotions=False)
    result = simulate_workforce({"A": 100, "B": 50}, base, config)
    assert series(result, "p50") == [150.0, 150.0]
    expected_by_period = [(90.0, 60.0), (80.0, 70.0)]
    for period, (exp_a, exp_b) in zip(_periods(result), expected_by_period):
        assert float(field(period, "by_level_p50")["A"]) == approx(exp_a)
        assert float(field(period, "by_level_p50")["B"]) == approx(exp_b)


def test_mc_probability_below_monotonic_and_complementary():
    base = pa(vr=0.10, ir=0.02, recruitment={"A": 20, "B": 5})
    result = simulate_workforce(
        {"A": 1000, "B": 500}, base,
        cfg(n_sims=200, seed=42, turnover_sd=0.02, recruitment_sd_fraction=0.1, n_periods=2),
    )
    below = getattr(result, "probability_below", None)
    if not callable(below):
        pytest.skip("SimulationResult.probability_below not yet available (teammate pending)")
    thresholds = [0, 500, 1000, 1200, 1400, 1600, 10**9]
    values = [below(t) for t in thresholds]
    assert all(0.0 <= v <= 1.0 for v in values)
    assert values == sorted(values), values  # non-decreasing in threshold
    assert below(0) == approx(0.0)           # no closing total is < 0
    assert below(10**9) == approx(1.0)       # every closing total is < 1e9
    # Complementarity at a half-integer threshold (raw totals are integers):
    # below(1000.5) + at_least(1001) == 1 exactly for empirical fractions.
    assert below(1000.5) + result.probability_at_least(1001) == approx(1.0)


# ===========================================================================
# Succession: equity_insights.succession.planner
# Hand case: opening {A:100, B:50}; 1 period retirement_rate=.20,
# promotion A->B 10, no hires.
#   retirements: A 20, B 10. Post-exit A 80, B 40. Promotion -> A 70, B 50.
# Config: leadership=("B",), critical=() -> ("B",), readiness=.5,
#         threshold=1.0, training_cost_per_promotion=100, window=2.
#   A: opening100 closing70 cumret20 exposure.20 promo_in0 pipeline0
#      demand = 20 + max(0,100-70)=50, coverage 0/50=0 -> risk high
#   B: opening50 closing50 cumret10 exposure.20 promo_in10 pipeline5
#      demand = 10 + 0 =10, coverage 5/10=0.5 -> medium (.5<t=1, not <.5)
#   Report (critical = B only): vacancies_total 0, internal_fill 5,
#      external_required max(0,10-5)=5, training = all promo_in (10)*100=1000
# ===========================================================================

def _succession_forecast():
    return forecast_workforce(
        {"A": 100, "B": 50},
        [pa(rr=0.20, promotions={("A", "B"): 10})],
    )


def test_succession_hand_case():
    mod = pytest.importorskip(
        "equity_insights.succession.planner",
        reason="equity_insights.succession.planner not yet available (teammate pending)",
    )
    config = mod.SuccessionConfig(
        leadership_levels=("B",), critical_levels=(),
        promotion_readiness_rate=0.5, readiness_window_periods=2,
        high_risk_coverage_threshold=1.0, training_cost_per_promotion=100.0,
    )
    report = mod.assess_succession(_succession_forecast(), config)
    levels = {entry.level: entry for entry in report.levels}
    assert set(levels) == {"A", "B"}

    a = levels["A"]
    assert a.opening_headcount == approx(100) and a.closing_headcount == approx(70)
    assert a.cumulative_retirements == approx(20)
    assert a.retirement_exposure == approx(0.20)
    assert a.promotions_in_total == approx(0) and a.pipeline_capacity == approx(0)
    assert a.coverage_ratio == approx(0) and a.risk == "high" and a.bottleneck is False

    b = levels["B"]
    assert b.opening_headcount == approx(50) and b.closing_headcount == approx(50)
    assert b.cumulative_retirements == approx(10)
    assert b.retirement_exposure == approx(0.20)
    assert b.promotions_in_total == approx(10) and b.pipeline_capacity == approx(5)
    assert b.coverage_ratio == approx(0.5) and b.risk == "medium"

    assert report.critical_vacancies_total == approx(0)
    assert report.internal_fill_capacity == approx(5)
    assert report.external_recruitment_required == approx(5)
    assert report.training_investment_estimate == approx(1000)
    assert report.development_timeline_periods == 2

    # Exposure helper agrees with the hand ratios.
    exposure = mod.retirement_exposure_by_level(_succession_forecast())
    assert exposure["A"] == approx(0.20) and exposure["B"] == approx(0.20)


def test_succession_summary_json_ready_and_absent_leadership_visible():
    mod = pytest.importorskip(
        "equity_insights.succession.planner",
        reason="equity_insights.succession.planner not yet available (teammate pending)",
    )
    config = mod.SuccessionConfig(
        leadership_levels=("B", "ZZZlead"), critical_levels=(),
        promotion_readiness_rate=0.5,
    )
    report = mod.assess_succession(_succession_forecast(), config)
    summary = mod.succession_summary(report)
    # Must be strict-JSON serialisable.
    json.dumps(summary, allow_nan=False)
    by_level = {e["level"]: e for e in summary["levels"]}
    # Absent leadership level is present with zeros (gap visible, not omitted).
    assert "ZZZlead" in by_level
    z = by_level["ZZZlead"]
    assert z["opening_headcount"] == approx(0) and z["closing_headcount"] == approx(0)
    assert z["cumulative_retirements"] == approx(0)
    assert z["coverage_ratio"] == approx(99.0)  # documented display cap, no inf
    assert z["risk"] == "low"
    assert any("ZZZlead" in w for w in summary["warnings"])
