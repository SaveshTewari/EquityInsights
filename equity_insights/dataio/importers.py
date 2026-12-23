"""CSV import/export for aggregate Equity Insights workforce datasets.

Two dataset kinds are supported:

* ``workforce_snapshot`` — columns ``occupational_level,department,headcount``.
* ``workforce_movements`` — columns ``period,occupational_level,opening,
  voluntary_exits,involuntary_exits,retirements,promotions_in,
  promotions_out,hires``. Each row must satisfy the flow identity
  ``closing = opening - voluntary_exits - involuntary_exits
  - retirements - promotions_out + promotions_in + hires >= 0``.

Conventions
-----------
* Datasets are aggregate only. Columns that look like person identifiers
  (``name``, ``id_number``, ``passport``, ``email``, ``phone`` and
  variants) are rejected as errors; no PII is required or accepted.
* ``ImportIssue.row`` is a CSV *file line number*: the header is row 1,
  the first data row is row 2, and row 0 denotes a file-level problem
  (e.g. an empty file). Header-level problems use row 1.
* Missing values are errors — never silently treated as zero.
* ``preview_import`` never writes. Its payload aggregates error-free
  rows only (structural failures — empty file, missing required
  headers, unparseable CSV — yield ``payload=None``). Warnings (unknown
  extra columns) do not exclude rows.
* ``import_dataset`` validates fully before touching the database. On
  any error-severity issue it writes nothing and returns
  ``committed=False, payload=None, rows_imported=0``. On success the
  insert runs in a single transaction (rolled back on exception) into
  its own idempotent table
  ``imported_datasets(name, kind, payload_json, source, created_at)``.
  A duplicate dataset name raises ``ValueError``.
* Cells starting with ``=``, ``+``, ``-`` or ``@`` (after stripping) in
  workforce fields are flagged as formula-injection errors (a plain
  negative number is reported as a negative-value error instead).
* Input is capped at 5 MB; larger input raises
  ``ValueError("input too large")``.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from equity_insights.synthetic import OCCUPATIONAL_LEVELS

from .contracts import EXPORT_SCHEMA_VERSION, map_levels, parse_column_mapping

__all__ = [
    "ImportIssue",
    "ImportReport",
    "preview_import",
    "import_dataset",
    "get_dataset",
    "list_datasets",
    "export_dataset_json",
    "compare_datasets",
    "EXPORT_SCHEMA_VERSION",
    "map_levels",
    "parse_column_mapping",
    "MAX_INPUT_BYTES",
    "WORKFORCE_SNAPSHOT",
    "WORKFORCE_MOVEMENTS",
]

MAX_INPUT_BYTES = 5 * 1024 * 1024

WORKFORCE_SNAPSHOT = "workforce_snapshot"
WORKFORCE_MOVEMENTS = "workforce_movements"

_SNAPSHOT_COLUMNS = ["occupational_level", "department", "headcount"]
_MOVEMENT_COLUMNS = [
    "period",
    "occupational_level",
    "opening",
    "voluntary_exits",
    "involuntary_exits",
    "retirements",
    "promotions_in",
    "promotions_out",
    "hires",
]
_REQUIRED_COLUMNS = {
    WORKFORCE_SNAPSHOT: _SNAPSHOT_COLUMNS,
    WORKFORCE_MOVEMENTS: _MOVEMENT_COLUMNS,
}
_MOVEMENT_NUMERIC_COLUMNS = _MOVEMENT_COLUMNS[2:]

_PII_COLUMNS = {
    "name", "full_name", "employee_name", "first_name", "last_name",
    "surname", "middle_name", "initials",
    "id", "id_number", "national_id", "employee_id", "staff_id",
    "passport", "passport_number",
    "email", "email_address",
    "phone", "phone_number", "mobile", "mobile_number", "cell",
    "cell_number", "telephone",
    "address", "home_address", "date_of_birth", "dob",
}

_FORMULA_PREFIXES = ("=", "+", "-", "@")
_NUMERIC_RE = re.compile(r"^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
_WHITESPACE_RE = re.compile(r"\s+")
_CLOSING_TOL = 1e-9

_CREATE_TABLE_SQL = (
    "CREATE TABLE IF NOT EXISTS imported_datasets ("
    "name TEXT PRIMARY KEY, kind TEXT, payload_json TEXT, "
    "source TEXT, created_at TEXT)"
)


# ---------------------------------------------------------------------------
# Public dataclasses
# ---------------------------------------------------------------------------

@dataclass
class ImportIssue:
    """One validation finding. ``row`` is a CSV file line number (see module docstring)."""

    row: int
    column: str = ""
    message: str = ""
    severity: str = "error"

    def __post_init__(self):
        self.row = int(self.row)
        if self.severity not in ("error", "warning"):
            raise ValueError(
                f"severity must be 'error' or 'warning', got {self.severity!r}."
            )


@dataclass
class ImportReport:
    """Result of a preview or an attempted import."""

    dataset_name: str = ""
    kind: str = WORKFORCE_SNAPSHOT
    rows_total: int = 0
    rows_imported: int = 0
    issues: list = field(default_factory=list)
    duplicates: list = field(default_factory=list)
    committed: bool = False
    payload: dict | None = None


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _collapse(value: object) -> str:
    return " ".join(str(value).strip().split())


_LEVEL_LOOKUP = {_collapse(level).casefold(): level for level in OCCUPATIONAL_LEVELS}


def _canonical_level(raw: str) -> str | None:
    return _LEVEL_LOOKUP.get(_collapse(raw).casefold())


def _normalise_header(header: object) -> str:
    text = str(header).lstrip("\ufeff").strip().casefold()
    text = re.sub(r"[\s\-]+", "_", text)
    text = re.sub(r"_+", "_", text)
    return text.strip("_")


def _clean_number(value):
    """Return ``int`` for integral floats, else the float unchanged."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _coerce_text(csv_text) -> str:
    """Return CSV text, enforcing the 5 MB input cap."""
    if csv_text is None:
        return ""
    if isinstance(csv_text, (bytes, bytearray)):
        raw = bytes(csv_text)
        if len(raw) > MAX_INPUT_BYTES:
            raise ValueError("input too large")
        text = raw.decode("utf-8-sig")
    elif isinstance(csv_text, str):
        text = csv_text
        if len(text.encode("utf-8", "ignore")) > MAX_INPUT_BYTES:
            raise ValueError("input too large")
    else:
        raise TypeError("csv_text must be str or bytes.")
    if text.startswith("\ufeff"):
        text = text[1:]
    return text


