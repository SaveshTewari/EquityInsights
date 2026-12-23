"""Statistical calibration and forecasting quality (v0.3).

Pure methodology helpers for evaluating workforce-total forecasts
out of sample.  This module adds no new forecasting model and no
stochastic structure: it reuses :func:`equity_insights.stats.backtesting.backtest`
for error metrics and provides rolling-origin evaluation, naive
benchmarks, interval-coverage counts, pooled turnover-parameter
estimation from movement records, a series data-quality report, and
a model-comparison ranking.  Every public function is pure (inputs
are copied/validated, never mutated) and every returned dict is
JSON-serialisable with ``json.dumps(..., allow_nan=False)``: no
returned float is NaN or infinite, and undefined quantities are
represented as ``None`` (JSON ``null``), never as 0.

Synthetic demonstration vs empirical validation
-------------------------------------------------
Functions here are *methodology*.  Running them on synthetic data
(e.g. a perfectly linear history) proves only that the mechanics
are correct -- origin arithmetic, leakage isolation, metric and
skill-score formulas.  It does **not** prove predictive validity
on real workforce data.  Empirical validation requires a real,
held-out history that the fitted/forecasting procedure never saw
during training, enough origins for the metrics to be stable, and
a report of failures as well as successes.  A perfect score on a
synthetic linear series is expected by construction and must not
be presented as evidence that a model will forecast a real
workforce through a regime change.

Leakage guarantee
-----------------
Rolling-origin evaluation is strictly out of sample: at origin
``train_end`` the forecast function receives exactly
``history[:train_end]`` (a fresh copy) and is scored only against
``history[train_end:train_end + horizon]``.  No element at or
after ``train_end`` is in the training slice, and the code asserts
this invariant at every origin (``assert len(train) == train_end``).
Callers must still not smuggle future information in through the
closure state of ``forecast_fn`` itself; the guarantee covers the
training slice this module passes.

Metrics representation
----------------------
Where a metric summary is returned (``metrics`` in
:func:`rolling_origin_backtest`, ``model_metrics`` /
``naive_metrics`` in :func:`out_of_sample_evaluation`) it is the
plain ``dict`` form of :class:`BacktestMetrics` --
``{"mae": float, "rmse": float, "mape": float | None, "bias": float,
"n": int}`` -- produced by ``dataclasses.asdict(backtest(...))``
with the backtesting MAPE convention (mean over non-zero actuals
only; ``None`` when every actual is zero).  A dict (not the
dataclass) is returned so the whole result round-trips through
JSON.

Minimum-sample guidance
-----------------------
The enforced minima are mechanical floors, not statistical
adequacy claims: ``min_train >= 2`` is required to call the
backtest, but two training points and one or two origins prove
mechanics only.  Prefer materially more origins (coverage and
skill scores move in steps of ``1 / n_origins`` and are coarse for
small ``n``), and treat fewer than 3 movement periods in
:func:`estimate_turnover_parameters` as ``insufficient_history``
(see that function's warnings).  Small-sample metrics should be
reported with their ``n`` and read as indicative, not validated.
"""

from __future__ import annotations

import dataclasses
import math
import numbers
from collections.abc import Mapping, Sequence

from equity_insights.stats.backtesting import BacktestMetrics, backtest

__all__ = [
    "rolling_origin_backtest",
    "naive_forecast",
    "seasonal_naive_forecast",
    "out_of_sample_evaluation",
    "prediction_interval_coverage",
    "estimate_turnover_parameters",
    "data_quality_report",
    "model_comparison_report",
]


# --------------------------------------------------------------------------
# Validation helpers (mirroring backtesting.py)
# --------------------------------------------------------------------------


def _finite_float(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a real number, got {value!r}.")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {result!r}.")
    return result


def _check_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, numbers.Integral):
        raise ValueError(f"{name} must be an integer, got {value!r}.")
    return int(value)


def _as_float_list(values: object, name: str) -> list[float]:
    if values is None or isinstance(values, (str, bytes)):
        raise ValueError(f"{name} must be a list of numbers, got {values!r}.")
    if isinstance(values, Sequence):
        items = list(values)
    else:
        try:
            items = list(values)  # type: ignore[arg-type]
        except TypeError as exc:
            raise ValueError(f"{name} must be a list of numbers, got {values!r}.") from exc
    return [_finite_float(value, f"{name}[{index}]") for index, value in enumerate(items)]


