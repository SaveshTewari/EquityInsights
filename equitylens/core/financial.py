"""Financial projection engine.

Projects annualised costs from a workforce forecast:

- remuneration(period i) =
  ``sum_level closing_by_level[level] * salary_by_level.get(level, 0)
  * (1 + inflation_rate_per_period) ** i``
  Salaries are annual ZAR amounts per employee at period-0 prices. A level
  missing from ``salary_by_level`` is treated as a zero salary (documented
  behaviour: missing levels contribute nothing to remuneration, they do
  not raise).
- recruitment_cost = total hires in the period * recruitment_cost_per_hire
  (not inflated).
- onboarding_cost = total hires * onboarding_cost_per_hire (not inflated).
- training_cost = closing_total * training_cost_per_employee (not inflated).
- replacement_cost = total exits * replacement_cost_per_exit (not inflated).

Only remuneration is inflation-adjusted, and only in periods after period 0.
Validation raises ``ValueError`` for negative or non-finite costs, salaries
or inflation, and for a malformed forecast result.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .workforce import ForecastResult

__all__ = [
    "FinancialAssumptions",
    "FinancialPeriodRecord",
    "FinancialResult",
    "project_financials",
]


def _check_nonnegative(value: object, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number, got {value!r}.")
    import numbers

    if not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a number, got {value!r}.")
    result = float(value)  # type: ignore[arg-type]
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {result!r}.")
    if result < 0.0:
        raise ValueError(f"{name} must not be negative, got {result!r}.")
    return result


def _sum_level_counts(value: object, name: str) -> float:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a dict mapping level names to counts, got {value!r}.")
    total = 0.0
    for level, count in value.items():
        if not isinstance(level, str) or level == "":
            raise ValueError(f"{name} level names must be non-empty strings, got {level!r}.")
        total += _check_nonnegative(count, f"{name}[{level!r}]")
    return total


@dataclass
class FinancialAssumptions:
    """Cost assumptions. ``salary_by_level`` is annual pay per employee at
    period-0 prices; levels missing from it are costed at 0."""

    salary_by_level: dict[str, float]
    recruitment_cost_per_hire: float = 0.0
    onboarding_cost_per_hire: float = 0.0
    training_cost_per_employee: float = 0.0
    replacement_cost_per_exit: float = 0.0
    inflation_rate_per_period: float = 0.0
    currency: str = "ZAR"


@dataclass
class FinancialPeriodRecord:
    """Cost breakdown for one forecast period."""

    index: int
    remuneration: float
    recruitment_cost: float
    onboarding_cost: float
    training_cost: float
    replacement_cost: float
    total: float


@dataclass
class FinancialResult:
    """Financial projection: per-period records plus a grand total."""

    currency: str
    periods: list[FinancialPeriodRecord] = field(default_factory=list)

    @property
    def total_cost(self) -> float:
        return float(sum(record.total for record in self.periods))


def project_financials(result: ForecastResult, a: FinancialAssumptions) -> FinancialResult:
    """Project costs for ``result`` under assumptions ``a``.

    Raises ``ValueError`` for negative/non-finite assumptions or a
    malformed result. Levels absent from ``salary_by_level`` contribute
    zero remuneration.
    """
    if a is None:
        raise ValueError("financial assumptions must be a FinancialAssumptions, got None.")
    try:
        salary_raw = a.salary_by_level
        recruitment_cost = _check_nonnegative(a.recruitment_cost_per_hire, "recruitment_cost_per_hire")
        onboarding_cost = _check_nonnegative(a.onboarding_cost_per_hire, "onboarding_cost_per_hire")
        training_cost = _check_nonnegative(a.training_cost_per_employee, "training_cost_per_employee")
        replacement_cost = _check_nonnegative(a.replacement_cost_per_exit, "replacement_cost_per_exit")
        inflation = _check_nonnegative(a.inflation_rate_per_period, "inflation_rate_per_period")
        currency = a.currency
    except AttributeError as exc:
        raise ValueError(
            "assumptions must be a FinancialAssumptions with salary_by_level, "
            "recruitment_cost_per_hire, onboarding_cost_per_hire, "
            "training_cost_per_employee, replacement_cost_per_exit, "
            "inflation_rate_per_period and currency attributes."
        ) from exc

    if not isinstance(salary_raw, dict):
        raise ValueError(f"salary_by_level must be a dict mapping level names to annual salaries, got {salary_raw!r}.")
    salaries: dict[str, float] = {}
    for level, salary in salary_raw.items():
        if not isinstance(level, str) or level == "":
            raise ValueError(f"salary_by_level level names must be non-empty strings, got {level!r}.")
        salaries[level] = _check_nonnegative(salary, f"salary_by_level[{level!r}]")

    if not isinstance(currency, str) or currency.strip() == "":
        raise ValueError(f"currency must be a non-empty string, got {currency!r}.")

    if result is None:
        raise ValueError("result must be a ForecastResult, got None.")
    try:
        records = result.records
    except AttributeError as exc:
        raise ValueError("result must be a ForecastResult with a records list.") from exc
    if not isinstance(records, (list, tuple)):
        raise ValueError(f"result.records must be a list, got {records!r}.")

    periods: list[FinancialPeriodRecord] = []
    running_total = 0.0
    for position, record in enumerate(records):
        try:
            index = record.index  # type: ignore[attr-defined]
            closing_by_level = record.closing_by_level  # type: ignore[attr-defined]
            hires_by_level = record.hires_by_level  # type: ignore[attr-defined]
            exits_by_level = record.total_exits_by_level  # type: ignore[attr-defined]
            closing_total_raw = record.closing_total  # type: ignore[attr-defined]
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError(f"result.records[{position}] is not a valid PeriodRecord.") from exc
        if type(index) is not int or index < 0:
            raise ValueError(f"result.records[{position}].index must be a non-negative integer, got {index!r}.")

        # Validate the closing breakdown itself, then sum it. closing_total
        # is validated too but the breakdown sum is authoritative for pay.
        closing_sum = _sum_level_counts(closing_by_level, f"records[{position}].closing_by_level")
        closing_total = _check_nonnegative(closing_total_raw, f"records[{position}].closing_total")
        if not math.isclose(closing_sum, closing_total, rel_tol=1e-9, abs_tol=1e-9):
            raise ValueError(f"records[{position}].closing_total does not match closing_by_level.")
        hires_total = _sum_level_counts(hires_by_level, f"records[{position}].hires_by_level")
        exits_total = _sum_level_counts(exits_by_level, f"records[{position}].total_exits_by_level")

        base_pay = sum(
            float(count) * salaries.get(level, 0.0)  # missing salary level = 0 (documented)
            for level, count in closing_by_level.items()
        )
        remuneration = base_pay * ((1.0 + inflation) ** index)
        rec_cost = hires_total * recruitment_cost
        onb_cost = hires_total * onboarding_cost
        train_cost = closing_total * training_cost
        repl_cost = exits_total * replacement_cost
        total = remuneration + rec_cost + onb_cost + train_cost + repl_cost

        running_total = _check_nonnegative(running_total + total, f"cumulative cost at period {index}")
        periods.append(
            FinancialPeriodRecord(
                index=index,
                remuneration=float(remuneration),
                recruitment_cost=float(rec_cost),
                onboarding_cost=float(onb_cost),
                training_cost=float(train_cost),
                replacement_cost=float(repl_cost),
                total=float(total),
            )
        )

    return FinancialResult(currency=currency, periods=periods)