def _ordered_levels(aggregates: dict) -> dict:
    """Aggregate dict ordered by OCCUPATIONAL_LEVELS, then extras alphabetically."""
    out: dict = {}
    for level in OCCUPATIONAL_LEVELS:
        if level in aggregates:
            out[level] = _clean_number(aggregates[level])
    for level in sorted(set(aggregates) - set(out)):
        out[level] = _clean_number(aggregates[level])
    return out


def _sort_periods(periods) -> list:
    unique = list(dict.fromkeys(periods))
    def _key(p):
        try:
            return (0, float(p), str(p))
        except (TypeError, ValueError):
            return (1, 0.0, str(p))
    # Numeric periods sort numerically; anything else lexicographically.
    if all(_key(p)[0] == 0 for p in unique):
        return sorted(unique, key=lambda p: (float(p), str(p)))
    return sorted(unique, key=lambda p: str(p))


# ---------------------------------------------------------------------------
# Field validators (append to ``issues``, return cleaned value or None)
# ---------------------------------------------------------------------------

def _formula_issue(issues: list, row: int, column: str, value: str) -> None:
    issues.append(ImportIssue(
        row=row,
        column=column,
        message=(
            f"possible formula injection in {column!r}: values starting with "
            f"'=', '+', '-' or '@' are not allowed (got {value!r})."
        ),
        severity="error",
    ))


