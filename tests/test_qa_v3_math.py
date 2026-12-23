"""Independent QA (v0.3) — shocks, stress testing, calibration (hand-computed).

Expected numbers are hand-derived in comments from the documented
contracts, never by calling the code under test to produce them.
New teammate modules are imported per-test (importorskip with reason):
equity_insights.stats.shocks, equity_insights.core.stress,
equity_insights.stats.calibration. No simulation here exceeds 300 sims.
"""

from __future__ import annotations

import copy
import dataclasses
import inspect
import json
import math

import pytest

from equity_insights.core.financial import FinancialAssumptions, project_financials
from equity_insights.core.workforce import PeriodAssumptions, forecast_workforce
from equity_insights.stats.montecarlo import SimulationConfig, simulate_workforce

TOL = 1e-9


def approx(expected, tol=1e-9):
    return pytest.approx(expected, abs=tol, rel=0.0)


def pa(vr=0.0, ir=0.0, rr=0.0, recruitment=None, promotions=None):
    return PeriodAssumptions(
        voluntary_turnover_rate=vr,
        involuntary_turnover_rate=ir,
        retirement_rate=rr,
        recruitment_by_level=dict(recruitment or {}),
        promotions=dict(promotions or {}),
    )


def _field_names(cls) -> set[str]:
    if dataclasses.is_dataclass(cls):
        return {f.name for f in dataclasses.fields(cls)}
    try:
        return set(inspect.signature(cls).parameters)
    except (TypeError, ValueError):
        return set()


def _get(obj, *names, default=None):
    for name in names:
        if isinstance(obj, dict) and name in obj:
            return obj[name]
        if not isinstance(obj, dict) and hasattr(obj, name):
            return getattr(obj, name)
    return default


def _series(result, attr):
    return [float(getattr(p, attr)) for p in result.periods]


# ===========================================================================
# Correlated shocks: equity_insights.stats.shocks
# ===========================================================================

def _shocks():
    return pytest.importorskip(
        "equity_insights.stats.shocks",
        reason="equity_insights.stats.shocks not yet available (teammate pending)",
    )


def _make_shock(mod, **overrides):
    cls = getattr(mod, "ShockConfig", None)
    if cls is None:
        pytest.skip("equity_insights.stats.shocks has no ShockConfig yet (teammate pending)")
    names = _field_names(cls)
    if names and "enabled" not in names:
        pytest.skip("ShockConfig has no 'enabled' field yet (teammate pending)")
    kwargs = {}
    wanted = dict(
        enabled=True,
        turnover_shock_sd=0.05,
        recruitment_shock_sd_fraction=0.10,
        retirement_shock_sd=0.01,
        persistence=0.0,
        duration_periods=12,
        cross_level_correlation=0.0,
    )
    wanted.update(overrides)
    for key, value in wanted.items():
        if not names or key in names:
            kwargs[key] = value
    return cls(**kwargs)


def _sim_cfg(shock=None, n_sims=200, seed=42, n_periods=3, turnover_sd=0.0,
             recruitment_sd_fraction=0.0):
    names = _field_names(SimulationConfig)
    kwargs = dict(n_sims=n_sims, seed=seed, n_periods=n_periods,
                  turnover_sd=turnover_sd,
                  recruitment_sd_fraction=recruitment_sd_fraction)
    if shock is not None:
        if "shock" in names:
            kwargs["shock"] = shock
            return SimulationConfig(**kwargs)
        cfg = SimulationConfig(**kwargs)
        try:
            object.__setattr__(cfg, "shock", shock)
        except Exception:
            pytest.skip("SimulationConfig has no 'shock' field yet (teammate pending)")
        return cfg
    return SimulationConfig(**kwargs)


def _draw(mod, config, n_periods, levels):
    """Call draw_shock_path(rng, n_periods, config, levels?) adaptively."""
    fn = getattr(mod, "draw_shock_path", None)
    if not callable(fn):
        pytest.skip("equity_insights.stats.shocks has no draw_shock_path yet (teammate pending)")
    import numpy as np

    rng = np.random.default_rng(20261214)
    params = list(inspect.signature(fn).parameters)
    kwargs = {}
    # Fill by parameter-name heuristics; fall back to positional order.
    for name in params:
        low = name.lower()
        if "level" in low:
            kwargs[name] = list(levels)
        elif low in ("n_periods", "periods", "horizon", "n", "length"):
            kwargs[name] = n_periods
        elif "config" in low or "shock" in low:
            kwargs[name] = config
        elif "rng" in low or "random" in low or "generator" in low:
            kwargs[name] = rng
    try:
        if len(kwargs) == len(params):
            return fn(**kwargs)
    except TypeError:
        pass
    # Positional attempt in declared order, skipping unfilled kwargs.
    args = []
    for name in params:
        if name in kwargs:
            args.append(kwargs[name])
    return fn(*args)


