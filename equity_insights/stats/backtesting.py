"""Backtesting and calibration diagnostics for workforce forecasts.

This module scores forecasts against realised totals and checks whether
a realised final total is plausible under a Monte Carlo result.  It is
purely diagnostic: it adds no new stochastic structure.

Metrics (:func:`backtest`)
--------------------------
For paired forecast/actual totals ``f_i`` / ``a_i``:

* ``mae``  -- mean absolute error, ``mean(|f - a|)``;
* ``rmse`` -- root mean squared error, ``sqrt(mean((f - a)**2))``
  (weights large misses more heavily than MAE);
* ``mape`` -- mean absolute percentage error,
  ``mean(|f - a| / |a|)`` computed **over pairs with a non-zero
  actual only** (a zero actual has no meaningful percentage error);
  ``None`` when every actual is zero, so "no information" is never
  silently reported as 0%;
* ``bias`` -- ``mean(f - a)`` (positive = systematic over-forecast);
* ``n``    -- number of pairs.

Calibration (:func:`calibration_diagnostics`)
---------------------------------------------
Compares one realised final total with the final period of a
:class:`~equity_insights.stats.montecarlo.SimulationResult`: the reported
P5/P50/P95 band, whether the actual lies inside it, its empirical
percentile rank among the final-period simulations (fraction of
simulations ``<=`` actual, from the stored raw totals; for a manually
constructed result without raw totals, a linear interpolation between
the reported P5/P50/P95 anchors, clamped outside the band), and
whether the deterministic closing total is within one simulated
standard deviation of the actual.

Limitations (retained from the Monte Carlo layer): the simulations
behind a calibration check draw exit/recruitment/promotion noise
independently across levels, periods and simulations -- no
autocorrelation, no common shocks, no correlation between turnover
and recruitment.  A well-calibrated band in-sample therefore does
not imply the forecast will track a realised path through a regime
change; these diagnostics describe marginal final-total calibration
only, at the aggregate level.  MAE/RMSE/bias are in headcount units
and MAPE is undefined at zero actuals (handled as above rather than
by adding an arbitrary epsilon).
"""

from __future__ import annotations

import dataclasses
import math
import numbers
from collections.abc import Sequence

__all__ = [
    "BacktestMetrics",
    "backtest",
    "calibration_diagnostics",
]


@dataclasses.dataclass
class BacktestMetrics:
    """Error summary of paired forecast vs actual totals."""

    mae: float
    rmse: float
    mape: float | None
    bias: float
    n: int


def _finite_float(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a real number, got {value!r}.")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {result!r}.")
    return result


def _as_float_list(values: object, name: str) -> list[float]:
    if values is None or isinstance(values, (str, bytes)):
        raise ValueError(f"{name} must be a list of numbers, got {values!r}.")
    if not isinstance(values, Sequence):
        # Accept any iterable of numbers (e.g. a generator) by
        # materialising it; a non-iterable raises TypeError -> ValueError.
        try:
            values = list(values)  # type: ignore[arg-type]
        except TypeError as exc:
            raise ValueError(f"{name} must be a list of numbers, got {values!r}.") from exc
    return [_finite_float(value, f"{name}[{index}]") for index, value in enumerate(values)]


def backtest(
    forecast_totals: list[float], actual_totals: list[float]
) -> BacktestMetrics:
    """Score forecast totals against actual totals.

    ``forecast_totals`` and ``actual_totals`` must have equal,
    non-zero length (``ValueError`` otherwise, including for empty
    inputs).  See the module docstring for the MAPE convention
    (non-zero actuals only; ``None`` when there are none).
    """
    forecasts = _as_float_list(forecast_totals, "forecast_totals")
    actuals = _as_float_list(actual_totals, "actual_totals")
    if len(forecasts) != len(actuals):
        raise ValueError(
            f"forecast_totals and actual_totals must have equal lengths, "
            f"got {len(forecasts)} and {len(actuals)}."
        )
    if len(forecasts) == 0:
        raise ValueError("forecast_totals and actual_totals must be non-empty.")

    errors = [forecast - actual for forecast, actual in zip(forecasts, actuals)]
    n = len(errors)
    scale = max(map(abs, errors))
    if not math.isfinite(scale):
        raise ValueError("Forecast errors exceed the finite numeric range.")
    # Scale before squaring to protect both very small and very large errors.
    normalised = [error / scale for error in errors] if scale else errors
    mae = scale * (math.fsum(map(abs, normalised)) / n)
    rmse = scale * math.sqrt(math.fsum(x * x for x in normalised) / n)
    bias = scale * (math.fsum(normalised) / n)

    percentage_errors = [
        abs(error) / abs(actual)
        for error, actual in zip(errors, actuals)
        if actual != 0.0
    ]
    mape = (
        float(math.fsum(percentage_errors) / len(percentage_errors))
        if percentage_errors
        else None
    )
    if mape is not None and not math.isfinite(mape):
        raise ValueError("Percentage errors exceed the finite numeric range.")
    return BacktestMetrics(mae=float(mae), rmse=float(rmse), mape=mape, bias=float(bias), n=n)


