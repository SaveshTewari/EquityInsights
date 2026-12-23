"""Tests for equity_insights.stats.calibration (v0.3, Agent 5).

Hand-case arithmetic is spelled out in comments and follows the
semantics documented in calibration.py:

* train_end is a boundary index: train = history[:train_end],
  actuals start at history[train_end]; origin_index is the
  0-based sequential origin number.
* origins store forecast/actual as lists of length horizon;
  metrics flatten all (origin, horizon-step) pairs, so
  metrics["n"] == n_origins * horizon.
* metrics/model_metrics/naive_metrics are plain dicts (JSON form
  of BacktestMetrics), so every output dumps with allow_nan=False.
"""

import json
import math

import pytest

from equity_insights.stats.backtesting import BacktestMetrics
from equity_insights.stats.calibration import (
    data_quality_report,
    estimate_turnover_parameters,
    model_comparison_report,
    naive_forecast,
    out_of_sample_evaluation,
    prediction_interval_coverage,
    rolling_origin_backtest,
    seasonal_naive_forecast,
)

HISTORY = [100.0, 102.0, 104.0, 106.0, 108.0]


def _dump(obj):
    return json.dumps(obj, allow_nan=False)


# --------------------------------------------------------------------------
# naive / seasonal naive
# --------------------------------------------------------------------------


def test_naive_forecast_repeats_last_value():
    assert naive_forecast([1.0, 2.0, 3.0], 3) == [3.0, 3.0, 3.0]
    assert naive_forecast([7.5], 1) == [7.5]


def test_naive_forecast_validation():
    with pytest.raises(ValueError):
        naive_forecast([], 1)
    with pytest.raises(ValueError):
        naive_forecast([1.0], 0)
    with pytest.raises(ValueError):
        naive_forecast([1.0, float("nan")], 1)


def test_seasonal_naive_repeats_last_cycle():
    # Last cycle of [10,20,30, 11,21,31] with season=3 is [11,21,31];
    # horizon 5 -> [11,21,31,11,21].
    train = [10.0, 20.0, 30.0, 11.0, 21.0, 31.0]
    assert seasonal_naive_forecast(train, 5, 3) == [11.0, 21.0, 31.0, 11.0, 21.0]
    # season=1 degenerates to the naive forecast.
    assert seasonal_naive_forecast(train, 2, 1) == [31.0, 31.0]
    # season == len(train) repeats the whole series.
    assert seasonal_naive_forecast([1.0, 2.0], 3, 2) == [1.0, 2.0, 1.0]


def test_seasonal_naive_validation():
    with pytest.raises(ValueError):
        seasonal_naive_forecast([1.0, 2.0], 1, 0)
    with pytest.raises(ValueError):
        seasonal_naive_forecast([1.0, 2.0], 1, 3)  # len < season
    with pytest.raises(ValueError):
        seasonal_naive_forecast([1.0, 2.0], 0, 1)


# --------------------------------------------------------------------------
# rolling_origin_backtest
# --------------------------------------------------------------------------


def test_rolling_origin_hand_case_horizon1():
    # history=[100,102,104,106,108], naive, min_train=3, horizon=1:
    #   origin 0: train_end=3, train=[100,102,104], forecast=[104],
    #             actual=[106], error=-2
    #   origin 1: train_end=4, train=[100,102,104,106], forecast=[106],
    #             actual=[108], error=-2
    # mae=2, rmse=sqrt((4+4)/2)=2, bias=-2, n=2
    # mape = (|{-2}|/106 + |{-2}|/108)/2 = (2/106 + 2/108)/2
    result = rolling_origin_backtest(HISTORY, naive_forecast, min_train=3, horizon=1)
    assert result["n_origins"] == 2
    assert result["origins"] == [
        {"origin_index": 0, "train_end": 3, "forecast": [104.0], "actual": [106.0]},
        {"origin_index": 1, "train_end": 4, "forecast": [106.0], "actual": [108.0]},
    ]
    metrics = result["metrics"]
    assert metrics["mae"] == 2.0
    assert metrics["rmse"] == 2.0
    assert metrics["bias"] == -2.0
    assert metrics["n"] == 2
    assert metrics["mape"] == pytest.approx((2.0 / 106.0 + 2.0 / 108.0) / 2.0)
    _dump(result)