def _metrics_dict(metrics: BacktestMetrics) -> dict:
    """Plain-dict form of BacktestMetrics (JSON-serialisable)."""
    as_dict = dataclasses.asdict(metrics)
    return {
        "mae": float(as_dict["mae"]),
        "rmse": float(as_dict["rmse"]),
        "mape": None if as_dict["mape"] is None else float(as_dict["mape"]),
        "bias": float(as_dict["bias"]),
        "n": int(as_dict["n"]),
    }


def _validate_forecast_output(raw: object, horizon: int) -> list[float]:
    if raw is None or isinstance(raw, (str, bytes)):
        raise ValueError(f"forecast_fn must return a list of {horizon} number(s), got {raw!r}.")
    if isinstance(raw, Sequence):
        items = list(raw)
    else:
        try:
            items = list(raw)  # type: ignore[arg-type]
        except TypeError as exc:
            raise ValueError(
                f"forecast_fn must return a list of {horizon} number(s), got {raw!r}."
            ) from exc
    if len(items) != horizon:
        raise ValueError(
            f"forecast_fn must return exactly horizon={horizon} value(s), got {len(items)}."
        )
    return [_finite_float(value, f"forecast[{index}]") for index, value in enumerate(items)]


def _check_horizon(horizon: object) -> int:
    checked = _check_int(horizon, "horizon")
    if checked < 1:
        raise ValueError(f"horizon must be >= 1, got {checked!r}.")
    return checked


# --------------------------------------------------------------------------
# Benchmark forecasts
# --------------------------------------------------------------------------


def naive_forecast(train: list[float], horizon: int) -> list[float]:
    """Last-value forecast: repeat the final training value ``horizon`` times.

    ``train`` must be a non-empty list of finite numbers and
    ``horizon`` an integer ``>= 1`` (``ValueError`` otherwise).
    Returns a ``list[float]`` of length ``horizon``.
    """
    checked_horizon = _check_horizon(horizon)
    values = _as_float_list(train, "train")
    if not values:
        raise ValueError("train must be non-empty for naive_forecast.")
    return [float(values[-1])] * checked_horizon


# Match the built-in by identity so custom callables still get private prefixes.
_LAST_VALUE_MODEL = naive_forecast


def seasonal_naive_forecast(train: list[float], horizon: int, season: int) -> list[float]:
    """Repeat the last ``season``-length cycle of ``train``.

    The last cycle is ``train[-season:]``; output position ``i``
    (0-based) is ``last_cycle[i % season]``, so the cycle repeats
    for as many periods as ``horizon`` requires.  Validates
    ``season >= 1`` (integer), ``horizon >= 1`` (integer),
    ``len(train) >= season``, and finite numeric ``train``
    (``ValueError`` otherwise).  Returns a ``list[float]`` of
    length ``horizon``.
    """
    checked_horizon = _check_horizon(horizon)
    checked_season = _check_int(season, "season")
    if checked_season < 1:
        raise ValueError(f"season must be >= 1, got {checked_season!r}.")
    values = _as_float_list(train, "train")
    if len(values) < checked_season:
        raise ValueError(
            f"train must contain at least season={checked_season} value(s), got {len(values)}."
        )
    last_cycle = values[-checked_season:]
    return [float(last_cycle[index % checked_season]) for index in range(checked_horizon)]


# --------------------------------------------------------------------------
# Rolling-origin evaluation
# --------------------------------------------------------------------------


