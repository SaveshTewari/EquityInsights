"""CSV templates for Equity Insights workforce imports.

Templates are plain, comment-free CSV (header row plus example rows).
Example values are synthetic and are meant to be replaced wholesale.
Both templates round-trip through
:func:`equity_insights.dataio.importers.preview_import` without errors.
"""

from __future__ import annotations

__all__ = [
    "TEMPLATE_VERSION",
    "workforce_template_csv",
    "movements_template_csv",
]

TEMPLATE_VERSION = "1.0"

_WORKFORCE_HEADER = "occupational_level,department,headcount"

# One example row per canonical occupational level (see
# ``equity_insights.synthetic.OCCUPATIONAL_LEVELS``). Values mirror the
# synthetic demonstration organisation and sum to 352.
_WORKFORCE_EXAMPLE_ROWS = (
    "Top management,Group Head Office,6",
    "Senior management,Group Head Office,22",
    "Professionally qualified,Finance,58",
    "Skilled technical,Maintenance & Engineering,124",
    "Semi-skilled,Housekeeping,96",
    "Unskilled,Housekeeping,46",
)

_MOVEMENTS_HEADER = (
    "period,occupational_level,opening,voluntary_exits,"
    "involuntary_exits,retirements,promotions_in,promotions_out,hires"
)

# Two example rows for one period. Implied closing headcount
# (opening - exits - promotions_out + promotions_in + hires) is >= 0
# for both rows: 62 and 121 respectively.
_MOVEMENTS_EXAMPLE_ROWS = (
    "2026-01,Professionally qualified,58,3,1,0,4,2,6",
    "2026-01,Skilled technical,124,8,2,1,2,4,10",
)


def workforce_template_csv() -> str:
    """Return the workforce-snapshot CSV template as text.

    Header ``occupational_level,department,headcount`` followed by six
    synthetic example rows (one per occupational level).
    """
    return "\n".join([_WORKFORCE_HEADER, *_WORKFORCE_EXAMPLE_ROWS]) + "\n"


def movements_template_csv() -> str:
    """Return the workforce-movements CSV template as text.

    Header ``period,occupational_level,opening,voluntary_exits,
    involuntary_exits,retirements,promotions_in,promotions_out,hires``
    followed by two synthetic example rows.
    """
    return "\n".join([_MOVEMENTS_HEADER, *_MOVEMENTS_EXAMPLE_ROWS]) + "\n"
