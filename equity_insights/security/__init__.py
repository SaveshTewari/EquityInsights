"""Security, privacy and disclosure helpers for Equity Insights (v0.2).

Drop-in helpers for the app layer (Agent 7 / primary integrates call
sites in ``equity_insights/app/main.py`` — see SECURITY.md "Integration
list").  This package contains no HTTP code and no statutory values.
"""

from __future__ import annotations

from .audit import audit_event, read_audit
from .csv_guard import safe_csv_writer, sanitize_cell, sanitize_row
from .disclosure import (
    MIN_GROUP_SIZE,
    DisclosureBudgetExceeded,
    QueryBudget,
    suppress_small_groups,
)
from .paths import join_within_base
from .redaction import redact_mapping, redact_text

__all__ = [
    "MIN_GROUP_SIZE",
    "DisclosureBudgetExceeded",
    "QueryBudget",
    "audit_event",
    "join_within_base",
    "read_audit",
    "redact_mapping",
    "redact_text",
    "safe_csv_writer",
    "sanitize_cell",
    "sanitize_row",
    "suppress_small_groups",
]