def rolling_origin_backtest(
    history: list[float],
    forecast_fn,
    min_train: int,
    horizon: int = 1,
    step: int = 1,
    *,
    season: int | None = None,
) -> dict:
    """Rolling-origin (expanding-window) out-of-sample backtest.

    Pass seasonal_naive_forecast with season set to the cycle length
    to score the built-in seasonal model without copying each prefix.
    Only custom models receive a fresh training list.

    Origins are the integer boundaries ``train_end = min_train,
    min_train + step, min_train + 2*step, ...`` while
    ``train_end + horizon <= len(history)``.  At each origin:

    * ``train = history[:train_end]`` -- a fresh copy, passed as
      ``forecast_fn(list(train), horizon)`` -- and the leakage
      invariant ``len(train) == train_end`` is asserted;
    * ``forecast`` is the validated ``list[float]`` of length
      ``horizon`` returned by ``forecast_fn``;
    * ``actual = history[train_end:train_end + horizon]``.

    Returns exactly::

        {"origins": [{"origin_index": int,      # 0-based sequential
                                              # origin number
                      "train_end": int,         # boundary above
                      "forecast": list[float],  # length horizon
                      "actual": list[float]},   # length horizon
                     ...],
         "metrics": {"mae": float, "rmse": float,
                     "mape": float | None, "bias": float, "n": int},
         "n_origins": int}

    ``metrics`` is the plain-dict form of
    :class:`BacktestMetrics` over *all* flattened
    (origin, horizon-step) pairs (see module docstring), so
    ``metrics["n"] == n_origins * horizon``.

    Validates ``min_train >= 2``, ``horizon >= 1`` and ``step >= 1``
    (all integers), ``forecast_fn`` callable, and a finite numeric
    ``history`` (``ValueError`` otherwise).  Raises
    ``ValueError("insufficient history: ...")`` when
    ``len(history) < min_train + horizon`` (no origin would exist).
    A ``forecast_fn`` returning the wrong length or non-finite
    values raises ``ValueError``; exceptions raised by
    ``forecast_fn`` itself propagate unchanged.
    """
    checked_min_train = _check_int(min_train, "min_train")
    if checked_min_train < 2:
        raise ValueError(f"min_train must be >= 2, got {checked_min_train!r}.")
    checked_horizon = _check_horizon(horizon)
    checked_step = _check_int(step, "step")
    if checked_step < 1:
        raise ValueError(f"step must be >= 1, got {checked_step!r}.")
    if not callable(forecast_fn):
        raise ValueError(f"forecast_fn must be callable, got {forecast_fn!r}.")

    if forecast_fn is seasonal_naive_forecast:
        season = _check_int(season, "season")
        if not 1 <= season <= checked_min_train:
            raise ValueError("season must be between 1 and min_train.")
    elif season is not None:
        raise ValueError("season requires seasonal_naive_forecast.")

    values = _as_float_list(history, "history")
    if len(values) < checked_min_train + checked_horizon:
        raise ValueError(
            f"insufficient history: need at least {checked_min_train + checked_horizon} "
            f"observations (min_train={checked_min_train} + horizon={checked_horizon}), "
            f"got {len(values)}."
        )

    origins: list[dict] = []
    flat_forecasts: list[float] = []
    flat_actuals: list[float] = []
    train_end = checked_min_train
    origin_index = 0
    while train_end + checked_horizon <= len(values):
        if forecast_fn is _LAST_VALUE_MODEL:
            forecast = [values[train_end - 1]] * checked_horizon
        elif season is not None:
            # History is already validated. Never index beyond the training boundary.
            forecast = [values[train_end - season + i % season] for i in range(checked_horizon)]
        else:
            # Each custom model receives a private prefix ending before the origin.
            forecast = _validate_forecast_output(
                forecast_fn(values[:train_end], checked_horizon), checked_horizon
            )
        actual = values[train_end : train_end + checked_horizon]
        assert len(actual) == checked_horizon
        origins.append(
            {
                "origin_index": int(origin_index),
                "train_end": int(train_end),
                "forecast": [float(value) for value in forecast],
                "actual": [float(value) for value in actual],
            }
        )
        flat_forecasts.extend(forecast)
        flat_actuals.extend(actual)
        train_end += checked_step
        origin_index += 1

    # The insufficient-history check above guarantees >= 1 origin,
    # so backtest() never sees an empty pair list here.
    assert origins
    metrics = _metrics_dict(backtest(flat_forecasts, flat_actuals))
    return {
        "origins": origins,
        "metrics": metrics,
        "n_origins": int(len(origins)),
    }


