"""Tests for equity_insights.dataio (templates, importers, contracts).

All database access uses tmp SQLite files / in-memory connections.
Row numbers asserted here follow the documented convention: CSV file
line numbers (header = 1, first data row = 2, file-level = 0).
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from equity_insights.dataio import (
    EXPORT_SCHEMA_VERSION,
    INTEGRATION_CONTRACT,
    TEMPLATE_VERSION,
    ImportIssue,
    ImportReport,
    compare_datasets,
    export_dataset_json,
    get_dataset,
    import_dataset,
    list_datasets,
    map_levels,
    movements_template_csv,
    parse_column_mapping,
    preview_import,
    workforce_template_csv,
)
from equity_insights.synthetic import OCCUPATIONAL_LEVELS

SNAPSHOT_HEADER = "occupational_level,department,headcount"
MOVEMENTS_HEADER = (
    "period,occupational_level,opening,voluntary_exits,involuntary_exits,"
    "retirements,promotions_in,promotions_out,hires"
)


def _errors(report):
    return [i for i in report.issues if i.severity == "error"]


def _snapshot(rows):
    return SNAPSHOT_HEADER + "\n" + "\n".join(rows) + "\n"


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------

def test_template_version_and_headers():
    assert TEMPLATE_VERSION == "1.0"
    workforce = workforce_template_csv()
    lines = workforce.strip().splitlines()
    assert lines[0] == SNAPSHOT_HEADER
    assert len(lines) == 1 + 6

    movements = movements_template_csv()
    m_lines = movements.strip().splitlines()
    assert m_lines[0] == MOVEMENTS_HEADER
    assert len(m_lines) == 1 + 2
    # Templates are comment-free CSV.
    for text in (workforce, movements):
        assert "#" not in text
        assert '"' not in text


def test_workforce_template_round_trip():
    report = preview_import(workforce_template_csv())
    assert report.issues == []
    assert report.committed is False
    assert report.rows_total == 6
    assert report.rows_imported == 6
    assert report.duplicates == []

    # Hand sum of the six example headcounts: 6+22+58+124+96+46 = 352.
    assert report.payload is not None
    assert report.payload["kind"] == "workforce_snapshot"
    assert report.payload["total_headcount"] == 352
    assert report.payload["row_count"] == 6
    assert report.payload["by_level"] == {
        "Top management": 6,
        "Senior management": 22,
        "Professionally qualified": 58,
        "Skilled technical": 124,
        "Semi-skilled": 96,
        "Unskilled": 46,
    }
    assert set(report.payload["by_level"]) == set(OCCUPATIONAL_LEVELS)
    assert report.payload["by_department"] == {
        "Finance": 58,
        "Group Head Office": 28,
        "Housekeeping": 142,
        "Maintenance & Engineering": 124,
    }


def test_movements_template_round_trip():
    report = preview_import(movements_template_csv(), kind="workforce_movements")
    assert report.issues == []
    assert report.rows_total == 2
    assert report.rows_imported == 2
    assert report.payload["kind"] == "workforce_movements"
    assert report.payload["periods"] == ["2026-01"]
    assert report.payload["row_count"] == 2
    # Implied closings: 58-3-1-0-2+4+6=62 and 124-8-2-1-4+2+10=121.
    assert [r["closing_implied"] for r in report.payload["rows"]] == [62, 121]
    assert report.payload["closing_by_level"] == {
        "Professionally qualified": 62,
        "Skilled technical": 121,
    }
    assert report.payload["total_headcount"] == 62 + 121


# ---------------------------------------------------------------------------
# Preview validation errors
# ---------------------------------------------------------------------------

def test_preview_unknown_level_lists_suggestions():
    report = preview_import(_snapshot(["Chief Executive,Finance,3"]))
    errors = _errors(report)
    assert len(errors) == 1
    assert errors[0].column == "occupational_level"
    assert errors[0].row == 2
    for level in OCCUPATIONAL_LEVELS:
        assert level in errors[0].message
    # The bad row contributes nothing to the payload.
    assert report.payload["total_headcount"] == 0
    assert report.rows_imported == 0


def test_preview_negative_and_non_numeric_headcount():
    neg = preview_import(_snapshot(["Unskilled,Housekeeping,-4"]))
    assert any(
        i.column == "headcount" and "negative" in i.message for i in _errors(neg)
    )

    text = preview_import(_snapshot(["Unskilled,Housekeeping,many"]))
    assert any(
        i.column == "headcount" and "must be a number" in i.message
        for i in _errors(text)
    )


def test_preview_missing_values_are_errors_not_zero():
    report = preview_import(_snapshot([
        "Unskilled,Housekeeping,",
        "Semi-skilled,,5",
        ",Finance,5",
    ]))
    errors = _errors(report)
    assert {i.column for i in errors} >= {"headcount", "department", "occupational_level"}
    assert all("missing" in i.message for i in errors)
    assert report.rows_imported == 0
    assert report.payload["total_headcount"] == 0


def test_preview_duplicate_rows_reported():
    report = preview_import(_snapshot([
        "Unskilled,Housekeeping,10",
        "Semi-skilled,Housekeeping,5",
        "Unskilled,Housekeeping,7",
    ]))
    assert report.duplicates == [4]  # file line of the second occurrence
    dup_issues = [i for i in _errors(report) if "duplicate" in i.message]
    assert len(dup_issues) == 1
    assert dup_issues[0].row == 4
    # Only clean rows aggregate: 10 + 5.
    assert report.payload["total_headcount"] == 15
    assert report.rows_imported == 2


@pytest.mark.parametrize("pii_column", ["name", "id_number", "passport", "email", "phone"])
def test_preview_pii_columns_rejected(pii_column):
    csv_text = (
        f"occupational_level,department,headcount,{pii_column}\n"
        "Unskilled,Housekeeping,10,secret\n"
    )
    report = preview_import(csv_text)
    errors = _errors(report)
    assert any(i.column == pii_column and "personally identifiable" in i.message
               for i in errors)
    # PII data never reaches the payload.
    assert "secret" not in json.dumps(report.payload)


@pytest.mark.parametrize("evil", ["=1+1", "=SUM(A1:A2)", "+2+2", "@cmd"])
def test_preview_formula_injection_in_headcount(evil):
    report = preview_import(_snapshot([f"Unskilled,Housekeeping,{evil}"]))
    assert any(
        i.column == "headcount" and "formula" in i.message for i in _errors(report)
    )


def test_preview_formula_injection_in_department():
    report = preview_import(_snapshot(["Unskilled,=SUM(A1:A2),10"]))
    assert any(
        i.column == "department" and "formula" in i.message for i in _errors(report)
    )


def test_preview_empty_and_header_only():
    empty = preview_import("")
    assert _errors(empty)
    assert empty.payload is None
    assert empty.rows_total == 0

    blank = preview_import("   \n\n")
    assert _errors(blank)
    assert blank.payload is None

    header_only = preview_import(SNAPSHOT_HEADER + "\n")
    assert any("no data rows" in i.message for i in _errors(header_only))
    assert header_only.payload is None


def test_preview_missing_required_header():
    report = preview_import("occupational_level,headcount\nUnskilled,10\n")
    assert any(
        i.column == "department" and "missing required" in i.message
        for i in _errors(report)
    )
    assert report.payload is None
    assert report.rows_total == 1


def test_preview_malformed_row_extra_columns():
    report = preview_import(_snapshot(["Unskilled,Housekeeping,10,extra"]))
    assert any("malformed" in i.message for i in _errors(report))
    assert report.rows_imported == 0


def test_preview_bom_whitespace_and_case_insensitivity():
    csv_text = (
        "\ufeff Occupational_Level , DEPARTMENT , Headcount \n"
        "  unskilled , Housekeeping , 12 \n"
        "TOP MANAGEMENT,Group Head Office,2\n"
    )
    report = preview_import(csv_text)
    assert report.issues == []
    assert report.payload["by_level"] == {"Top management": 2, "Unskilled": 12}
    assert report.payload["total_headcount"] == 14


def test_preview_unknown_extra_column_is_warning_only():
    csv_text = (
        "occupational_level,department,headcount,notes\n"
        "Unskilled,Housekeeping,10,hello\n"
    )
    report = preview_import(csv_text)
    assert _errors(report) == []
    warnings = [i for i in report.issues if i.severity == "warning"]
    assert len(warnings) == 1
    assert warnings[0].column == "notes"
    assert report.payload["total_headcount"] == 10


def test_preview_input_too_large():
    big = "x" * (5 * 1024 * 1024 + 1)
    with pytest.raises(ValueError, match="input too large"):
        preview_import(big)


def test_preview_unknown_kind_raises():
    with pytest.raises(ValueError):
        preview_import(_snapshot([]), kind="payroll")


def test_preview_fractional_headcount_allowed():
    report = preview_import(_snapshot(["Unskilled,Housekeeping,10.5"]))
    assert report.issues == []
    assert report.payload["total_headcount"] == 10.5


# ---------------------------------------------------------------------------
# Movements validation
# ---------------------------------------------------------------------------

def test_movements_negative_implied_closing_is_error():
    csv_text = (
        MOVEMENTS_HEADER + "\n"
        "2026-01,Unskilled,10,8,4,2,0,3,1\n"  # 10-14-3+0+1 = -6
    )
    report = preview_import(csv_text, kind="workforce_movements")
    errors = _errors(report)
    assert any("implied closing" in i.message and "-6" in i.message for i in errors)
    assert report.rows_imported == 0


def test_movements_missing_and_negative_flows():
    csv_text = (
        MOVEMENTS_HEADER + "\n"
        "2026-01,Unskilled,10,,0,0,0,0,-2\n"
    )
    report = preview_import(csv_text, kind="workforce_movements")
    errors = _errors(report)
    assert any(i.column == "voluntary_exits" and "missing" in i.message for i in errors)
    assert any(i.column == "hires" and "negative" in i.message for i in errors)


def test_movements_duplicate_period_level():
    row = "2026-01,Unskilled,10,1,0,0,0,0,1"
    csv_text = MOVEMENTS_HEADER + "\n" + row + "\n" + row + "\n"
    report = preview_import(csv_text, kind="workforce_movements")
    assert report.duplicates == [3]
    assert report.rows_imported == 1


def test_movements_periods_sorted():
    csv_text = (
        MOVEMENTS_HEADER + "\n"
        "2026-02,Unskilled,11,1,0,0,0,0,1\n"
        "2026-01,Unskilled,10,1,0,0,0,0,1\n"
        "2026-01,Semi-skilled,5,0,0,0,0,0,0\n"
    )
    report = preview_import(csv_text, kind="workforce_movements")
    assert report.issues == []
    assert report.payload["periods"] == ["2026-01", "2026-02"]


# ---------------------------------------------------------------------------
# Import: commit, rollback-on-error, duplicates (tmp sqlite only)
# ---------------------------------------------------------------------------

def test_import_commit_get_and_list(tmp_path):
    db_path = tmp_path / "imports.db"
    report = import_dataset(
        workforce_template_csv(), "demo-2026", db_path=str(db_path)
    )
    assert report.committed is True
    assert report.rows_imported == 6
    assert report.payload["total_headcount"] == 352

    stored = get_dataset("demo-2026", db_path=str(db_path))
    assert stored is not None
    assert stored["name"] == "demo-2026"
    assert stored["kind"] == "workforce_snapshot"
    assert stored["source"] == "csv_import"
    assert stored["created_at"]
    assert stored["payload"] == report.payload

    listed = list_datasets(db_path=str(db_path))
    assert [d["name"] for d in listed] == ["demo-2026"]
    assert listed[0]["payload"]["total_headcount"] == 352


def test_import_rollback_on_error_db_unchanged(tmp_path):
    db_path = tmp_path / "imports.db"
    good = import_dataset(
        _snapshot(["Unskilled,Housekeeping,10"]), "good", db_path=db_path
    )
    assert good.committed is True
    before = list_datasets(db_path=db_path)

    bad = import_dataset(
        _snapshot(["Unskilled,Housekeeping,-1"]),
        "bad",
        db_path=db_path,
    )
    assert bad.committed is False
    assert bad.payload is None
    assert bad.rows_imported == 0
    assert bad.rows_total == 1
    assert _errors(bad)

    after = list_datasets(db_path=db_path)
    assert [d["name"] for d in after] == [d["name"] for d in before]
    assert get_dataset("bad", db_path=db_path) is None


def test_import_invalid_does_not_create_dataset_on_fresh_db(tmp_path):
    db_path = tmp_path / "fresh.db"
    report = import_dataset(
        _snapshot(["Nonsense Level,Finance,3"]), "nope", db_path=db_path
    )
    assert report.committed is False
    assert list_datasets(db_path=db_path) == []


def test_import_duplicate_name_raises(tmp_path):
    db_path = tmp_path / "imports.db"
    csv_text = _snapshot(["Unskilled,Housekeeping,10"])
    assert import_dataset(csv_text, "dup", db_path=db_path).committed is True
    with pytest.raises(ValueError, match="duplicate"):
        import_dataset(csv_text, "dup", db_path=db_path)
    # Original row untouched.
    assert get_dataset("dup", db_path=db_path)["payload"]["total_headcount"] == 10


def test_import_commit_false_is_dry_run(tmp_path):
    db_path = tmp_path / "imports.db"
    report = import_dataset(
        workforce_template_csv(), "dry", db_path=db_path, commit=False
    )
    assert report.committed is False
    assert report.payload is not None
    assert report.payload["total_headcount"] == 352
    assert report.rows_imported == 6
    assert list_datasets(db_path=db_path) == []


def test_import_with_caller_connection():
    conn = sqlite3.connect(":memory:")
    try:
        report = import_dataset(
            _snapshot(["Unskilled,Housekeeping,4"]), "mem", conn=conn
        )
        assert report.committed is True
        stored = get_dataset("mem", conn=conn)
        assert stored["payload"]["total_headcount"] == 4
        assert [d["name"] for d in list_datasets(conn=conn)] == ["mem"]
        # Caller-owned connection is not closed by the importer.
        assert conn.execute("SELECT 1").fetchone()[0] == 1
    finally:
        conn.close()


def test_get_missing_dataset_returns_none(tmp_path):
    assert get_dataset("nope", db_path=tmp_path / "x.db") is None
    assert list_datasets(db_path=tmp_path / "x.db") == []


def test_import_empty_name_raises(tmp_path):
    with pytest.raises(ValueError):
        import_dataset(workforce_template_csv(), "  ", db_path=tmp_path / "x.db")


def test_import_movements_round_trip(tmp_path):
    db_path = tmp_path / "imports.db"
    report = import_dataset(
        movements_template_csv(), "moves",
        kind="workforce_movements", db_path=db_path,
    )
    assert report.committed is True
    stored = get_dataset("moves", db_path=db_path)
    assert stored["kind"] == "workforce_movements"
    assert stored["payload"]["periods"] == ["2026-01"]
    assert stored["payload"]["rows"][0]["closing_implied"] == 62


def test_import_movements_identity_error_blocks_commit(tmp_path):
    db_path = tmp_path / "imports.db"
    csv_text = (
        MOVEMENTS_HEADER + "\n"
        "2026-01,Unskilled,2,5,0,0,0,0,0\n"  # implied closing -3
    )
    report = import_dataset(
        csv_text, "bad-moves", kind="workforce_movements", db_path=db_path
    )
    assert report.committed is False
    assert report.payload is None
    assert list_datasets(db_path=db_path) == []


# ---------------------------------------------------------------------------
# Compare / export
# ---------------------------------------------------------------------------

def test_compare_datasets_hand_case():
    a = {
        "kind": "workforce_snapshot",
        "by_level": {"Top management": 6, "Unskilled": 46},
        "by_department": {},
        "total_headcount": 52,
        "row_count": 2,
    }
    b = {
        "kind": "workforce_snapshot",
        "by_level": {"Top management": 6, "Semi-skilled": 96, "Unskilled": 40},
        "by_department": {},
        "total_headcount": 142,
        "row_count": 3,
    }
    result = compare_datasets(a, b)
    assert result == {
        "total_a": 52,
        "total_b": 142,
        "delta_total": 90,
        "by_level_delta": {
            "Top management": 0,
            "Semi-skilled": 96,
            "Unskilled": -6,
        },
    }


def test_compare_datasets_accepts_get_dataset_wrapper():
    a = {"payload": {"by_level": {"Unskilled": 10}, "total_headcount": 10}}
    b = {"by_level": {"Unskilled": 15}, "total_headcount": 15}
    result = compare_datasets(a, b)
    assert result["delta_total"] == 5
    assert result["by_level_delta"] == {"Unskilled": 5}


def test_export_dataset_json_schema_version():
    payload = preview_import(workforce_template_csv()).payload
    original = dict(payload)
    text = export_dataset_json(payload)
    exported = json.loads(text)
    assert exported["schema_version"] == EXPORT_SCHEMA_VERSION == "1.0"
    assert exported["kind"] == "workforce_snapshot"
    assert exported["total_headcount"] == 352
    assert exported["by_level"]["Skilled technical"] == 124
    # Input payload not mutated.
    assert payload == original
    assert "schema_version" not in payload


# ---------------------------------------------------------------------------
# Contracts / map_levels
# ---------------------------------------------------------------------------

def test_integration_contract_shape():
    assert INTEGRATION_CONTRACT["contract"] == "equity-insights-integration"
    assert INTEGRATION_CONTRACT["version"] == "1.0"
    assert INTEGRATION_CONTRACT["principles"] == ["aggregate-only", "no PII", "versioned"]
    names = {d["name"]: d for d in INTEGRATION_CONTRACT["datasets"]}
    assert set(names) == {"workforce_snapshot", "workforce_movements"}
    for entry in names.values():
        assert entry["schema_version"] == "1.0"
        assert entry["fields"]
    snapshot_fields = {f["name"] for f in names["workforce_snapshot"]["fields"]}
    assert snapshot_fields == {"occupational_level", "department", "headcount"}


def test_map_levels_canonicalises_case_insensitively():
    rows = [
        {"occupational_level": "top management", "headcount": 1},
        {"occupational_level": "  SKILLED   technical ", "headcount": 2},
        {"occupational_level": "Tier 1", "headcount": 3},
        {"occupational_level": "Custom Level", "headcount": 4},
    ]
    mapped = map_levels(rows, {"tier 1": "unskilled"})
    assert mapped[0]["occupational_level"] == "Top management"
    assert mapped[1]["occupational_level"] == "Skilled technical"
    assert mapped[2]["occupational_level"] == "Unskilled"
    # Unknown levels are kept for the caller to report via preview.
    assert mapped[3]["occupational_level"] == "Custom Level"
    # Inputs are not mutated.
    assert rows[0]["occupational_level"] == "top management"
    assert rows[2]["occupational_level"] == "Tier 1"


def test_map_levels_plain_strings_and_level_key():
    assert map_levels(["semi-skilled".replace("semi-skilled", "Semi-Skilled"), "Other"], {}) == [
        "Semi-skilled", "Other"
    ]
    rows = [{"level": "unskilled", "n": 1}]
    assert map_levels(rows, {})[0]["level"] == "Unskilled"


def test_parse_column_mapping_normalises_and_delegates():
    cleaned = parse_column_mapping({"Tier 1": "top management", "Other": "whatever"})
    assert cleaned == {"Tier 1": "Top management", "Other": "whatever"}

    rows = [{"occupational_level": "Tier 1"}]
    assert parse_column_mapping(rows, {"Tier 1": "Unskilled"})[0]["occupational_level"] == "Unskilled"


def test_issue_severity_validated():
    with pytest.raises(ValueError):
        ImportIssue(row=2, column="headcount", message="x", severity="fatal")
    ok = ImportIssue(row=2, column="headcount", message="x", severity="warning")
    assert ok.severity == "warning"
    report = ImportReport(dataset_name="t", kind="workforce_snapshot")
    assert report.issues == [] and report.duplicates == [] and report.payload is None