def _is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _level_series_candidates(result, levels, n_periods):
    """Normalise assorted draw_shock_path shapes to [(label, {level: series})].

    Handles: dict level->series, dict level->channel->series,
    dict channel->level->series, list per period of dicts, 2-D/3-D arrays
    (via tolist), and objects with per-channel attributes.
    """
    out: list[tuple[str, dict[str, list[float]]]] = []

    def add(label, mapping):
        series = {}
        for lvl in levels:
            if lvl in mapping:
                vals = mapping[lvl]
                if isinstance(vals, (list, tuple)) and vals and all(_is_num(v) for v in vals):
                    series[lvl] = [float(v) for v in vals]
        if len(series) == len(levels) and all(len(s) == n_periods for s in series.values()):
            out.append((label, series))

    def walk(obj, label=""):
        if obj is None:
            return
        if hasattr(obj, "tolist") and not isinstance(obj, (list, tuple, dict)):
            walk(obj.tolist(), label or "array")
            return
        if isinstance(obj, dict):
            keys = set(obj)
            if keys & set(levels):
                # level -> series, or level -> channel -> series
                if all(isinstance(obj[l], (list, tuple)) and obj[l] and _is_num(obj[l][0])
                       for l in levels if l in obj):
                    add(label or "values", obj)
                for l in levels:
                    sub = obj.get(l)
                    if isinstance(sub, dict):
                        for ch, vals in sub.items():
                            if isinstance(vals, (list, tuple)) and all(_is_num(v) for v in vals):
                                add(f"{l}:{ch}" if False else str(ch), {l: vals}) if False else None
                        # channel -> series-for-this-level assembled below
                # level -> channel -> series: transpose per channel
                channels = set()
                for l in levels:
                    if isinstance(obj.get(l), dict):
                        channels.update(obj[l].keys())
                for ch in channels:
                    mapping = {l: obj[l][ch] for l in levels
                               if isinstance(obj.get(l), dict) and ch in obj[l]}
                    if len(mapping) == len(levels):
                        add(str(ch), mapping)
                return
            # channel -> level -> series (or channel -> series)
            for key, val in obj.items():
                if isinstance(val, dict) and (set(val) & set(levels)):
                    add(str(key), val)
                elif isinstance(val, (list, tuple)) and val and isinstance(val[0], dict):
                    walk(val, str(key))
                elif isinstance(val, (list, tuple)) and val and all(_is_num(v) for v in val):
                    pass  # single series without levels: handled by caller if 1 level
            return
        if isinstance(obj, (list, tuple)):
            if obj and all(isinstance(e, dict) for e in obj):
                # per-period dicts
                by_level: dict[str, list[float]] = {l: [] for l in levels}
                ok = True
                for entry in obj:
                    if set(entry) & set(levels):
                        for l in levels:
                            v = entry.get(l)
                            if isinstance(v, dict):
                                ok = False
                                break
                            by_level[l].append(float(v))
                    else:
                        ok = False
                    if not ok:
                        break
                if ok:
                    add(label or "per-period", by_level)
                    return
                # per-period channel->level->value: transpose by channel
                channels = set()
                for entry in obj:
                    for k, v in entry.items():
                        if isinstance(v, dict):
                            channels.add(str(k))
                for ch in channels:
                    mapping = {l: [] for l in levels}
                    good = True
                    for entry in obj:
                        sub = entry.get(ch)
                        if not isinstance(sub, dict):
                            good = False
                            break
                        for l in levels:
                            mapping[l].append(float(sub[l]))
                    if good:
                        add(ch, mapping)
                return
            if obj and all(isinstance(e, (list, tuple)) for e in obj):
                arr = [list(e) for e in obj]
                # (n_periods, n_levels) or (n_levels, n_periods)
                if len(arr) == n_periods and arr and len(arr[0]) == len(levels) \
                        and all(_is_num(v) for row in arr for v in row):
                    add(label or "matrix-periods-x-levels",
                        {l: [float(arr[i][j]) for i in range(n_periods)]
                         for j, l in enumerate(levels)})
                elif len(arr) == len(levels) and arr and len(arr[0]) == n_periods \
                        and all(_is_num(v) for row in arr for v in row):
                    add(label or "matrix-levels-x-periods",
                        {l: [float(v) for v in arr[j]] for j, l in enumerate(levels)})
                else:
                    for idx, sub in enumerate(arr):
                        walk(sub, f"{label}[{idx}]")
                return
            return
        # Object with attributes (channel attributes or a mapping attr).
        for attr in ("turnover", "turnover_shock", "turnover_shocks", "recruitment",
                     "recruitment_shock", "retirement", "retirement_shock",
                     "shocks", "by_level", "levels", "path", "values"):
            if hasattr(obj, attr):
                walk(getattr(obj, attr), attr)

    walk(result)
    return out


def _main_series(mod, config, n_periods, levels):
    result = _draw(mod, config, n_periods, levels)
    cands = _level_series_candidates(result, list(levels), n_periods)
    if not cands:
        # Single-level / channel-series fallback: dict channel->series.
        if isinstance(result, dict):
            for key, val in result.items():
                if isinstance(val, (list, tuple)) and val and all(_is_num(v) for v in val) \
                        and len(val) == n_periods:
                    return {levels[0]: [float(v) for v in val]}
        pytest.fail(
            f"could not extract per-level series from draw_shock_path result "
            f"type={type(result).__name__!r} value={result!r:.500} "
            f"(owner: equity_insights/stats/shocks.py)"
        )
    # Prefer a turnover-labelled candidate if present.
    for label, mapping in cands:
        if "turnover" in str(label).lower():
            return mapping
    return cands[0][1]