def _validate_text(issues: list, row: int, column: str, raw):
    """Stripped text value, or None with a missing/formula error appended."""
    if raw is None or str(raw).strip() == "":
        issues.append(ImportIssue(
            row=row, column=column,
            message=f"missing value for {column!r} (missing values are not treated as 0).",
            severity="error",
        ))
        return None
    value = str(raw).strip()
    if value.startswith(_FORMULA_PREFIXES):
        _formula_issue(issues, row, column, value)
        return None
    return value


def _validate_level(issues: list, row: int, raw):
    """Return ``(canonical_or_None, raw_collapsed_or_None)``."""
    if raw is None or str(raw).strip() == "":
        issues.append(ImportIssue(
            row=row, column="occupational_level",
            message="missing value for 'occupational_level' (missing values are not treated as 0).",
            severity="error",
        ))
        return None, None
    value = str(raw).strip()
    if value.startswith(_FORMULA_PREFIXES):
        _formula_issue(issues, row, "occupational_level", value)
        return None, None
    collapsed = _collapse(value)
    canonical = _LEVEL_LOOKUP.get(collapsed.casefold())
    if canonical is None:
        issues.append(ImportIssue(
            row=row, column="occupational_level",
            message=(
                f"unknown occupational_level {collapsed!r}; expected one of: "
                + ", ".join(OCCUPATIONAL_LEVELS) + "."
            ),
            severity="error",
        ))
        return None, collapsed
    return canonical, collapsed


def _validate_number(issues: list, row: int, column: str, raw):
    """Cleaned non-negative number, or None with an error appended."""
    if raw is None or str(raw).strip() == "":
        issues.append(ImportIssue(
            row=row, column=column,
            message=f"missing value for {column!r} (missing values are not treated as 0).",
            severity="error",
        ))
        return None
    value = str(raw).strip()
    if value.startswith(("=", "@")):
        _formula_issue(issues, row, column, value)
        return None
    if value.startswith("+"):
        _formula_issue(issues, row, column, value)
        return None
    if value.startswith("-"):
        try:
            parsed = float(value)
        except ValueError:
            _formula_issue(issues, row, column, value)
            return None
        if math.isfinite(parsed) and parsed < 0:
            issues.append(ImportIssue(
                row=row, column=column,
                message=f"{column} must not be negative, got {value!r}.",
                severity="error",
            ))
        else:
            _formula_issue(issues, row, column, value)
        return None
    if not _NUMERIC_RE.match(value):
        issues.append(ImportIssue(
            row=row, column=column,
            message=f"{column} must be a number, got {value!r}.",
            severity="error",
        ))
        return None
    number = float(value)
    if not math.isfinite(number):
        issues.append(ImportIssue(
            row=row, column=column,
            message=f"{column} must be a finite number, got {value!r}.",
            severity="error",
        ))
        return None
    if number < 0:  # unreachable given the checks above; kept as a guard
        issues.append(ImportIssue(
            row=row, column=column,
            message=f"{column} must not be negative, got {value!r}.",
            severity="error",
        ))
        return None
    return _clean_number(number)


# ---------------------------------------------------------------------------
# Core preview (shared by preview_import and import_dataset)
# ---------------------------------------------------------------------------

