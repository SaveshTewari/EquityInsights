"""Synthetic demonstration / test datasets.

All data here is PUBLIC, clearly labelled synthetic data for a fictional
South African hospitality group. No real employees, properties or departments
are represented. Deterministic: ``hospitality_demo`` builds its 36-month
history with ``random.Random(42)`` and every call returns fresh dicts.
"""

from __future__ import annotations

import random

__all__ = ["OCCUPATIONAL_LEVELS", "hospitality_demo", "test_datasets"]


OCCUPATIONAL_LEVELS = [
    "Top management",
    "Senior management",
    "Professionally qualified",
    "Skilled technical",
    "Semi-skilled",
    "Unskilled",
]

# Salaries rise with seniority (entries follow OCCUPATIONAL_LEVELS order,
# i.e. ascending from Unskilled up to Top management).
_DEMO_SALARIES = {
    "Top management": 1_850_000.0,
    "Senior management": 1_150_000.0,
    "Professionally qualified": 720_000.0,
    "Skilled technical": 420_000.0,
    "Semi-skilled": 260_000.0,
    "Unskilled": 168_000.0,
}

_STANDARD_ASSUMPTIONS = {
    "voluntary_turnover_rate": 0.10,
    "involuntary_turnover_rate": 0.02,
    "retirement_rate": 0.01,
}


def hospitality_demo() -> dict:
    """Synthetic fictional SA hospitality group, ~350 opening employees.

    Keys: ``name``, ``label``, ``opening_by_level``, ``departments``
    (list of ``{name, property}``), ``properties`` (list of property names),
    ``salary_by_level`` (annual ZAR, ascending with seniority),
    ``base_recruitment_by_level``, ``history`` (36 monthly records, each
    ``{period, opening_total, closing_total, hires, exits}`` plus month
    labels, generated deterministically with ``random.Random(42)``) and
    ``assumptions``. The assumptions are per-period (annual-basis) rates;
    the monthly history applies them at one-twelfth per month.
    """
    opening_by_level = {
        "Top management": 6.0,
        "Senior management": 22.0,
        "Professionally qualified": 58.0,
        "Skilled technical": 124.0,
        "Semi-skilled": 96.0,
        "Unskilled": 46.0,
    }  # total = 352

    properties = [
        "Cape Town Seaside Hotel",
        "Durban Beachfront Resort",
        "Johannesburg Business Hotel",
        "Kruger Safari Lodge",
        "Group Head Office",
    ]

    departments = [
        {"name": "Front Office", "property": "Cape Town Seaside Hotel"},
        {"name": "Housekeeping", "property": "Cape Town Seaside Hotel"},
        {"name": "Restaurant & Bar", "property": "Durban Beachfront Resort"},
        {"name": "Kitchen", "property": "Durban Beachfront Resort"},
        {"name": "Guest Experience", "property": "Johannesburg Business Hotel"},
        {"name": "Game Lodge Operations", "property": "Kruger Safari Lodge"},
        {"name": "Maintenance & Engineering", "property": "Kruger Safari Lodge"},
        {"name": "Human Resources", "property": "Group Head Office"},
        {"name": "Finance", "property": "Group Head Office"},
        {"name": "Sales & Marketing", "property": "Group Head Office"},
    ]

    base_recruitment_by_level = {
        "Top management": 0.0,
        "Senior management": 2.0,
        "Professionally qualified": 7.0,
        "Skilled technical": 13.0,
        "Semi-skilled": 9.0,
        "Unskilled": 5.0,
    }

    assumptions = dict(_STANDARD_ASSUMPTIONS)

    # 36 monthly records, deterministic via random.Random(42). Monthly exit
    # pressure is the (annual-basis) total exit rate / 12 with jitter;
    # hires roughly replace exits with jitter and a slight growth drift.
    rng = random.Random(42)
    monthly_exit_rate = (
        assumptions["voluntary_turnover_rate"]
        + assumptions["involuntary_turnover_rate"]
        + assumptions["retirement_rate"]
    ) / 12.0
    history = []
    opening_total = int(sum(opening_by_level.values()))
    for period in range(36):
        jitter = rng.uniform(0.8, 1.2)
        exits = int(round(opening_total * monthly_exit_rate * jitter))
        exits = max(0, min(exits, opening_total))
        hires = int(round(exits * rng.uniform(0.85, 1.2)))
        closing_total = opening_total - exits + hires
        history.append(
            {
                "period": period,
                "month": period + 1,
                "period_label": f"Month {period + 1}",
                "opening_total": float(opening_total),
                "closing_total": float(closing_total),
                "hires": float(hires),
                "exits": float(exits),
            }
        )
        opening_total = closing_total

    demo = {
        "name": "Ubuntu Coast Hospitality Group (fictional)",
        "label": "Synthetic demonstration data — fictional organisation, not real employees",
        "opening_by_level": dict(opening_by_level),
        "departments": [dict(department) for department in departments],
        "properties": list(properties),
        "salary_by_level": dict(_DEMO_SALARIES),
        "base_recruitment_by_level": dict(base_recruitment_by_level),
        "history": history,
        "assumptions": assumptions,
    }
    total = sum(demo["opening_by_level"].values())
    assert 330 <= total <= 370, f"hospitality_demo opening total {total} outside 330..370"
    return demo


def _dataset(label: str, opening_by_level: dict, base_recruitment_by_level: dict, assumptions: dict) -> dict:
    return {
        "label": label,
        "opening_by_level": dict(opening_by_level),
        "salary_by_level": dict(_DEMO_SALARIES),
        "base_recruitment_by_level": dict(base_recruitment_by_level),
        "assumptions": dict(assumptions),
    }


