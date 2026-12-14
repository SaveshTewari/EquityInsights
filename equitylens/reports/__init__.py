"""Executive reporting (v0.3.0): pure-python HTML report builders.

Builders return HTML fragments (with inline ``@media print`` CSS scoped
to ``.el-report``) for Agent 11's page endpoint to embed; printing to PDF
is browser-native.  No heavy libraries, no external assets.
"""

from .builder import (
    build_report,
    ee_planning_report,
    evidence_summary_report,
    forecast_quality_report,
    methodology_appendix,
    report_header,
    scenario_comparison_report,
    stress_report,
    succession_report,
    workforce_planning_report,
)
from .templates import EE_DISCLAIMER_FALLBACK, EVIDENCE_DISCLAIMER, PRINT_CSS

__all__ = [
    "EE_DISCLAIMER_FALLBACK",
    "EVIDENCE_DISCLAIMER",
    "PRINT_CSS",
    "build_report",
    "ee_planning_report",
    "evidence_summary_report",
    "forecast_quality_report",
    "methodology_appendix",
    "report_header",
    "scenario_comparison_report",
    "stress_report",
    "succession_report",
    "workforce_planning_report",
]
