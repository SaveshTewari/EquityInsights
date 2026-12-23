"""Interoperability contracts for Equity Insights datasets (pure data).

``INTEGRATION_CONTRACT`` describes the read-only JSON surface that future
sister tools (e.g. PeopleLens / TalentLens) may consume: exported dataset
payloads are aggregate-only, carry no personally identifiable
information (PII), and are versioned via ``schema_version`` so consumers
can detect breaking changes.

``map_levels`` is a small helper for callers that hold rows using their
own occupational-level labels: it rewrites level values to the canonical
``equity_insights.synthetic.OCCUPATIONAL_LEVELS`` spelling (case-insensitive),
applying an explicit source->target ``mapping`` first when supplied.
Unknown labels are kept verbatim (after stripping); reporting them is
the caller's job, e.g. by running the rows through
:func:`equity_insights.dataio.importers.preview_import`.
"""

from __future__ import annotations

from equity_insights.synthetic import OCCUPATIONAL_LEVELS

__all__ = [
    "EXPORT_SCHEMA_VERSION",
    "INTEGRATION_CONTRACT",
    "map_levels",
    "parse_column_mapping",
]

EXPORT_SCHEMA_VERSION = "1.0"

_SNAPSHOT_FIELDS = [
    {"name": "occupational_level", "type": "string", "required": True,
     "values": list(OCCUPATIONAL_LEVELS)},
    {"name": "department", "type": "string", "required": True},
    {"name": "headcount", "type": "number", "required": True, "minimum": 0},
]

_MOVEMENT_FIELDS = [
    {"name": "period", "type": "string", "required": True},
    {"name": "occupational_level", "type": "string", "required": True,
     "values": list(OCCUPATIONAL_LEVELS)},
    {"name": "opening", "type": "number", "required": True, "minimum": 0},
    {"name": "voluntary_exits", "type": "number", "required": True, "minimum": 0},
    {"name": "involuntary_exits", "type": "number", "required": True, "minimum": 0},
    {"name": "retirements", "type": "number", "required": True, "minimum": 0},
    {"name": "promotions_in", "type": "number", "required": True, "minimum": 0},
    {"name": "promotions_out", "type": "number", "required": True, "minimum": 0},
    {"name": "hires", "type": "number", "required": True, "minimum": 0},
]

INTEGRATION_CONTRACT: dict = {
    "contract": "equity-insights-integration",
    "version": "1.0",
    "access": "read-only",
    "format": "json",
    "description": (
        "Read-only JSON interoperability for Equity Insights aggregate workforce "
        "datasets, for consumption by future PeopleLens/TalentLens tools."
    ),
    "occupational_levels": list(OCCUPATIONAL_LEVELS),
    "datasets": [
        {
            "name": "workforce_snapshot",
            "kind": "workforce_snapshot",
            "schema_version": EXPORT_SCHEMA_VERSION,
            "fields": _SNAPSHOT_FIELDS,
            "payload_fields": [
                "kind", "by_level", "by_department",
                "total_headcount", "row_count",
            ],
        },
        {
            "name": "workforce_movements",
            "kind": "workforce_movements",
            "schema_version": EXPORT_SCHEMA_VERSION,
            "fields": _MOVEMENT_FIELDS,
            "payload_fields": [
                "kind", "by_level", "by_department", "total_headcount",
                "row_count", "periods", "rows",
                "opening_by_level", "closing_by_level",
            ],
        },
    ],
    "principles": ["aggregate-only", "no PII", "versioned"],
}


def _collapse(value: str) -> str:
    """Strip surrounding whitespace and collapse internal runs to one space."""
    return " ".join(str(value).strip().split())


_LEVEL_LOOKUP = {_collapse(level).casefold(): level for level in OCCUPATIONAL_LEVELS}


def _canonical_or_raw(value):
    """Canonical level for ``value`` (case-insensitive), else stripped value."""
    if not isinstance(value, str):
        return value
    collapsed = _collapse(value)
    return _LEVEL_LOOKUP.get(collapsed.casefold(), collapsed)


def _normalise_mapping(mapping) -> dict:
    """Mapping keyed by case-folded, whitespace-collapsed source labels."""
    if not mapping:
        return {}
    return {
        _collapse(str(key)).casefold(): value
        for key, value in dict(mapping).items()
    }


def _map_level_value(value, mapping_norm: dict):
    if not isinstance(value, str):
        return value
    collapsed = _collapse(value)
    key = collapsed.casefold()
    if key in mapping_norm:
        return _canonical_or_raw(mapping_norm[key])
    return _LEVEL_LOOKUP.get(key, collapsed)


_LEVEL_KEYS = ("occupational_level", "level", "level_name")


def _find_level_key(row: dict):
    for key in row:
        normalised = "_".join(str(key).strip().casefold().replace("-", " ").split())
        if normalised in _LEVEL_KEYS:
            return key
    return None


def map_levels(rows, mapping: dict | None = None) -> list:
    """Return ``rows`` with occupational levels rewritten canonically.

    ``rows`` is an iterable of mappings (each holding an
    ``occupational_level`` or ``level`` entry) or plain level strings.
    ``mapping`` maps source labels to target labels; keys are matched
    case-insensitively (after whitespace collapsing/stripping) and
    mapped targets are themselves canonicalised case-insensitively
    against ``OCCUPATIONAL_LEVELS``. Labels with no canonical match are
    kept (stripped); callers detect them via ``preview_import``.
    Input rows are not mutated.
    """
    mapping_norm = _normalise_mapping(mapping)
    out: list = []
    for row in rows or []:
        if isinstance(row, str):
            out.append(_map_level_value(row, mapping_norm))
        elif isinstance(row, dict):
            new_row = dict(row)
            key = _find_level_key(new_row)
            if key is not None:
                new_row[key] = _map_level_value(new_row[key], mapping_norm)
            out.append(new_row)
        else:
            out.append(row)
    return out


def parse_column_mapping(rows=None, mapping: dict | None = None):
    """Normalise a column/level mapping, or map rows with one.

    Two call shapes are supported:

    * ``parse_column_mapping(rows, mapping)`` — delegates to
      :func:`map_levels`.
    * ``parse_column_mapping(mapping_spec)`` — returns a cleaned copy of
      the mapping dict with canonical level spellings substituted
      wherever a target matches ``OCCUPATIONAL_LEVELS``
      case-insensitively.
    """
    if mapping is None and isinstance(rows, dict):
        cleaned: dict = {}
        for key, value in rows.items():
            cleaned[str(key).strip()] = _canonical_or_raw(value)
        return cleaned
    return map_levels(rows if rows is not None else [], mapping)