def test_shock_disabled_identical_to_no_shock_same_seed():
    mod = _shocks()
    base = pa(vr=0.10, ir=0.02, recruitment={"A": 20, "B": 5})
    opening = {"A": 1000, "B": 500}
    plain = simulate_workforce(opening, base, _sim_cfg(n_sims=100, seed=42, n_periods=3))
    # Disabled even with large SDs configured must be a no-op (exact series).
    disabled = _make_shock(mod, enabled=False, turnover_shock_sd=0.5,
                           recruitment_shock_sd_fraction=0.5, retirement_shock_sd=0.5,
                           persistence=0.9, cross_level_correlation=1.0)
    shocked_off = simulate_workforce(
        opening, base, _sim_cfg(shock=disabled, n_sims=100, seed=42, n_periods=3))
    assert _series(shocked_off, "closing_total_p50") == _series(plain, "closing_total_p50")
    assert _series(shocked_off, "closing_total_mean") == _series(plain, "closing_total_mean")
    assert _series(shocked_off, "closing_total_p5") == _series(plain, "closing_total_p5")


def test_shock_rho1_cross_level_paths_identical():
    mod = _shocks()
    cfg = _make_shock(mod, enabled=True, turnover_shock_sd=0.10,
                      recruitment_shock_sd_fraction=0.10, retirement_shock_sd=0.05,
                      persistence=0.0, duration_periods=6, cross_level_correlation=1.0)
    levels = ["A", "B", "C"]
    result = _draw(mod, cfg, 6, levels)
    cands = _level_series_candidates(result, levels, 6)
    if not cands:
        pytest.fail(
            "could not extract per-level series from draw_shock_path at rho=1; "
            f"result={result!r:.500} (owner: equity_insights/stats/shocks.py)"
        )
    for label, mapping in cands:
        assert mapping["A"] == mapping["B"] == mapping["C"], (
            f"channel {label!r} differs across levels at rho=1: {mapping!r}")


def _lag1_autocorr(xs):
    # Hand Pearson lag-1 autocorrelation.
    n = len(xs)
    mean = sum(xs) / n
    num = sum((xs[i] - mean) * (xs[i + 1] - mean) for i in range(n - 1))
    den = sum((x - mean) ** 2 for x in xs)
    return num / den if den else 0.0


def test_shock_persistence_lag1_autocorr_higher_seeded_loose():
    mod = _shocks()
    n = 500
    # Landed semantics (shocks.py): lag-1 autocorr of a by_level path is
    # rho*phi, so rho must be 1 for phi to show in the per-level series.
    common = dict(enabled=True, turnover_shock_sd=0.10, recruitment_shock_sd_fraction=0.0,
                  retirement_shock_sd=0.0, duration_periods=n, cross_level_correlation=1.0)
    cfg_persist = _make_shock(mod, persistence=0.8, **common)
    cfg_iid = _make_shock(mod, persistence=0.0, **common)
    xs_p = _main_series(mod, cfg_persist, n, ["A"])["A"]
    xs_0 = _main_series(mod, cfg_iid, n, ["A"])["A"]
    ac_p = _lag1_autocorr(xs_p)
    ac_0 = _lag1_autocorr(xs_0)
    # AR(1) with phi=0.8: theoretical lag-1 ~0.8; phi=0: ~0. Loose seeded bands.
    assert ac_p > 0.4, f"persistent path lag-1 autocorr too low: {ac_p}"
    assert abs(ac_0) < 0.25, f"iid path lag-1 autocorr too high: {ac_0}"
    assert ac_p > ac_0 + 0.3, (ac_p, ac_0)


def test_shock_huge_turnover_sd_mean_below_deterministic():
    mod = _shocks()
    # Base exit rate 0.05 (voluntary only). Deterministic survival over
    # 3 periods: 1000 * 0.95^3 = 857.375. A huge clipped turnover shock
    # (sd 1.0 around 0.05, clipped to [0,1]) has mean exit rate ~0.47, so
    # the stochastic mean must be far below the deterministic closing.
    base = pa(vr=0.05, recruitment={"A": 0})
    shock = _make_shock(mod, enabled=True, turnover_shock_sd=1.0,
                        recruitment_shock_sd_fraction=0.0, retirement_shock_sd=0.0,
                        persistence=0.0, cross_level_correlation=0.0)
    result = simulate_workforce(
        {"A": 1000}, base,
        _sim_cfg(shock=shock, n_sims=300, seed=42, n_periods=3))
    det = 1000 * 0.95 ** 3  # 857.375 hand value
    assert result.deterministic_closing_total == pytest.approx(det, abs=1e-6)
    mean_final = result.periods[-1].closing_total_mean
    assert mean_final < det, (mean_final, det)
    assert mean_final < 0.8 * det, (mean_final, det)


