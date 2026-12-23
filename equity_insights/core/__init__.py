"""Equity Insights core engine: workforce, financial, feasibility and scenarios."""

from .feasibility import FeasibilityConstraints, FeasibilityReport, assess_feasibility
from .financial import FinancialAssumptions, FinancialPeriodRecord, FinancialResult, project_financials
from .scenarios import SCENARIO_NAMES, build_scenario
from .workforce import (
    ForecastResult,
    PeriodAssumptions,
    PeriodRecord,
    forecast_workforce,
    reconcile,
    representation_shares,
)

__all__ = [
    "FeasibilityConstraints",
    "FeasibilityReport",
    "assess_feasibility",
    "FinancialAssumptions",
    "FinancialPeriodRecord",
    "FinancialResult",
    "project_financials",
    "SCENARIO_NAMES",
    "build_scenario",
    "ForecastResult",
    "PeriodAssumptions",
    "PeriodRecord",
    "forecast_workforce",
    "reconcile",
    "representation_shares",
]
