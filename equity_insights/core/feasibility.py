"""Feasibility assessment for a workforce forecast.

A plan is assessed against up to six constraint dimensions (see
``FeasibilityConstraints``). Training demand is defined, as a documented
proxy, as the total number of promotions *into* levels in that period
(sum of ``promotion_in_by_level``): a promotion normally requires
training/induction effort, so promotions-in are used as the training load.

Status logic:
- No constraints supplied at all -> ``"insufficient_information"``.
- Any failed check -> ``"infeasible"``; failed checks are named in
  ``binding_constraints``.
- All supplied checks pass but at least one of the six dimensions is
  ``None`` -> ``"conditionally_feasible"``.
- All six supplied and passing -> ``"feasible"``.
- If ``max_budget_per_period`` is set but no financial result is supplied,
  that check is recorded as ``"insufficient_information"`` and the overall
  status is at best ``"conditionally_feasible"`` (a failure elsewhere
  still yields ``"infeasible"``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .financial import FinancialResult
from .workforce import ForecastResult

__all__ = [
    "FeasibilityConstraints",
    "FeasibilityReport",
    "assess_feasibility",
]

# Fixed dimension order used for checks and binding_constraints.
_DIMENSIONS = (
    "max_recruitment_per_period",
    "max_promotions_per_period",
    "max_budget_per_period",
    "min_total_headcount",
    "max_total_headcount",
    "training_capacity_per_period",
)


@dataclass
class FeasibilityConstraints:
    """Optional limits; ``None`` means that dimension was not supplied."""

    max_recruitment_per_period: float | None = None
    max_promotions_per_period: float | None = None
    max_budget_per_period: float | None = None
    min_total_headcount: float | None = None
    max_total_headcount: float | None = None
    training_capacity_per_period: float | None = None


@dataclass
class FeasibilityReport:
    status: str  # "feasible" | "conditionally_feasible" | "infeasible" | "insufficient_information"
    binding_constraints: list[str] = field(default_factory=list)
    explanations: list[str] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)


def _check_limit(value: object, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number or None, got {value!r}.")
    import numbers

    if not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a number or None, got {value!r}.")
    result = float(value)  # type: ignore[arg-type]
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {result!r}.")
    if result < 0.0:
        raise ValueError(f"{name} must not be negative, got {result!r}.")
    return result


def _within(observed: float, limit: float) -> bool:
    return abs(observed - limit) <= 1e-9 * max(1.0, abs(observed), abs(limit))


def _dict_sum(value: object, name: str) -> float:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a dict, got {value!r}.")
    total = 0.0
    for level, count in value.items():
        if isinstance(count, bool):
            raise ValueError(f"{name}[{level!r}] must be a number, got {count!r}.")
        try:
            numeric = float(count)  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name}[{level!r}] must be a number, got {count!r}.") from exc
        if not math.isfinite(numeric) or numeric < 0.0:
            raise ValueError(f"{name}[{level!r}] must be a finite non-negative number, got {count!r}.")
        total += numeric
    return total


def assess_feasibility(
    result: ForecastResult,
    constraints: FeasibilityConstraints,
    financial_result: FinancialResult | None = None,
) -> FeasibilityReport:
    """Assess ``result`` against ``constraints`` (pure function).

    ``financial_result`` is required only for the budget check; without it
    a set ``max_budget_per_period`` yields an insufficient-information
    check rather than a pass/fail. Raises ``ValueError`` for negative or
    non-finite limits or a malformed result. (If ``min_total_headcount``
    exceeds ``max_total_headcount`` the headcount checks simply cannot
    both pass, yielding ``"infeasible"``.)
    """
    if result is None:
        raise ValueError("result must be a ForecastResult, got None.")
    if constraints is None:
        raise ValueError("constraints must be a FeasibilityConstraints, got None.")
    try:
        records = result.records
    except AttributeError as exc:
        raise ValueError("result must be a ForecastResult with a records list.") from exc
    if not isinstance(records, (list, tuple)):
        raise ValueError(f"result.records must be a list, got {records!r}.")

    limits: dict[str, float | None] = {}
    for dimension in _DIMENSIONS:
        try:
            raw = getattr(constraints, dimension)
        except AttributeError as exc:
            raise ValueError(f"constraints must be a FeasibilityConstraints (missing {dimension!r}).") from exc
        limits[dimension] = None if raw is None else _check_limit(raw, dimension)

    if all(limit is None for limit in limits.values()):
        return FeasibilityReport(
            status="insufficient_information",
            binding_constraints=[],
            explanations=[
                "No feasibility constraints were supplied, so feasibility cannot be assessed."
            ],
            checks=[],
        )

    # Observed values per period.
    hires_per_period: list[float] = []
    promotions_per_period: list[float] = []
    closing_totals: list[float] = []
    for position, record in enumerate(records):
        try:
            hires_per_period.append(_dict_sum(record.hires_by_level, f"records[{position}].hires_by_level"))
            promotions_per_period.append(
                _dict_sum(record.promotion_in_by_level, f"records[{position}].promotion_in_by_level")
            )
            closing = float(record.closing_total)
        except AttributeError as exc:
            raise ValueError(f"result.records[{position}] is not a valid PeriodRecord.") from exc
        if not math.isfinite(closing) or closing < 0.0:
            raise ValueError(f"records[{position}].closing_total must be finite and non-negative, got {closing!r}.")
        closing_totals.append(closing)

    if not closing_totals:
        # No periods: fall back to the result's closing total if available.
        try:
            fallback = float(result.closing_total)
        except (AttributeError, TypeError, ValueError):
            fallback = 0.0
        if math.isfinite(fallback) and fallback >= 0.0:
            closing_totals = [fallback]

    budget_totals: list[float] | None = None
    if financial_result is not None:
        try:
            financial_periods = financial_result.periods
        except AttributeError as exc:
            raise ValueError("financial_result must be a FinancialResult with a periods list.") from exc
        if not isinstance(financial_periods, (list, tuple)):
            raise ValueError(f"financial_result.periods must be a list, got {financial_periods!r}.")
        budget_totals = []
        for position, fin_record in enumerate(financial_periods):
            try:
                total = float(fin_record.total)
            except (AttributeError, TypeError, ValueError) as exc:
                raise ValueError(f"financial_result.periods[{position}] is not a valid FinancialPeriodRecord.") from exc
            if not math.isfinite(total) or total < 0.0:
                raise ValueError(f"financial_result.periods[{position}].total must be finite and non-negative, got {total!r}.")
            budget_totals.append(total)

    def _max_or_zero(values: list[float]) -> float:
        return max(values) if values else 0.0

    observed_by_dimension: dict[str, float | None] = {
        "max_recruitment_per_period": _max_or_zero(hires_per_period),
        "max_promotions_per_period": _max_or_zero(promotions_per_period),
        "max_budget_per_period": (_max_or_zero(budget_totals) if budget_totals is not None else None),
        "min_total_headcount": (min(closing_totals) if closing_totals else 0.0),
        "max_total_headcount": _max_or_zero(closing_totals),
        # Training demand proxy: total promotions_in per period.
        "training_capacity_per_period": _max_or_zero(promotions_per_period),
    }
    detail_by_dimension = {
        "max_recruitment_per_period": "maximum total hires in any period",
        "max_promotions_per_period": "maximum total promotions_in in any period",
        "max_budget_per_period": "maximum total cost in any period",
        "min_total_headcount": "minimum closing total headcount over all periods",
        "max_total_headcount": "maximum closing total headcount over all periods",
        "training_capacity_per_period": "maximum training demand (total promotions_in, as a documented proxy) in any period",
    }

    checks: list[dict] = []
    explanations: list[str] = []
    binding: list[str] = []
    any_failed = False
    any_insufficient = False

    for dimension in _DIMENSIONS:
        limit = limits[dimension]
        if limit is None:
            continue
        observed = observed_by_dimension[dimension]

        if dimension == "max_budget_per_period" and observed is None:
            status = "insufficient_information"
            passed: bool | None = None
            any_insufficient = True
            detail = (
                "max_budget_per_period was supplied but no financial result was provided, "
                "so the budget check cannot be assessed."
            )
        elif dimension == "min_total_headcount":
            assert observed is not None
            passed = observed >= limit or _within(observed, limit)
            status = "pass" if passed else "fail"
            detail = (
                f"minimum closing headcount {observed!r} is {'at or above' if passed else 'below'} "
                f"the required minimum {limit!r}."
            )
        else:
            assert observed is not None
            passed = observed <= limit or _within(observed, limit)
            status = "pass" if passed else "fail"
            detail = (
                f"{detail_by_dimension[dimension]} is {observed!r}, "
                f"{'within' if passed else 'above'} the limit {limit!r}."
            )

        if passed is False:
            any_failed = True
            binding.append(dimension)

        check: dict = {
            "name": dimension,
            "constraint": dimension,
            "dimension": dimension,
            "limit": limit,
            "threshold": limit,
            "value": observed,
            "observed": observed,
            "status": status,
            "passed": passed,
            "detail": detail,
            "explanation": detail,
        }
        if dimension == "min_total_headcount":
            check["observed_min"] = observed
        elif observed is not None:
            check["observed_max"] = observed
        checks.append(check)
        explanations.append(f"{dimension}: {detail}")

    unsupplied = [d for d in _DIMENSIONS if limits[d] is None]

    if any_failed:
        status = "infeasible"
        explanations.append(
            "Failed constraints: " + ", ".join(binding) + "."
        )
    elif any_insufficient:
        status = "conditionally_feasible"
        explanations.append(
            "All assessable supplied checks pass, but the budget check lacks a "
            "financial result, so feasibility is at best conditional."
        )
    elif unsupplied:
        status = "conditionally_feasible"
        explanations.append(
            "All supplied checks pass, but these dimensions were not supplied: "
            + ", ".join(unsupplied)
            + "."
        )
    else:
        status = "feasible"
        explanations.append("All six constraint dimensions were supplied and pass.")

    return FeasibilityReport(
        status=status,
        binding_constraints=binding,
        explanations=explanations,
        checks=checks,
    )