def test_shock_conservation_no_negative_and_bounds():
    mod = _shocks()
    base = pa(vr=0.10, rr=0.02, recruitment={"A": 10, "B": 10})
    shock = _make_shock(mod, enabled=True, turnover_shock_sd=0.30,
                        recruitment_shock_sd_fraction=0.0, retirement_shock_sd=0.10,
                        persistence=0.5, duration_periods=3, cross_level_correlation=0.5)
    result = simulate_workforce(
        {"A": 120, "B": 80}, base,
        _sim_cfg(shock=shock, n_sims=200, seed=3, n_periods=3))
    opening_total = 200.0
    hires_per_period = 20.0  # deterministic hires (shock fraction 0, sd 0)
    raw = getattr(result, "_closing_totals", None) or getattr(
        result, "_closing_totals_by_period", None)
    for idx, period in enumerate(result.periods):
        bound = opening_total + hires_per_period * (idx + 1)
        assert period.closing_total_mean <= bound + 1e-9, (idx, period.closing_total_mean, bound)
        assert period.closing_total_p95 <= bound + 1e-9
        assert period.closing_total_p5 >= 0.0
        for lvl, v in period.by_level_p5.items():
            assert v >= 0.0, (idx, lvl, v)
        if raw:
            for value in raw[idx]:
                assert 0.0 <= float(value) <= bound, (idx, value, bound)


def test_shock_invalid_config_raises():
    mod = _shocks()
    cases = [
        {"persistence": 1.5},
        {"persistence": -1.5},
        {"cross_level_correlation": 1.5},
        {"cross_level_correlation": -1.5},
        {"turnover_shock_sd": -0.1},
        {"recruitment_shock_sd_fraction": -0.1},
        {"retirement_shock_sd": -0.1},
        {"turnover_shock_sd": float("nan")},
        {"duration_periods": -1},
    ]
    for overrides in cases:
        def exercise(overrides=overrides):
            cfg = _make_shock(mod, **overrides)
            # If construction did not raise, drawing must.
            _draw(mod, cfg, 3, ["A"])
            return cfg

        with pytest.raises((ValueError, TypeError)):
            exercise()


def test_shock_quantile_ordering_preserved():
    mod = _shocks()
    base = pa(vr=0.10, recruitment={"A": 20, "B": 5})
    shock = _make_shock(mod, enabled=True, turnover_shock_sd=0.05,
                        recruitment_shock_sd_fraction=0.20, retirement_shock_sd=0.02,
                        persistence=0.5, cross_level_correlation=0.5)
    result = simulate_workforce(
        {"A": 500, "B": 300}, base,
        _sim_cfg(shock=shock, n_sims=200, seed=11, n_periods=3,
                 turnover_sd=0.02, recruitment_sd_fraction=0.1))
    for period in result.periods:
        assert period.closing_total_p5 <= period.closing_total_p50 <= period.closing_total_p95
        for lvl in ("A", "B"):
            assert period.by_level_p5[lvl] <= period.by_level_p50[lvl] <= period.by_level_p95[lvl]


# ===========================================================================
# Stress testing: equity_insights.core.stress
# Hand fixture (used below), 1 level x 2 periods:
#   opening A=100, no exits, no hires -> closing A=100 in both periods.
#   salary A=100,000, base inflation 0, all other costs 0:
#     period index 0 remuneration = 100*100000*(1+0)^0 = 10,000,000
#     period index 1 remuneration = 100*100000*(1+0)^1 = 10,000,000
#   inflation shock +0.10 -> period index 1: 100*100000*1.1 = 11,000,000
#     (period index 0 unchanged: exponent 0). Total 20,000,000 -> 21,000,000.
# ===========================================================================

def _stress_mod():
    return pytest.importorskip(
        "equity_insights.core.stress",
        reason="equity_insights.core.stress not yet available (teammate pending)",
    )


def _stress_fixture():
    opening = {"A": 100.0}
    periods = [pa(recruitment={"A": 0}), pa(recruitment={"A": 0})]
    fin = FinancialAssumptions(salary_by_level={"A": 100_000.0},
                               inflation_rate_per_period=0.0)
    return opening, periods, fin


def test_stress_neutral_equals_baseline_to_1e9():
    mod = _stress_mod()
    opening, periods, fin = _stress_fixture()
    baseline_fin = project_financials(forecast_workforce(opening, periods), fin)
    expected_totals = [r.total for r in baseline_fin.periods]
    assert expected_totals == approx_list([10_000_000.0, 10_000_000.0])
    # Landed API: STRESS_PRESETS has no neutral entry; the neutral stress is
    # StressAssumptions() with all defaults (docstring: neutral defaults
    # reproduce the baseline). run_stress_test(opening, base_periods,
    # base_financial, stress) -> StressReport with per-period
    # baseline_total_cost / stressed_total_cost.
    report = mod.run_stress_test(opening, periods, fin, mod.StressAssumptions())
    assert report.baseline_total == pytest.approx(20_000_000.0, abs=1e-9, rel=0.0)
    assert report.stressed_total == pytest.approx(20_000_000.0, abs=1e-9, rel=0.0)
    assert report.total_delta == pytest.approx(0.0, abs=1e-9, rel=0.0)
    assert [p.index for p in report.periods] == [0, 1]
    for p, e in zip(report.periods, expected_totals):
        assert p.stressed_total_cost == pytest.approx(e, abs=1e-9, rel=0.0), (p, e)
        assert p.baseline_total_cost == pytest.approx(e, abs=1e-9, rel=0.0), (p, e)
        assert p.cost_delta == pytest.approx(0.0, abs=1e-9, rel=0.0)


def approx_list(expected):
    return pytest.approx(expected, abs=1e-9, rel=0.0)