def test_rolling_origin_horizon2_flattens_pairs():
    # history=[100,102,104,106,108,110], naive, min_train=3, horizon=2:
    #   train_end=3: forecast [104,104], actual [106,108], errors -2,-4
    #   train_end=4: forecast [106,106], actual [108,110], errors -2,-4
    #   train_end=5: 5+2=7 > 6 -> stop. 2 origins, n=4 pairs.
    # mae=(2+4+2+4)/4=3, rmse=sqrt((4+16+4+16)/4)=sqrt(10), bias=-3.
    history = [100.0, 102.0, 104.0, 106.0, 108.0, 110.0]
    result = rolling_origin_backtest(history, naive_forecast, min_train=3, horizon=2)
    assert result["n_origins"] == 2
    assert result["origins"][0] == {
        "origin_index": 0,
        "train_end": 3,
        "forecast": [104.0, 104.0],
        "actual": [106.0, 108.0],
    }
    assert result["origins"][1]["forecast"] == [106.0, 106.0]
    assert result["origins"][1]["actual"] == [108.0, 110.0]
    metrics = result["metrics"]
    assert metrics["n"] == 4
    assert metrics["mae"] == 3.0
    assert metrics["rmse"] == pytest.approx(math.sqrt(10.0))
    assert metrics["bias"] == -3.0


def test_rolling_origin_step_skips_origins():
    # min_train=2, horizon=1, step=2 on HISTORY (len 5):
    # train_end = 2, 4 (next 6 > 5-1... 6+1>5 stop). 2 origins.
    result = rolling_origin_backtest(HISTORY, naive_forecast, min_train=2, horizon=1, step=2)
    assert [o["train_end"] for o in result["origins"]] == [2, 4]
    assert [o["origin_index"] for o in result["origins"]] == [0, 1]
    assert result["origins"][0]["forecast"] == [102.0]
    assert result["origins"][0]["actual"] == [104.0]


def test_rolling_origin_no_leakage_train_is_strict_prefix():
    seen = []

    def recording_forecast(train, horizon):
        # Record exactly what the module handed us.
        seen.append(list(train))
        return naive_forecast(train, horizon)

    result = rolling_origin_backtest(HISTORY, recording_forecast, min_train=3, horizon=1)
    assert len(seen) == result["n_origins"] == 2
    for train_seen, origin in zip(seen, result["origins"]):
        train_end = origin["train_end"]
        # Train is precisely history[:train_end]: its length is the
        # boundary, its last index is train_end-1, and it contains
        # no evaluation index >= train_end.
        assert train_seen == HISTORY[:train_end]
        assert len(train_seen) == train_end
        assert max(range(len(train_seen)), default=-1) <= train_end - 1


def test_rolling_origin_forecast_cannot_mutate_history():
    history = list(HISTORY)

    def mutating_forecast(train, horizon):
        train.append(999999.0)  # mutates only the copy it was given
        return [train[0]] * horizon

    rolling_origin_backtest(history, mutating_forecast, min_train=3, horizon=1)
    assert history == HISTORY


def test_rolling_origin_insufficient_history_raises():
    # len=4 < min_train(3)+horizon(2)=5.
    with pytest.raises(ValueError, match="insufficient history"):
        rolling_origin_backtest([1.0, 2.0, 3.0, 4.0], naive_forecast, 3, horizon=2)
    # len=3 < 3+1=4.
    with pytest.raises(ValueError, match="insufficient history"):
        rolling_origin_backtest([1.0, 2.0, 3.0], naive_forecast, 3, horizon=1)
    # Exactly min_train+horizon is sufficient (one origin).
    result = rolling_origin_backtest([1.0, 2.0, 3.0, 4.0], naive_forecast, 3, horizon=1)
    assert result["n_origins"] == 1