def out_of_sample_evaluation(
    history: list[float],
    forecast_fn,
    min_train: int,
    horizon: int = 1,
    step: int = 1,
) -> dict:
    """Score ``forecast_fn`` against the naive benchmark, out of sample.

    Scores both models on identical origins, reusing the run when
    the model itself is :func:`naive_forecast`. Returns exactly::

        {"model_metrics": {...},   # dict-form BacktestMetrics
         "naive_metrics": {...},   # dict-form BacktestMetrics
         "skill_score": float | None,
         "improved_over_naive": bool}

    ``skill_score`` is ``1 - rmse_model / rmse_naive`` when
    ``rmse_naive != 0`` (1.0 = perfect vs naive, 0.0 = as bad as
    naive, negative = worse than naive) and ``None`` when the naive
    RMSE is 0 (the ratio is undefined; never reported as 0).
    ``improved_over_naive`` is the strict comparison
    ``rmse_model < rmse_naive``, so it is ``False`` on a tie --
    including when both RMSEs are 0 and ``skill_score`` is ``None``.

    All validation (including ``insufficient history``) is inherited
    from :func:`rolling_origin_backtest`.
    """
    model_result = rolling_origin_backtest(history, forecast_fn, min_train, horizon, step)
    naive_result = (model_result if forecast_fn is _LAST_VALUE_MODEL else
                    rolling_origin_backtest(history, naive_forecast, min_train, horizon, step))
    return compare_to_naive(model_result["metrics"], naive_result["metrics"])


def compare_to_naive(model_metrics: dict, naive_metrics: dict) -> dict:
    """Compare metrics already scored on the same origin and horizon pairs."""
    rmse_model = float(model_metrics["rmse"])
    rmse_naive = float(naive_metrics["rmse"])
    if not all(math.isfinite(x) and x >= 0 for x in (rmse_model, rmse_naive)):
        raise ValueError("RMSE must be finite and non-negative.")
    if rmse_naive == 0.0:
        skill_score: float | None = None
    else:
        skill_score = float(1.0 - rmse_model / rmse_naive)
        if not math.isfinite(skill_score):
            raise ValueError("Skill score exceeds the finite numeric range.")
    return {
        "model_metrics": model_metrics,
        "naive_metrics": naive_metrics,
        "skill_score": skill_score,
        "improved_over_naive": bool(rmse_model < rmse_naive),
    }


# --------------------------------------------------------------------------
# Prediction-interval coverage
# --------------------------------------------------------------------------


def prediction_interval_coverage(
    actuals: list[float], lowers: list[float], uppers: list[float]
) -> dict:
    """Empirical coverage of paired prediction intervals.

    ``lowers``/``uppers`` are typically the P5/P95 (or any nominal
    band) from, e.g., a ``PeriodDistribution`` in the Monte Carlo
    layer.  An actual is *inside* when ``lower <= actual <= upper``
    (bounds inclusive), a *miss below* when ``actual < lower`` and
    a *miss above* when ``actual > upper``.

    Returns exactly ``{"coverage": float, "n": int, "misses_below":
    int, "misses_above": int, "mean_width": float}`` where
    ``coverage = inside / n`` and ``mean_width = mean(upper -
    lower)``.

    Validates equal lengths, non-empty inputs, finite numeric
    values, and ``lower <= upper`` at every index (``ValueError``
    otherwise; empty input raises rather than reporting a
    misleading 0 coverage).
    """
    actual_values = _as_float_list(actuals, "actuals")
    lower_values = _as_float_list(lowers, "lowers")
    upper_values = _as_float_list(uppers, "uppers")
    if not (len(actual_values) == len(lower_values) == len(upper_values)):
        raise ValueError(
            f"actuals, lowers and uppers must have equal lengths, got "
            f"{len(actual_values)}, {len(lower_values)} and {len(upper_values)}."
        )
    if len(actual_values) == 0:
        raise ValueError("actuals, lowers and uppers must be non-empty.")
    for index, (lower, upper) in enumerate(zip(lower_values, upper_values)):
        if lower > upper:
            raise ValueError(
                f"lowers[{index}] ({lower!r}) must be <= uppers[{index}] ({upper!r})."
            )

    n = len(actual_values)
    misses_below = sum(
        1 for actual, lower in zip(actual_values, lower_values) if actual < lower
    )
    misses_above = sum(
        1 for actual, upper in zip(actual_values, upper_values) if actual > upper
    )
    inside = n - misses_below - misses_above
    mean_width = math.fsum(upper - lower for lower, upper in zip(lower_values, upper_values)) / n
    return {
        "coverage": float(inside / n),
        "n": int(n),
        "misses_below": int(misses_below),
        "misses_above": int(misses_above),
        "mean_width": float(mean_width),
    }


