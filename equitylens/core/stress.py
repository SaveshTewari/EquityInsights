"""Economic/financial stress laboratory layered on the existing engines.

Pure functions only: this module transforms *user-supplied* baseline
assumptions into stressed copies (via :func:`apply_stress`) and runs the
unchanged workforce/financial engines on both copies (via
:func:`run_stress_test`). No contemporary economic data are hard-coded
anywhere: every shock is an explicit :class:`StressAssumptions`
parameter with a neutral default, and :data:`STRESS_PRESETS` are
documented as HYPOTHETICAL user-defined assumptions, not observations.

Definitions (all hand-verifiable):

- ``apply_stress`` builds a stressed :class:`FinancialAssumptions` whose
  ``inflation_rate_per_period`` is
  ``base + inflation_shock + wage_escalation_shock``. Wage escalation is
  therefore modelled *only* as extra remuneration inflation (a proxy);
  ``salary_by_level`` itself is copied unchanged and
  ``project_financials`` compounds the combined rate as
  ``(1 + rate) ** period_index``. A negative resulting rate raises
  ``ValueError``. The cost multipliers are folded into unit costs:
  ``recruitment_cost_per_hire * recruitment_cost_multiplier``,
  ``replacement_cost_per_exit * replacement_cost_multiplier`` and
  ``training_cost_per_employee * (1 + training_budget_change_fraction)``.
  Onboarding cost and salaries are unchanged.
- Turnover: ``voluntary`` and ``involuntary`` rates are multiplied by
  ``turnover_multiplier`` (retirement unchanged), then the triple is
  clipped/rescaled exactly as in ``scenarios._clip_rates``: each rate is
  clipped to ``[0, 1]`` and, if the sum exceeds 1, all three are scaled
  down proportionally so the sum is exactly 1.
- ``hiring_freeze=True`` zeroes every level's recruitment count (keys
  preserved) in every period. Promotions are copied unchanged, so a
  turnover shock can make a promotion infeasible, in which case
  ``forecast_workforce`` raises ``ValueError`` as usual.
- Per period, ``vacancies = max(0, baseline_closing - stressed_closing)``
  (closing *totals*), ``shortfall_cost = vacancies *
  staffing_shortfall_cost_per_vacancy`` and
  ``stressed_total_with_shortfall = stressed_total_cost + shortfall_cost``.
  Headline totals exclude the shortfall proxy: ``stressed_total`` is the
  sum of the stressed engine period totals and per-period ``cost_delta``
  is the stressed-minus-baseline engine delta, so period deltas sum to
  ``total_delta``. The shortfall proxy is reported per period and as
  ``StressReport.shortfall_total``.
- Budget: ``budget_baseline_total = baseline_total`` and
  ``budget_stressed_total`` is the *cap* (allowed spend under the
  reduction, not actual spend): ``baseline_total *
  (1 - budget_reduction_fraction)``, cumulative over all periods.
  ``budget_excess = max(0, stressed_total - budget_stressed_total)``.
- Cost per output (cumulative, per person-period):
  ``cost_per_output_baseline = baseline_total / sum(baseline closings)``
  (baseline productivity is implicitly 1.0) and
  ``cost_per_output_stressed = stressed_total /
  (sum(stressed closings) * productivity_index)``. A zero denominator
  yields 0.0. ``productivity_index`` affects only this metric, never
  the forecast or financials.
- ``delta_percent = 100 * total_delta / baseline_total``; if
  ``baseline_total`` is 0 it is 0.0 when the delta is also 0 and
  ``inf`` otherwise.

Validation: cost/productivity multipliers must be finite and > 0,
``turnover_multiplier`` must be finite and >= 0 (0 legitimately zeroes
voluntary/involuntary turnover), ``budget_reduction_fraction`` must lie
in ``[0, 0.95]``, ``training_budget_change_fraction`` in ``[-0.9, 2.0]``,
the shortfall cost must be finite and >= 0, ``hiring_freeze`` must be a
``bool`` and the shocks must be finite. ``apply_stress`` /
``run_stress_test`` re-validate the stress object, so post-construction
mutation to an invalid value still raises ``ValueError``.
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass, field

from .financial import FinancialAssumptions, project_financials
from .workforce import PeriodAssumptions, forecast_workforce

__all__ = [
    "StressAssumptions",
    "StressPeriodResult",
    "StressReport",
    "STRESS_PRESETS",
    "apply_stress",
    "run_stress_test",
    "compare_stress_reports",
]


def _finite(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a real number, got {value!r}.")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {result!r}.")
    return result


def _normalize_stress_fields(
    *,
    inflation_shock: object,
    wage_escalation_shock: object,
    recruitment_cost_multiplier: object,
    replacement_cost_multiplier: object,
    budget_reduction_fraction: object,
    turnover_multiplier: object,
    hiring_freeze: object,
    productivity_index: object,
    staffing_shortfall_cost_per_vacancy: object,
    training_budget_change_fraction: object,
) -> dict[str, object]:
    inflation = _finite(inflation_shock, "inflation_shock")
    wage = _finite(wage_escalation_shock, "wage_escalation_shock")

    recruitment_mult = _finite(recruitment_cost_multiplier, "recruitment_cost_multiplier")
    if recruitment_mult <= 0.0:
        raise ValueError(
            f"recruitment_cost_multiplier must be > 0, got {recruitment_mult!r}."
        )
    replacement_mult = _finite(replacement_cost_multiplier, "replacement_cost_multiplier")
    if replacement_mult <= 0.0:
        raise ValueError(
            f"replacement_cost_multiplier must be > 0, got {replacement_mult!r}."
        )

    budget_fraction = _finite(budget_reduction_fraction, "budget_reduction_fraction")
    if not 0.0 <= budget_fraction <= 0.95:
        raise ValueError(
            f"budget_reduction_fraction must be within [0, 0.95], got {budget_fraction!r}."
        )

    turnover_mult = _finite(turnover_multiplier, "turnover_multiplier")
    if turnover_mult < 0.0:
        raise ValueError(f"turnover_multiplier must not be negative, got {turnover_mult!r}.")

    if not isinstance(hiring_freeze, bool):
        raise ValueError(f"hiring_freeze must be a bool, got {hiring_freeze!r}.")

    productivity = _finite(productivity_index, "productivity_index")
    if productivity <= 0.0:
        raise ValueError(f"productivity_index must be > 0, got {productivity!r}.")

    shortfall_cost = _finite(
        staffing_shortfall_cost_per_vacancy, "staffing_shortfall_cost_per_vacancy"
    )
    if shortfall_cost < 0.0:
        raise ValueError(
            f"staffing_shortfall_cost_per_vacancy must not be negative, got {shortfall_cost!r}."
        )

    training_change = _finite(
        training_budget_change_fraction, "training_budget_change_fraction"
    )
    if not -0.9 <= training_change <= 2.0:
        raise ValueError(
            "training_budget_change_fraction must be within [-0.9, 2.0], "
            f"got {training_change!r}."
        )

    return {
        "inflation_shock": inflation,
        "wage_escalation_shock": wage,
        "recruitment_cost_multiplier": recruitment_mult,
        "replacement_cost_multiplier": replacement_mult,
        "budget_reduction_fraction": budget_fraction,
        "turnover_multiplier": turnover_mult,
        "hiring_freeze": hiring_freeze,
        "productivity_index": productivity,
        "staffing_shortfall_cost_per_vacancy": shortfall_cost,
        "training_budget_change_fraction": training_change,
    }


@dataclass
class StressAssumptions:
    """User-supplied shocks. Neutral defaults reproduce the baseline.

    ``inflation_shock`` / ``wage_escalation_shock`` are added to the base
    ``inflation_rate_per_period`` (wage escalation is thus a remuneration-
    inflation proxy). ``turnover_multiplier`` scales the voluntary and
    involuntary rates only. ``productivity_index`` is used only by the
    cost-per-output metric. See the module docstring for validation.
    """

    inflation_shock: float = 0.0
    wage_escalation_shock: float = 0.0
    recruitment_cost_multiplier: float = 1.0
    replacement_cost_multiplier: float = 1.0
    budget_reduction_fraction: float = 0.0
    turnover_multiplier: float = 1.0
    hiring_freeze: bool = False
    productivity_index: float = 1.0
    staffing_shortfall_cost_per_vacancy: float = 0.0
    training_budget_change_fraction: float = 0.0

    def __post_init__(self) -> None:
        values = _normalize_stress_fields(
            inflation_shock=self.inflation_shock,
            wage_escalation_shock=self.wage_escalation_shock,
            recruitment_cost_multiplier=self.recruitment_cost_multiplier,
            replacement_cost_multiplier=self.replacement_cost_multiplier,
            budget_reduction_fraction=self.budget_reduction_fraction,
            turnover_multiplier=self.turnover_multiplier,
            hiring_freeze=self.hiring_freeze,
            productivity_index=self.productivity_index,
            staffing_shortfall_cost_per_vacancy=self.staffing_shortfall_cost_per_vacancy,
            training_budget_change_fraction=self.training_budget_change_fraction,
        )
        for name, value in values.items():
            setattr(self, name, value)


def _validate_stress(stress: object) -> StressAssumptions:
    """Return a validated copy of ``stress``, or raise ``ValueError``."""
    if stress is None:
        raise ValueError("stress must be a StressAssumptions, got None.")
    try:
        values = _normalize_stress_fields(
            inflation_shock=stress.inflation_shock,  # type: ignore[attr-defined]
            wage_escalation_shock=stress.wage_escalation_shock,  # type: ignore[attr-defined]
            recruitment_cost_multiplier=stress.recruitment_cost_multiplier,  # type: ignore[attr-defined]
            replacement_cost_multiplier=stress.replacement_cost_multiplier,  # type: ignore[attr-defined]
            budget_reduction_fraction=stress.budget_reduction_fraction,  # type: ignore[attr-defined]
            turnover_multiplier=stress.turnover_multiplier,  # type: ignore[attr-defined]
            hiring_freeze=stress.hiring_freeze,  # type: ignore[attr-defined]
            productivity_index=stress.productivity_index,  # type: ignore[attr-defined]
            staffing_shortfall_cost_per_vacancy=stress.staffing_shortfall_cost_per_vacancy,  # type: ignore[attr-defined]
            training_budget_change_fraction=stress.training_budget_change_fraction,  # type: ignore[attr-defined]
        )
    except AttributeError as exc:
        raise ValueError(
            "stress must be a StressAssumptions with inflation_shock, "
            "wage_escalation_shock, recruitment_cost_multiplier, "
            "replacement_cost_multiplier, budget_reduction_fraction, "
            "turnover_multiplier, hiring_freeze, productivity_index, "
            "staffing_shortfall_cost_per_vacancy and "
            "training_budget_change_fraction attributes."
        ) from exc
    return StressAssumptions(**values)  # type: ignore[arg-type]


# HYPOTHETICAL user-defined assumption sets for exploration only. They are
# not observations, forecasts or statutory values; callers should treat
# them as named starting points and override fields as needed. Monetary
# shortfall costs are left at the neutral 0.0 in every preset.
STRESS_PRESETS: dict[str, StressAssumptions] = {
    "downturn": StressAssumptions(
        inflation_shock=0.02,
        wage_escalation_shock=0.01,
        replacement_cost_multiplier=1.2,
        budget_reduction_fraction=0.05,
        turnover_multiplier=1.3,
        productivity_index=0.95,
        training_budget_change_fraction=-0.10,
    ),
    "high_inflation": StressAssumptions(
        inflation_shock=0.05,
        wage_escalation_shock=0.02,
        recruitment_cost_multiplier=1.2,
        replacement_cost_multiplier=1.1,
        turnover_multiplier=1.1,
        training_budget_change_fraction=0.10,
    ),
    "wage_pressure": StressAssumptions(
        inflation_shock=0.01,
        wage_escalation_shock=0.04,
        recruitment_cost_multiplier=1.3,
        replacement_cost_multiplier=1.3,
        turnover_multiplier=1.2,
    ),
    "hiring_freeze": StressAssumptions(
        hiring_freeze=True,
        budget_reduction_fraction=0.05,
    ),
    "expansion": StressAssumptions(
        inflation_shock=0.01,
        wage_escalation_shock=0.02,
        recruitment_cost_multiplier=1.1,
        turnover_multiplier=0.9,
        productivity_index=1.05,
        training_budget_change_fraction=0.20,
    ),
    "austerity": StressAssumptions(
        inflation_shock=0.01,
        budget_reduction_fraction=0.20,
        turnover_multiplier=1.1,
        productivity_index=0.95,
        training_budget_change_fraction=-0.50,
    ),
}


@dataclass
class StressPeriodResult:
    """One period of a stress run. ``*_total_cost`` are engine totals
    (excluding the shortfall proxy); ``cost_delta`` is their difference;
    ``baseline_closing``/``stressed_closing`` are closing headcount totals;
    ``shortfall_cost`` prices ``max(0, baseline_closing - stressed_closing)``
    vacancies and ``stressed_total_with_shortfall`` adds it to the stressed
    engine total."""

    index: int = 0
    baseline_total_cost: float = 0.0
    stressed_total_cost: float = 0.0
    cost_delta: float = 0.0
    baseline_closing: float = 0.0
    stressed_closing: float = 0.0
    shortfall_cost: float = 0.0
    stressed_total_with_shortfall: float = 0.0


@dataclass
class StressReport:
    """Aggregate stress result. ``baseline_total``/``stressed_total`` are
    sums of engine period totals (shortfall proxy excluded, see
    ``shortfall_total``). ``budget_baseline_total`` equals
    ``baseline_total``; ``budget_stressed_total`` is the cumulative budget
    *cap* ``baseline_total * (1 - budget_reduction_fraction)`` and
    ``budget_excess = max(0, stressed_total - cap)``. Cost-per-output
    metrics are cumulative per person-period as defined in the module
    docstring."""

    periods: list[StressPeriodResult] = field(default_factory=list)
    baseline_total: float = 0.0
    stressed_total: float = 0.0
    total_delta: float = 0.0
    delta_percent: float = 0.0
    budget_baseline_total: float = 0.0
    budget_stressed_total: float = 0.0
    budget_excess: float = 0.0
    cost_per_output_baseline: float = 0.0
    cost_per_output_stressed: float = 0.0
    assumptions: StressAssumptions = field(default_factory=StressAssumptions)
    preset_name: str | None = None
    shortfall_total: float = 0.0


def _clip_rates(voluntary: float, involuntary: float, retirement: float) -> tuple[float, float, float]:
    """Clip each rate to [0, 1]; if the sum exceeds 1, scale proportionally.

    Mirrors the documented guard in ``scenarios``.
    """
    v = min(max(voluntary, 0.0), 1.0)
    i = min(max(involuntary, 0.0), 1.0)
    r = min(max(retirement, 0.0), 1.0)
    total = v + i + r
    if total > 1.0:
        scale = 1.0 / total
        v, i, r = v * scale, i * scale, r * scale
    return v, i, r


def _delta_percent(total_delta: float, baseline_total: float) -> float:
    if baseline_total == 0.0:
        return 0.0 if total_delta == 0.0 else math.inf
    return 100.0 * total_delta / baseline_total


def _count_dict(value: object, name: str) -> dict[str, float]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a dict mapping level names to counts, got {value!r}.")
    out: dict[str, float] = {}
    for level, count in value.items():
        if not isinstance(level, str) or level == "":
            raise ValueError(f"{name} level names must be non-empty strings, got {level!r}.")
        numeric = _finite(count, f"{name}[{level!r}]")
        if numeric < 0.0:
            raise ValueError(f"{name}[{level!r}] must not be negative, got {numeric!r}.")
        out[level] = numeric
    return out


def _promotion_dict(value: object, name: str) -> dict[tuple[str, str], float]:
    if not isinstance(value, dict):
        raise ValueError(
            f"{name} must be a dict mapping (from_level, to_level) tuples to counts, got {value!r}."
        )
    out: dict[tuple[str, str], float] = {}
    for key, amount_raw in value.items():
        if not isinstance(key, tuple) or len(key) != 2:
            raise ValueError(f"{name} keys must be (from_level, to_level) tuples, got {key!r}.")
        src, dst = key
        if not isinstance(src, str) or src == "" or not isinstance(dst, str) or dst == "":
            raise ValueError(f"{name} level names must be non-empty strings, got {key!r}.")
        if src == dst:
            raise ValueError(f"{name}: promotion from {src!r} to itself is not allowed.")
        amount = _finite(amount_raw, f"{name}[{key!r}]")
        if amount < 0.0:
            raise ValueError(f"{name}[{key!r}] must not be negative, got {amount!r}.")
        out[(src, dst)] = amount
    return out


def _transform_periods(
    base_periods: object, stress: StressAssumptions
) -> list[PeriodAssumptions]:
    if isinstance(base_periods, (str, bytes)) or not isinstance(base_periods, (list, tuple)):
        raise ValueError(f"base_periods must be a list of PeriodAssumptions, got {base_periods!r}.")
    periods: list[PeriodAssumptions] = []
    for index, period in enumerate(base_periods):
        prefix = f"base_periods[{index}]"
        if period is None:
            raise ValueError(f"{prefix} must be a PeriodAssumptions, got None.")
        try:
            voluntary_raw = period.voluntary_turnover_rate  # type: ignore[attr-defined]
            involuntary_raw = period.involuntary_turnover_rate  # type: ignore[attr-defined]
            retirement_raw = period.retirement_rate  # type: ignore[attr-defined]
            recruitment_raw = period.recruitment_by_level  # type: ignore[attr-defined]
            promotions_raw = period.promotions  # type: ignore[attr-defined]
        except AttributeError as exc:
            raise ValueError(
                f"{prefix} must be a PeriodAssumptions with voluntary_turnover_rate, "
                "involuntary_turnover_rate, retirement_rate, recruitment_by_level "
                "and promotions attributes."
            ) from exc
        voluntary_base = _finite(voluntary_raw, f"{prefix}.voluntary_turnover_rate")
        involuntary_base = _finite(involuntary_raw, f"{prefix}.involuntary_turnover_rate")
        retirement_base = _finite(retirement_raw, f"{prefix}.retirement_rate")
        recruitment = _count_dict(recruitment_raw, f"{prefix}.recruitment_by_level")
        promotions = _promotion_dict(promotions_raw, f"{prefix}.promotions")

        v, i, r = _clip_rates(
            voluntary_base * stress.turnover_multiplier,
            involuntary_base * stress.turnover_multiplier,
            retirement_base,
        )
        if stress.hiring_freeze:
            recruitment = {level: 0.0 for level in recruitment}
        periods.append(
            PeriodAssumptions(
                voluntary_turnover_rate=v,
                involuntary_turnover_rate=i,
                retirement_rate=r,
                recruitment_by_level=dict(recruitment),
                promotions=dict(promotions),
            )
        )
    return periods


def _transform_financial(
    base_financial: object, stress: StressAssumptions
) -> FinancialAssumptions:
    if base_financial is None:
        raise ValueError("base_financial must be a FinancialAssumptions, got None.")
    try:
        salary_raw = base_financial.salary_by_level  # type: ignore[attr-defined]
        recruitment_raw = base_financial.recruitment_cost_per_hire  # type: ignore[attr-defined]
        onboarding_raw = base_financial.onboarding_cost_per_hire  # type: ignore[attr-defined]
        training_raw = base_financial.training_cost_per_employee  # type: ignore[attr-defined]
        replacement_raw = base_financial.replacement_cost_per_exit  # type: ignore[attr-defined]
        inflation_raw = base_financial.inflation_rate_per_period  # type: ignore[attr-defined]
        currency = base_financial.currency  # type: ignore[attr-defined]
    except AttributeError as exc:
        raise ValueError(
            "base_financial must be a FinancialAssumptions with salary_by_level, "
            "recruitment_cost_per_hire, onboarding_cost_per_hire, "
            "training_cost_per_employee, replacement_cost_per_exit, "
            "inflation_rate_per_period and currency attributes."
        ) from exc

    if not isinstance(salary_raw, dict):
        raise ValueError(
            f"base_financial.salary_by_level must be a dict mapping level names to salaries, got {salary_raw!r}."
        )
    salaries: dict[str, float] = {}
    for level, salary in salary_raw.items():
        if not isinstance(level, str) or level == "":
            raise ValueError(
                f"base_financial.salary_by_level level names must be non-empty strings, got {level!r}."
            )
        numeric = _finite(salary, f"base_financial.salary_by_level[{level!r}]")
        if numeric < 0.0:
            raise ValueError(
                f"base_financial.salary_by_level[{level!r}] must not be negative, got {numeric!r}."
            )
        salaries[level] = numeric

    def _cost(value: object, name: str) -> float:
        numeric = _finite(value, f"base_financial.{name}")
        if numeric < 0.0:
            raise ValueError(f"base_financial.{name} must not be negative, got {numeric!r}.")
        return numeric

    recruitment_cost = _cost(recruitment_raw, "recruitment_cost_per_hire")
    onboarding_cost = _cost(onboarding_raw, "onboarding_cost_per_hire")
    training_cost = _cost(training_raw, "training_cost_per_employee")
    replacement_cost = _cost(replacement_raw, "replacement_cost_per_exit")
    base_inflation = _cost(inflation_raw, "inflation_rate_per_period")

    if not isinstance(currency, str) or currency.strip() == "":
        raise ValueError(f"base_financial.currency must be a non-empty string, got {currency!r}.")

    stressed_inflation = _finite(
        base_inflation + stress.inflation_shock + stress.wage_escalation_shock,
        "stressed inflation_rate_per_period",
    )
    if stressed_inflation < 0.0:
        raise ValueError(
            "stressed inflation_rate_per_period would be negative "
            f"({stressed_inflation!r}): base {base_inflation!r} + inflation_shock "
            f"{stress.inflation_shock!r} + wage_escalation_shock "
            f"{stress.wage_escalation_shock!r}."
        )

    return FinancialAssumptions(
        salary_by_level=dict(salaries),
        recruitment_cost_per_hire=recruitment_cost * stress.recruitment_cost_multiplier,
        onboarding_cost_per_hire=onboarding_cost,
        training_cost_per_employee=(
            training_cost * (1.0 + stress.training_budget_change_fraction)
        ),
        replacement_cost_per_exit=replacement_cost * stress.replacement_cost_multiplier,
        inflation_rate_per_period=stressed_inflation,
        currency=currency,
    )


def apply_stress(
    base_periods: list[PeriodAssumptions],
    base_financial: FinancialAssumptions,
    stress: StressAssumptions,
) -> tuple[list[PeriodAssumptions], FinancialAssumptions]:
    """Return stressed copies of the baseline assumptions.

    Inputs are never mutated: period objects, recruitment/promotion
    dicts and the salary dict are all rebuilt. Raises ``ValueError``
    for invalid stress values, malformed base assumptions, or a
    stressed inflation rate below zero.
    """
    normalized = _validate_stress(stress)
    stressed_periods = _transform_periods(base_periods, normalized)
    stressed_financial = _transform_financial(base_financial, normalized)
    return stressed_periods, stressed_financial


def run_stress_test(
    opening: dict[str, float],
    base_periods: list[PeriodAssumptions],
    base_financial: FinancialAssumptions,
    stress: StressAssumptions,
    preset_name: str | None = None,
) -> StressReport:
    """Run baseline and stressed forecasts/financials and compare them.

    ``preset_name`` may be supplied explicitly; when omitted it is
    inferred by equality against :data:`STRESS_PRESETS` (``None`` if no
    preset matches). The report's ``assumptions`` is a validated copy,
    so later mutation of the caller's object cannot alter the report.
    """
    normalized = _validate_stress(stress)
    if preset_name is not None:
        if not isinstance(preset_name, str) or preset_name.strip() == "":
            raise ValueError(f"preset_name must be a non-empty string or None, got {preset_name!r}.")

    stressed_periods, stressed_financial = apply_stress(base_periods, base_financial, normalized)

    baseline_forecast = forecast_workforce(opening, base_periods)
    stressed_forecast = forecast_workforce(opening, stressed_periods)
    baseline_financial_result = project_financials(baseline_forecast, base_financial)
    stressed_financial_result = project_financials(stressed_forecast, stressed_financial)

    period_results: list[StressPeriodResult] = []
    for position, (baseline_record, stressed_record) in enumerate(
        zip(baseline_forecast.records, stressed_forecast.records)
    ):
        baseline_total_cost = float(baseline_financial_result.periods[position].total)
        stressed_total_cost = float(stressed_financial_result.periods[position].total)
        baseline_closing = float(baseline_record.closing_total)
        stressed_closing = float(stressed_record.closing_total)
        vacancies = max(0.0, baseline_closing - stressed_closing)
        shortfall_cost = vacancies * normalized.staffing_shortfall_cost_per_vacancy
        period_results.append(
            StressPeriodResult(
                index=int(baseline_record.index),
                baseline_total_cost=baseline_total_cost,
                stressed_total_cost=stressed_total_cost,
                cost_delta=stressed_total_cost - baseline_total_cost,
                baseline_closing=baseline_closing,
                stressed_closing=stressed_closing,
                shortfall_cost=float(shortfall_cost),
                stressed_total_with_shortfall=float(stressed_total_cost + shortfall_cost),
            )
        )

    baseline_total = float(baseline_financial_result.total_cost)
    stressed_total = float(stressed_financial_result.total_cost)
    total_delta = stressed_total - baseline_total
    budget_cap = baseline_total * (1.0 - normalized.budget_reduction_fraction)

    baseline_person_periods = sum(p.baseline_closing for p in period_results)
    stressed_person_periods = sum(p.stressed_closing for p in period_results)
    cost_per_output_baseline = (
        baseline_total / baseline_person_periods if baseline_person_periods > 0.0 else 0.0
    )
    stressed_output_denominator = stressed_person_periods * normalized.productivity_index
    cost_per_output_stressed = (
        stressed_total / stressed_output_denominator
        if stressed_output_denominator > 0.0
        else 0.0
    )

    if preset_name is None:
        resolved_preset_name = next(
            (name for name, preset in STRESS_PRESETS.items() if preset == normalized),
            None,
        )
    else:
        resolved_preset_name = preset_name

    return StressReport(
        periods=period_results,
        baseline_total=baseline_total,
        stressed_total=stressed_total,
        total_delta=total_delta,
        delta_percent=_delta_percent(total_delta, baseline_total),
        budget_baseline_total=baseline_total,
        budget_stressed_total=float(budget_cap),
        budget_excess=float(max(0.0, stressed_total - budget_cap)),
        cost_per_output_baseline=float(cost_per_output_baseline),
        cost_per_output_stressed=float(cost_per_output_stressed),
        assumptions=normalized,
        preset_name=resolved_preset_name,
        shortfall_total=float(sum(p.shortfall_cost for p in period_results)),
    )


def compare_stress_reports(baseline: StressReport, stressed: StressReport) -> dict:
    """Compare a baseline report with a stressed report.

    ``total_delta = stressed.stressed_total - baseline.baseline_total``
    (in the usual paired use the baseline report is a neutral run, so
    its ``baseline_total`` is the reference cost) and ``delta_percent``
    is relative to that reference. ``worst_period_index`` is the index
    of the stressed report's period with the largest ``cost_delta``
    (first such period on ties, ``None`` when there are no periods) and
    ``shortfall_total`` sums the stressed report's per-period shortfall
    costs. Raises ``ValueError`` for non-``StressReport`` inputs or
    malformed period records.
    """
    if not isinstance(baseline, StressReport) or not isinstance(stressed, StressReport):
        raise ValueError(
            f"compare_stress_reports requires StressReport instances, got {baseline!r} and {stressed!r}."
        )
    baseline_reference = _finite(baseline.baseline_total, "baseline.baseline_total")
    stressed_total_value = _finite(stressed.stressed_total, "stressed.stressed_total")
    if not isinstance(stressed.periods, (list, tuple)):
        raise ValueError(f"stressed.periods must be a list, got {stressed.periods!r}.")

    total_delta = stressed_total_value - baseline_reference

    worst_period_index: int | None = None
    worst_delta: float | None = None
    shortfall_total = 0.0
    for position, period in enumerate(stressed.periods):
        try:
            delta = _finite(period.cost_delta, f"stressed.periods[{position}].cost_delta")  # type: ignore[attr-defined]
            shortfall = _finite(period.shortfall_cost, f"stressed.periods[{position}].shortfall_cost")  # type: ignore[attr-defined]
            period_index = int(period.index)  # type: ignore[attr-defined]
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError(f"stressed.periods[{position}] is not a valid StressPeriodResult.") from exc
        shortfall_total += shortfall
        if worst_delta is None or delta > worst_delta:
            worst_delta = delta
            worst_period_index = period_index

    return {
        "total_delta": float(total_delta),
        "delta_percent": float(_delta_percent(total_delta, baseline_reference)),
        "worst_period_index": worst_period_index,
        "shortfall_total": float(shortfall_total),
    }
