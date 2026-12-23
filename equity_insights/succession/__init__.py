"""Equity Insights succession-planning package (aggregate level totals only).

Never ranks, recommends or assesses individuals; see
``equity_insights.succession.planner`` for definitions and limitations.
"""

from equity_insights.succession.planner import (
    LevelSuccession,
    SuccessionConfig,
    SuccessionReport,
    assess_succession,
    retirement_exposure_by_level,
    succession_summary,
)

__all__ = [
    "LevelSuccession",
    "SuccessionConfig",
    "SuccessionReport",
    "assess_succession",
    "retirement_exposure_by_level",
    "succession_summary",
]