# --------------------------------------------------------------------------
# Turnover-parameter estimation from movement records
# --------------------------------------------------------------------------

_TURNOVER_FIELDS = (
    "opening",
    "voluntary_exits",
    "involuntary_exits",
    "retirements",
    "hires",
)


def estimate_turnover_parameters(records: list[dict]) -> dict:
    """Pool workforce movement records into aggregate turnover rates.

    Each record is a mapping with numeric fields ``opening``,
    ``voluntary_exits``, ``involuntary_exits``, ``retirements`` and
    ``hires`` (extra keys are ignored).  Rates are *pooled* --
    total exits of a kind over the total opening across all
    records, not an average of per-period rates::

        voluntary_rate   = sum(voluntary_exits)   / sum(opening)
        involuntary_rate = sum(involuntary_exits) / sum(opening)
        retirement_rate  = sum(retirements)       / sum(opening)
        hire_ratio       = sum(hires)             / sum(opening)

    Returns exactly ``{"voluntary_rate": float | None,
    "involuntary_rate": float | None, "retirement_rate": float |
    None, "hire_ratio": float | None, "n_periods": int,
    "warnings": list[str]}``.  No clamping is applied: pooled exits
    exceeding pooled opening legitimately yield a rate above 1 in
    the arithmetic.

    Warnings, in this order:

    * ``"insufficient_history"`` when ``n_periods < 3`` (rates are
      still computed when the denominator allows);
    * ``"zero_denominator"`` when ``sum(opening) == 0`` -- then all
      four rates/ratios are ``None`` (never 0, never NaN).

    Negative or non-finite field values, missing fields, and
    non-mapping records raise ``ValueError``.  An empty ``records``
    list is not an error: it yields ``n_periods == 0``, all rates
    ``None`` and both warnings in the order above.
    """
    if records is None or isinstance(records, (str, bytes)):
        raise ValueError(f"records must be a list of dicts, got {records!r}.")
    try:
        record_list = list(records)
    except TypeError as exc:
        raise ValueError(f"records must be a list of dicts, got {records!r}.") from exc

    totals = {field: 0.0 for field in _TURNOVER_FIELDS}
    for index, record in enumerate(record_list):
        if not isinstance(record, Mapping):
            raise ValueError(f"records[{index}] must be a dict, got {record!r}.")
        for field in _TURNOVER_FIELDS:
            if field not in record:
                raise ValueError(f"records[{index}] is missing field {field!r}.")
            value = _finite_float(record[field], f"records[{index}][{field!r}]")
            if value < 0.0:
                raise ValueError(
                    f"records[{index}][{field!r}] must be >= 0, got {value!r}."
                )
            totals[field] += value
            if not math.isfinite(totals[field]):
                raise ValueError(f"Pooled {field} exceeds the finite numeric range.")

    n_periods = len(record_list)
    warnings: list[str] = []
    if n_periods < 3:
        warnings.append("insufficient_history")
    total_opening = totals["opening"]
    if total_opening == 0.0:
        warnings.append("zero_denominator")
        voluntary_rate: float | None = None
        involuntary_rate: float | None = None
        retirement_rate: float | None = None
        hire_ratio: float | None = None
    else:
        voluntary_rate = float(totals["voluntary_exits"] / total_opening)
        involuntary_rate = float(totals["involuntary_exits"] / total_opening)
        retirement_rate = float(totals["retirements"] / total_opening)
        hire_ratio = float(totals["hires"] / total_opening)

    return {
        "voluntary_rate": voluntary_rate,
        "involuntary_rate": involuntary_rate,
        "retirement_rate": retirement_rate,
        "hire_ratio": hire_ratio,
        "n_periods": int(n_periods),
        "warnings": warnings,
    }


# --------------------------------------------------------------------------
# Data-quality report
# --------------------------------------------------------------------------


