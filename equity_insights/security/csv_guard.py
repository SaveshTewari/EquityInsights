"""Spreadsheet formula-injection guard for CSV exports (v0.2).

The v0.1 guard in ``equity_insights/app/main.py`` only inspected the first
character of a cell.  A cell such as ``" =2+5"``, ``"\\t@SUM(...)"`` or
``"\\x00=+1"`` therefore passed through unchanged even though
spreadsheet applications trim leading whitespace/control characters
before deciding whether a cell is a formula.

``sanitize_cell`` instead inspects the first *non-control* character:
leading characters that are whitespace, U+0000-U+0020, or U+FEFF are
skipped (and removed when the cell is dangerous).  If that character is
one of ``= + - @ | %`` the cell is prefixed with a single quote ``'``
so spreadsheets treat it as text.

Caveat (unchanged from v0.1, deliberately conservative): a plain
negative/positive number such as ``-42`` is also prefixed.  In a
spreadsheet it will then appear as text rather than a number.  That is
inconvenient but safe; refusing to distinguish numbers from formulas
avoids reintroducing a bypass via values such as ``-2+3`` (not a plain
number, but a formula in some spreadsheet parsers).
"""

from __future__ import annotations

import csv
import io
from typing import Any, Iterable

__all__ = ["sanitize_cell", "sanitize_row", "safe_csv_writer"]

_DANGEROUS_FIRST_CHARS = ("=", "+", "-", "@", "|", "%")


def _is_leading_inspection_char(ch: str) -> bool:
    return ch == "\ufeff" or ord(ch) <= 0x20 or ch.isspace()


def sanitize_cell(value: str) -> str:
    """Return *value* neutralised against spreadsheet formula injection.

    Leading whitespace/control characters (``[\\s\\u0000-\\u0020\\uFEFF]``)
    are used only for inspection.  If the first non-control character is
    one of ``= + - @ | %`` the leading controls are removed and the cell
    is prefixed with ``'``.  Non-dangerous values are returned unchanged
    (data fidelity).  ``None`` becomes ``""`` and non-string values are
    stringified first, so callers may pass numbers safely.
    """
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)

    index = 0
    length = len(text)
    while index < length and _is_leading_inspection_char(text[index]):
        index += 1

    if index < length and text[index] in _DANGEROUS_FIRST_CHARS:
        return "'" + text[index:]
    return text


def sanitize_row(row: Iterable[Any]) -> list[str]:
    """Apply :func:`sanitize_cell` to every cell in *row*."""
    if row is None:
        return []
    return [sanitize_cell(cell) for cell in row]


def safe_csv_writer(rows: Iterable[Iterable[Any]]) -> str:
    """Serialise *rows* to CSV text with every cell sanitised.

    Uses the :mod:`csv` module for quoting/escaping; sanitisation happens
    before quoting so the ``'`` prefix lives inside the cell value.
    """
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    for row in rows or []:
        writer.writerow(sanitize_row(row))
    return buffer.getvalue()