def test_stress_inflation_hand_case_period2_remuneration_11m():
    mod = _stress_mod()
    opening, periods, fin = _stress_fixture()
    # Landed: inflation_shock is additive to the base rate (0.0 + 0.10).
    stress = mod.StressAssumptions(inflation_shock=0.10)
    report = mod.run_stress_test(opening, periods, fin, stress)
    # run_stress_test numbers: other costs are all 0 in this fixture, so each
    # period's stressed_total_cost IS its remuneration.
    # Hand: period idx0: 100*100000*1.1**0 = 10,000,000 (unchanged);
    #       period idx1: 100*100000*1.1**1 = 11,000,000.
    assert report.periods[0].stressed_total_cost == pytest.approx(
        10_000_000.0, rel=1e-12, abs=1e-6)
    assert report.periods[1].stressed_total_cost == pytest.approx(
        11_000_000.0, rel=1e-12, abs=1e-6)
    assert report.baseline_total == pytest.approx(20_000_000.0, rel=1e-12, abs=1e-6)
    assert report.stressed_total == pytest.approx(21_000_000.0, rel=1e-12, abs=1e-6)
    assert report.total_delta == pytest.approx(1_000_000.0, rel=1e-12, abs=1e-6)
    # Independent remuneration check via apply_stress -> core engines:
    # apply_stress(base_periods, base_financial, stress) -> (periods, financial).
    s_periods, s_fin = mod.apply_stress(periods, fin, stress)
    assert s_fin.inflation_rate_per_period == pytest.approx(0.10, abs=1e-12)
    fr = project_financials(forecast_workforce(opening, s_periods), s_fin)
    assert fr.periods[0].remuneration == pytest.approx(10_000_000.0, rel=1e-12, abs=1e-6)
    assert fr.periods[1].remuneration == pytest.approx(11_000_000.0, rel=1e-12, abs=1e-6)
    assert fr.periods[1].total == pytest.approx(fr.periods[1].remuneration, abs=1e-6)


def test_stress_hiring_freeze_stressed_hires_zero():
    mod = _stress_mod()
    opening = {"A": 100.0}
    periods = [pa(vr=0.10, recruitment={"A": 10}), pa(vr=0.10, recruitment={"A": 10})]
    fin = FinancialAssumptions(salary_by_level={"A": 1000.0})
    stress = mod.StressAssumptions(hiring_freeze=True)
    # Landed: apply_stress(base_periods, base_financial, stress) ->
    # (stressed_periods, stressed_financial); hiring freeze zeroes every
    # level's recruitment (keys preserved).
    stressed_periods, _s_fin = mod.apply_stress(periods, fin, stress)
    for p in stressed_periods:
        assert all(float(v) == 0.0 for v in p.recruitment_by_level.values()), p
    fc = forecast_workforce(opening, stressed_periods)
    for rec in fc.records:
        assert sum(rec.hires_by_level.values()) == 0.0
    # Hand closings, stressed (no hires, 10% exits): 100 -> 90 -> 81.
    # Baseline with 10 hires/period: 100 -> 100 -> 100.
    assert [rec.closing_total for rec in fc.records] == [90.0, 81.0]
    report = mod.run_stress_test(opening, periods, fin, stress)
    assert [p.stressed_closing for p in report.periods] == [90.0, 81.0]
    assert [p.baseline_closing for p in report.periods] == [100.0, 100.0]


def test_stress_apply_immutability_deep_compare():
    mod = _stress_mod()
    opening, periods, fin = _stress_fixture()
    # Give periods content worth mutating.
    periods = [pa(vr=0.10, recruitment={"A": 10}), pa(vr=0.10, recruitment={"A": 10})]
    stress = mod.StressAssumptions(inflation_shock=0.10, turnover_multiplier=2.0,
                                   recruitment_cost_multiplier=1.5)
    snap_opening = copy.deepcopy(opening)
    snap_periods = copy.deepcopy(periods)
    snap_fin = copy.deepcopy(fin)
    snap_stress = copy.deepcopy(stress)
    # Landed signature: apply_stress(base_periods, base_financial, stress).
    s_periods, s_fin = mod.apply_stress(periods, fin, stress)
    mod.run_stress_test(opening, periods, fin, stress)
    assert opening == snap_opening
    assert periods == snap_periods
    assert fin == snap_fin
    assert stress == snap_stress
    assert repr(periods) == repr(snap_periods)
    # Returned objects must not alias the inputs' mutable dicts.
    assert s_periods[0] is not periods[0]
    assert s_fin.salary_by_level is not fin.salary_by_level
    s_periods[0].recruitment_by_level["A"] = 999_999.0
    s_fin.salary_by_level["A"] = -1.0
    assert periods == snap_periods and fin == snap_fin


