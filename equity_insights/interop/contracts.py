"""Interoperability contracts v1.1 for Equity Insights aggregate datasets.

This is a *superset* of the v1.0 read-only JSON surface described by
``equity_insights.dataio.contracts.INTEGRATION_CONTRACT`` (which is not modified
here): contract version ``"1.1"`` adds a mandatory ``provenance`` block
(``source`` required, plus ``generated_at`` / ``dataset_id``) to the 1.0
payloads. Payloads in the 1.0 shape remain valid under this module:
``schema_version: "1.0"`` payloads may omit ``provenance`` entirely,
whereas ``"1.1"`` payloads must carry a non-empty ``provenance.source``.
Consumers should treat 1.0 -> 1.1 as backwards compatible (additive only);
see :func:`compatibility`.

Kinds known to v1.1:

* ``workforce_snapshot`` — ``by_level`` / ``by_department`` aggregates.
* ``workforce_movements`` — per-period flows with a closing identity.
* ``scenario_envelope`` — a named opening position plus per-period
  assumption dicts (``"scenario"`` is accepted as an alias).

Everything here is aggregate-only: no individual-level selection,
ranking or proxy inference. Conversion helpers reject PII-like keys
(``name`` / ``email`` / ``id_number`` / ``phone`` and obvious compounds
such as ``full_name`` / ``phone_number``) at any nesting level.

The occupational-level classification is imported from
``equity_insights.synthetic.OCCUPATIONAL_LEVELS`` so it cannot drift.
Intended future consumers include sister tools such as PeopleLens and
TalentLens; they are mentioned here only as future consumers.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any

from equity_insights.synthetic import OCCUPATIONAL_LEVELS

__all__ = [
    "CONTRACT_VERSION",
    "SUPPORTED_VERSIONS",
    "LevelClassification",
    "KNOWN_KINDS",
    "Provenance",
    "MovementRowV1",
    "WorkforceSnapshotV1",
    "WorkforceMovementsV1",
    "ScenarioEnvelope",
    "snapshot_to_contract",
    "movements_to_contract",
    "validate_contract",
    "compatibility",
    "recruitment_pipeline_aggregate",
    "vacancy_turnover_summary",
]

CONTRACT_VERSION = "1.1"
SUPPORTED_VERSIONS = ["1.0", "1.1"]

#: Canonical occupational levels (imported, not re-typed, to avoid drift).
LevelClassification = list(OCCUPATIONAL_LEVELS)

_LEVEL_SET = set(OCCUPATIONAL_LEVELS)
_LEVEL_ORDER = {level: i for i, level in enumerate(OCCUPATIONAL_LEVELS)}

KIND_SNAPSHOT = "workforce_snapshot"
KIND_MOVEMENTS = "workforce_movements"
KIND_SCENARIO = "scenario_envelope"
_KIND_ALIASES = {"scenario": KIND_SCENARIO}
KNOWN_KINDS = [KIND_SNAPSHOT, KIND_MOVEMENTS, KIND_SCENARIO]

_TOL = 1e-6

_MOVEMENT_NUMERIC = [
    "opening",
    "voluntary_exits",
    "involuntary_exits",
    "retirements",
    "promotions_in",
    "promotions_out",
    "hires",
    "closing_implied",
]


def _clean_number(value):
    """Return ``int`` for integral floats, else the float (dataio style)."""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return value
    return int(f) if f.is_integer() else f


def _is_number(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _safe_float(value) -> float:
    return float(value) if _is_number(value) else 0.0


# --------------------------------------------------------------------------
# Dataclass shapes (dict conversion via to_dict / from_dict)
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Provenance:
    """Where a contract payload came from."""

    source: str = ""
    generated_at: str | None = None
    dataset_id: str | None = None

    def to_dict(self) -> dict:
        out: dict[str, Any] = {"source": self.source}
        if self.generated_at is not None:
            out["generated_at"] = self.generated_at
        if self.dataset_id is not None:
            out["dataset_id"] = self.dataset_id
        return out

    @classmethod
    def from_dict(cls, data) -> "Provenance":
        if isinstance(data, Provenance):
            return data
        if not isinstance(data, dict):
            return cls()
        return cls(
            source=data.get("source", "") if isinstance(data.get("source", ""), str) else str(data.get("source", "")),
            generated_at=data.get("generated_at"),
            dataset_id=data.get("dataset_id"),
        )


def _coerce_provenance(value) -> Provenance:
    if isinstance(value, Provenance):
        return value
    if isinstance(value, dict):
        return Provenance.from_dict(value)
    return Provenance()


@dataclass(frozen=True)
class WorkforceSnapshotV1:
    schema_version: str = CONTRACT_VERSION
    kind: str = KIND_SNAPSHOT
    by_level: dict = field(default_factory=dict)
    by_department: dict = field(default_factory=dict)
    total_headcount: float = 0.0
    row_count: int = 0
    provenance: Provenance = field(default_factory=Provenance)

    def __post_init__(self):
        object.__setattr__(self, "provenance", _coerce_provenance(self.provenance))

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "kind": self.kind,
            "by_level": dict(self.by_level or {}),
            "by_department": dict(self.by_department or {}),
            "total_headcount": self.total_headcount,
            "row_count": self.row_count,
            "provenance": self.provenance.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "WorkforceSnapshotV1":
        data = dict(data or {})
        return cls(
            schema_version=data.get("schema_version", CONTRACT_VERSION),
            kind=data.get("kind", KIND_SNAPSHOT),
            by_level=dict(data.get("by_level") or {}),
            by_department=dict(data.get("by_department") or {}),
            total_headcount=data.get("total_headcount", 0.0),
            row_count=data.get("row_count", 0),
            provenance=_coerce_provenance(data.get("provenance")),
        )


@dataclass(frozen=True)
class MovementRowV1:
    period: Any = None
    occupational_level: str = ""
    opening: float = 0.0
    voluntary_exits: float = 0.0
    involuntary_exits: float = 0.0
    retirements: float = 0.0
    promotions_in: float = 0.0
    promotions_out: float = 0.0
    hires: float = 0.0
    closing_implied: float | None = None

    def __post_init__(self):
        if self.closing_implied is None:
            closing = (
                _safe_float(self.opening)
                - _safe_float(self.voluntary_exits)
                - _safe_float(self.involuntary_exits)
                - _safe_float(self.retirements)
                - _safe_float(self.promotions_out)
                + _safe_float(self.promotions_in)
                + _safe_float(self.hires)
            )
            object.__setattr__(self, "closing_implied", closing)

    def to_dict(self) -> dict:
        return {
            "period": self.period,
            "occupational_level": self.occupational_level,
            "opening": self.opening,
            "voluntary_exits": self.voluntary_exits,
            "involuntary_exits": self.involuntary_exits,
            "retirements": self.retirements,
            "promotions_in": self.promotions_in,
            "promotions_out": self.promotions_out,
            "hires": self.hires,
            "closing_implied": self.closing_implied,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "MovementRowV1":
        data = dict(data or {})
        if "occupational_level" not in data and "level" in data:
            data["occupational_level"] = data["level"]
        fields = {k: data.get(k) for k in (
            "period", "occupational_level", "opening", "voluntary_exits",
            "involuntary_exits", "retirements", "promotions_in",
            "promotions_out", "hires", "closing_implied",
        )}
        if fields["occupational_level"] is None:
            fields["occupational_level"] = ""
        return cls(**fields)


@dataclass(frozen=True)
class WorkforceMovementsV1:
    schema_version: str = CONTRACT_VERSION
    kind: str = KIND_MOVEMENTS
    periods: list = field(default_factory=list)
    opening_by_level: dict = field(default_factory=dict)
    closing_by_level: dict = field(default_factory=dict)
    rows: list = field(default_factory=list)
    provenance: Provenance = field(default_factory=Provenance)
    # Optional dataio 1.0 aggregates, preserved when supplied.
    by_level: dict | None = None
    by_department: dict | None = None
    total_headcount: float | None = None
    row_count: int | None = None

    def __post_init__(self):
        object.__setattr__(self, "provenance", _coerce_provenance(self.provenance))
        converted = [
            row if isinstance(row, MovementRowV1) else MovementRowV1.from_dict(row)
            if isinstance(row, dict) else row
            for row in (self.rows or [])
        ]
        object.__setattr__(self, "rows", converted)

    def to_dict(self) -> dict:
        out: dict[str, Any] = {
            "schema_version": self.schema_version,
            "kind": self.kind,
            "periods": list(self.periods or []),
            "opening_by_level": dict(self.opening_by_level or {}),
            "closing_by_level": dict(self.closing_by_level or {}),
            "rows": [
                row.to_dict() if isinstance(row, MovementRowV1) else dict(row)
                for row in (self.rows or [])
            ],
            "provenance": self.provenance.to_dict(),
        }
        if self.by_level is not None:
            out["by_level"] = dict(self.by_level)
        if self.by_department is not None:
            out["by_department"] = dict(self.by_department)
        if self.total_headcount is not None:
            out["total_headcount"] = self.total_headcount
        if self.row_count is not None:
            out["row_count"] = self.row_count
        return out

    @classmethod
    def from_dict(cls, data: dict) -> "WorkforceMovementsV1":
        data = dict(data or {})
        return cls(
            schema_version=data.get("schema_version", CONTRACT_VERSION),
            kind=data.get("kind", KIND_MOVEMENTS),
            periods=list(data.get("periods") or []),
            opening_by_level=dict(data.get("opening_by_level") or {}),
            closing_by_level=dict(data.get("closing_by_level") or {}),
            rows=list(data.get("rows") or []),
            provenance=_coerce_provenance(data.get("provenance")),
            by_level=dict(data["by_level"]) if isinstance(data.get("by_level"), dict) else None,
            by_department=dict(data["by_department"]) if isinstance(data.get("by_department"), dict) else None,
            total_headcount=data.get("total_headcount"),
            row_count=data.get("row_count"),
        )


@dataclass(frozen=True)
class ScenarioEnvelope:
    """A named opening position plus per-period assumption dicts."""

    schema_version: str = CONTRACT_VERSION
    kind: str = KIND_SCENARIO
    name: str = ""
    opening_by_level: dict = field(default_factory=dict)
    periods: list = field(default_factory=list)
    provenance: Provenance = field(default_factory=Provenance)

    def __post_init__(self):
        object.__setattr__(self, "provenance", _coerce_provenance(self.provenance))

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "kind": self.kind,
            "name": self.name,
            "opening_by_level": dict(self.opening_by_level or {}),
            "periods": copy.deepcopy(list(self.periods or [])),
            "provenance": self.provenance.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ScenarioEnvelope":
        data = dict(data or {})
        return cls(
            schema_version=data.get("schema_version", CONTRACT_VERSION),
            kind=data.get("kind", KIND_SCENARIO),
            name=data.get("name", ""),
            opening_by_level=dict(data.get("opening_by_level") or {}),
            periods=list(data.get("periods") or []),
            provenance=_coerce_provenance(data.get("provenance")),
        )


# --------------------------------------------------------------------------
# PII guard + conversion from dataio payloads
# --------------------------------------------------------------------------

_PII_TOKENS = {"name", "email", "phone"}
_PII_EXACT = {"id_number", "idnumber"}


def _normalise_key(key) -> str:
    text = str(key).strip().casefold().replace("-", "_").replace(" ", "_")
    while "__" in text:
        text = text.replace("__", "_")
    return text.strip("_")


def _is_pii_key(key) -> bool:
    norm = _normalise_key(key)
    if norm in _PII_EXACT:
        return True
    tokens = norm.split("_") if norm else []
    if any(token in _PII_TOKENS for token in tokens):
        return True
    # "id_number" appearing as a compound, e.g. employee_id_number.
    return any(a == "id" and b == "number" for a, b in zip(tokens, tokens[1:]))


def _check_no_pii(value, path: str) -> None:
    if isinstance(value, dict):
        for key, sub in value.items():
            if _is_pii_key(key):
                raise ValueError(
                    f"PII-like key {key!r} at {path} is not permitted in "
                    "aggregate-only contracts"
                )
            _check_no_pii(sub, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            _check_no_pii(item, f"{path}[{i}]")


def _normalise_provenance_arg(provenance) -> dict:
    if provenance is None:
        return {}
    if isinstance(provenance, Provenance):
        return provenance.to_dict()
    if isinstance(provenance, dict):
        return copy.deepcopy(provenance)
    raise ValueError("provenance must be a dict or Provenance")


def snapshot_to_contract(payload: dict, provenance: dict | None = None) -> dict:
    """Convert a dataio workforce-snapshot payload to a v1.1 contract dict.

    Adds ``schema_version: "1.1"`` and ``provenance``; all other payload
    fields (``kind``, ``by_level``, ``by_department``, ``total_headcount``,
    ``row_count``) are preserved. Raises ``ValueError`` if the payload (or
    provenance) contains a PII-like key at any level, if the payload is
    not a dict, or if its ``kind`` is present but not
    ``"workforce_snapshot"``. The input is not mutated.
    """
    if not isinstance(payload, dict):
        raise ValueError("payload must be a dict")
    if payload.get("kind") not in (None, KIND_SNAPSHOT):
        raise ValueError(
            f"snapshot_to_contract requires kind {KIND_SNAPSHOT!r}, "
            f"got {payload.get('kind')!r}"
        )
    _check_no_pii(payload, "payload")
    prov = _normalise_provenance_arg(provenance)
    _check_no_pii(prov, "provenance")
    out = copy.deepcopy(payload)
    out["schema_version"] = CONTRACT_VERSION
    out["kind"] = KIND_SNAPSHOT
    out["provenance"] = prov
    return out


def movements_to_contract(payload: dict, provenance: dict | None = None) -> dict:
    """Convert a dataio workforce-movements payload to a v1.1 contract dict.

    Adds ``schema_version: "1.1"`` and ``provenance``. Missing
    ``closing_implied`` values are computed from the flow identity;
    missing ``periods`` / ``opening_by_level`` / ``closing_by_level`` are
    derived (pooled across rows, matching dataio semantics) when every
    row supplies the needed fields. Raises ``ValueError`` on PII-like
    keys, a non-dict payload, or a mismatched ``kind``. Input not mutated.
    """
    if not isinstance(payload, dict):
        raise ValueError("payload must be a dict")
    if payload.get("kind") not in (None, KIND_MOVEMENTS):
        raise ValueError(
            f"movements_to_contract requires kind {KIND_MOVEMENTS!r}, "
            f"got {payload.get('kind')!r}"
        )
    _check_no_pii(payload, "payload")
    prov = _normalise_provenance_arg(provenance)
    _check_no_pii(prov, "provenance")
    out = copy.deepcopy(payload)
    out["schema_version"] = CONTRACT_VERSION
    out["kind"] = KIND_MOVEMENTS
    out["provenance"] = prov

    rows = out.get("rows")
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict):
                if "occupational_level" not in row and "level" in row:
                    row["occupational_level"] = row.pop("level")
                if row.get("closing_implied") is None and all(
                    _is_number(row.get(f)) for f in _MOVEMENT_NUMERIC[:-1]
                ):
                    row["closing_implied"] = _clean_number(
                        row["opening"] - row["voluntary_exits"]
                        - row["involuntary_exits"] - row["retirements"]
                        - row["promotions_out"] + row["promotions_in"]
                        + row["hires"]
                    )
        if "periods" not in out or out.get("periods") is None:
            seen = []
            for row in rows:
                if isinstance(row, dict) and row.get("period") is not None \
                        and row["period"] not in seen:
                    seen.append(row["period"])
            out["periods"] = sorted(seen, key=lambda v: str(v))
        if not isinstance(out.get("opening_by_level"), dict):
            opening: dict[str, float] = {}
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get("occupational_level"), str) \
                        and _is_number(row.get("opening")):
                    lvl = row["occupational_level"]
                    opening[lvl] = opening.get(lvl, 0.0) + float(row["opening"])
            out["opening_by_level"] = {k: _clean_number(v) for k, v in opening.items()}
        if not isinstance(out.get("closing_by_level"), dict):
            closing_map: dict[str, float] = {}
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get("occupational_level"), str) \
                        and _is_number(row.get("closing_implied")):
                    lvl = row["occupational_level"]
                    closing_map[lvl] = closing_map.get(lvl, 0.0) + float(row["closing_implied"])
            out["closing_by_level"] = {k: _clean_number(v) for k, v in closing_map.items()}
    return out


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------

def _err_count(errors: list, label: str, value) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors.append(f"{label} must be a number, got {type(value).__name__}")
    elif not math.isfinite(float(value)):
        errors.append(f"{label} must be finite, got {value!r}")
    elif float(value) < 0:
        errors.append(f"{label} must be >= 0, got {value!r}")


def _err_level_map(errors: list, label: str, value, *, require_dict: bool = True) -> None:
    if value is None and not require_dict:
        return
    if not isinstance(value, dict):
        errors.append(f"{label} must be a dict, got {type(value).__name__}")
        return
    for level, count in value.items():
        if level not in _LEVEL_SET:
            errors.append(
                f"{label} has unknown occupational level {level!r}; "
                f"expected one of {LevelClassification}"
            )
        _err_count(errors, f"{label}[{level!r}]", count)


def _err_count_map(errors: list, label: str, value) -> None:
    """Numeric map whose keys are free labels (e.g. departments)."""
    if not isinstance(value, dict):
        errors.append(f"{label} must be a dict, got {type(value).__name__}")
        return
    for key, count in value.items():
        if not isinstance(key, str) or not key.strip():
            errors.append(f"{label} keys must be non-empty strings, got {key!r}")
        _err_count(errors, f"{label}[{key!r}]", count)


def _err_row_count(errors: list, label: str, value) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        if isinstance(value, float) and math.isfinite(value) and float(value).is_integer():
            if value < 0:
                errors.append(f"{label} must be >= 0, got {value!r}")
            return
        errors.append(f"{label} must be an integer, got {type(value).__name__}")
    elif value < 0:
        errors.append(f"{label} must be >= 0, got {value!r}")


def _err_provenance(errors: list, obj: dict, version) -> None:
    prov = obj.get("provenance", None)
    if version == "1.0":
        # 1.0 compatibility: provenance is optional (absent/None valid).
        if prov is None:
            return
        if not isinstance(prov, dict):
            errors.append(f"provenance must be a dict, got {type(prov).__name__}")
            return
        if "source" in prov and prov["source"] is not None \
                and not isinstance(prov["source"], str):
            errors.append("provenance.source must be a string")
        return
    # 1.1 (and any other version string reaching here): source required.
    if not isinstance(prov, dict):
        errors.append(
            "provenance is required for schema_version 1.1 and must be a "
            f"dict with a non-empty source, got {type(prov).__name__ if prov is not None else 'missing'}"
        )
        return
    source = prov.get("source")
    if not isinstance(source, str) or not source.strip():
        errors.append("provenance.source is required and must be a non-empty string")
    for opt in ("generated_at", "dataset_id"):
        if opt in prov and prov[opt] is not None and not isinstance(prov[opt], str):
            errors.append(f"provenance.{opt} must be a string")


def _validate_snapshot(errors: list, obj: dict) -> None:
    for f in ("by_level", "by_department", "total_headcount", "row_count"):
        if f not in obj:
            errors.append(f"{f} is required for workforce_snapshot")
    if "by_level" in obj:
        _err_level_map(errors, "by_level", obj["by_level"])
    if "by_department" in obj:
        _err_count_map(errors, "by_department", obj["by_department"])
    if "total_headcount" in obj:
        _err_count(errors, "total_headcount", obj["total_headcount"])
    if "row_count" in obj:
        _err_row_count(errors, "row_count", obj["row_count"])


def _validate_movements(errors: list, obj: dict) -> None:
    for f in ("periods", "opening_by_level", "closing_by_level", "rows"):
        if f not in obj:
            errors.append(f"{f} is required for workforce_movements")
    if "periods" in obj:
        periods = obj["periods"]
        if not isinstance(periods, list):
            errors.append(f"periods must be a list, got {type(periods).__name__}")
        else:
            for i, p in enumerate(periods):
                if isinstance(p, bool) or not isinstance(p, (str, int, float)):
                    errors.append(f"periods[{i}] must be a string or number, got {type(p).__name__}")
                elif isinstance(p, float) and not math.isfinite(p):
                    errors.append(f"periods[{i}] must be finite, got {p!r}")
    if "opening_by_level" in obj:
        _err_level_map(errors, "opening_by_level", obj["opening_by_level"])
    if "closing_by_level" in obj:
        _err_level_map(errors, "closing_by_level", obj["closing_by_level"])
    # Optional dataio 1.0 aggregates: validate when present.
    if "by_level" in obj and obj["by_level"] is not None:
        _err_level_map(errors, "by_level", obj["by_level"])
    if "by_department" in obj and obj["by_department"] is not None:
        _err_count_map(errors, "by_department", obj["by_department"])
    if "total_headcount" in obj and obj["total_headcount"] is not None:
        _err_count(errors, "total_headcount", obj["total_headcount"])
    if "row_count" in obj and obj["row_count"] is not None:
        _err_row_count(errors, "row_count", obj["row_count"])

    rows = obj.get("rows")
    if not isinstance(rows, list):
        if "rows" in obj:
            errors.append(f"rows must be a list, got {type(rows).__name__}")
        return
    required = ["period", "occupational_level"] + _MOVEMENT_NUMERIC
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            errors.append(f"rows[{i}] must be a dict, got {type(row).__name__}")
            continue
        for f in required:
            if f not in row:
                errors.append(f"rows[{i}].{f} is required")
        if "period" in row:
            p = row["period"]
            if isinstance(p, bool) or not isinstance(p, (str, int, float)):
                errors.append(f"rows[{i}].period must be a string or number, got {type(p).__name__}")
            elif isinstance(p, float) and not math.isfinite(p):
                errors.append(f"rows[{i}].period must be finite, got {p!r}")
        if "occupational_level" in row:
            lvl = row["occupational_level"]
            if not isinstance(lvl, str) or lvl not in _LEVEL_SET:
                errors.append(
                    f"rows[{i}].occupational_level has unknown occupational "
                    f"level {lvl!r}; expected one of {LevelClassification}"
                )
        for f in _MOVEMENT_NUMERIC:
            if f in row:
                _err_count(errors, f"rows[{i}].{f}", row[f])
        numeric = [f for f in _MOVEMENT_NUMERIC if _is_number(row.get(f))]
        if len(numeric) == len(_MOVEMENT_NUMERIC):
            expected = (
                float(row["opening"]) - float(row["voluntary_exits"])
                - float(row["involuntary_exits"]) - float(row["retirements"])
                - float(row["promotions_out"]) + float(row["promotions_in"])
                + float(row["hires"])
            )
            if abs(float(row["closing_implied"]) - expected) > _TOL:
                errors.append(
                    f"rows[{i}].closing_implied {row['closing_implied']!r} does not "
                    f"match flow identity {expected!r} "
                    "(opening - exits - promotions_out + promotions_in + hires, "
                    f"tol {_TOL:g})"
                )


def _walk_scenario_numbers(errors: list, label: str, value, level_key: bool = False) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if level_key and k not in _LEVEL_SET:
                errors.append(
                    f"{label} has unknown occupational level {k!r}; "
                    f"expected one of {LevelClassification}"
                )
            _walk_scenario_numbers(errors, f"{label}[{k!r}]", v, level_key=False)
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            _walk_scenario_numbers(errors, f"{label}[{i}]", item)
    elif isinstance(value, bool):
        errors.append(f"{label} must be a number, got bool")
    elif isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            errors.append(f"{label} must be finite, got {value!r}")
        elif float(value) < 0:
            errors.append(f"{label} must be >= 0, got {value!r}")


def _validate_scenario(errors: list, obj: dict) -> None:
    for f in ("name", "opening_by_level", "periods"):
        if f not in obj:
            errors.append(f"{f} is required for scenario_envelope")
    if "name" in obj:
        if not isinstance(obj["name"], str) or not obj["name"].strip():
            errors.append("name must be a non-empty string")
    if "opening_by_level" in obj:
        _err_level_map(errors, "opening_by_level", obj["opening_by_level"])
    periods = obj.get("periods")
    if "periods" in obj:
        if not isinstance(periods, list):
            errors.append(f"periods must be a list, got {type(periods).__name__}")
        else:
            for i, item in enumerate(periods):
                if isinstance(item, dict):
                    for map_key in ("opening_by_level", "closing_by_level",
                                    "by_level", "hires_by_level"):
                        if map_key in item:
                            _err_level_map(errors, f"periods[{i}].{map_key}", item[map_key])
                    _walk_scenario_numbers(errors, f"periods[{i}]", item)
                elif isinstance(item, bool) or not isinstance(item, (str, int, float)):
                    errors.append(
                        f"periods[{i}] must be an assumption dict or a period "
                        f"label, got {type(item).__name__}"
                    )
                elif isinstance(item, float) and not math.isfinite(item):
                    errors.append(f"periods[{i}] must be finite, got {item!r}")


def validate_contract(obj) -> list[str]:
    """Validate a contract payload; return a list of error strings ([] = valid).

    Checks: ``schema_version`` is in :data:`SUPPORTED_VERSIONS`; ``kind``
    is known; required fields for the kind are present and correctly
    typed; every occupational level is in :data:`LevelClassification`;
    every count is a finite number >= 0; movement rows satisfy the flow
    identity ``closing_implied == opening - exits - promotions_out +
    promotions_in + hires`` within 1e-6; and provenance rules hold —
    ``provenance.source`` non-empty is required for 1.1, while 1.0
    payloads without provenance remain valid (1.0 compatibility).
    """
    errors: list[str] = []
    if not isinstance(obj, dict):
        return [f"contract must be a dict, got {type(obj).__name__}"]

    version = obj.get("schema_version")
    if "schema_version" not in obj:
        errors.append("schema_version is required")
    elif not isinstance(version, str):
        errors.append(f"schema_version must be a string, got {type(version).__name__}")
    elif version not in SUPPORTED_VERSIONS:
        errors.append(
            f"unsupported schema_version {version!r}; "
            f"expected one of {SUPPORTED_VERSIONS}"
        )

    _err_provenance(errors, obj, version)

    kind = obj.get("kind")
    if "kind" not in obj:
        errors.append("kind is required")
        return errors
    canonical = _KIND_ALIASES.get(kind, kind) if isinstance(kind, str) else kind
    if canonical == KIND_SNAPSHOT:
        _validate_snapshot(errors, obj)
    elif canonical == KIND_MOVEMENTS:
        _validate_movements(errors, obj)
    elif canonical == KIND_SCENARIO:
        _validate_scenario(errors, obj)
    else:
        errors.append(
            f"unknown kind {kind!r}; expected one of {KNOWN_KINDS} "
            f"(or alias {sorted(_KIND_ALIASES)})"
        )
    return errors


# --------------------------------------------------------------------------
# Compatibility
# --------------------------------------------------------------------------

def _parse_version(value):
    if not isinstance(value, str):
        return None
    parts = value.strip().split(".")
    if len(parts) not in (1, 2) or any(not p.isdigit() for p in parts):
        return None
    major = int(parts[0])
    minor = int(parts[1]) if len(parts) == 2 else 0
    return (major, minor)


def compatibility(old: str, new: str) -> dict:
    """Return ``{"compatible": bool, "breaking_changes": [...]}``.

    Same-major versions within :data:`SUPPORTED_VERSIONS` (i.e. "1.0"
    <-> "1.1", in either direction — 1.1 only adds provenance, which
    older consumers may ignore) are compatible. Unknown or malformed
    versions on either side are incompatible, with the reason listed in
    ``breaking_changes``. A major-version change is breaking.
    """
    breaking: list[str] = []
    parsed = {}
    for label, v in (("old", old), ("new", new)):
        p = _parse_version(v)
        parsed[label] = p
        if p is None:
            breaking.append(
                f"unknown version {v!r} ({label}): expected a numeric "
                "'MAJOR.MINOR' version string"
            )
        elif v not in SUPPORTED_VERSIONS:
            breaking.append(
                f"unknown version {v!r} ({label}): supported versions "
                f"are {SUPPORTED_VERSIONS}"
            )
    if breaking:
        return {"compatible": False, "breaking_changes": breaking}
    if parsed["old"][0] != parsed["new"][0]:
        return {
            "compatible": False,
            "breaking_changes": [
                f"major version change {old!r} -> {new!r} is breaking"
            ],
        }
    return {"compatible": True, "breaking_changes": []}


# --------------------------------------------------------------------------
# Aggregate helpers (honest proxies — see docstrings)
# --------------------------------------------------------------------------

def _as_dict(obj) -> dict:
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    to_dict = getattr(obj, "to_dict", None)
    if callable(to_dict):
        result = to_dict()
        return result if isinstance(result, dict) else {}
    return {}


def _rows_of(movements) -> list:
    data = _as_dict(movements)
    rows = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    out = []
    for row in rows:
        if isinstance(row, dict):
            out.append(row)
        else:
            rd = _as_dict(row)
            if rd:
                out.append(rd)
    return out


def _row_level(row: dict):
    lvl = row.get("occupational_level", row.get("level"))
    return lvl if isinstance(lvl, str) and lvl else None


def recruitment_pipeline_aggregate(movements_payload) -> dict:
    """Pool movement rows per level: hires, promotions_in, fill share.

    Returns ``{"by_level": {level: {"hires": ..., "promotions_in": ...,
    "internal_fill_share": ...}}}`` summed over all periods/rows.
    ``internal_fill_share = promotions_in / (promotions_in + hires)`` —
    the share of *inflow events* (in the pooled flow rows, where an
    internal promotion appears once as ``promotions_in`` at the
    destination level) that arrived via internal promotion rather than
    external hire. It is a flow share, not a headcount share, and is
    ``None`` when ``promotions_in + hires == 0`` (undefined, not zero).
    Levels appear only if present in the rows, in classification order
    followed by any unknown labels in first-seen order.
    """
    totals: dict[str, dict[str, float]] = {}
    for row in _rows_of(movements_payload):
        lvl = _row_level(row)
        if lvl is None:
            continue
        bucket = totals.setdefault(lvl, {"hires": 0.0, "promotions_in": 0.0})
        bucket["hires"] += _safe_float(row.get("hires"))
        bucket["promotions_in"] += _safe_float(row.get("promotions_in"))

    def _order_key(lvl):
        return (_LEVEL_ORDER.get(lvl, len(_LEVEL_ORDER)), list(totals).index(lvl))

    by_level: dict[str, dict] = {}
    for lvl in sorted(totals, key=_order_key):
        hires = totals[lvl]["hires"]
        prom_in = totals[lvl]["promotions_in"]
        denom = prom_in + hires
        by_level[lvl] = {
            "hires": _clean_number(hires),
            "promotions_in": _clean_number(prom_in),
            "internal_fill_share": (prom_in / denom) if denom > 0 else None,
        }
    return {"by_level": by_level}


def vacancy_turnover_summary(snapshot, movements=None) -> dict:
    """Summarise headcount, pooled turnover, and an honest flow proxy.

    Returns ``{"total_headcount": ..., "turnover_rate": ...,
    "vacancy_proxy": ...}``:

    * ``total_headcount`` — the snapshot's ``total_headcount``, else the
      sum of ``by_level``, else ``None``.
    * ``turnover_rate`` — pooled exits / pooled opening across all
      movement rows (exits = voluntary + involuntary + retirements),
      or ``None`` when there are no movement rows or pooled opening
      is zero (undefined, not zero).
    * ``vacancy_proxy`` — ``None`` when no movement rows are supplied.
      The contract carries no vacancy / requisition / establishment
      data, so a vacancy count **cannot** be estimated from it; the
      returned dict is explicitly only a flow proxy (``method:
      "flow-proxy-not-vacancy-count"``, ``vacancy_estimate: None``)
      reporting pooled opening/closing/hires/exits/promotions and the
      pooled external-hire flow share
      ``hires / (hires + promotions_in)`` (``None`` on zero
      denominator). Do not present it as a vacancy count.
    """
    snap = _as_dict(snapshot)
    total = snap.get("total_headcount")
    if not _is_number(total):
        by_level = snap.get("by_level")
        if isinstance(by_level, dict) and by_level:
            total = _clean_number(
                sum(_safe_float(v) for v in by_level.values())
            )
        else:
            total = None
    else:
        total = _clean_number(total)

    rows = _rows_of(movements)
    if not rows:
        return {
            "total_headcount": total,
            "turnover_rate": None,
            "vacancy_proxy": None,
        }

    opening = sum(_safe_float(r.get("opening")) for r in rows)
    exits = sum(
        _safe_float(r.get("voluntary_exits"))
        + _safe_float(r.get("involuntary_exits"))
        + _safe_float(r.get("retirements"))
        for r in rows
    )
    hires = sum(_safe_float(r.get("hires")) for r in rows)
    prom_in = sum(_safe_float(r.get("promotions_in")) for r in rows)
    prom_out = sum(_safe_float(r.get("promotions_out")) for r in rows)
    closing = 0.0
    for r in rows:
        if _is_number(r.get("closing_implied")):
            closing += float(r["closing_implied"])
        else:
            closing += (
                _safe_float(r.get("opening")) - _safe_float(r.get("voluntary_exits"))
                - _safe_float(r.get("involuntary_exits"))
                - _safe_float(r.get("retirements"))
                - _safe_float(r.get("promotions_out"))
                + _safe_float(r.get("promotions_in"))
                + _safe_float(r.get("hires"))
            )

    turnover = (exits / opening) if opening > 0 else None
    denom = hires + prom_in
    vacancy_proxy = {
        "method": "flow-proxy-not-vacancy-count",
        "opening": _clean_number(opening),
        "closing_implied_total": _clean_number(closing),
        "hires": _clean_number(hires),
        "exits": _clean_number(exits),
        "promotions_in": _clean_number(prom_in),
        "promotions_out": _clean_number(prom_out),
        "net_change": _clean_number(closing - opening),
        "external_hire_share": (hires / denom) if denom > 0 else None,
        "vacancy_estimate": None,
    }
    return {
        "total_headcount": total,
        "turnover_rate": turnover,
        "vacancy_proxy": vacancy_proxy,
    }