@pytest.mark.parametrize(
    "kwargs",
    [
        {"min_train": 1},
        {"min_train": 0},
        {"min_train": 3, "horizon": 0},
        {"min_train": 3, "step": 0},
        {"min_train": 2.5},
        {"min_train": True},
    ],
)
def test_rolling_origin_parameter_validation(kwargs):
    with pytest.raises(ValueError):
        rolling_origin_backtest(HISTORY, naive_forecast, **kwargs)


def test_rolling_origin_rejects_non_callable_and_bad_history():
    with pytest.raises(ValueError):
        rolling_origin_backtest(HISTORY, "not-callable", 3)
    with pytest.raises(ValueError):
        rolling_origin_backtest([1.0, float("inf"), 3.0, 4.0], naive_forecast, 2)
    with pytest.raises(ValueError):
        rolling_origin_backtest([1.0, None, 3.0, 4.0], naive_forecast, 2)


def test_rolling_origin_rejects_wrong_length_forecast():
    def short_forecast(train, horizon):
        return [train[-1]] * (horizon - 1)

    with pytest.raises(ValueError):
        rolling_origin_backtest(HISTORY, short_forecast, 3, horizon=2)

    def nan_forecast(train, horizon):
        return [float("nan")] * horizon

    with pytest.raises(ValueError):
        rolling_origin_backtest(HISTORY, nan_forecast, 3)


def test_rolling_origin_mape_none_when_all_actuals_zero():
    # Constant zero history: naive is perfect, MAPE undefined -> None.
    result = rolling_origin_backtest([0.0, 0.0, 0.0, 0.0], naive_forecast, 2, horizon=1)
    assert result["metrics"]["rmse"] == 0.0
    assert result["metrics"]["mape"] is None
    payload = _dump(result)
    assert "null" in payload


# --------------------------------------------------------------------------
# out_of_sample_evaluation
# --------------------------------------------------------------------------


def _trend_forecast(train, horizon):
    # Last value plus the last observed step, extended linearly.
    # Uses only training data: no leakage.
    step = train[-1] - train[-2]
    return [train[-1] + step * (i + 1) for i in range(horizon)]


def test_oos_perfect_trend_model_beats_naive():
    # On the linear HISTORY the trend fn is exact: rmse_model=0.
    # Naive rmse=2 (see hand case), so skill = 1 - 0/2 = 1.0.
    result = out_of_sample_evaluation(HISTORY, _trend_forecast, min_train=3, horizon=1)
    assert result["model_metrics"]["rmse"] == 0.0
    assert result["naive_metrics"]["rmse"] == 2.0
    assert result["skill_score"] == 1.0
    assert result["improved_over_naive"] is True
    _dump(result)


def test_oos_model_identical_to_naive_has_zero_skill():
    result = out_of_sample_evaluation(HISTORY, naive_forecast, min_train=3, horizon=1)
    assert result["model_metrics"] == result["naive_metrics"]
    assert result["skill_score"] == 0.0
    assert result["improved_over_naive"] is False  # strict <, tie is not improvement


def test_oos_worse_model_negative_skill():
    def bad_forecast(train, horizon):
        return [train[-1] + 100.0] * horizon

    # Model errors on HISTORY origins: (204-106)=98, (206-108)=98 -> rmse 98.
    # Naive rmse 2 -> skill = 1 - 98/2 = -48.
    result = out_of_sample_evaluation(HISTORY, bad_forecast, min_train=3)
    assert result["model_metrics"]["rmse"] == 98.0
    assert result["skill_score"] == pytest.approx(-48.0)
    assert result["improved_over_naive"] is False


