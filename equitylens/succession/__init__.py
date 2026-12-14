"""EquityLens succession-planning package (aggregate level totals only).

Never ranks, recommends or assesses individuals; see
``equitylens.succession.planner`` for definitions and limitations.
"""

from equitylens.succession.planner import (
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