def _preview(csv_text, kind: str, dataset_name: str) -> ImportReport:
    if kind not in _REQUIRED_COLUMNS:
        raise ValueError(
            f"unknown kind {kind!r}; expected one of: "
            + ", ".join(sorted(_REQUIRED_COLUMNS)) + "."
        )
    text = _coerce_text(csv_text)
    required = _REQUIRED_COLUMNS[kind]
    issues: list[ImportIssue] = []
    duplicates: list[int] = []

    if text.strip() == "":
        issues.append(ImportIssue(
            row=0, column="", message="empty file: no CSV content.",
            severity="error",
        ))
        return ImportReport(
            dataset_name=dataset_name, kind=kind, rows_total=0,
            rows_imported=0, issues=issues, duplicates=duplicates,
            committed=False, payload=None,
        )

    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)

    try:
        fieldnames = reader.fieldnames
    except csv.Error as exc:
        issues.append(ImportIssue(
            row=1, column="", message=f"malformed CSV header: {exc}.",
            severity="error",
        ))
        return ImportReport(
            dataset_name=dataset_name, kind=kind, rows_total=0,
            rows_imported=0, issues=issues, duplicates=duplicates,
            committed=False, payload=None,
        )

    if not fieldnames or all(str(h).strip() == "" for h in fieldnames):
        issues.append(ImportIssue(
            row=0, column="", message="empty file: no CSV header row.",
            severity="error",
        ))
        return ImportReport(
            dataset_name=dataset_name, kind=kind, rows_total=0,
            rows_imported=0, issues=issues, duplicates=duplicates,
            committed=False, payload=None,
        )

    # Map normalised header -> original DictReader key.
    header_map: dict[str, str] = {}
    for original in fieldnames:
        if original is None:
            continue
        normalised = _normalise_header(original)
        display = str(original).strip()
        if normalised in _PII_COLUMNS:
            issues.append(ImportIssue(
                row=1, column=display,
                message=(
                    f"personally identifiable information column {display!r} "
                    "is not allowed in aggregate workforce imports."
                ),
                severity="error",
            ))
            continue
        if normalised in header_map:
            issues.append(ImportIssue(
                row=1, column=normalised,
                message=f"duplicate column {normalised!r} in header.",
                severity="error",
            ))
            continue
        header_map[normalised] = original
        if normalised not in required:
            issues.append(ImportIssue(
                row=1, column=display,
                message=f"unknown column {display!r} ignored.",
                severity="warning",
            ))

    missing_headers = [c for c in required if c not in header_map]
    for column in missing_headers:
        issues.append(ImportIssue(
            row=1, column=column,
            message=f"missing required column {column!r}.",
            severity="error",
        ))

    rows_total = 0
    clean_count = 0
    structural_error = False

    by_level: dict = {}
    by_department: dict = {}
    department_display: dict[str, str] = {}
    movement_rows: list[dict] = []
    seen_keys: dict = {}

    while True:
        try:
            raw_row = next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            error_row = reader.line_num
            if not error_row or error_row <= rows_total + 1:
                error_row = rows_total + 2  # the row that failed to parse
            issues.append(ImportIssue(
                row=error_row, column="",
                message=f"malformed CSV: {exc}.", severity="error",
            ))
            structural_error = True
            break

        # Skip wholly blank lines (DictReader skips truly empty lines but
        # yields rows for whitespace-only / separator-only lines).
        values = list(raw_row.values())
        flat = []
        for v in values:
            if isinstance(v, list):
                flat.extend(v)
            else:
                flat.append(v)
        if all(v is None or str(v).strip() == "" for v in flat):
            continue

        rows_total += 1
        line_no = reader.line_num if reader.line_num and reader.line_num > 1 else rows_total + 1

        if missing_headers:
            continue  # counting only; payload stays None

        row_start = len(issues)

        def _cell(column: str):
            original_key = header_map.get(column)
            return raw_row.get(original_key) if original_key is not None else None

        if None in raw_row:  # restkey: more values than headers
            issues.append(ImportIssue(
                row=line_no, column="",
                message=(
                    f"malformed row: too many columns "
                    f"(header has {len(fieldnames)} columns)."
                ),
                severity="error",
            ))

        canonical_level, raw_level = _validate_level(issues, line_no, _cell("occupational_level"))
        level_key = canonical_level if canonical_level is not None else (
            raw_level.casefold() if raw_level else None
        )

        if kind == WORKFORCE_SNAPSHOT:
            department = _validate_text(issues, line_no, "department", _cell("department"))
            headcount = _validate_number(issues, line_no, "headcount", _cell("headcount"))

            if level_key is not None and department is not None:
                dup_key = (level_key, department.casefold())
                if dup_key in seen_keys:
                    duplicates.append(line_no)
                    issues.append(ImportIssue(
                        row=line_no, column="occupational_level",
                        message=(
                            f"duplicate row for occupational_level "
                            f"{(canonical_level or raw_level)!r} and department "
                            f"{department!r} (first seen on row {seen_keys[dup_key]})."
                        ),
                        severity="error",
                    ))
                else:
                    seen_keys[dup_key] = line_no

            row_has_error = any(i.severity == "error" for i in issues[row_start:])
            if not row_has_error and canonical_level is not None \
                    and department is not None and headcount is not None:
                clean_count += 1
                by_level[canonical_level] = by_level.get(canonical_level, 0) + headcount
                display_dept = department_display.setdefault(
                    department.casefold(), department
                )
                by_department[display_dept] = by_department.get(display_dept, 0) + headcount
        else:  # workforce_movements
            period = _validate_text(issues, line_no, "period", _cell("period"))
            if period and re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", period):
                try:
                    datetime.fromisoformat(period + "-01" if len(period) == 7 else period)
                except ValueError:
                    issues.append(ImportIssue(line_no, "period", "Invalid calendar date or month."))
            flows = {
                column: _validate_number(issues, line_no, column, _cell(column))
                for column in _MOVEMENT_NUMERIC_COLUMNS
            }

            if level_key is not None and period is not None:
                dup_key = (period, level_key)
                if dup_key in seen_keys:
                    duplicates.append(line_no)
                    issues.append(ImportIssue(
                        row=line_no, column="period",
                        message=(
                            f"duplicate row for period {period!r} and "
                            f"occupational_level {(canonical_level or raw_level)!r} "
                            f"(first seen on row {seen_keys[dup_key]})."
                        ),
                        severity="error",
                    ))
                else:
                    seen_keys[dup_key] = line_no

            closing = None
            if all(v is not None for v in flows.values()):
                closing = (
                    flows["opening"]
                    - flows["voluntary_exits"] - flows["involuntary_exits"]
                    - flows["retirements"] - flows["promotions_out"]
                    + flows["promotions_in"] + flows["hires"]
                )
                if closing < -_CLOSING_TOL:
                    issues.append(ImportIssue(
                        row=line_no, column="opening",
                        message=(
                            "implied closing headcount "
                            f"{_clean_number(closing)!r} is negative: opening "
                            f"{flows['opening']!r} - voluntary_exits "
                            f"{flows['voluntary_exits']!r} - involuntary_exits "
                            f"{flows['involuntary_exits']!r} - retirements "
                            f"{flows['retirements']!r} - promotions_out "
                            f"{flows['promotions_out']!r} + promotions_in "
                            f"{flows['promotions_in']!r} + hires "
                            f"{flows['hires']!r} must be >= 0."
                        ),
                        severity="error",
                    ))
                elif closing < 0:
                    closing = 0  # numerical dust within tolerance

            row_has_error = any(i.severity == "error" for i in issues[row_start:])
            if not row_has_error and canonical_level is not None \
                    and period is not None and closing is not None:
                clean_count += 1
                cleaned = {"period": period, "occupational_level": canonical_level}
                cleaned.update(flows)
                cleaned["closing_implied"] = _clean_number(closing)
                movement_rows.append(cleaned)

    if structural_error or missing_headers:
        return ImportReport(
            dataset_name=dataset_name, kind=kind, rows_total=rows_total,
            rows_imported=0, issues=issues, duplicates=duplicates,
            committed=False, payload=None,
        )

    if rows_total == 0:
        issues.append(ImportIssue(
            row=1, column="", message="no data rows in file.",
            severity="error",
        ))
        return ImportReport(
            dataset_name=dataset_name, kind=kind, rows_total=0,
            rows_imported=0, issues=issues, duplicates=duplicates,
            committed=False, payload=None,
        )

    if kind == WORKFORCE_SNAPSHOT:
        ordered_by_level = _ordered_levels(by_level)
        payload = {
            "kind": kind,
            "by_level": ordered_by_level,
            "by_department": {
                dept: _clean_number(total)
                for dept, total in sorted(by_department.items())
            },
            "total_headcount": _clean_number(sum(ordered_by_level.values())),
            "row_count": clean_count,
        }
    else:
        payload = _movement_summary(movement_rows)
        periods = payload["periods"]
        if all(re.fullmatch(r"\d{4}-\d{2}", label) for label in periods):
            months = [12 * int(label[:4]) + int(label[-2:]) for label in periods]
            for idx in range(1, len(months)):
                if months[idx] - months[idx - 1] != 1:
                    issues.append(ImportIssue(
                        1, "period", f"Non-consecutive months {periods[idx-1]} and {periods[idx]}. "
                        "Check the reporting frequency before backtesting. No months were filled.",
                        severity="warning",
                    ))
                    break

    return ImportReport(
        dataset_name=dataset_name, kind=kind, rows_total=rows_total,
        rows_imported=clean_count, issues=issues, duplicates=duplicates,
        committed=False, payload=payload,
    )


