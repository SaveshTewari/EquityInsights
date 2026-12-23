"""v0.3 database resilience/recovery tests (Agent 8). ``tmp_path`` only.

The real ``data/equity_insights.db`` is never touched: every test points
``EQUITY_INSIGHTS_DB`` at a file under ``tmp_path`` (or passes explicit
paths under ``tmp_path``) before any db/backup call.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

import equity_insights
from equity_insights.app import backup, db


@pytest.fixture()
def db_file(tmp_path, monkeypatch):
    """Fresh DB under tmp_path with EQUITY_INSIGHTS_DB pointing at it."""
    path = tmp_path / "equity-insights-test.db"
    monkeypatch.setenv("EQUITY_INSIGHTS_DB", str(path))
    db.init_db()
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build_v1_db(path: Path) -> None:
    """Create a database with exactly the v0.1 schema (uv=0, no archived_at)."""
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            "CREATE TABLE scenarios ("
            " name TEXT PRIMARY KEY,"
            " payload_json TEXT NOT NULL,"
            " created_at TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE regulatory_audit ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " action TEXT NOT NULL,"
            " package_id TEXT,"
            " created_at TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO scenarios (name, payload_json, created_at) "
            "VALUES (?, ?, ?)",
            ("legacy", '{"v": 1}', "2024-01-01T00:00:00+00:00"),
        )
        conn.execute(
            "INSERT INTO regulatory_audit (action, package_id, created_at) "
            "VALUES (?, ?, ?)",
            ("activate", "pkg-1", "2024-01-01T00:00:00+00:00"),
        )
        conn.commit()
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Backup metadata sidecar
# ---------------------------------------------------------------------------

def test_backup_sidecar_written_and_verify_metadata_ok(db_file, tmp_path):
    assert db.save_scenario("keep", {"v": 1})
    dest = tmp_path / "backups" / "equity-insights-20260101-000000.db"

    result = backup.backup_database(dest, db_path=db_file)

    # Backward-compatible return shape, plus metadata_path.
    assert result["path"] == str(dest.resolve())
    assert result["sha256"] == _sha256(dest)
    assert result["metadata_path"] == str(dest.resolve()) + ".meta.json"

    meta_path = Path(result["metadata_path"])
    assert meta_path.is_file()
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["created_at"] == result["created_at"]
    assert meta["schema_version"] == 2
    assert meta["sha256"] == _sha256(dest)
    assert meta["size_bytes"] == dest.stat().st_size
    # Basename only: no absolute-path leakage into the sidecar.
    assert meta["source_db_name"] == db_file.name
    assert "/" not in meta["source_db_name"]
    assert meta["equity_insights_version"] == equity_insights.__version__

    info = backup.verify_backup(dest)
    assert info["metadata_ok"] is True
    assert info["valid"] is True
    assert info["integrity_ok"] is True


def test_verify_no_sidecar_metadata_ok_none_but_valid(db_file, tmp_path):
    assert db.save_scenario("keep", {"v": 1})
    dest = tmp_path / "equity-insights-nometa.db"
    backup.backup_database(dest, db_path=db_file)
    Path(str(dest) + ".meta.json").unlink()

    info = backup.verify_backup(dest)
    assert info["metadata_ok"] is None  # no sidecar: unknown, not a failure
    assert info["valid"] is True


def test_tampered_sidecar_metadata_ok_false_but_valid_true(db_file, tmp_path):
    assert db.save_scenario("keep", {"v": 1})
    dest = tmp_path / "equity-insights-tampered.db"
    result = backup.backup_database(dest, db_path=db_file)

    meta_path = Path(result["metadata_path"])
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["sha256"] = "0" * 64  # tamper: sidecar no longer describes the DB
    meta_path.write_text(json.dumps(meta), encoding="utf-8")

    info = backup.verify_backup(dest)
    assert info["metadata_ok"] is False  # loud warning...
    assert info["valid"] is True         # ...but the DB itself verified
    assert info["integrity_ok"] is True

    # Unreadable sidecar JSON is likewise metadata_ok=False, valid stays True.
    meta_path.write_text("{not json", encoding="utf-8")
    info2 = backup.verify_backup(dest)
    assert info2["metadata_ok"] is False
    assert info2["valid"] is True


# ---------------------------------------------------------------------------
# prune_backups retention
# ---------------------------------------------------------------------------

_NOW = datetime(2026, 1, 10, tzinfo=timezone.utc)
_NOW_TS = _NOW.timestamp()


def _make_backup_file(dirpath: Path, name: str, age_days: float) -> Path:
    path = dirpath / name
    path.write_bytes(b"dummy backup bytes (prune checks names/mtimes only)")
    meta = Path(str(path) + ".meta.json")
    meta.write_text("{}", encoding="utf-8")
    ts = _NOW_TS - age_days * 86400
    os.utime(path, (ts, ts))
    os.utime(meta, (ts, ts))
    return path


def test_prune_backups_keep_newest_and_meta_pairs_removed_together(tmp_path):
    backups = tmp_path / "backups"
    backups.mkdir()
    a = _make_backup_file(backups, "equity-insights-2026-01-09.db", 1)
    b = _make_backup_file(backups, "equity-insights-2026-01-08.db", 2)
    c = _make_backup_file(backups, "equity-insights-2026-01-07.db", 3)
    d = _make_backup_file(backups, "equity-insights-2026-01-06.db", 4)
    # Non-candidates must never be touched, however old.
    other = backups / "other.db"
    other.write_bytes(b"x")
    note = backups / "keepme.txt"
    note.write_text("keep", encoding="utf-8")
    for stray in (other, note):
        old = _NOW_TS - 365 * 86400
        os.utime(stray, (old, old))

    result = backup.prune_backups(backups, keep=2, now=_NOW)

    assert result["kept"] == [a.name, b.name]        # newest-first
    assert result["deleted"] == [c.name, d.name]
    assert result["dry_run"] is False
    assert a.exists() and b.exists()
    assert not c.exists() and not d.exists()
    # .meta.json pairs are removed together with their .db.
    assert Path(str(a) + ".meta.json").exists()
    assert not Path(str(c) + ".meta.json").exists()
    assert not Path(str(d) + ".meta.json").exists()
    assert other.exists() and note.exists()


def test_prune_backups_max_age_semantics(tmp_path):
    # Beyond-keep but young files are kept when max_age_days is set;
    # beyond-keep and older than max_age_days are deleted.
    young = tmp_path / "young"
    young.mkdir()
    n1 = _make_backup_file(young, "equity-insights-a.db", 1)
    y2 = _make_backup_file(young, "equity-insights-b.db", 10)
    y3 = _make_backup_file(young, "equity-insights-c.db", 20)
    o4 = _make_backup_file(young, "equity-insights-d.db", 100)

    result = backup.prune_backups(young, keep=1, max_age_days=30, now=_NOW)
    assert result["kept"] == [n1.name, y2.name, y3.name]
    assert result["deleted"] == [o4.name]
    assert y2.exists() and y3.exists() and not o4.exists()

    # The newest `keep` files are always kept, even when older than
    # max_age_days (keep is a guaranteed minimum, not a cap).
    old = tmp_path / "old"
    old.mkdir()
    k1 = _make_backup_file(old, "equity-insights-a.db", 35)
    k2 = _make_backup_file(old, "equity-insights-b.db", 40)
    k3 = _make_backup_file(old, "equity-insights-c.db", 50)

    result2 = backup.prune_backups(old, keep=1, max_age_days=30, now=_NOW)
    assert result2["kept"] == [k1.name]
    assert result2["deleted"] == [k2.name, k3.name]
    assert k1.exists() and not k2.exists() and not k3.exists()


def test_prune_backups_dry_run_and_keep_validation(tmp_path):
    backups = tmp_path / "backups"
    backups.mkdir()
    a = _make_backup_file(backups, "equity-insights-a.db", 1)
    b = _make_backup_file(backups, "equity-insights-b.db", 90)

    dry = backup.prune_backups(backups, keep=1, now=_NOW, dry_run=True)
    assert dry["dry_run"] is True
    assert dry["deleted"] == [b.name]
    assert dry["kept"] == [a.name]
    assert b.exists()  # dry run removed nothing
    assert Path(str(b) + ".meta.json").exists()

    with pytest.raises(ValueError):
        backup.prune_backups(backups, keep=0, now=_NOW)
    with pytest.raises(ValueError):
        backup.prune_backups(backups, keep=1, max_age_days=-1, now=_NOW)

    real = backup.prune_backups(backups, keep=1, now=_NOW)
    assert real["deleted"] == [b.name]
    assert not b.exists()


# ---------------------------------------------------------------------------
# diagnose_database (read-only)
# ---------------------------------------------------------------------------

def test_diagnose_database_read_only_counts_and_wal(db_file):
    assert db.save_scenario("s1", {"v": 1})
    assert db.save_scenario("s2", {"v": 2})
    assert db.save_dataset("ds1", "workforce", {"rows": 3})
    assert db.save_snapshot("snap1", {"closing": 42})

    mtime_before = db_file.stat().st_mtime_ns
    wal_before = Path(str(db_file) + "-wal").exists()

    diag = backup.diagnose_database(db_file)

    assert diag["schema_version"] == 2
    assert diag["integrity_ok"] is True
    assert diag["quick_check"] == "ok"
    assert diag["tables"] == {
        "datasets": 1,
        "regulatory_audit": 0,
        "scenarios": 2,
        "snapshots": 1,
    }
    assert diag["foreign_key_check_ok"] is True
    assert diag["size_bytes"] == db_file.stat().st_size > 0
    assert diag["wal_exists"] == wal_before
    # Read-only: content/mtime unchanged, no WAL sidecar created.
    assert db_file.stat().st_mtime_ns == mtime_before
    assert Path(str(db_file) + "-wal").exists() == wal_before


def test_diagnose_database_missing_and_corrupt(tmp_path):
    missing = tmp_path / "missing.db"
    diag = backup.diagnose_database(missing)
    assert diag["exists"] is False
    assert diag["schema_version"] == 0
    assert diag["integrity_ok"] is False
    assert diag["quick_check"] is None
    assert diag["tables"] == {}
    assert diag["size_bytes"] == 0
    assert diag["foreign_key_check_ok"] is False
    assert not missing.exists()  # diagnose never creates the file

    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"this is definitely not a sqlite file" * 4)
    diag2 = backup.diagnose_database(corrupt)
    assert diag2["exists"] is True
    assert diag2["integrity_ok"] is False
    assert diag2["quick_check"] != "ok"
    assert diag2["schema_version"] == 0
    assert diag2["tables"] == {}
    assert diag2["foreign_key_check_ok"] is False
    assert diag2["size_bytes"] == corrupt.stat().st_size


# ---------------------------------------------------------------------------
# db.safe_transaction / migrate / vacuum_and_analyze
# ---------------------------------------------------------------------------

def test_safe_transaction_commit_and_rollback(db_file):
    assert "safe_transaction" in db.__all__
    assert db.save_scenario("before", {"v": 0})

    conn = sqlite3.connect(str(db_file))
    try:
        with db.safe_transaction(conn) as txn:
            assert txn is conn
            conn.execute(
                "INSERT INTO scenarios (name, payload_json, created_at) "
                "VALUES (?, ?, ?)",
                ("committed", '{"v": 1}', "2026-01-01T00:00:00+00:00"),
            )
        # Committed: visible outside the connection/transaction.
        assert db.get_scenario("committed")["payload"] == {"v": 1}

        with pytest.raises(RuntimeError, match="boom"):
            with db.safe_transaction(conn):
                conn.execute(
                    "INSERT INTO scenarios (name, payload_json, created_at) "
                    "VALUES (?, ?, ?)",
                    ("rolled-back", '{"v": 2}', "2026-01-01T00:00:00+00:00"),
                )
                raise RuntimeError("boom")
        # Rolled back: data unchanged by the failed block.
        assert db.get_scenario("rolled-back") is None
        assert db.get_scenario("committed")["payload"] == {"v": 1}
        assert db.get_scenario("before")["payload"] == {"v": 0}

        # A database error inside the block also rolls back fully.
        with pytest.raises(sqlite3.IntegrityError):
            with db.safe_transaction(conn):
                conn.execute(
                    "INSERT INTO scenarios (name, payload_json, created_at) "
                    "VALUES (?, ?, ?)",
                    ("before", '{"v": 99}', "2026-01-01T00:00:00+00:00"),
                )
        assert db.get_scenario("before")["payload"] == {"v": 0}
    finally:
        conn.close()


def test_migrate_v1_to_v2_then_idempotent(tmp_path, monkeypatch):
    assert "migrate" in db.__all__
    path = tmp_path / "migrate.db"
    _build_v1_db(path)
    monkeypatch.setenv("EQUITY_INSIGHTS_DB", str(path))
    assert db.schema_version(path) == 0

    first = db.migrate(path)
    assert first["from_version"] == 0
    assert first["to_version"] == 2
    assert first["applied"] == ["migrate_v1_to_v2"]
    assert db.schema_version(path) == 2

    def _counts() -> dict:
        conn = sqlite3.connect(str(path))
        try:
            return {
                t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("scenarios", "regulatory_audit", "datasets", "snapshots")
            }
        finally:
            conn.close()

    counts = _counts()
    assert counts == {
        "scenarios": 1, "regulatory_audit": 1, "datasets": 0, "snapshots": 0,
    }
    assert db.get_scenario("legacy")["payload"] == {"v": 1}

    second = db.migrate(path)
    assert second == {"from_version": 2, "to_version": 2, "applied": []}
    assert _counts() == counts  # idempotent: rows untouched
    assert db.get_scenario("legacy")["payload"] == {"v": 1}

    # Fresh-file creation is reported distinctly, and default-path
    # migrate() resolves EQUITY_INSIGHTS_DB.
    fresh = tmp_path / "fresh.db"
    created = db.migrate(fresh)
    assert created["from_version"] == 0 and created["to_version"] == 2
    assert created["applied"] == ["create_schema_v2"]
    assert db.schema_version(fresh) == 2
    assert db.migrate() == {"from_version": 2, "to_version": 2, "applied": []}


def test_vacuum_and_analyze_reclaims_pages_and_preserves_data(db_file, tmp_path):
    assert "vacuum_and_analyze" in db.__all__
    assert db.save_scenario("keep", {"v": 1})
    # Allocate then free several pages so freelist_count becomes > 0.
    assert db.save_snapshot("big", {"blob": "x" * 200_000})
    assert db.delete_snapshot("big")

    result = db.vacuum_and_analyze(db_file)
    assert result["ok"] is True
    assert result["freed_pages_before"] > 0
    assert result["freelist_count_before"] == result["freed_pages_before"]
    assert result["freelist_count_after"] == result["freed_pages_after"]
    assert result["freed_pages_after"] < result["freed_pages_before"]
    assert result["freed_pages"] == (
        result["freed_pages_before"] - result["freed_pages_after"]
    )
    assert db.get_scenario("keep")["payload"] == {"v": 1}
    assert db.integrity_check(db_file) is True

    missing = tmp_path / "vacuum-missing.db"
    missing_result = db.vacuum_and_analyze(missing)
    assert missing_result["ok"] is False
    assert missing_result["freed_pages_before"] is None  # missing != 0
    assert not missing.exists()


# ---------------------------------------------------------------------------
# recover_interrupted_restore
# ---------------------------------------------------------------------------

def test_recover_interrupted_restore_removes_stray_tmp(db_file, tmp_path):
    assert db.save_scenario("orig", {"v": 1})

    # Two pre-restore snapshots; the newer (by mtime) is recoverable.
    older_bak = Path(str(db_file) + ".pre-restore-20251231T000000000000Z.bak")
    newer_bak = Path(str(db_file) + ".pre-restore-20260101T000000000000Z.bak")
    shutil.copy2(db_file, older_bak)
    shutil.copy2(db_file, newer_bak)
    old_ts = _NOW_TS - 2 * 86400
    new_ts = _NOW_TS - 1 * 86400
    os.utime(older_bak, (old_ts, old_ts))
    os.utime(newer_bak, (new_ts, new_ts))

    # Planted interruption leftovers from a tmp-file based restore.
    stray = Path(str(db_file) + ".restore-tmp")
    stray.write_bytes(b"partial restore")
    stray_wal = Path(str(db_file) + ".restore-tmp-wal")
    stray_wal.write_bytes(b"partial wal")

    result = backup.recover_interrupted_restore(db_file)

    assert result["found_stray_tmp"] is True
    assert result["cleaned"] == [str(stray.resolve()), str(stray_wal.resolve())]
    assert not stray.exists() and not stray_wal.exists()
    assert result["integrity_ok"] is True
    assert Path(result["latest_pre_restore"]).name == newer_bak.name
    # Snapshots are reported, never deleted/applied by recovery.
    assert older_bak.exists() and newer_bak.exists()
    assert db.get_scenario("orig")["payload"] == {"v": 1}

    # Second call: nothing stray left, latest snapshot still reported.
    again = backup.recover_interrupted_restore(db_file)
    assert again["found_stray_tmp"] is False
    assert again["cleaned"] == []
    assert again["integrity_ok"] is True
    assert Path(again["latest_pre_restore"]).name == newer_bak.name

    # Missing DB: no file created, nothing found, integrity False.
    missing = tmp_path / "recover-missing.db"
    missing_result = backup.recover_interrupted_restore(missing)
    assert missing_result["found_stray_tmp"] is False
    assert missing_result["cleaned"] == []
    assert missing_result["integrity_ok"] is False
    assert missing_result["latest_pre_restore"] is None
    assert not missing.exists()


# ---------------------------------------------------------------------------
# Legacy v0.1 backup regression (v0.2 fix must keep holding in v0.3)
# ---------------------------------------------------------------------------

def test_legacy_v01_backup_verifies_and_restores(tmp_path, monkeypatch):
    src = tmp_path / "legacy-src.db"
    _build_v1_db(src)
    legacy_backup = tmp_path / "legacy-backup.db"
    shutil.copy2(src, legacy_backup)  # pre-v0.3 backup: no sidecar, uv=0

    info = backup.verify_backup(legacy_backup)
    assert info["exists"] is True
    assert info["integrity_ok"] is True
    assert info["schema_version"] == 0
    assert info["legacy_v1"] is True
    assert info["valid"] is True
    assert info["metadata_ok"] is None

    restored = tmp_path / "legacy-restored.db"
    result = backup.restore_database(legacy_backup, db_path=restored)
    assert result["integrity_ok"] is True
    assert result["pre_restore_backup"] is None

    # Restored file is migrated by init_db, data preserved.
    monkeypatch.setenv("EQUITY_INSIGHTS_DB", str(restored))
    db.init_db()
    assert db.schema_version(restored) == 2
    assert db.get_scenario("legacy")["payload"] == {"v": 1}
    # The legacy backup file itself was not mutated by the restore.
    assert db.schema_version(legacy_backup) == 0
