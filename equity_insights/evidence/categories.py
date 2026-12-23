"""Reasonable-grounds evidence categories for qualified human review.

Grounding (see ``REGULATORY_SOURCES.md``):

* Gazette 52514 (GoN 6124), Determination of sectoral numerical targets:
  cl. 3.1 states the targets exclude white males with no disabilities and
  foreign nationals (so they are not intended to add up to 100%); cl. 3.3
  states a designated employer will not incur penalties or disadvantage if,
  in the assessment of compliance, it shows there are reasonable grounds
  for not complying with the EE targets.
* Employment Equity Regulations, 2025 (Gazette 52515), reg. 9(14) reflects
  the same reasonable-grounds context (read with Act ss. 42(4), 53(6)(b)).

The nine keys below are a *recording taxonomy* for organising documented
circumstances to put before a qualified human reviewer in that context.
They are not a statutory checklist and recording an item under a category
does not establish that reasonable grounds exist.
"""

from __future__ import annotations

# Exact source citation carried by every category (and available for items).
SOURCE_REF_REASONABLE_GROUNDS = (
    "Gazette 52514 (GoN 6124) cl.3.3 reasonable-grounds context; "
    "human legal assessment required"
)

DISCLAIMER = (
    "Equity Insights records documented circumstances for qualified human review. "
    "It does not determine that reasonable grounds exist or that an employer "
    "is legally compliant."
)

STATUSES = ["draft", "in_review", "accepted_by_management", "rejected", "expired"]

REASONABLE_GROUND_CATEGORIES: dict[str, dict[str, str]] = {
    "recruitment_constraints": {
        "label": "Recruitment constraints",
        "description": (
            "Documented constraints on recruiting suitably qualified people "
            "from designated groups, recorded for qualified human review."
        ),
        "source_ref": SOURCE_REF_REASONABLE_GROUNDS,
    },
    "promotion_limitations": {
        "label": "Promotion limitations",
        "description": (
            "Documented limitations on promotion opportunities or internal "
            "progression pathways, recorded for qualified human review."
        ),
        "source_ref": SOURCE_REF_REASONABLE_GROUNDS,
    },
    "economic_conditions": {
        "label": "Economic conditions",
        "description": (
            "Documented economic conditions affecting the business, such as "
            "contraction or restructuring, recorded for qualified human review."
        ),
        "source_ref": SOURCE_REF_REASONABLE_GROUNDS,
    },
    "insufficient_workforce_movement": {
        "label": "Insufficient workforce movement",
        "description": (
            "Documented low turnover or workforce movement limiting how far "
            "the workforce profile can change, recorded for qualified human "
            "review."
        ),
        "source_ref": SOURCE_REF_REASONABLE_GROUNDS,
    },
    "training_capacity": {
        "label": "Training capacity",
        "description": (
            "Documented training or development pipeline capacity and "
            "timeframes, recorded for qualified human review."
        ),
        "source_ref": SOURCE_REF_REASONABLE_GROUNDS,
    },
    "retirement_wave": {
        "label": "Retirement wave",
        "description": (
            "Documented impending retirements affecting the workforce "
            "profile, recorded for qualified human review."
        ),
        "source_ref": SOURCE_REF_REASONABLE_GROUNDS,
    },
    "operational_requirements": {
        "label": "Operational requirements",
        "description": (
            "Documented operational requirements affecting roles or "
            "appointments, recorded for qualified human review."
        ),
        "source_ref": SOURCE_REF_REASONABLE_GROUNDS,
    },
    "skills_shortage": {
        "label": "Skills shortage",
        "description": (
            "Documented shortage of suitably qualified skills or relevant "
            "experience in the applicable labour market, recorded for "
            "qualified human review."
        ),
        "source_ref": SOURCE_REF_REASONABLE_GROUNDS,
    },
    "other_documented": {
        "label": "Other documented circumstances",
        "description": (
            "Other documented circumstances, described specifically in the "
            "item description, recorded for qualified human review."
        ),
        "source_ref": SOURCE_REF_REASONABLE_GROUNDS,
    },
}

__all__ = [
    "DISCLAIMER",
    "REASONABLE_GROUND_CATEGORIES",
    "SOURCE_REF_REASONABLE_GROUNDS",
    "STATUSES",
]