def _movement_summary(rows: list[dict]) -> dict:
    """Headcount is a stock. Only use observed rows at each time boundary."""
    periods = _sort_periods([row["period"] for row in rows])
    opening = _ordered_levels({r["occupational_level"]: r["opening"]
                               for r in rows if r["period"] == periods[0]})
    closing = _ordered_levels({r["occupational_level"]: r["closing_implied"]
                               for r in rows if r["period"] == periods[-1]})
    return {
        "kind": WORKFORCE_MOVEMENTS, "periods": periods, "rows": rows,
        "opening_by_level": opening, "closing_by_level": closing,
        "by_level": dict(closing), "by_department": {},
        "total_headcount": _clean_number(sum(closing.values())), "row_count": len(rows),
    }


def preview_import(csv_text: str, kind: str = WORKFORCE_SNAPSHOT) -> ImportReport:
    """Validate ``csv_text`` without writing anything.

    Returns an :class:`ImportReport` with ``committed=False``. On
    success ``payload`` is ``{kind, by_level, by_department,
    total_headcount, row_count}`` for snapshots (movements payloads add
    ``periods``, ``rows``, ``opening_by_level`` and
    ``closing_by_level``; their ``by_level``/``total_headcount`` are the
    implied closing aggregates). Raises ``ValueError`` for an unknown
    ``kind`` or input over 5 MB (``"input too large"``).
    """
    return _preview(csv_text, kind, dataset_name="")