def test_oos_skill_none_when_naive_is_perfect():
    # Constant history: naive rmse = 0, ratio undefined -> skill None,
    # and strict improvement is False even though the model ties at 0.
    result = out_of_sample_evaluation([5.0, 5.0, 5.0, 5.0, 5.0], _trend_forecast, min_train=3)
    assert result["naive_metrics"]["rmse"] == 0.0
    assert result["skill_score"] is None
    assert result["improved_over_naive"] is False
    _dump(result)


def test_oos_propagates_insufficient_history():
    with pytest.raises(ValueError, match="insufficient history"):
        out_of_sample_evaluation([1.0, 2.0], naive_forecast, 3)


# --------------------------------------------------------------------------
# prediction_interval_coverage
# --------------------------------------------------------------------------


def test_coverage_hand_case_three_of_four():
    # actuals [10,20,30,40], intervals [5,15],[25,35],[25,35],[35,45]:
    #   10 inside; 20 < 25 miss below; 30 inside; 40 inside.
    # coverage=3/4=0.75, mean_width=(10+10+10+10)/4=10.0.
    result = prediction_interval_coverage(
        [10.0, 20.0, 30.0, 40.0],
        [5.0, 25.0, 25.0, 35.0],
        [15.0, 35.0, 35.0, 45.0],
    )
    assert result == {
        "coverage": 0.75,
        "n": 4,
        "misses_below": 1,
        "misses_above": 0,
        "mean_width": 10.0,
    }
    _dump(result)
    # Miss-above branch on its own: actual 100 > upper 50.
    above = prediction_interval_coverage([100.0], [0.0], [50.0])
    assert above == {
        "coverage": 0.0,
        "n": 1,
        "misses_below": 0,
        "misses_above": 1,
        "mean_width": 50.0,
    }


def test_coverage_bounds_are_inclusive():
    result = prediction_interval_coverage([5.0, 15.0], [5.0, 5.0], [15.0, 15.0])
    assert result["coverage"] == 1.0
    assert result["misses_below"] == 0
    assert result["misses_above"] == 0
    assert result["mean_width"] == 10.0


def test_coverage_validation():
    with pytest.raises(ValueError):
        prediction_interval_coverage([1.0, 2.0], [0.0], [3.0, 3.0])
    with pytest.raises(ValueError):
        prediction_interval_coverage([1.0], [5.0], [4.0])  # lower > upper
    with pytest.raises(ValueError):
        prediction_interval_coverage([], [], [])
    with pytest.raises(ValueError):
        prediction_interval_coverage([float("nan")], [0.0], [1.0])


# --------------------------------------------------------------------------
# estimate_turnover_parameters
# --------------------------------------------------------------------------

POOLED_RECORDS = [
    {"opening": 100.0, "voluntary_exits": 10.0, "involuntary_exits": 5.0,
     "retirements": 5.0, "hires": 20.0},
    {"opening": 200.0, "voluntary_exits": 10.0, "involuntary_exits": 10.0,
     "retirements": 10.0, "hires": 30.0},
    {"opening": 100.0, "voluntary_exits": 5.0, "involuntary_exits": 5.0,
     "retirements": 0.0, "hires": 10.0},
]
# Pooled: opening=400, vol=25 -> 0.0625; inv=20 -> 0.05;
# ret=15 -> 0.0375; hires=60 -> 0.15. (Note: pooled, not the mean of
# per-period rates, which would differ.)


def test_estimate_turnover_pooled_rates_hand_case():
    result = estimate_turnover_parameters(POOLED_RECORDS)
    assert result == {
        "voluntary_rate": 25.0 / 400.0,
        "involuntary_rate": 20.0 / 400.0,
        "retirement_rate": 15.0 / 400.0,
        "hire_ratio": 60.0 / 400.0,
        "n_periods": 3,
        "warnings": [],
    }
    _dump(result)


def test_estimate_turnover_insufficient_history_warning_still_computes():
    result = estimate_turnover_parameters(POOLED_RECORDS[:1])
    assert result["n_periods"] == 1
    assert result["warnings"] == ["insufficient_history"]
    assert result["voluntary_rate"] == pytest.approx(10.0 / 100.0)
    assert result["hire_ratio"] == pytest.approx(20.0 / 100.0)