def test_datasets() -> dict[str, dict]:
    """Small deterministic datasets for tests/demos.

    Keys: ``"small"`` (~25 employees), ``"large"`` (~2,500),
    ``"zero_growth"`` (recruitment exactly offsets expected exits at every
    level, so headcount is unchanged), ``"high_turnover"``,
    ``"contraction"`` and ``"constrained_promotions"`` (only a capped,
    small promotion flow is supplied). Every dataset has ``label``,
    ``opening_by_level``, ``salary_by_level``, ``base_recruitment_by_level``
    and ``assumptions`` (the three exit rates plus a ``promotions`` dict).
    """
    small_opening = {
        "Top management": 1.0,
        "Senior management": 2.0,
        "Professionally qualified": 4.0,
        "Skilled technical": 8.0,
        "Semi-skilled": 6.0,
        "Unskilled": 4.0,
    }  # total = 25

    large_opening = {
        "Top management": 25.0,
        "Senior management": 120.0,
        "Professionally qualified": 450.0,
        "Skilled technical": 900.0,
        "Semi-skilled": 650.0,
        "Unskilled": 355.0,
    }  # total = 2500

    zero_opening = {
        "Top management": 4.0,
        "Senior management": 14.0,
        "Professionally qualified": 40.0,
        "Skilled technical": 80.0,
        "Semi-skilled": 62.0,
        "Unskilled": 40.0,
    }  # total = 240
    zero_rates = {
        "voluntary_turnover_rate": 0.05,
        "involuntary_turnover_rate": 0.01,
        "retirement_rate": 0.005,
    }
    zero_total_rate = sum(zero_rates.values())
    zero_recruitment = {level: count * zero_total_rate for level, count in zero_opening.items()}

    high_opening = {
        "Top management": 3.0,
        "Senior management": 12.0,
        "Professionally qualified": 45.0,
        "Skilled technical": 150.0,
        "Semi-skilled": 120.0,
        "Unskilled": 70.0,
    }  # total = 400

    contraction_opening = {
        "Top management": 5.0,
        "Senior management": 25.0,
        "Professionally qualified": 80.0,
        "Skilled technical": 180.0,
        "Semi-skilled": 130.0,
        "Unskilled": 80.0,
    }  # total = 500

    constrained_opening = {
        "Top management": 2.0,
        "Senior management": 8.0,
        "Professionally qualified": 30.0,
        "Skilled technical": 60.0,
        "Semi-skilled": 50.0,
        "Unskilled": 30.0,
    }  # total = 180

    return {
        "small": _dataset(
            "Small synthetic organisation (~25 employees)",
            small_opening,
            {
                "Top management": 0.0,
                "Senior management": 0.0,
                "Professionally qualified": 1.0,
                "Skilled technical": 2.0,
                "Semi-skilled": 1.0,
                "Unskilled": 1.0,
            },
            {**_STANDARD_ASSUMPTIONS, "promotions": {}},
        ),
        "large": _dataset(
            "Large synthetic organisation (~2,500 employees)",
            large_opening,
            {
                "Top management": 1.0,
                "Senior management": 8.0,
                "Professionally qualified": 35.0,
                "Skilled technical": 70.0,
                "Semi-skilled": 55.0,
                "Unskilled": 40.0,
            },
            {**_STANDARD_ASSUMPTIONS, "promotions": {}},
        ),
        "zero_growth": _dataset(
            "Zero-growth synthetic organisation (recruitment offsets expected exits)",
            zero_opening,
            zero_recruitment,
            {**zero_rates, "promotions": {}},
        ),
        "high_turnover": _dataset(
            "High-turnover synthetic organisation",
            high_opening,
            {
                "Top management": 0.0,
                "Senior management": 1.0,
                "Professionally qualified": 6.0,
                "Skilled technical": 20.0,
                "Semi-skilled": 16.0,
                "Unskilled": 10.0,
            },
            {
                "voluntary_turnover_rate": 0.35,
                "involuntary_turnover_rate": 0.05,
                "retirement_rate": 0.02,
                "promotions": {},
            },
        ),
        "contraction": _dataset(
            "Contracting synthetic organisation",
            contraction_opening,
            {
                "Top management": 0.0,
                "Senior management": 0.0,
                "Professionally qualified": 2.0,
                "Skilled technical": 5.0,
                "Semi-skilled": 3.0,
                "Unskilled": 2.0,
            },
            {
                "voluntary_turnover_rate": 0.08,
                "involuntary_turnover_rate": 0.08,
                "retirement_rate": 0.02,
                "promotions": {},
            },
        ),
        "constrained_promotions": _dataset(
            "Synthetic organisation with constrained promotions",
            constrained_opening,
            {
                "Top management": 0.0,
                "Senior management": 1.0,
                "Professionally qualified": 3.0,
                "Skilled technical": 6.0,
                "Semi-skilled": 5.0,
                "Unskilled": 3.0,
            },
            {
                "voluntary_turnover_rate": 0.08,
                "involuntary_turnover_rate": 0.01,
                "retirement_rate": 0.01,
                # Deliberately tiny: only a handful of promotions per period.
                "promotions": {
                    ("Semi-skilled", "Skilled technical"): 2.0,
                    ("Skilled technical", "Professionally qualified"): 1.0,
                },
                "max_promotions_per_period": 3.0,
            },
        ),
    }