# ---------------------------------------------------------------------------
# Persistence (own table; does not touch equity_insights.app.db tables)
# ---------------------------------------------------------------------------

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _default_db_path() -> Path:
    env_path = os.environ.get("EQUITY_INSIGHTS_DB")
    if env_path:
        return Path(env_path)
    return _PROJECT_ROOT / "data" / "equity_insights.db"


def _resolve_db_path(db_path) -> Path:
    if db_path is None:
        return _default_db_path()
    return Path(db_path)


@contextmanager
def _session(db_path, conn):
    """Yield a connection; close it only if we opened it."""
    if conn is not None:
        yield conn
        return
    path = _resolve_db_path(db_path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    opened = sqlite3.connect(str(path), timeout=30.0)
    try:
        yield opened
    finally:
        opened.close()


def _ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute(_CREATE_TABLE_SQL)


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_payload(payload_json):
    if payload_json is None:
        return None
    try:
        return json.loads(payload_json)
    except (TypeError, ValueError):
        return None


def _row_to_dataset(row) -> dict:
    name, kind, payload_json, source, created_at = row[0], row[1], row[2], row[3], row[4]
    payload = _parse_payload(payload_json)
    if kind == WORKFORCE_MOVEMENTS and isinstance(payload, dict) and payload.get("rows"):
        # Read older imports with corrected boundaries without migrating user files.
        payload.update(_movement_summary(payload["rows"]))
        payload_json = json.dumps(payload, ensure_ascii=False)
    return {
        "name": name,
        "kind": kind,
        "payload": payload,
        "payload_json": payload_json,
        "source": source,
        "created_at": created_at,
    }


def import_dataset(csv_text, name, kind: str = WORKFORCE_SNAPSHOT,
                   db_path=None, conn=None, commit: bool = True,
                   source: str = "csv_import") -> ImportReport:
    """Validate and (unless ``commit=False``) persist a dataset.

    Validation runs fully first: if any error-severity issue exists,
    nothing is written (the database is not even opened) and the report
    has ``committed=False, payload=None, rows_imported=0``. With
    ``commit=False`` this is a dry run equivalent to
    :func:`preview_import` against ``name``. A valid commit inserts in
    a single transaction (rolled back on exception); a duplicate
    ``name`` raises ``ValueError``. ``conn`` (caller-owned, not closed)
    takes precedence over ``db_path``; with neither, the database path
    resolves like the app DB (``EQUITY_INSIGHTS_DB`` env, else
    ``data/equity_insights.db``).
    """
    dataset_name = "" if name is None else str(name).strip()
    if not dataset_name:
        raise ValueError("dataset name must not be empty.")

    report = _preview(csv_text, kind, dataset_name=dataset_name)

    if any(issue.severity == "error" for issue in report.issues):
        return ImportReport(
            dataset_name=dataset_name, kind=kind,
            rows_total=report.rows_total, rows_imported=0,
            issues=report.issues, duplicates=report.duplicates,
            committed=False, payload=None,
        )

    if not commit:
        return report

    payload_json = json.dumps(report.payload, ensure_ascii=False)
    created_at = _utcnow_iso()

    with _session(db_path, conn) as connection:
        _ensure_table(connection)
        existing = connection.execute(
            "SELECT 1 FROM imported_datasets WHERE name = ?", (dataset_name,)
        ).fetchone()
        if existing is not None:
            raise ValueError(f"duplicate dataset name: {dataset_name!r}.")
        try:
            with connection:
                _ensure_table(connection)
                connection.execute(
                    "INSERT INTO imported_datasets "
                    "(name, kind, payload_json, source, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (dataset_name, kind, payload_json, str(source), created_at),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError(
                f"duplicate dataset name: {dataset_name!r}."
            ) from exc

    return ImportReport(
        dataset_name=dataset_name, kind=kind,
        rows_total=report.rows_total, rows_imported=report.rows_imported,
        issues=report.issues, duplicates=report.duplicates,
        committed=True, payload=report.payload,
    )


def get_dataset(name, db_path=None, conn=None) -> dict | None:
    """Return ``{name, kind, payload, payload_json, source, created_at}`` or None.

    ``payload`` is the parsed JSON payload (``None`` if the stored JSON
    is somehow unparseable; the raw text remains in ``payload_json``).
    """
    dataset_name = "" if name is None else str(name).strip()
    if not dataset_name:
        return None
    with _session(db_path, conn) as connection:
        _ensure_table(connection)
        row = connection.execute(
            "SELECT name, kind, payload_json, source, created_at "
            "FROM imported_datasets WHERE name = ?",
            (dataset_name,),
        ).fetchone()
    if row is None:
        return None
    return _row_to_dataset(row)


def list_datasets(db_path=None, conn=None) -> list:
    """Return all imported datasets (same dict shape as :func:`get_dataset`), ordered by name."""
    with _session(db_path, conn) as connection:
        _ensure_table(connection)
        rows = connection.execute(
            "SELECT name, kind, payload_json, source, created_at "
            "FROM imported_datasets ORDER BY name ASC"
        ).fetchall()
    return [_row_to_dataset(row) for row in rows]


# ---------------------------------------------------------------------------
# Export / comparison
# ---------------------------------------------------------------------------

def export_dataset_json(payload: dict) -> str:
    """Serialise a dataset payload to versioned JSON text.

    The output is ``{schema_version: EXPORT_SCHEMA_VERSION, kind,
    ...payload}`` (a ``schema_version`` already in the payload is
    replaced by the current export version). The input dict is not
    mutated.
    """
    if not isinstance(payload, dict):
        raise ValueError("payload must be a dict.")
    exported: dict = {"schema_version": EXPORT_SCHEMA_VERSION}
    for key, value in payload.items():
        if key != "schema_version":
            exported[key] = value
    return json.dumps(exported, ensure_ascii=False, indent=2, default=str)


def _unwrap_payload(payload, label: str) -> dict:
    if isinstance(payload, str):  # tolerate exported JSON text
        try:
            payload = json.loads(payload)
        except ValueError as exc:
            raise ValueError(f"{label} must be a dict payload.") from exc
    if not isinstance(payload, dict):
        inner = getattr(payload, "payload", None)  # e.g. an ImportReport
        if isinstance(inner, dict):
            payload = inner
        else:
            raise ValueError(f"{label} must be a dict payload.")
    if "by_level" not in payload and isinstance(payload.get("payload"), dict):
        return payload["payload"]
    return payload


def _level_totals(payload: dict, label: str) -> tuple[dict, float]:
    by_level = payload.get("by_level")
    if not isinstance(by_level, dict):
        raise ValueError(f"{label} requires a by_level mapping.")
    totals = {}
    for level, value in by_level.items():
        if (type(value) not in (int, float) or not math.isfinite(value) or value < 0):
            raise ValueError(f"{label} by_level[{level!r}] must be finite and non-negative.")
        totals[str(level)] = float(value)
    total = math.fsum(totals.values())
    if "total_headcount" in payload:
        given = payload["total_headcount"]
        if (type(given) not in (int, float) or given < 0
                or not math.isclose(given, total, rel_tol=1e-14, abs_tol=1e-9)):
            raise ValueError(f"{label} total_headcount must match the level sum.")
    return totals, total


def compare_datasets(a: dict, b: dict) -> dict:
    """Compare two snapshot payloads: ``{total_a, total_b, delta_total, by_level_delta}``.

    Deltas are ``b - a``. Levels absent from one side count as 0.
    ``by_level_delta`` follows ``OCCUPATIONAL_LEVELS`` order, then any
    extra levels alphabetically. Payloads wrapped by
    :func:`get_dataset` (with a ``payload`` key), exported JSON text,
    and reports exposing a ``payload`` are also accepted.
    """
    payload_a = _unwrap_payload(a, "a")
    payload_b = _unwrap_payload(b, "b")
    totals_a, total_a = _level_totals(payload_a, "a")
    totals_b, total_b = _level_totals(payload_b, "b")

    levels = [lvl for lvl in OCCUPATIONAL_LEVELS if lvl in totals_a or lvl in totals_b]
    levels += sorted((set(totals_a) | set(totals_b)) - set(levels))
    by_level_delta = {
        level: _clean_number(totals_b.get(level, 0.0) - totals_a.get(level, 0.0))
        for level in levels
    }
    return {
        "total_a": _clean_number(total_a),
        "total_b": _clean_number(total_b),
        "delta_total": _clean_number(total_b - total_a),
        "by_level_delta": by_level_delta,
    }