def test_estimate_turnover_zero_denominator_rates_none():
    zero_records = [
        {"opening": 0.0, "voluntary_exits": 0.0, "involuntary_exits": 0.0,
         "retirements": 0.0, "hires": 5.0}
        for _ in range(3)
    ]
    result = estimate_turnover_parameters(zero_records)
    assert result["voluntary_rate"] is None
    assert result["involuntary_rate"] is None
    assert result["retirement_rate"] is None
    assert result["hire_ratio"] is None
    assert result["n_periods"] == 3
    assert result["warnings"] == ["zero_denominator"]
    _dump(result)  # None -> null, all finite otherwise


def test_estimate_turnover_empty_records_both_warnings_in_order():
    result = estimate_turnover_parameters([])
    assert result["n_periods"] == 0
    assert result["voluntary_rate"] is None
    assert result["warnings"] == ["insufficient_history", "zero_denominator"]
    _dump(result)


def test_estimate_turnover_zero_plus_short_order():
    record = {"opening": 0.0, "voluntary_exits": 1.0, "involuntary_exits": 0.0,
              "retirements": 0.0, "hires": 0.0}
    result = estimate_turnover_parameters([record])
    assert result["warnings"] == ["insufficient_history", "zero_denominator"]


@pytest.mark.parametrize(
    "field",
    ["opening", "voluntary_exits", "involuntary_exits", "retirements", "hires"],
)
def test_estimate_turnover_rejects_negative_values(field):
    record = {"opening": 10.0, "voluntary_exits": 1.0, "involuntary_exits": 1.0,
              "retirements": 1.0, "hires": 1.0, field: -1.0}
    with pytest.raises(ValueError):
        estimate_turnover_parameters([record])


def test_estimate_turnover_rejects_missing_field_and_nonfinite():
    record = {"opening": 10.0, "voluntary_exits": 1.0, "involuntary_exits": 1.0,
              "retirements": 1.0}  # no hires
    with pytest.raises(ValueError):
        estimate_turnover_parameters([record])
    bad = dict(POOLED_RECORDS[0], hires=float("inf"))
    with pytest.raises(ValueError):
        estimate_turnover_parameters([bad])
    with pytest.raises(ValueError):
        estimate_turnover_parameters([42])


# --------------------------------------------------------------------------
# data_quality_report
# --------------------------------------------------------------------------


def test_data_quality_missing_is_not_zero():
    # [None, 0.0]: one missing, one zero -- distinct counts/shares
    # over n=2.
    result = data_quality_report([None, 0.0])
    assert result["n"] == 2
    assert result["missing"] == 1
    assert result["missing_share"] == 0.5
    assert result["zero_share"] == 0.5
    assert result["negative_count"] == 0
    assert result["warnings"] == ["missing_values"]


def test_data_quality_hand_case():
    # series = [1, None, 0, -2, None, 0]: n=6, missing=2 (share 1/3),
    # zeros=2 (share 1/3), negatives=1.
    result = data_quality_report([1.0, None, 0.0, -2.0, None, 0.0])
    assert result["n"] == 6
    assert result["missing"] == 2
    assert result["missing_share"] == pytest.approx(2.0 / 6.0)
    assert result["zero_share"] == pytest.approx(2.0 / 6.0)
    assert result["negative_count"] == 1
    assert result["warnings"] == ["missing_values", "negative_values"]
    _dump(result)


def test_data_quality_clean_and_empty_series():
    clean = data_quality_report([1.0, 2.0, 0.0])
    assert clean == {
        "n": 3,
        "missing": 0,
        "missing_share": 0.0,
        "zero_share": pytest.approx(1.0 / 3.0),
        "negative_count": 0,
        "warnings": [],
    }
    empty = data_quality_report([])
    assert empty == {
        "n": 0,
        "missing": 0,
        "missing_share": 0.0,
        "zero_share": 0.0,
        "negative_count": 0,
        "warnings": ["empty_series"],
    }
    _dump(clean)
    _dump(empty)