def data_quality_report(series: list[float | None]) -> dict:
    """Summarise missing/zero/negative entries in a numeric series.

    ``None`` counts as *missing* and never as zero.  Returns
    exactly ``{"n": int, "missing": int, "missing_share": float,
    "zero_share": float, "negative_count": int, "warnings":
    list[str]}`` where both shares use the total length ``n`` as
    denominator (``missing / n`` and ``zeros / n``, zeros counted
    among non-missing entries only, ``-0.0`` counting as zero);
    for ``n == 0`` both shares are ``0.0``.

    Warnings, in this order: ``"empty_series"`` when ``n == 0``;
    ``"missing_values"`` when ``missing > 0``; ``"negative_values"``
    when ``negative_count > 0``.  Zeros alone produce no warning.

    Non-``None`` entries must be finite numbers (``ValueError``
    for booleans, strings, NaN or infinities).
    """
    if series is None or isinstance(series, (str, bytes)):
        raise ValueError(f"series must be a list of numbers or None, got {series!r}.")
    try:
        items = list(series)
    except TypeError as exc:
        raise ValueError(
            f"series must be a list of numbers or None, got {series!r}."
        ) from exc

    values: list[float] = []
    missing = 0
    for index, item in enumerate(items):
        if item is None:
            missing += 1
        else:
            values.append(_finite_float(item, f"series[{index}]"))

    n = len(items)
    zero_count = sum(1 for value in values if value == 0.0)
    negative_count = sum(1 for value in values if value < 0.0)
    warnings: list[str] = []
    if n == 0:
        warnings.append("empty_series")
    if missing > 0:
        warnings.append("missing_values")
    if negative_count > 0:
        warnings.append("negative_values")

    return {
        "n": int(n),
        "missing": int(missing),
        "missing_share": float(missing / n) if n > 0 else 0.0,
        "zero_share": float(zero_count / n) if n > 0 else 0.0,
        "negative_count": int(negative_count),
        "warnings": warnings,
    }


# --------------------------------------------------------------------------
# Model comparison
# --------------------------------------------------------------------------


def model_comparison_report(models: dict[str, BacktestMetrics]) -> dict:
    """Rank models by RMSE (ascending; lower is better).

    ``models`` maps model names to :class:`BacktestMetrics` (any
    object carrying finite ``rmse``/``mae``/``bias`` attributes is
    accepted).  Returns exactly::

        {"ranked": [{"model": str, "rmse": float, "mae": float,
                      "bias": float}, ...],
         "best": str | None,
         "notes": list[str]}

    Sorting is by ``(rmse, mae, model name)`` ascending, so ties on
    RMSE break on MAE and then lexicographically on the name --
    the ranking never depends on dict insertion order.  ``best``
    is ``ranked[0]["model"]``, or ``None`` for an empty ``models``
    dict, in which case ``ranked`` is ``[]`` and ``notes`` is
    ``["no models provided"]``.  For a non-empty input ``notes``
    is ``[]``.

    ``rmse``/``mae``/``bias`` must be finite floats: ``None``,
    NaN, infinite or missing attributes raise ``ValueError`` (a
    genuine ``BacktestMetrics`` always carries floats here).
    Model names must be non-empty strings.
    """
    if not isinstance(models, Mapping):
        raise ValueError(f"models must be a dict mapping names to BacktestMetrics, got {models!r}.")

    ranked: list[dict] = []
    for name, metrics in models.items():
        if not isinstance(name, str) or name == "":
            raise ValueError(f"model names must be non-empty strings, got {name!r}.")
        try:
            rmse_raw = metrics.rmse  # type: ignore[attr-defined]
            mae_raw = metrics.mae  # type: ignore[attr-defined]
            bias_raw = metrics.bias  # type: ignore[attr-defined]
        except AttributeError as exc:
            raise ValueError(
                f"models[{name!r}] must be a BacktestMetrics with rmse, mae and bias."
            ) from exc
        ranked.append(
            {
                "model": name,
                "rmse": _finite_float(rmse_raw, f"models[{name!r}].rmse"),
                "mae": _finite_float(mae_raw, f"models[{name!r}].mae"),
                "bias": _finite_float(bias_raw, f"models[{name!r}].bias"),
            }
        )

    ranked.sort(key=lambda entry: (entry["rmse"], entry["mae"], entry["model"]))
    if not ranked:
        return {"ranked": [], "best": None, "notes": ["no models provided"]}
    return {"ranked": ranked, "best": ranked[0]["model"], "notes": []}