def test_stress_budget_excess_hand_case():
    mod = _stress_mod()
    opening, periods, fin = _stress_fixture()
    # Landed semantics (stress.py): there is no absolute budget_cap field.
    # budget_reduction_fraction f -> cap = baseline_total * (1 - f),
    # budget_excess = max(0, stressed_total - cap), cumulative horizon total.
    # Hand: baseline = stressed (neutral) = 20,000,000; f=0.25 ->
    # cap = 15,000,000; excess = 20,000,000 - 15,000,000 = 5,000,000.
    stress = mod.StressAssumptions(budget_reduction_fraction=0.25)
    report = mod.run_stress_test(opening, periods, fin, stress)
    assert report.budget_baseline_total == pytest.approx(20_000_000.0, rel=1e-12, abs=1e-6)
    assert report.budget_stressed_total == pytest.approx(15_000_000.0, rel=1e-12, abs=1e-6)
    assert report.budget_excess == pytest.approx(5_000_000.0, rel=1e-12, abs=1e-6)
    # Zero reduction: cap equals baseline total, no excess for a neutral run.
    report0 = mod.run_stress_test(opening, periods, fin, mod.StressAssumptions())
    assert report0.budget_stressed_total == pytest.approx(20_000_000.0, rel=1e-12, abs=1e-6)
    assert report0.budget_excess == pytest.approx(0.0, abs=1e-6)


def test_stress_multiplier_validation_raises():
    mod = _stress_mod()
    opening, periods, fin = _stress_fixture()
    # Landed validation (stress.py __post_init__): cost/productivity
    # multipliers must be > 0 (0 is invalid there, unlike turnover),
    # turnover_multiplier >= 0, budget fraction in [0, 0.95],
    # training fraction in [-0.9, 2.0], hiring_freeze a bool, shocks finite.
    bad_kwargs = [
        {"turnover_multiplier": -1.0},
        {"recruitment_cost_multiplier": 0.0},
        {"recruitment_cost_multiplier": -0.5},
        {"replacement_cost_multiplier": 0.0},
        {"productivity_index": 0.0},
        {"budget_reduction_fraction": 0.99},
        {"training_budget_change_fraction": -1.0},
        {"hiring_freeze": "yes"},
        {"inflation_shock": float("nan")},
        {"staffing_shortfall_cost_per_vacancy": -1.0},
    ]
    for kwargs in bad_kwargs:
        with pytest.raises(ValueError):
            mod.StressAssumptions(**kwargs)
    # turnover_multiplier == 0 is legitimate (zeroes voluntary/involuntary).
    ok = mod.StressAssumptions(turnover_multiplier=0.0)
    assert ok.turnover_multiplier == 0.0
    # Post-construction mutation to an invalid value is re-validated at use.
    ok.turnover_multiplier = -1.0
    with pytest.raises(ValueError):
        mod.apply_stress(periods, fin, ok)


def test_stress_compare_reports_inflation_delta_hand():
    mod = _stress_mod()
    compare = getattr(mod, "compare_stress_reports", None)
    if not callable(compare):
        pytest.skip("equity_insights.core.stress has no compare_stress_reports yet (teammate pending)")
    opening, periods, fin = _stress_fixture()
    base_report = mod.run_stress_test(opening, periods, fin, mod.StressAssumptions())
    stressed_report = mod.run_stress_test(
        opening, periods, fin, mod.StressAssumptions(inflation_shock=0.10))
    # Hand: total_delta = 21,000,000 - 20,000,000 = 1,000,000 (period idx1
    # only); delta_percent = 100 * 1,000,000 / 20,000,000 = 5.0;
    # worst period = index 1 (delta 1,000,000 vs 0); shortfall 0 (closings
    # unchanged at 100, vacancies 0).
    out = compare(base_report, stressed_report)
    json.dumps(out, allow_nan=False)
    assert out["total_delta"] == pytest.approx(1_000_000.0, rel=1e-12, abs=1e-6)
    assert out["delta_percent"] == pytest.approx(5.0, abs=1e-9)
    assert out["worst_period_index"] == 1
    assert out["shortfall_total"] == pytest.approx(0.0, abs=1e-9)


# ===========================================================================
# Calibration: equity_insights.stats.calibration (exact landed signatures)
#   naive_forecast(train, horizon)
#   seasonal_naive_forecast(train, horizon, season)
#   rolling_origin_backtest(history, forecast_fn, min_train, horizon=1, step=1)
#       -> {"origins":[{"origin_index","train_end","forecast","actual"}],
#           "metrics":{mae,rmse,mape,bias,n}, "n_origins"}
#   out_of_sample_evaluation(history, forecast_fn, min_train, horizon, step)
#       -> skill = 1 - rmse_model/rmse_naive (None if rmse_naive == 0)
#   prediction_interval_coverage(actuals, lowers, uppers)
#   estimate_turnover_parameters(records: list[dict]) pooled rates
#   data_quality_report(series) None=missing, never zero
#   model_comparison_report(models: dict[str, BacktestMetrics])
# ===========================================================================

def _calibration():
    return pytest.importorskip(
        "equity_insights.stats.calibration",
        reason="equity_insights.stats.calibration not yet available (teammate pending)",
    )


def test_calibration_naive_forecast_hand():
    mod = _calibration()
    # Last value repeated: [5,9,13] -> horizon 3 = [13,13,13]
    assert mod.naive_forecast([5, 9, 13], 3) == [13.0, 13.0, 13.0]
    assert mod.naive_forecast([7], 1) == [7.0]
    with pytest.raises(ValueError):
        mod.naive_forecast([], 1)
    with pytest.raises(ValueError):
        mod.naive_forecast([1, 2], 0)