def test_data_quality_rejects_nonfinite_and_non_numeric():
    with pytest.raises(ValueError):
        data_quality_report([1.0, float("nan")])
    with pytest.raises(ValueError):
        data_quality_report([1.0, "x"])
    with pytest.raises(ValueError):
        data_quality_report([True])


# --------------------------------------------------------------------------
# model_comparison_report
# --------------------------------------------------------------------------


def _metrics(rmse, mae, bias):
    return BacktestMetrics(mae=mae, rmse=rmse, mape=None, bias=bias, n=3)


def test_model_comparison_ranked_by_rmse():
    models = {
        "gamma": _metrics(rmse=3.0, mae=2.0, bias=1.0),
        "alpha": _metrics(rmse=1.0, mae=0.5, bias=-0.5),
        "beta": _metrics(rmse=2.0, mae=1.5, bias=0.0),
    }
    result = model_comparison_report(models)
    assert result["ranked"] == [
        {"model": "alpha", "rmse": 1.0, "mae": 0.5, "bias": -0.5},
        {"model": "beta", "rmse": 2.0, "mae": 1.5, "bias": 0.0},
        {"model": "gamma", "rmse": 3.0, "mae": 2.0, "bias": 1.0},
    ]
    assert result["best"] == "alpha"
    assert result["notes"] == []
    _dump(result)


def test_model_comparison_tie_breaks_mae_then_name():
    # Same rmse: lower mae first; equal mae: name lexicographic.
    models = {
        "zeta": _metrics(rmse=1.0, mae=1.0, bias=0.0),
        "mid": _metrics(rmse=1.0, mae=0.5, bias=0.0),
        "apex": _metrics(rmse=1.0, mae=1.0, bias=0.0),
    }
    result = model_comparison_report(models)
    assert [entry["model"] for entry in result["ranked"]] == ["mid", "apex", "zeta"]
    assert result["best"] == "mid"


def test_model_comparison_empty_dict():
    result = model_comparison_report({})
    assert result == {"ranked": [], "best": None, "notes": ["no models provided"]}
    _dump(result)


def test_model_comparison_rejects_none_or_nonfinite_rmse():
    # A genuine BacktestMetrics carries float rmse; None/non-finite
    # (hand-built or duck-typed) is a ValueError, per docstring.
    with pytest.raises(ValueError):
        model_comparison_report({"bad": _metrics(rmse=None, mae=1.0, bias=0.0)})  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        model_comparison_report({"bad": _metrics(rmse=float("inf"), mae=1.0, bias=0.0)})
    with pytest.raises(ValueError):
        model_comparison_report({"": _metrics(rmse=1.0, mae=1.0, bias=0.0)})


# --------------------------------------------------------------------------
# JSON serialisability of every public output
# --------------------------------------------------------------------------


def test_all_outputs_json_serializable_no_nan():
    outputs = [
        rolling_origin_backtest(HISTORY, naive_forecast, 3),
        out_of_sample_evaluation(HISTORY, _trend_forecast, 3),
        out_of_sample_evaluation([5.0] * 5, naive_forecast, 3),  # skill None
        prediction_interval_coverage([1.0, 2.0], [0.0, 0.0], [2.0, 3.0]),
        estimate_turnover_parameters(POOLED_RECORDS),
        estimate_turnover_parameters([]),  # rates None
        data_quality_report([1.0, None, 0.0, -1.0]),
        model_comparison_report({"a": _metrics(1.0, 1.0, 0.0)}),
        model_comparison_report({}),
        naive_forecast([1.0, 2.0], 3),
        seasonal_naive_forecast([1.0, 2.0, 3.0], 4, 2),
    ]
    for output in outputs:
        payload = _dump(output)  # allow_nan=False raises on NaN/inf
        # Round-trip: loads gives back the same plain structure.
        assert json.loads(payload) == output
