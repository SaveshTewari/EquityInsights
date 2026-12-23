"""Independent QA (v0.2) for data import, SQLite v2, backup/restore, evidence.

Hand-computed expectations:
* Snapshot CSV (canonical levels): Skilled technical 100 + Semi-skilled 50
  -> total_headcount 150, by_level exactly those values, 2 rows.
* Template snapshot sums to 352 (6+22+58+124+96+46).
* Movements hand rows below imply closings 121 and 96 (total 217).
* Compare A(total 150) -> B(total 160): delta_total +10,
  Skilled technical +20, Semi-skilled -10 (deltas are b - a).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

pytest.importorskip("equity_insights.app.db", reason="equity_insights.app.db not yet available")

from equity_insights.app import db  # noqa: E402

SNAPSHOT_HEADER = "occupational_level,department,headcount"
SNAPSHOT_CSV = (
    SNAPSHOT_HEADER + "\n"
    "Skilled technical,Department A,100\n"
    "Semi-skilled,Department B,50\n"
)
SNAPSHOT_CSV_B = (
    SNAPSHOT_HEADER + "\n"
    "Skilled technical,Department A,120\n"
    "Semi-skilled,Department B,40\n"
)
INVALID_SNAPSHOT_CSV = (
    SNAPSHOT_HEADER + "\n"
    "Skilled technical,Department A,-5\n"
    "Semi-skilled,Department B,not-a-number\n"
)

MOVEMENTS_HEADER = (
    "period,occupational_level,opening,voluntary_exits,involuntary_exits,"
    "retirements,promotions_in,promotions_out,hires"
)
# Row 1: 124 -8 -2 -1 -4 +2 +10 = 121.  Row 2: 96 -5 -1 -2 -2 +4 +6 = 96.
MOVEMENTS_CSV = (
    MOVEMENTS_HEADER + "\n"
    "2026-01,Skilled technical,124,8,2,1,2,4,10\n"
    "2026-01,Semi-skilled,96,5,1,2,4,2,6\n"
)
# Identity violation: implied closing = 10 - 20 = -10 < 0.
MOVEMENTS_IDENTITY_VIOLATION_CSV = (
    MOVEMENTS_HEADER + "\n"
    "2026-01,Skilled technical,10,20,0,0,0,0,0\n"
)


def _importers():
    return pytest.importorskip(
        "equity_insights.dataio.importers",
        reason="equity_insights.dataio.importers not yet available (teammate pending)",
    )


def _templates():
    return pytest.importorskip(
        "equity_insights.dataio.templates",
        reason="equity_insights.dataio.templates not yet available (teammate pending)",
    )


def _errors(report):
    issues = getattr(report, "issues", None)
    if issues is None and isinstance(report, dict):
        issues = report.get("issues", [])
    return [i for i in (issues or []) if getattr(i, "severity", "error") == "error"]


def _issue_text(report):
    parts = []
    for issue in getattr(report, "issues", []) or []:
        parts.append(
            f"row={getattr(issue, 'row', '?')} col={getattr(issue, 'column', '')!r} "
            f"msg={getattr(issue, 'message', issue)!r} sev={getattr(issue, 'severity', '')}"
        )
    return " | ".join(parts)


# ===========================================================================
# Templates + preview/import (equity_insights.dataio)
# ===========================================================================

def test_workforce_template_round_trips_with_hand_total_352():
    templates = _templates()
    importers = _importers()
    text = templates.workforce_template_csv()
    assert isinstance(text, str)
    assert text.splitlines()[0] == SNAPSHOT_HEADER
    report = importers.preview_import(text, kind="workforce_snapshot")
    assert _errors(report) == [], _issue_text(report)
    assert report.committed is False  # preview never writes
    # Hand sum of the six documented example rows: 6+22+58+124+96+46 = 352.
    assert report.payload["total_headcount"] == 352
    assert report.payload["row_count"] == 6
    assert report.rows_imported == 6


def test_movements_template_round_trips_with_hand_closing_total():
    templates = _templates()
    importers = _importers()
    text = templates.movements_template_csv()
    assert text.splitlines()[0] == MOVEMENTS_HEADER
    report = importers.preview_import(text, kind="workforce_movements")
    assert _errors(report) == [], _issue_text(report)
    # Implied closings: (58-3-1-0-2+4+6)=62 and (124-8-2-1-4+2+10)=121 -> 183.
    assert report.payload["total_headcount"] == 183
    assert report.payload["closing_by_level"] == {
        "Professionally qualified": 62, "Skilled technical": 121}
    assert report.payload["opening_by_level"] == {
        "Professionally qualified": 58, "Skilled technical": 124}


def test_import_valid_snapshot_hand_totals_and_get_list(tmp_path):
    importers = _importers()
    db_path = tmp_path / "imported.db"
    report = importers.import_dataset(
        SNAPSHOT_CSV, "qa-snapshot-a", kind="workforce_snapshot",
        db_path=str(db_path), commit=True)
    assert report.committed is True
    assert report.rows_imported == 2 and report.rows_total == 2
    assert _errors(report) == [], _issue_text(report)
    assert report.payload["total_headcount"] == 150
    assert report.payload["by_level"] == {"Skilled technical": 100, "Semi-skilled": 50}
    assert report.payload["by_department"] == {"Department A": 100, "Department B": 50}

    stored = importers.get_dataset("qa-snapshot-a", db_path=str(db_path))
    assert stored is not None
    assert stored["kind"] == "workforce_snapshot"
    assert stored["payload"]["total_headcount"] == 150
    assert stored["payload"]["by_level"] == {"Skilled technical": 100, "Semi-skilled": 50}

    listed = importers.list_datasets(db_path=str(db_path))
    assert [d["name"] for d in listed] == ["qa-snapshot-a"]

    # Unknown dataset -> None at library level (API maps this to 404).
    assert importers.get_dataset("qa-no-such-dataset", db_path=str(db_path)) is None


def test_preview_and_dry_run_commit_nothing(tmp_path):
    importers = _importers()
    db_path = tmp_path / "preview.db"
    preview = importers.preview_import(SNAPSHOT_CSV, kind="workforce_snapshot")
    assert preview.committed is False
    assert preview.payload["total_headcount"] == 150
    assert importers.list_datasets(db_path=str(db_path)) == []

    dry = importers.import_dataset(
        SNAPSHOT_CSV, "qa-dry-run", kind="workforce_snapshot",
        db_path=str(db_path), commit=False)
    assert dry.committed is False
    assert dry.payload["total_headcount"] == 150
    assert importers.list_datasets(db_path=str(db_path)) == []
    assert importers.get_dataset("qa-dry-run", db_path=str(db_path)) is None


def test_import_invalid_rows_committed_false_and_db_empty(tmp_path):
    importers = _importers()
    db_path = tmp_path / "invalid.db"
    report = importers.import_dataset(
        INVALID_SNAPSHOT_CSV, "qa-invalid", kind="workforce_snapshot",
        db_path=str(db_path), commit=True)
    assert report.committed is False
    assert report.payload is None
    assert report.rows_imported == 0
    errors = _errors(report)
    assert len(errors) >= 2, _issue_text(report)  # negative row AND non-numeric row
    # DB holds no datasets after the refused import.
    assert importers.list_datasets(db_path=str(db_path)) == []
    assert importers.get_dataset("qa-invalid", db_path=str(db_path)) is None


def test_import_missing_value_is_error_not_zero(tmp_path):
    importers = _importers()
    db_path = tmp_path / "missing.db"
    csv_text = SNAPSHOT_HEADER + "\nSkilled technical,Department A,\n"
    report = importers.import_dataset(
        csv_text, "qa-missing", kind="workforce_snapshot",
        db_path=str(db_path), commit=True)
    assert report.committed is False
    assert importers.list_datasets(db_path=str(db_path)) == []


def test_import_duplicate_name_raises_and_original_unchanged(tmp_path):
    importers = _importers()
    db_path = tmp_path / "dup.db"
    first = importers.import_dataset(
        SNAPSHOT_CSV, "qa-dup-dataset", kind="workforce_snapshot",
        db_path=str(db_path), commit=True)
    assert first.committed is True
    with pytest.raises(ValueError, match="(?i)duplicate"):
        importers.import_dataset(
            SNAPSHOT_CSV_B, "qa-dup-dataset", kind="workforce_snapshot",
            db_path=str(db_path), commit=True)
    stored = importers.get_dataset("qa-dup-dataset", db_path=str(db_path))
    assert stored["payload"]["total_headcount"] == 150  # B (160) did not overwrite


def test_import_duplicate_rows_within_file_rejected(tmp_path):
    importers = _importers()
    db_path = tmp_path / "duprows.db"
    csv_text = (
        SNAPSHOT_HEADER + "\n"
        "Skilled technical,Department A,100\n"
        "Skilled technical,Department A,50\n"
    )
    report = importers.import_dataset(
        csv_text, "qa-dup-rows", kind="workforce_snapshot",
        db_path=str(db_path), commit=True)
    assert report.committed is False
    assert report.duplicates, _issue_text(report)
    assert importers.list_datasets(db_path=str(db_path)) == []


def test_import_unknown_level_and_pii_column_rejected(tmp_path):
    importers = _importers()
    db_path = tmp_path / "badlevel.db"
    bad_level = SNAPSHOT_HEADER + "\nWizard level,Department A,10\n"
    report = importers.import_dataset(
        bad_level, "qa-bad-level", kind="workforce_snapshot",
        db_path=str(db_path), commit=True)
    assert report.committed is False
    assert "unknown occupational_level" in _issue_text(report)

    pii_csv = (
        "occupational_level,department,headcount,email\n"
        "Skilled technical,Department A,10,person@example.com\n"
    )
    report2 = importers.import_dataset(
        pii_csv, "qa-pii", kind="workforce_snapshot",
        db_path=str(db_path), commit=True)
    assert report2.committed is False
    assert "personally identifiable" in _issue_text(report2)
    assert importers.list_datasets(db_path=str(db_path)) == []


def test_import_formula_cell_rejected(tmp_path):
    importers = _importers()
    db_path = tmp_path / "formula.db"
    csv_text = SNAPSHOT_HEADER + "\nSkilled technical,=cmd,10\n"
    report = importers.import_dataset(
        csv_text, "qa-formula", kind="workforce_snapshot",
        db_path=str(db_path), commit=True)
    assert report.committed is False
    assert "formula" in _issue_text(report).lower()


def test_import_unknown_kind_raises(tmp_path):
    importers = _importers()
    with pytest.raises(ValueError):
        importers.preview_import(SNAPSHOT_CSV, kind="qa-no-such-kind")
    with pytest.raises(ValueError):
        importers.import_dataset(
            SNAPSHOT_CSV, "qa-kind", kind="qa-no-such-kind",
            db_path=str(tmp_path / "kind.db"), commit=True)


def test_movements_valid_import_implied_closings(tmp_path):
    importers = _importers()
    db_path = tmp_path / "movements.db"
    report = importers.import_dataset(
        MOVEMENTS_CSV, "qa-movements", kind="workforce_movements",
        db_path=str(db_path), commit=True)
    assert report.committed is True, _issue_text(report)
    payload = report.payload
    assert payload["closing_by_level"] == {"Skilled technical": 121, "Semi-skilled": 96}
    assert payload["opening_by_level"] == {"Skilled technical": 124, "Semi-skilled": 96}
    assert payload["total_headcount"] == 217  # 121 + 96 implied closing
    assert payload["periods"] == ["2026-01"]
    rows = {r["occupational_level"]: r for r in payload["rows"]}
    assert rows["Skilled technical"]["closing_implied"] == 121
    assert rows["Semi-skilled"]["closing_implied"] == 96


def test_movements_identity_violation_caught_and_db_unchanged(tmp_path):
    importers = _importers()
    db_path = tmp_path / "movements-bad.db"
    good = importers.import_dataset(
        MOVEMENTS_CSV, "qa-movements-good", kind="workforce_movements",
        db_path=str(db_path), commit=True)
    assert good.committed is True

    bad = importers.import_dataset(
        MOVEMENTS_IDENTITY_VIOLATION_CSV, "qa-movements-bad",
        kind="workforce_movements", db_path=str(db_path), commit=True)
    assert bad.committed is False
    assert bad.payload is None and bad.rows_imported == 0
    text = _issue_text(bad).lower()
    assert "closing" in text and "negative" in text, _issue_text(bad)
    # Pre-existing good dataset untouched; bad one absent.
    names = [d["name"] for d in importers.list_datasets(db_path=str(db_path))]
    assert names == ["qa-movements-good"]


def test_compare_datasets_deltas_hand(tmp_path):
    importers = _importers()
    db_path = tmp_path / "compare.db"
    importers.import_dataset(SNAPSHOT_CSV, "qa-cmp-a", kind="workforce_snapshot",
                             db_path=str(db_path), commit=True)
    importers.import_dataset(SNAPSHOT_CSV_B, "qa-cmp-b", kind="workforce_snapshot",
                             db_path=str(db_path), commit=True)
    payload_a = importers.get_dataset("qa-cmp-a", db_path=str(db_path))["payload"]
    payload_b = importers.get_dataset("qa-cmp-b", db_path=str(db_path))["payload"]

    # Deltas are b - a: total 160-150=+10; Skilled 120-100=+20; Semi 40-50=-10.
    result = importers.compare_datasets(payload_a, payload_b)
    assert result["total_a"] == 150 and result["total_b"] == 160
    assert result["delta_total"] == 10
    assert result["by_level_delta"] == {"Skilled technical": 20, "Semi-skilled": -10}

    # Reverse direction flips every sign.
    reverse = importers.compare_datasets(payload_b, payload_a)
    assert reverse["delta_total"] == -10
    assert reverse["by_level_delta"]["Skilled technical"] == -20
    assert reverse["by_level_delta"]["Semi-skilled"] == 10

    # Wrapped get_dataset() records (with a "payload" key) are also accepted.
    wrapped_a = importers.get_dataset("qa-cmp-a", db_path=str(db_path))
    wrapped_b = importers.get_dataset("qa-cmp-b", db_path=str(db_path))
    assert importers.compare_datasets(wrapped_a, wrapped_b)["delta_total"] == 10


def test_export_dataset_json_is_versioned_and_round_trips(tmp_path):
    importers = _importers()
    db_path = tmp_path / "export.db"
    importers.import_dataset(SNAPSHOT_CSV, "qa-export", kind="workforce_snapshot",
                             db_path=str(db_path), commit=True)
    payload = importers.get_dataset("qa-export", db_path=str(db_path))["payload"]
    text = importers.export_dataset_json(payload)
    exported = json.loads(text)
    assert exported["kind"] == "workforce_snapshot"
    assert exported["total_headcount"] == 150
    assert exported["schema_version"]  # versioned export surface
    assert "schema_version" not in payload  # input not mutated


# ===========================================================================
# SQLite v2 (equity_insights.app.db): save-no-overwrite, migration
# ===========================================================================

def test_db_save_dataset_and_snapshot_never_overwrite(db_path, monkeypatch):
    monkeypatch.setenv("EQUITY_INSIGHTS_DB", str(db_path))
    db.init_db()
    assert db.save_dataset("qa-ds", "workforce_snapshot",
                           {"marker": "ORIGINAL150", "total": 150}) is True
    assert db.save_dataset("qa-ds", "workforce_snapshot",
                           {"marker": "OVERWRITE999", "total": 999}) is False
    stored = db.get_dataset("qa-ds")
    assert stored is not None and stored["payload"]["marker"] == "ORIGINAL150"
    assert stored["payload"]["total"] == 150
    assert stored["kind"] == "workforce_snapshot"
    assert [d["name"] for d in db.list_datasets()] == ["qa-ds"]
    assert db.get_dataset("qa-no-such") is None

    assert db.save_snapshot("qa-snap", {"marker": "SNAP1", "total": 7}) is True
    assert db.save_snapshot("qa-snap", {"marker": "SNAP2", "total": 8}) is False
    snap = db.get_snapshot("qa-snap")
    assert snap["payload"] == {"marker": "SNAP1", "total": 7}
    assert [s["name"] for s in db.list_snapshots()] == ["qa-snap"]

    # v0.1 scenario contract still holds under the v2 schema.
    assert db.save_scenario("qa-scen", {"v": 1}) is True
    assert db.save_scenario("qa-scen", {"v": 2}) is False
    assert db.get_scenario("qa-scen")["payload"] == {"v": 1}


def _build_v1_db(path: Path) -> None:
    """Create a database with exactly the v0.1 schema (no archived_at, uv=0)."""
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            "CREATE TABLE scenarios (name TEXT PRIMARY KEY, "
            "payload_json TEXT NOT NULL, created_at TEXT NOT NULL)")
        conn.execute(
            "CREATE TABLE regulatory_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "action TEXT NOT NULL, package_id TEXT, created_at TEXT NOT NULL)")
        conn.execute(
            "INSERT INTO scenarios (name, payload_json, created_at) VALUES (?, ?, ?)",
            ("legacy-qa", json.dumps({"legacy": True, "total": 150}),
             "2026-01-01T00:00:00+00:00"))
        conn.execute(
            "INSERT INTO regulatory_audit (action, package_id, created_at) "
            "VALUES (?, ?, ?)",
            ("activate", "legacy-pkg", "2026-01-01T00:00:00+00:00"))
        conn.commit()
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
    finally:
        conn.close()


def test_v1_to_v2_migration_preserves_scenario_row(tmp_path, monkeypatch):
    v1_path = tmp_path / "legacy.db"
    _build_v1_db(v1_path)
    monkeypatch.setenv("EQUITY_INSIGHTS_DB", str(v1_path))

    # Pre-migration: a genuine v1 file reports version 0.
    assert db.schema_version(str(v1_path)) == 0

    db.init_db()  # migration entry point

    assert db.schema_version(str(v1_path)) == 2
    assert db.schema_version() == 2  # env-resolved path agrees

    # Raw pragma + table inventory, independent of db helpers.
    conn = sqlite3.connect(str(v1_path))
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"scenarios", "regulatory_audit", "datasets", "snapshots"} <= tables
        columns = [r[1] for r in conn.execute("PRAGMA table_info(scenarios)")]
        assert "archived_at" in columns  # v2 nullable column added in place
        raw_payload = conn.execute(
            "SELECT payload_json FROM scenarios WHERE name = 'legacy-qa'"
        ).fetchone()[0]
        assert json.loads(raw_payload) == {"legacy": True, "total": 150}
        audit_rows = conn.execute(
            "SELECT action, package_id FROM regulatory_audit").fetchall()
        assert audit_rows == [("activate", "legacy-pkg")]  # audit preserved too
    finally:
        conn.close()

    # Public read path preserves the row unchanged.
    row = db.get_scenario("legacy-qa")
    assert row is not None and row["payload"] == {"legacy": True, "total": 150}

    status = db.database_status(str(v1_path))
    assert status["schema_version"] == 2
    assert status["integrity_ok"] is True
    assert {"scenarios", "datasets", "snapshots"} <= set(status["tables"])

    # Idempotent: a second init changes nothing.
    db.init_db()
    assert db.schema_version(str(v1_path)) == 2
    assert db.get_scenario("legacy-qa")["payload"] == {"legacy": True, "total": 150}


def test_db_status_missing_and_corrupt(tmp_path):
    missing = tmp_path / "does-not-exist.db"
    assert db.schema_version(str(missing)) == 0
    assert db.integrity_check(str(missing)) is False
    status = db.database_status(str(missing))
    assert status["schema_version"] == 0 and status["tables"] == []
    assert status["integrity_ok"] is False

    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"this is not a sqlite database at all")
    assert db.schema_version(str(corrupt)) == 0
    assert db.integrity_check(str(corrupt)) is False


# ===========================================================================
# Backup / restore (equity_insights.app.backup)
# ===========================================================================

def _backup_module():
    return pytest.importorskip(
        "equity_insights.app.backup",
        reason="equity_insights.app.backup not yet available (teammate pending)",
    )


def _seeded_source_db(path, monkeypatch):
    monkeypatch.setenv("EQUITY_INSIGHTS_DB", str(path))
    db.init_db()
    assert db.save_scenario("qa-backup-probe", {"v": 1, "total": 150}) is True
    assert db.save_dataset("qa-backup-ds", "workforce_snapshot",
                           {"total": 150}) is True
    return path


def test_backup_restore_round_trip_data_equality(tmp_path, monkeypatch):
    backup_mod = _backup_module()
    src = _seeded_source_db(tmp_path / "src.db", monkeypatch)
    dest_backup = tmp_path / "backups" / "qa-backup.db"

    info = backup_mod.backup_database(str(dest_backup), str(src))
    assert dest_backup.exists() and dest_backup.stat().st_size > 0
    assert info["integrity_ok"] is True
    assert info["schema_version"] == 2
    assert info["sha256"] and info["size_bytes"] == dest_backup.stat().st_size

    verified = backup_mod.verify_backup(str(dest_backup))
    assert verified["valid"] is True
    assert verified["exists"] is True and verified["integrity_ok"] is True
    assert verified["sha256"] == info["sha256"]
    assert verified["schema_version"] == 2

    restored_path = tmp_path / "restored.db"
    result = backup_mod.restore_database(str(dest_backup), str(restored_path))
    assert result["integrity_ok"] is True
    assert restored_path.exists()

    # Data equality through the public db layer on the restored file.
    monkeypatch.setenv("EQUITY_INSIGHTS_DB", str(restored_path))
    scen = db.get_scenario("qa-backup-probe")
    assert scen is not None and scen["payload"] == {"v": 1, "total": 150}
    ds = db.get_dataset("qa-backup-ds")
    assert ds is not None and ds["payload"] == {"total": 150}
    assert ds["kind"] == "workforce_snapshot"


def test_restore_over_existing_db_takes_pre_restore_snapshot(tmp_path, monkeypatch):
    backup_mod = _backup_module()
    src = _seeded_source_db(tmp_path / "src2.db", monkeypatch)
    backup_file = tmp_path / "b2.db"
    backup_mod.backup_database(str(backup_file), str(src))

    target = tmp_path / "target.db"
    monkeypatch.setenv("EQUITY_INSIGHTS_DB", str(target))
    db.init_db()
    assert db.save_scenario("qa-target-only", {"old": True}) is True

    result = backup_mod.restore_database(str(backup_file), str(target))
    pre = result["pre_restore_backup"]
    assert pre and str(tmp_path) in pre
    from pathlib import Path as _P

    assert _P(pre).exists()
    assert backup_mod.verify_backup(pre)["valid"] is True

    scen = db.get_scenario("qa-backup-probe")
    assert scen is not None and scen["payload"]["total"] == 150
    assert db.get_scenario("qa-target-only") is None  # replaced by the restore


def test_corrupt_backup_refused_and_target_untouched(tmp_path, monkeypatch):
    backup_mod = _backup_module()
    corrupt = tmp_path / "corrupt-backup.db"
    corrupt.write_bytes(b"definitely not sqlite\x00\x01\x02")

    verified = backup_mod.verify_backup(str(corrupt))
    assert verified["valid"] is False

    target = _seeded_source_db(tmp_path / "victim.db", monkeypatch)
    with pytest.raises(ValueError):
        backup_mod.restore_database(str(corrupt), str(target))

    # Target still holds its sentinel row (env still points at it).
    scen = db.get_scenario("qa-backup-probe")
    assert scen is not None and scen["payload"] == {"v": 1, "total": 150}

    # Missing source is refused the same way.
    with pytest.raises(ValueError):
        backup_mod.restore_database(str(tmp_path / "no-such-backup.db"), str(target))
    assert db.get_scenario("qa-backup-probe") is not None


def test_backup_path_traversal_refused(tmp_path, monkeypatch):
    backup_mod = _backup_module()
    src = _seeded_source_db(tmp_path / "src3.db", monkeypatch)
    # Relative traversal escapes cwd/project roots -> ValueError, no file.
    escape_target = (tmp_path.parent / "qa-evil-backup.db")
    with pytest.raises(ValueError):
        backup_mod.backup_database("../qa-evil-backup.db", str(src))
    assert not (tmp_path.parent.parent / "qa-evil-backup.db").exists()
    assert not escape_target.exists()
    # Verify similarly refuses escaping paths outright.
    with pytest.raises(ValueError):
        backup_mod.verify_backup("../../etc/passwd")
    # Dest == source is refused.
    with pytest.raises(ValueError):
        backup_mod.backup_database(str(src), str(src))


# ===========================================================================
# Evidence store (equity_insights.evidence.store)
# ===========================================================================

def _evidence_store(tmp_path):
    module = pytest.importorskip(
        "equity_insights.evidence.store",
        reason="equity_insights.evidence.store not yet available (teammate pending)",
    )
    return module, module.EvidenceStore(str(tmp_path / "evidence.db"))


def test_evidence_store_lifecycle_completeness_and_disclaimer(tmp_path):
    module, store = _evidence_store(tmp_path)
    try:
        empty = store.completeness(today="2026-12-14")
        assert empty["total"] == 0
        assert empty["coverage_ratio"] == pytest.approx(0.0)
        assert all(v == 0 for v in empty["by_status"].values())

        item_cls = module.EvidenceItem
        first = store.add_item(item_cls(
            title="QA skills shortage note", category="skills_shortage",
            description="Documented shortage circumstances for review.",
            source_ref="qa-ref-1", review_due="2020-01-01"))
        assert first.id is not None
        second = store.add_item(item_cls(
            title="QA retirement wave note", category="retirement_wave",
            description="Documented retirement circumstances for review.",
            source_ref="qa-ref-2", review_due="2099-01-01"))
        assert second.id != first.id

        updated = store.update_status(second.id, "accepted_by_management")
        assert updated.status == "accepted_by_management"
        note = store.add_note(first.id, "reviewer note text")
        assert note["note"] == "reviewer note text"

        listed = store.list_items()
        assert {i.title for i in listed} == {
            "QA skills shortage note", "QA retirement wave note"}
        accepted_only = store.list_items(status="accepted_by_management")
        assert [i.id for i in accepted_only] == [second.id]
        assert store.get_item(999999) is None

        # Completeness at a fixed "today": first item is draft + overdue
        # (due 2020-01-01); second is accepted (never overdue). 2 of the
        # 9 known categories covered -> coverage_ratio 2/9.
        comp = store.completeness(today="2026-12-14")
        assert comp["total"] == 2
        assert comp["by_status"]["draft"] == 1
        assert comp["by_status"]["accepted_by_management"] == 1
        assert comp["by_category"]["skills_shortage"] == 1
        assert comp["by_category"]["retirement_wave"] == 1
        assert comp["overdue_review"] == 1
        assert comp["expired_count"] == 0
        assert comp["coverage_ratio"] == pytest.approx(2 / 9)

        # Audit trail: created x2 + status_changed + note = 4 rows so far.
        audit_actions = [a["action"] for a in store.audit_for(second.id)]
        assert audit_actions == ["created", "status_changed"]

        report = store.export_report(today="2026-12-14")
        assert report["audit_trail_count"] == 4
        assert {i["title"] for i in report["items"]} == {
            "QA skills shortage note", "QA retirement wave note"}
        disclaimer = report["disclaimer"]
        assert "qualified human review" in disclaimer
        assert "does not determine" in disclaimer
        assert "reasonable grounds" in disclaimer
        assert "legally compliant" in disclaimer
        assert report["completeness"]["total"] == 2

        # Expiry flips only the overdue draft; accepted item untouched.
        assert store.expire_overdue(today="2026-12-14") == 1
        after = store.completeness(today="2026-12-14")
        assert after["expired_count"] == 1
        assert after["overdue_review"] == 0
        assert store.get_item(first.id).status == "expired"
        assert store.get_item(second.id).status == "accepted_by_management"
    finally:
        store.close()

    # Persistence: reopening the same file sees the same items.
    reopened = module.EvidenceStore(str(tmp_path / "evidence.db"))
    try:
        assert {i.title for i in reopened.list_items()} == {
            "QA skills shortage note", "QA retirement wave note"}
    finally:
        reopened.close()


def test_evidence_store_validation(tmp_path):
    module, store = _evidence_store(tmp_path)
    try:
        with pytest.raises(ValueError):
            store.add_item(module.EvidenceItem(
                title="", category="skills_shortage"))
        with pytest.raises(ValueError):
            store.add_item(module.EvidenceItem(
                title="QA bad category", category="no_such_category"))
        item = store.add_item(module.EvidenceItem(
            title="QA validation item", category="other_documented",
            description="x"))
        with pytest.raises(ValueError):
            store.update_status(item.id, "no_such_status")
        with pytest.raises(ValueError):
            store.update_status(999999, "accepted_by_management")
        with pytest.raises(ValueError):
            store.add_note(item.id, "   ")
        # Failed validations stored nothing extra.
        assert store.completeness()["total"] == 1
    finally:
        store.close()