def _fallback_percentile_rank(actual: float, p5: float, p50: float, p95: float) -> float:
    """Approximate percentile rank from reported P5/P50/P95 anchors.

    Linear interpolation between the (p5, 0.05), (p50, 0.50) and
    (p95, 0.95) anchors, clamped to the end anchors outside the band.
    A degenerate band (p5 == p50 == p95, a point mass) uses the exact
    empirical convention for that distribution: 1.0 at/above the mass
    point, 0.0 below it.
    """
    if p5 == p50 == p95:
        return 1.0 if actual >= p50 else 0.0
    if actual <= p5:
        return 0.05
    if actual <= p50:
        if p50 <= p5:
            return 0.5
        return 0.05 + 0.45 * (actual - p5) / (p50 - p5)
    if actual <= p95:
        if p95 <= p50:
            return 0.95
        return 0.5 + 0.45 * (actual - p50) / (p95 - p50)
    return 0.95


def calibration_diagnostics(result, actual_final_total: float) -> dict:
    """Compare a realised final total with a simulation result's final period.

    Returns ``{actual, p5, p50, p95, within_p5_p95, percentile_rank,
    deterministic_close}`` where the band/standard deviation come from
    the result's final period, ``percentile_rank`` is the empirical
    fraction of final-period simulations ``<= actual`` (from the raw
    totals stored by ``simulate_workforce``; linear-interpolation
    fallback from P5/P50/P95 for a manually constructed result), and
    ``deterministic_close`` is ``|deterministic - actual| <= std`` for
    the final period. Raises ``ValueError`` for a non-finite actual or
    a result with no periods.
    """
    actual = _finite_float(actual_final_total, "actual_final_total")
    periods = getattr(result, "periods", None)
    if not periods:
        raise ValueError("result must have at least one simulated period.")
    final = periods[-1]
    try:
        p5 = _finite_float(final.closing_total_p5, "result.periods[-1].closing_total_p5")
        p50 = _finite_float(final.closing_total_p50, "result.periods[-1].closing_total_p50")
        p95 = _finite_float(final.closing_total_p95, "result.periods[-1].closing_total_p95")
        std = _finite_float(final.closing_total_std, "result.periods[-1].closing_total_std")
    except AttributeError as exc:
        raise ValueError(
            "result periods must carry closing_total_p5/p50/p95/std."
        ) from exc
    if not p5 <= p50 <= p95 or std < 0:
        raise ValueError("Require ordered P5, P50 and P95 and non-negative standard deviation.")
    deterministic = _finite_float(
        getattr(result, "deterministic_closing_total", None),
        "result.deterministic_closing_total",
    )

    # Empirical percentile rank from raw final-period totals, when the
    # result carries them (simulate_workforce stores them per period).
    percentile_rank: float | None = None
    raw = getattr(result, "_closing_totals", None)
    if raw is None:
        raw = getattr(result, "_closing_totals_by_period", None)
    if raw is not None:
        try:
            final_row = raw[-1] if len(raw) > 0 else None
        except TypeError:
            final_row = None
        # Tolerate a flat raw list (single-period sims) as well as the
        # per-period list simulate_workforce stores.
        if isinstance(final_row, numbers.Real) and not isinstance(final_row, bool):
            final_row = raw
        if final_row:
            hits = sum(1 for value in final_row if _finite_float(value, "raw closing total") <= actual)
            percentile_rank = float(hits / len(final_row))
    if percentile_rank is None:
        percentile_rank = _fallback_percentile_rank(actual, p5, p50, p95)

    return {
        "actual": float(actual),
        "p5": float(p5),
        "p50": float(p50),
        "p95": float(p95),
        "within_p5_p95": bool(p5 <= actual <= p95),
        "percentile_rank": float(percentile_rank),
        "deterministic_close": bool(abs(deterministic - actual) <= std),
    }
