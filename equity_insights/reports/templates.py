"""Shared style / disclaimer constants for Equity Insights executive reports.

Pure-python HTML generation only: no template engine, no external assets.
Agent 11's page endpoint embeds the fragments produced by
:mod:`equity_insights.reports.builder` and relies on browser-native print-to-PDF
via the ``@media print`` rules below (scoped to ``.ei-report``).
"""

from __future__ import annotations

__all__ = [
    "EE_DISCLAIMER_FALLBACK",
    "EE_DISCLAIMER_SUPPLEMENT",
    "EVIDENCE_DISCLAIMER",
    "PRINT_CSS",
    "REPORT_CSS",
    "style_tag",
]

# Verbatim copy of ``equity_insights.app.main.EE_DISCLAIMER`` (fallback if that
# module is not already loaded; builder resolves it defensively at runtime
# to avoid a circular import with the app layer).
EE_DISCLAIMER_FALLBACK = (
    "Descriptive aggregate analysis only. This does not determine legal "
    "compliance and must not be used for individual selection, ranking, "
    "dismissal or proxy inference."
)

# Supplement rendered alongside (not instead of) the EE disclaimer above.
EE_DISCLAIMER_SUPPLEMENT = (
    "This report is not legally authoritative and requires qualified "
    "human review before any decision."
)

# Verbatim ``equity_insights.evidence.categories.DISCLAIMER``.
EVIDENCE_DISCLAIMER = (
    "Equity Insights records documented circumstances for qualified human review. "
    "It does not determine that reasonable grounds exist or that an employer "
    "is legally compliant."
)

_SCREEN_CSS = """
.ei-report { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; color: #111; line-height: 1.45; max-width: 72rem; margin: 0 auto; }
.ei-report h1 { font-size: 1.5rem; margin: 0 0 .25rem; }
.ei-report h2 { font-size: 1.15rem; margin: 1.5rem 0 .5rem; border-bottom: 1px solid #999; padding-bottom: .25rem; }
.ei-report h3 { font-size: 1rem; margin: 1rem 0 .4rem; }
.ei-report table { border-collapse: collapse; margin: .5rem 0 1rem; width: auto; }
.ei-report th, .ei-report td { border: 1px solid #888; padding: .3rem .6rem; text-align: left; vertical-align: top; }
.ei-report th { background: #eee; }
.ei-report .ei-meta, .ei-report .ei-provenance { color: #444; font-size: .9rem; }
.ei-report .ei-disclaimer, .ei-report .ei-warn { border: 1px solid #888; padding: .6rem .8rem; margin: .8rem 0; background: #fafafa; }
.ei-report .ei-toc ul { margin: .3rem 0; }
.ei-report dl { margin: .4rem 0 1rem; }
.ei-report dt { font-weight: 600; margin-top: .5rem; }
.ei-report dd { margin: 0 0 .3rem 1.2rem; }
"""

# Print rules: page-level CSS primarily lives with Agent 11's endpoint/page;
# these minimal rules scoped to .ei-report make fragments printable alone.
PRINT_CSS = """
@media print {
  .ei-report { color: #000; background: #fff; max-width: none; font-size: 11pt; }
  .ei-report a { color: #000; text-decoration: none; }
  .ei-report table { width: 100%; table-layout: fixed; overflow-wrap: anywhere; font-size: 9pt; }
  .ei-report thead { display: table-header-group; }
  .ei-report tr { break-inside: avoid; }
  .ei-report h2, .ei-report h3 { break-after: avoid; }
  .print-area pre { white-space: pre-wrap; overflow-wrap: anywhere; }
  .ei-report .ei-no-print, .ei-report nav.ei-toc { display: none; }
  nav, .app-nav, .site-nav, .no-print { display: none !important; }
}
"""

REPORT_CSS = _SCREEN_CSS + PRINT_CSS


def style_tag() -> str:
    """Inline ``<style>`` block with screen + ``@media print`` report CSS."""
    return f"<style>{REPORT_CSS.strip()}</style>"
