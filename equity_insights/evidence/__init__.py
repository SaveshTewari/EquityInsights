"""Employment-equity evidence intelligence (v0.2.0).

Records documented circumstances for qualified human review in the
reasonable-grounds context of Gazette 52514 cl. 3.3 / Reg 9.  Equity Insights
does not determine that reasonable grounds exist or that an employer is
legally compliant.
"""

from .categories import (
    DISCLAIMER,
    REASONABLE_GROUND_CATEGORIES,
    SOURCE_REF_REASONABLE_GROUNDS,
    STATUSES,
)
from .store import EvidenceItem, EvidenceStore

__all__ = [
    "DISCLAIMER",
    "REASONABLE_GROUND_CATEGORIES",
    "SOURCE_REF_REASONABLE_GROUNDS",
    "STATUSES",
    "EvidenceItem",
    "EvidenceStore",
]
