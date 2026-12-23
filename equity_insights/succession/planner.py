"""Aggregate succession-planning assessment from a workforce forecast.

Aggregate only
--------------
This module assesses succession *capacity at occupational-level
aggregate*. It never ranks, recommends, selects or assesses any
individual person, and it must not be used for individual selection,
ranking, dismissal or proxy inference. Every input and output is a
level total taken from :class:`~equity_insights.core.workforce.ForecastResult`.

Method (all definitions are deliberately explicit because the forecast
contains no person-level readiness data)
----------------------------------------------------------------------
For each level over the whole forecast horizon:

* ``opening_headcount`` is the level's count in
  ``result.initial_opening`` (0.0 if absent there).
* ``closing_headcount`` is the level's count in the final
  ``result.closing_by_level`` (the initial opening when there are no
  periods).
* ``cumulative_retirements`` is the sum of
  ``record.retirement_exits_by_level[level]`` over all records.
* ``promotions_in_total`` is the sum of
  ``record.promotion_in_by_level[level]`` over all records. Hires are
  also summed internally (and their total is reported in
  ``assumptions``) but are not successor pipeline: a hire into a level
  is already external fill in the forecast, not an internally
  developed successor.
* ``pipeline_capacity = promotions_in_total * promotion_readiness_rate``.
  ``promotion_readiness_rate`` is an *assumption* (validated to lie in
  [0, 1]): the fraction of promotions into a level assumed to be
  "ready" successors. Readiness is not observed in a ``ForecastResult``.
* ``retirement_exposure = cumulative_retirements / opening_headcount``,
  a raw, uncapped ratio (0.0 when the opening headcount is 0). Because
  the numerator accumulates over the horizon while the denominator is
  only the initial opening, the ratio can exceed 1.0.
* ``critical_vacancies`` proxy (per level, used internally and exposed
  in :func:`succession_summary`) is
  ``max(0.0, opening_headcount - closing_headcount)``: net shrinkage
  versus the initial opening. It is a proxy, not a gross vacancy count
  during the horizon, and shrinkage already partly reflects retirements
  (partly offset by promotions-in and hires), so adding it to cumulative
  retirements (below) is a conservative demand proxy, not an accounting
  identity.
* ``coverage_ratio``: demand for successors at a level is
  ``cumulative_retirements + critical_vacancies`` and the uncapped
  coverage is ``pipeline_capacity / demand``. When
  ``closing_headcount >= opening_headcount`` the critical-vacancies
  proxy is 0 and the denominator reduces to cumulative retirements
  alone. When demand is 0 (or below 1e-9) there is no measured
  successor demand, so the stored coverage is the documented display
  cap 99.0 rather than ``inf`` (which is not strict-JSON friendly).
  Stored coverage is in all cases capped at 99.0; risk (below) is
  assessed on the uncapped ratio before that cap is applied.
* ``risk`` from the uncapped coverage ``c`` and
  ``high_risk_coverage_threshold`` ``t``: ``"high"`` if ``c < 0.5 * t``,
  ``"medium"`` if ``c < t``, otherwise ``"low"``.
* ``bottleneck`` is ``True`` only when ``risk == "high"`` and the level
  is a leadership level.

Report totals:

* ``critical_vacancies_total`` sums the critical-vacancies proxy over
  the resolved critical levels only.
* ``internal_fill_capacity`` sums ``pipeline_capacity`` over the
  resolved critical levels.
* ``external_recruitment_required`` sums, over the resolved critical
  levels, ``max(0.0, demand - pipeline_capacity)`` using the same
  demand proxy as coverage.
* ``training_investment_estimate``: if a financial result is supplied,
  the sum of its per-period ``training_cost`` values (the
  ``training_cost_per_promotion`` config value is then ignored);
  otherwise ``promotions_in_total`` summed over *all* levels times
  ``training_cost_per_promotion``.
* ``development_timeline_periods`` echoes ``readiness_window_periods``.
  The window does not filter which promotions count (horizon totals
  are used, since the forecast carries no retirement/promotion timing
  at person level); it is the assumed development lead time reported
  alongside the readiness assumption.

``critical_levels`` resolution: an empty ``critical_levels`` resolves
to ``leadership_levels``. Configured leadership/critical levels absent
from the forecast are included in ``levels`` with zero counts so that
gaps are visible rather than silently omitted, and a closing headcount
of zero at a leadership level (including an absent one) raises a
warning.

Validation raises ``ValueError`` for a ``None``/malformed result,
negative or non-finite counts in the result or financial result, and
for invalid config values: negative threshold or training cost,
readiness rate outside [0, 1], a negative or non-integer readiness
window, or malformed level tuples.
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass, field

from equity_insights.core.financial import FinancialResult
from equity_insights.core.workforce import ForecastResult

__all__ = [
    "SuccessionConfig",
    "LevelSuccession",
    "SuccessionReport",
    "assess_succession",
    "succession_summary",
    "retirement_exposure_by_level",
]

_EPS = 1e-9
_COVERAGE_CAP = 99.0


@dataclass
class SuccessionConfig:
    """Assumptions for :func:`assess_succession` (validated there)."""

    leadership_levels: tuple = ("Top management", "Senior management")
    # Empty resolves to leadership_levels inside assess_succession().
    critical_levels: tuple = ()
    # Fraction of promotions_in assumed to be ready successors; an
    # assumption, not observed data. Validated to [0, 1].
    promotion_readiness_rate: float = 0.5
    readiness_window_periods: int = 1
    high_risk_coverage_threshold: float = 1.0
    training_cost_per_promotion: float = 0.0


@dataclass
class LevelSuccession:
    """Per-level aggregate succession capacity over the horizon."""

    level: str
    opening_headcount: float
    closing_headcount: float
    cumulative_retirements: float
    retirement_exposure: float
    promotions_in_total: float
    pipeline_capacity: float
    # Stored capped at 99.0 (see module docstring); risk uses the
    # uncapped ratio.
    coverage_ratio: float
    risk: str  # "high" | "medium" | "low"
    bottleneck: bool


@dataclass
class SuccessionReport:
    """Aggregate succession assessment for a whole forecast."""

    levels: list[LevelSuccession] = field(default_factory=list)
    critical_vacancies_total: float = 0.0
    internal_fill_capacity: float = 0.0
    external_recruitment_required: float = 0.0
    training_investment_estimate: float = 0.0
    development_timeline_periods: int = 0
    warnings: list[str] = field(default_factory=list)
    assumptions: dict = field(default_factory=dict)


# --------------------------------------------------------------------------
# Validation / collection helpers
# --------------------------------------------------------------------------


def _finite_real(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a real number, got {value!r}.")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {result!r}.")
    return result


def _check_nonnegative(value: object, name: str) -> float:
    result = _finite_real(value, name)
    if result < 0.0:
        raise ValueError(f"{name} must not be negative, got {result!r}.")
    return result


def _check_level_tuple(value: object, name: str) -> tuple[str, ...]:
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise ValueError(
            f"config.{name} must be a tuple/list of level names, got {value!r}."
        )
    out: list[str] = []
    for level in value:
        if not isinstance(level, str) or level == "":
            raise ValueError(
                f"config.{name} level names must be non-empty strings, got {level!r}."
            )
        if level not in out:  # de-duplicate, preserving order
            out.append(level)
    return tuple(out)


def _validate_config(
    config: SuccessionConfig,
) -> tuple[tuple[str, ...], tuple[str, ...], float, int, float, float]:
    """Validate config, returning copies (the config is never mutated)."""
    if config is None:
        raise ValueError("config must be a SuccessionConfig, got None.")
    try:
        leadership_raw = config.leadership_levels
        critical_raw = config.critical_levels
        readiness_raw = config.promotion_readiness_rate
        window_raw = config.readiness_window_periods
        threshold_raw = config.high_risk_coverage_threshold
        training_raw = config.training_cost_per_promotion
    except AttributeError as exc:
        raise ValueError(
            "config must be a SuccessionConfig with leadership_levels, "
            "critical_levels, promotion_readiness_rate, "
            "readiness_window_periods, high_risk_coverage_threshold and "
            "training_cost_per_promotion attributes."
        ) from exc

    leadership = _check_level_tuple(leadership_raw, "leadership_levels")
    critical = _check_level_tuple(critical_raw, "critical_levels")
    if not critical:
        critical = leadership

    readiness = _finite_real(readiness_raw, "config.promotion_readiness_rate")
    if readiness < 0.0 or readiness > 1.0:
        raise ValueError(
            f"config.promotion_readiness_rate must be within [0, 1], got {readiness!r}."
        )

    if isinstance(window_raw, bool) or not isinstance(window_raw, numbers.Integral):
        raise ValueError(
            f"config.readiness_window_periods must be an integer, got {window_raw!r}."
        )
    window = int(window_raw)
    if window < 0:
        raise ValueError(
            f"config.readiness_window_periods must not be negative, got {window!r}."
        )

    threshold = _check_nonnegative(
        threshold_raw, "config.high_risk_coverage_threshold"
    )
    training_cost = _check_nonnegative(
        training_raw, "config.training_cost_per_promotion"
    )
    return leadership, critical, readiness, window, threshold, training_cost


def _dict_counts(value: object, name: str) -> dict[str, float]:
    if not isinstance(value, dict):
        raise ValueError(
            f"{name} must be a dict mapping level names to counts, got {value!r}."
        )
    out: dict[str, float] = {}
    for level, count in value.items():
        if not isinstance(level, str) or level == "":
            raise ValueError(f"{name} level names must be non-empty strings, got {level!r}.")
        out[level] = _check_nonnegative(count, f"{name}[{level!r}]")
    return out


def _collect(result: ForecastResult):
    """Aggregate a forecast into per-level opening/closing/flow totals.

    Returns ``(levels, opening, closing, cum_retirements,
    cum_promotions_in, cum_hires, period_count)`` with ``levels`` in
    deterministic forecast order (initial opening, then levels first
    seen in records). Raises ``ValueError`` for a malformed result or
    negative/non-finite counts.
    """
    if result is None:
        raise ValueError("result must be a ForecastResult, got None.")
    try:
        initial_raw = result.initial_opening
        records_raw = result.records
    except AttributeError as exc:
        raise ValueError(
            "result must be a ForecastResult with initial_opening and records attributes."
        ) from exc
    if not isinstance(records_raw, (list, tuple)):
        raise ValueError(f"result.records must be a list, got {records_raw!r}.")

    initial = _dict_counts(initial_raw, "result.initial_opening")

    levels: list[str] = []

    def _ensure(level: str) -> None:
        if level not in levels:
            levels.append(level)

    for level in initial:
        _ensure(level)

    cum_retirements: dict[str, float] = {level: 0.0 for level in levels}
    cum_promotions_in: dict[str, float] = {level: 0.0 for level in levels}
    cum_hires: dict[str, float] = {level: 0.0 for level in levels}
    last_closing: dict[str, float] | None = None

    flow_fields = (
        "opening_by_level",
        "closing_by_level",
        "retirement_exits_by_level",
        "promotion_in_by_level",
        "hires_by_level",
    )
    for position, record in enumerate(records_raw):
        per_field: dict[str, dict[str, float]] = {}
        for field_name in flow_fields:
            try:
                raw = getattr(record, field_name)
            except AttributeError as exc:
                raise ValueError(
                    f"result.records[{position}] is not a valid PeriodRecord "
                    f"(missing {field_name!r})."
                ) from exc
            per_field[field_name] = _dict_counts(
                raw, f"records[{position}].{field_name}"
            )
        for counts in per_field.values():
            for level in counts:
                _ensure(level)
                cum_retirements.setdefault(level, 0.0)
                cum_promotions_in.setdefault(level, 0.0)
                cum_hires.setdefault(level, 0.0)
        for level, value in per_field["retirement_exits_by_level"].items():
            cum_retirements[level] += value
        for level, value in per_field["promotion_in_by_level"].items():
            cum_promotions_in[level] += value
        for level, value in per_field["hires_by_level"].items():
            cum_hires[level] += value
        last_closing = per_field["closing_by_level"]

    # Final closing: prefer the result's closing_by_level property, as
    # documented on ForecastResult; fall back to the last record, then
    # to the initial opening (empty forecast).
    closing: dict[str, float] | None = None
    try:
        closing_prop = result.closing_by_level
    except AttributeError:
        closing_prop = None
    if isinstance(closing_prop, dict):
        closing = _dict_counts(closing_prop, "result.closing_by_level")
        for level in closing:
            _ensure(level)
            cum_retirements.setdefault(level, 0.0)
            cum_promotions_in.setdefault(level, 0.0)
            cum_hires.setdefault(level, 0.0)
    elif last_closing is not None:
        closing = dict(last_closing)
    else:
        closing = dict(initial)

    opening = {level: float(initial.get(level, 0.0)) for level in levels}
    closing_full = {level: float(closing.get(level, 0.0)) for level in levels}
    return (
        levels,
        opening,
        closing_full,
        cum_retirements,
        cum_promotions_in,
        cum_hires,
        len(records_raw),
    )


def _financial_training_total(financial_result: FinancialResult) -> float:
    """Sum of per-period training_cost in a financial result."""
    try:
        periods = financial_result.periods
    except AttributeError as exc:
        raise ValueError(
            "financial_result must be a FinancialResult with a periods list."
        ) from exc
    if not isinstance(periods, (list, tuple)):
        raise ValueError(
            f"financial_result.periods must be a list, got {periods!r}."
        )
    total = 0.0
    for position, period in enumerate(periods):
        try:
            raw = period.training_cost
        except AttributeError as exc:
            raise ValueError(
                f"financial_result.periods[{position}] is not a valid "
                "FinancialPeriodRecord (missing 'training_cost')."
            ) from exc
        total += _check_nonnegative(
            raw, f"financial_result.periods[{position}].training_cost"
        )
    return total


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------


def retirement_exposure_by_level(result: ForecastResult) -> dict[str, float]:
    """Cumulative retirements / initial opening, per forecast level.

    A level whose initial opening is 0 maps to 0.0 (documented, rather
    than dividing by a near-zero denominator). The ratio is raw and
    uncapped, so it can exceed 1.0 over a multi-period horizon.
    Raises ``ValueError`` for a malformed result or negative/non-finite
    counts.
    """
    levels, opening, _closing, cum_retirements, _promo, _hires, _n = _collect(result)
    out: dict[str, float] = {}
    for level in levels:
        base = opening[level]
        out[level] = 0.0 if base <= _EPS else cum_retirements[level] / base
    return out


def assess_succession(
    result: ForecastResult,
    config: SuccessionConfig = SuccessionConfig(),
    financial_result: FinancialResult | None = None,
) -> SuccessionReport:
    """Assess aggregate succession capacity of ``result`` under ``config``.

    Pure function; see the module docstring for the precise
    definitions. Aggregate only: no individual is ever ranked,
    recommended or assessed. Raises ``ValueError`` for invalid config
    values or a malformed result/financial result.
    """
    leadership, critical, readiness, window, threshold, training_cost = (
        _validate_config(config)
    )
    levels, opening, closing, cum_retirements, cum_promotions_in, cum_hires, n_periods = (
        _collect(result)
    )

    # Configured levels absent from the forecast join the report with
    # zero counts (documented in the module docstring).
    for level in leadership:
        if level not in levels:
            levels.append(level)
            opening[level] = 0.0
            closing[level] = 0.0
            cum_retirements.setdefault(level, 0.0)
            cum_promotions_in.setdefault(level, 0.0)
            cum_hires.setdefault(level, 0.0)
    for level in critical:
        if level not in levels:
            levels.append(level)
            opening[level] = 0.0
            closing[level] = 0.0
            cum_retirements.setdefault(level, 0.0)
            cum_promotions_in.setdefault(level, 0.0)
            cum_hires.setdefault(level, 0.0)

    leadership_set = set(leadership)

    assessed: list[LevelSuccession] = []
    by_level: dict[str, LevelSuccession] = {}
    for level in levels:
        opening_hc = float(opening.get(level, 0.0))
        closing_hc = float(closing.get(level, 0.0))
        cum_ret = float(cum_retirements.get(level, 0.0))
        promo_in = float(cum_promotions_in.get(level, 0.0))
        pipeline = promo_in * readiness

        exposure = 0.0 if opening_hc <= _EPS else cum_ret / opening_hc
        critical_vacancies = max(0.0, opening_hc - closing_hc)
        demand = cum_ret + critical_vacancies
        if demand <= _EPS:
            raw_coverage = math.inf
            stored_coverage = _COVERAGE_CAP
        else:
            raw_coverage = pipeline / demand
            stored_coverage = min(_COVERAGE_CAP, raw_coverage)

        if raw_coverage < threshold * 0.5:
            risk = "high"
        elif raw_coverage < threshold:
            risk = "medium"
        else:
            risk = "low"

        entry = LevelSuccession(
            level=level,
            opening_headcount=opening_hc,
            closing_headcount=closing_hc,
            cumulative_retirements=cum_ret,
            retirement_exposure=float(exposure),
            promotions_in_total=promo_in,
            pipeline_capacity=float(pipeline),
            coverage_ratio=float(stored_coverage),
            risk=risk,
            bottleneck=bool(risk == "high" and level in leadership_set),
        )
        assessed.append(entry)
        by_level[level] = entry

    critical_vacancies_total = 0.0
    internal_fill_capacity = 0.0
    external_recruitment_required = 0.0
    for level in critical:
        entry = by_level[level]
        vacancies = max(
            0.0, entry.opening_headcount - entry.closing_headcount
        )
        critical_vacancies_total += vacancies
        internal_fill_capacity += entry.pipeline_capacity
        demand = entry.cumulative_retirements + vacancies
        external_recruitment_required += max(
            0.0, demand - entry.pipeline_capacity
        )

    promotions_in_total_all = float(sum(cum_promotions_in.values()))
    if financial_result is not None:
        training_estimate = _financial_training_total(financial_result)
        training_source = "financial_result.training_cost"
    else:
        training_estimate = promotions_in_total_all * training_cost
        training_source = "config.training_cost_per_promotion"

    warnings: list[str] = []
    for entry in assessed:
        if entry.pipeline_capacity == 0.0 and entry.cumulative_retirements > 0.0:
            warnings.append(
                f"Level {entry.level!r} has cumulative retirements "
                f"({entry.cumulative_retirements:g}) but no ready successor "
                f"pipeline (promotions_in_total={entry.promotions_in_total:g}, "
                f"promotion_readiness_rate={readiness:g})."
            )
    for level in leadership:
        if by_level[level].closing_headcount == 0.0:
            warnings.append(
                f"Leadership level {level!r} closes at zero headcount over "
                "the horizon; succession at that level depends entirely on "
                "future appointments."
            )
    warnings.append(
        f"Assumption: promotion_readiness_rate={readiness:g} treats that "
        f"fraction of all promotions_in over the horizon as ready successor "
        f"capacity, with readiness_window_periods={window} reported as the "
        "development timeline; readiness is not observed in the forecast "
        "and no individuals are assessed."
    )

    assumptions = {
        "leadership_levels": list(leadership),
        "critical_levels": list(critical),
        "promotion_readiness_rate": float(readiness),
        "readiness_window_periods": int(window),
        "high_risk_coverage_threshold": float(threshold),
        "training_cost_per_promotion": float(training_cost),
        "training_source": training_source,
        "period_count": int(n_periods),
        "hires_total": float(sum(cum_hires.values())),
        "promotions_in_total": promotions_in_total_all,
        "coverage_cap": float(_COVERAGE_CAP),
        "coverage_definition": (
            "pipeline_capacity / (cumulative_retirements + "
            "max(0, opening_headcount - closing_headcount)); stored "
            "coverage capped at 99.0, risk assessed on the uncapped ratio"
        ),
        "critical_vacancies_definition": (
            "max(0, opening_headcount - closing_headcount) per level, "
            "summed over resolved critical levels"
        ),
    }

    return SuccessionReport(
        levels=assessed,
        critical_vacancies_total=float(critical_vacancies_total),
        internal_fill_capacity=float(internal_fill_capacity),
        external_recruitment_required=float(external_recruitment_required),
        training_investment_estimate=float(training_estimate),
        development_timeline_periods=int(window),
        warnings=warnings,
        assumptions=assumptions,
    )


def _summary_number(value: object, name: str) -> float:
    """Float for JSON, replacing any non-finite value with the 99.0 cap."""
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number, got {value!r}.")
    try:
        numeric = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number, got {value!r}.") from exc
    if not math.isfinite(numeric):
        return _COVERAGE_CAP
    return numeric


def _json_ready(value: object) -> object:
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(item) for item in value]
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        numeric = float(value)
        return numeric if math.isfinite(numeric) else _COVERAGE_CAP
    return str(value)


def succession_summary(report: SuccessionReport) -> dict:
    """JSON-ready dict view of a :class:`SuccessionReport`.

    Tuples become lists and any non-finite number (in particular a
    ``coverage_ratio`` of ``inf`` on a manually built report) is
    replaced by the documented 99.0 cap, so the result always passes
    ``json.dumps(..., allow_nan=False)`` for reports built by
    :func:`assess_succession`. Each level entry also exposes the
    ``critical_vacancies`` proxy ``max(0, opening - closing)`` used in
    the coverage/external-recruitment definitions.
    """
    if report is None:
        raise ValueError("report must be a SuccessionReport, got None.")
    try:
        levels_raw = report.levels
        critical_vacancies_total = report.critical_vacancies_total
        internal_fill = report.internal_fill_capacity
        external = report.external_recruitment_required
        training = report.training_investment_estimate
        timeline = report.development_timeline_periods
        warnings_raw = report.warnings
        assumptions_raw = report.assumptions
    except AttributeError as exc:
        raise ValueError(
            "report must be a SuccessionReport with levels, "
            "critical_vacancies_total, internal_fill_capacity, "
            "external_recruitment_required, training_investment_estimate, "
            "development_timeline_periods, warnings and assumptions attributes."
        ) from exc
    if not isinstance(levels_raw, (list, tuple)):
        raise ValueError(f"report.levels must be a list, got {levels_raw!r}.")
    if not isinstance(warnings_raw, (list, tuple)):
        raise ValueError(f"report.warnings must be a list, got {warnings_raw!r}.")
    if assumptions_raw is None:
        assumptions_obj: object = {}
    elif isinstance(assumptions_raw, dict):
        assumptions_obj = assumptions_raw
    else:
        raise ValueError(f"report.assumptions must be a dict, got {assumptions_raw!r}.")

    level_entries: list[dict] = []
    for position, entry in enumerate(levels_raw):
        try:
            level = entry.level
            opening_hc = _summary_number(
                entry.opening_headcount, f"levels[{position}].opening_headcount"
            )
            closing_hc = _summary_number(
                entry.closing_headcount, f"levels[{position}].closing_headcount"
            )
            cum_ret = _summary_number(
                entry.cumulative_retirements,
                f"levels[{position}].cumulative_retirements",
            )
            exposure = _summary_number(
                entry.retirement_exposure,
                f"levels[{position}].retirement_exposure",
            )
            promo_in = _summary_number(
                entry.promotions_in_total,
                f"levels[{position}].promotions_in_total",
            )
            pipeline = _summary_number(
                entry.pipeline_capacity, f"levels[{position}].pipeline_capacity"
            )
            coverage = _summary_number(
                entry.coverage_ratio, f"levels[{position}].coverage_ratio"
            )
            risk = entry.risk
            bottleneck = entry.bottleneck
        except AttributeError as exc:
            raise ValueError(
                f"report.levels[{position}] is not a valid LevelSuccession."
            ) from exc
        if not isinstance(level, str):
            raise ValueError(f"levels[{position}].level must be a string, got {level!r}.")
        level_entries.append(
            {
                "level": level,
                "opening_headcount": opening_hc,
                "closing_headcount": closing_hc,
                "cumulative_retirements": cum_ret,
                "retirement_exposure": exposure,
                "promotions_in_total": promo_in,
                "pipeline_capacity": pipeline,
                "coverage_ratio": coverage,
                "critical_vacancies": float(max(0.0, opening_hc - closing_hc)),
                "risk": str(risk),
                "bottleneck": bool(bottleneck),
            }
        )

    if isinstance(timeline, bool) or not isinstance(timeline, numbers.Integral):
        # Tolerate integral floats on manually built reports, else fail.
        timeline_value = _summary_number(
            timeline, "report.development_timeline_periods"
        )
        if timeline_value != int(timeline_value):
            raise ValueError(
                f"report.development_timeline_periods must be an integer, got {timeline!r}."
            )
        timeline_int = int(timeline_value)
    else:
        timeline_int = int(timeline)

    return {
        "levels": level_entries,
        "critical_vacancies_total": _summary_number(
            critical_vacancies_total, "report.critical_vacancies_total"
        ),
        "internal_fill_capacity": _summary_number(
            internal_fill, "report.internal_fill_capacity"
        ),
        "external_recruitment_required": _summary_number(
            external, "report.external_recruitment_required"
        ),
        "training_investment_estimate": _summary_number(
            training, "report.training_investment_estimate"
        ),
        "development_timeline_periods": timeline_int,
        "warnings": [str(warning) for warning in warnings_raw],
        "assumptions": _json_ready(assumptions_obj),
    }