def test_calibration_seasonal_naive_hand():
    mod = _calibration()
    train = [10, 20, 30, 40, 11, 21, 31, 41]
    # season=4: last cycle [11,21,31,41]; horizon 6 repeats it:
    # [11,21,31,41,11,21]
    assert mod.seasonal_naive_forecast(train, 6, 4) == [11.0, 21.0, 31.0, 41.0, 11.0, 21.0]
    assert mod.seasonal_naive_forecast(train, 4, 4) == [11.0, 21.0, 31.0, 41.0]
    # season=1 degenerates to naive (last value).
    assert mod.seasonal_naive_forecast(train, 3, 1) == [41.0, 41.0, 41.0]
    with pytest.raises(ValueError):
        mod.seasonal_naive_forecast([1, 2], 2, 4)  # train shorter than season


def test_calibration_rolling_origin_leakage_probe():
    mod = _calibration()
    history = [100.0, 110.0, 120.0, 130.0, 140.0, 150.0]
    calls: list[list[float]] = []

    def probe(train, horizon):
        calls.append(list(train))
        # The probe itself asserts the leakage invariant at call time:
        # train must be a strict prefix of history (never reaches future),
        # and shorter than the full history (an origin remains).
        assert train == history[:len(train)], f"leaked/non-prefix train: {train!r}"
        assert len(train) < len(history)
        # Mutating the handed slice must not corrupt the caller's history
        # if a copy was passed; either way subsequent calls re-check prefix.
        train.append(999_999.0)
        return [calls[-1][-1]] * horizon

    result = mod.rolling_origin_backtest(history, probe, min_train=2, horizon=1, step=1)
    # Origins train_end = 2,3,4,5 (train_end+1 <= 6): lengths handed over.
    assert [len(c) for c in calls] == [2, 3, 4, 5]
    assert [o["train_end"] for o in result["origins"]] == [2, 3, 4, 5]
    assert max(len(c) for c in calls) <= len(history) - 1
    assert history == [100.0, 110.0, 120.0, 130.0, 140.0, 150.0]  # probe mutation isolated
    for call in calls:
        assert call == history[:len(call)]


def test_calibration_rolling_origin_hand_metrics_independent():
    mod = _calibration()
    history = [100.0, 110.0, 120.0, 130.0, 140.0, 150.0]
    # Naive (last value), min_train=2, horizon=1:
    # forecasts [110,120,130,140], actuals [120,130,140,150], errors all -10.
    # mae = (10+10+10+10)/4 = 10 ; rmse = sqrt((100*4)/4) = 10 ; bias = -10
    # mape = (10/120 + 10/130 + 10/140 + 10/150)/4  (literal, below)
    result = mod.rolling_origin_backtest(history, mod.naive_forecast, min_train=2, horizon=1)
    assert result["n_origins"] == 4
    forecasts = [o["forecast"][0] for o in result["origins"]]
    actuals = [o["actual"][0] for o in result["origins"]]
    assert forecasts == [110.0, 120.0, 130.0, 140.0]
    assert actuals == [120.0, 130.0, 140.0, 150.0]
    # Independent recomputation by literal arithmetic (NOT via backtest()).
    hand_mae = (abs(110 - 120) + abs(120 - 130) + abs(130 - 140) + abs(140 - 150)) / 4
    hand_rmse = math.sqrt(((110 - 120) ** 2 + (120 - 130) ** 2
                           + (130 - 140) ** 2 + (140 - 150) ** 2) / 4)
    hand_bias = ((110 - 120) + (120 - 130) + (130 - 140) + (140 - 150)) / 4
    hand_mape = (10 / 120 + 10 / 130 + 10 / 140 + 10 / 150) / 4
    m = result["metrics"]
    assert m["mae"] == pytest.approx(hand_mae, abs=1e-12)
    assert m["rmse"] == pytest.approx(hand_rmse, abs=1e-12)
    assert m["bias"] == pytest.approx(hand_bias, abs=1e-12)
    assert m["mape"] == pytest.approx(hand_mape, abs=1e-12)
    assert m["n"] == 4  # n_origins * horizon


def _trend_fn(train, horizon):
    slope = train[-1] - train[-2]
    return [train[-1] + slope * (i + 1) for i in range(horizon)]


def test_calibration_naive_vs_perfect_trend_oos_skill_positive():
    mod = _calibration()
    # Perfect arithmetic trend, slope 10: trend extrapolation is exact.
    history = [100.0 + 10.0 * i for i in range(10)]  # 100..190
    ev = mod.out_of_sample_evaluation(history, _trend_fn, min_train=2, horizon=1)
    # Model: every error 0 -> mae=rmse=0. Naive: every error -10 -> rmse 10.
    # skill = 1 - 0/10 = 1.0 > 0.
    assert ev["model_metrics"]["mae"] == approx(0.0)
    assert ev["model_metrics"]["rmse"] == approx(0.0)
    assert ev["naive_metrics"]["rmse"] == approx(10.0)
    assert ev["skill_score"] == pytest.approx(1.0, abs=1e-12)
    assert ev["skill_score"] > 0
    assert ev["improved_over_naive"] is True


def test_calibration_oos_skill_undefined_when_naive_perfect():
    mod = _calibration()
    # Constant history: naive RMSE = 0, so skill is undefined -> None (never 0),
    # and a tie is not an improvement.
    ev = mod.out_of_sample_evaluation([50.0, 50.0, 50.0, 50.0], mod.naive_forecast, min_train=2)
    assert ev["naive_metrics"]["rmse"] == approx(0.0)
    assert ev["skill_score"] is None
    assert ev["improved_over_naive"] is False


