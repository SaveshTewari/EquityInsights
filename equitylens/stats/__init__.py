"""EquityLens statistical simulation package."""

from equitylens.stats.backtesting import (
    BacktestMetrics,
    backtest,
    calibration_diagnostics,
)
from equitylens.stats.montecarlo import (
    PeriodDistribution,
    SimulationCancelled,
    SimulationConfig,
    SimulationResult,
    sensitivity_analysis,
    sensitivity_ranking,
    simulate_workforce,
)

__all__ = [
    "BacktestMetrics",
    "PeriodDistribution",
    "SimulationCancelled",
    "SimulationConfig",
    "SimulationResult",
    "backtest",
    "calibration_diagnostics",
    "sensitivity_analysis",
    "sensitivity_ranking",
    "simulate_workforce",
]