def test_calibration_prediction_interval_coverage_three_quarters_hand():
    mod = _calibration()
    # actuals [100,100,100,120], bands [90,110]x4: first three inside,
    # fourth above upper -> coverage 3/4, misses_above 1, width 20 each.
    out = mod.prediction_interval_coverage(
        [100, 100, 100, 120], [90, 90, 90, 90], [110, 110, 110, 110])
    assert out["coverage"] == pytest.approx(0.75, abs=1e-12)
    assert out["n"] == 4
    assert out["misses_above"] == 1
    assert out["misses_below"] == 0
    assert out["mean_width"] == approx(20.0)
    # Bounds are inclusive: actual == lower and == upper both count inside.
    edge = mod.prediction_interval_coverage([90, 110], [90, 90], [110, 110])
    assert edge["coverage"] == approx(1.0)
    # Miss below is counted separately.
    below = mod.prediction_interval_coverage([80], [90], [110])
    assert below["coverage"] == approx(0.0) and below["misses_below"] == 1


def test_calibration_turnover_parameters_pooled_hand():
    mod = _calibration()
    records = [
        {"opening": 100, "voluntary_exits": 10, "involuntary_exits": 5,
         "retirements": 5, "hires": 20},
        {"opening": 200, "voluntary_exits": 20, "involuntary_exits": 0,
         "retirements": 10, "hires": 0},
        {"opening": 100, "voluntary_exits": 0, "involuntary_exits": 10,
         "retirements": 5, "hires": 10},
    ]
    # Pooled denominators: opening 100+200+100 = 400.
    # voluntary 30/400=0.075 ; involuntary 15/400=0.0375 ;
    # retirement 20/400=0.05 ; hire ratio 30/400=0.075.
    out = mod.estimate_turnover_parameters(records)
    assert out["voluntary_rate"] == pytest.approx(30 / 400, abs=1e-12)
    assert out["involuntary_rate"] == pytest.approx(15 / 400, abs=1e-12)
    assert out["retirement_rate"] == pytest.approx(20 / 400, abs=1e-12)
    assert out["hire_ratio"] == pytest.approx(30 / 400, abs=1e-12)
    assert out["n_periods"] == 3
    assert out["warnings"] == []
    # Pooled != mean of per-record rates (guards against averaging):
    # mean of voluntary per-record rates = (0.10+0.10+0.0)/3 = 0.0666.. != 0.075
    assert out["voluntary_rate"] != pytest.approx((0.10 + 0.10 + 0.0) / 3, abs=1e-9)


def test_calibration_turnover_parameters_zero_opening_warning():
    mod = _calibration()
    records = [
        {"opening": 0, "voluntary_exits": 0, "involuntary_exits": 0,
         "retirements": 0, "hires": 0},
        {"opening": 0, "voluntary_exits": 0, "involuntary_exits": 0,
         "retirements": 0, "hires": 0},
        {"opening": 0, "voluntary_exits": 0, "involuntary_exits": 0,
         "retirements": 0, "hires": 0},
    ]
    out = mod.estimate_turnover_parameters(records)
    assert "zero_denominator" in out["warnings"]
    # Undefined rates are None, never 0 / NaN.
    assert out["voluntary_rate"] is None
    assert out["involuntary_rate"] is None
    assert out["retirement_rate"] is None
    assert out["hire_ratio"] is None
    json.dumps(out, allow_nan=False)


def test_calibration_data_quality_missing_is_not_zero():
    mod = _calibration()
    series = [100, None, 0, 50, None, 0, 0]
    # n=7; missing(None)=2; zeros among observed = 3 (distinct concepts).
    out = mod.data_quality_report(series)
    assert out["n"] == 7
    assert out["missing"] == 2
    assert out["missing_share"] == pytest.approx(2 / 7, abs=1e-12)
    assert out["zero_share"] == pytest.approx(3 / 7, abs=1e-12)
    zero_count = round(out["zero_share"] * out["n"])
    assert zero_count == 3
    assert out["missing"] != zero_count  # missing != zero, explicitly
    assert out["negative_count"] == 0
    assert out["warnings"] == ["missing_values"]


def test_calibration_model_comparison_ranking_hand():
    mod = _calibration()
    from equity_insights.stats.backtesting import BacktestMetrics

    def bm(rmse, mae, bias):
        return BacktestMetrics(mae=mae, rmse=rmse, mape=None, bias=bias, n=4)

    # Ranking key (rmse, mae, name): mid (1,9) first despite worst MAE;
    # alpha/zeta tie on (2,1) -> name order alpha before zeta.
    out = mod.model_comparison_report({
        "zeta": bm(rmse=2.0, mae=1.0, bias=-1.0),
        "alpha": bm(rmse=2.0, mae=1.0, bias=5.0),
        "mid": bm(rmse=1.0, mae=9.0, bias=0.0),
    })
    assert [r["model"] for r in out["ranked"]] == ["mid", "alpha", "zeta"]
    assert out["best"] == "mid"
    assert out["ranked"][0] == {"model": "mid", "rmse": 1.0, "mae": 9.0, "bias": 0.0}
    empty = mod.model_comparison_report({})
    assert empty == {"ranked": [], "best": None, "notes": ["no models provided"]}
