"""v0.2 database/backup tests (Agent 3). ``tmp_path`` only.

The real ``data/equity_insights.db`` is never touched: every test points
``EQUITY_INSIGHTS_DB`` at a file under ``tmp_path`` (or passes explicit
paths under ``tmp_path``) before any db/backup call.
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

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


# ---------------------------------------------------------------------------
# Schema / migration
# ---------------------------------------------------------------------------

def test_schema_version_and_status_keys(db_file):
    db.init_db()  # idempotent
    assert db.SCHEMA_VERSION == 2
    assert db.schema_version() == 2
    assert db.schema_version(db_file) == 2

    status = db.database_status()
    assert set(status.keys()) == {
        "path",
        "schema_version",
        "integrity_ok",
        "size_bytes",
        "tables",
    }
    assert status["path"] == str(db_file)
    assert status["schema_version"] == 2
    assert status["integrity_ok"] is True
    assert status["size_bytes"] > 0
    assert {"scenarios", "regulatory_audit", "datasets", "snapshots"} <= set(
        status["tables"]
    )
    assert db.integrity_check() is True


def test_v1_to_v2_migration_preserves_scenarios(tmp_path, monkeypatch):
    """Build the exact v1 schema by hand, then init_db() migrates it."""
    path = tmp_path / "v1.db"
    monkeypatch.setenv("EQUITY_INSIGHTS_DB", str(path))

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
        conn.commit()  # v1 code never set user_version; it stays 0.
    finally:
        conn.close()

    assert db.schema_version() == 0
    db.init_db()
    db.init_db()  # idempotent

    assert db.schema_version() == 2
    row = db.get_scenario("legacy")
    assert row is not None
    assert row["payload"] == {"v": 1}
    assert row["created_at"] == "2024-01-01T00:00:00+00:00"
    assert row["archived_at"] is None

    audit = db.list_regulatory_audit()
    assert audit and audit[0]["action"] == "activate"
    assert audit[0]["package_id"] == "pkg-1"

    tables = set(db.database_status()["tables"])
    assert {"datasets", "snapshots"} <= tables

    # Migration-added column is fully usable on the migrated row.
    assert db.archive_scenario("legacy") is True
    assert db.list_scenarios() == []
    assert [s["name"] for s in db.list_scenarios(include_archived=True)] == ["legacy"]


def test_integrity_and_schema_of_missing_and_corrupt(tmp_path, monkeypatch):
    monkeypatch.setenv("EQUITY_INSIGHTS_DB", str(tmp_path / "missing.db"))
    assert db.schema_version() == 0
    assert db.integrity_check() is False
    # Probing a missing DB must not create it.
    assert not (tmp_path / "missing.db").exists()

    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"this is definitely not a sqlite file" * 4)
    assert db.integrity_check(corrupt) is False  # False, no exception leak
    assert db.schema_version(corrupt) == 0
    status = db.database_status(corrupt)
    assert status["integrity_ok"] is False
    assert status["tables"] == []


# ---------------------------------------------------------------------------
# Scenarios (v1 API preserved) + archive / retention
# ---------------------------------------------------------------------------

def test_scenario_duplicate_never_overwrites(db_file):
    assert db.save_scenario("s1", {"v": 1}) is True
    assert db.save_scenario("s1", {"v": 2}) is False
    assert db.get_scenario("s1")["payload"] == {"v": 1}
    assert db.delete_scenario("s1") is True
    assert db.get_scenario("s1") is None
    assert db.delete_scenario("s1") is False


def test_archive_and_purge_archived(db_file):
    assert db.save_scenario("old", {"a": 1})
    assert db.save_scenario("recent", {"a": 2})
    assert db.save_scenario("active", {"a": 3})

    assert db.archive_scenario("old") is True
    assert db.archive_scenario("recent") is True
    assert db.archive_scenario("old") is False  # already archived
    assert db.archive_scenario("nope") is False

    # Archived rows still exist and are retrievable, just unlisted.
    assert db.get_scenario("old")["archived_at"] is not None
    assert [s["name"] for s in db.list_scenarios()] == ["active"]
    assert {s["name"] for s in db.list_scenarios(include_archived=True)} == {
        "old",
        "recent",
        "active",
    }

    # Age only "old" well past any cutoff; purge with an explicit now.
    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute(
            "UPDATE scenarios SET archived_at = ? WHERE name = 'old'",
            ("2020-01-01T00:00:00+00:00",),
        )
        conn.commit()
    finally:
        conn.close()

    deleted = db.purge_archived(
        30, now=datetime(2020, 2, 1, tzinfo=timezone.utc)
    )
    assert deleted == 1
    assert db.get_scenario("old") is None
    assert db.get_scenario("recent") is not None  # archived recently: kept
    assert db.get_scenario("active") is not None  # never archived: kept

    # Nothing left that is old enough at the same 'now'.
    assert db.purge_archived(30, now=datetime(2020, 2, 1, tzinfo=timezone.utc)) == 0
    with pytest.raises(ValueError):
        db.purge_archived(-1)


# ---------------------------------------------------------------------------
# Datasets / snapshots
# ---------------------------------------------------------------------------

def test_dataset_save_get_list_delete_and_duplicate(db_file):
    assert db.save_dataset("ds1", "workforce", {"rows": 3}) is True
    # Duplicate names never overwrite, even with a different payload/kind.
    assert db.save_dataset("ds1", "other", {"rows": 99}) is False

    row = db.get_dataset("ds1")
    assert row["payload"] == {"rows": 3}
    assert row["kind"] == "workforce"
    assert row["source"] == "api"  # default
    assert row["created_at"]

    assert db.save_dataset("ds2", "ee", [1, 2], source="upload") is True
    listed = {d["name"]: d for d in db.list_datasets()}
    assert set(listed) == {"ds1", "ds2"}
    assert listed["ds2"]["source"] == "upload"
    assert listed["ds2"]["kind"] == "ee"

    assert db.get_dataset("missing") is None
    assert db.delete_dataset("ds1") is True
    assert db.get_dataset("ds1") is None
    assert db.delete_dataset("ds1") is False


def test_snapshot_save_get_list_and_duplicate(db_file):
    assert db.save_snapshot("snap1", {"closing": 42}) is True
    assert db.save_snapshot("snap1", {"closing": 0}) is False
    row = db.get_snapshot("snap1")
    assert row["payload"] == {"closing": 42}
    assert row["created_at"]
    assert db.save_snapshot("snap2", {"closing": 7}) is True
    assert [s["name"] for s in db.list_snapshots()] == ["snap1", "snap2"]
    assert db.get_snapshot("missing") is None


# ---------------------------------------------------------------------------
# Backup / verify
# ---------------------------------------------------------------------------

def test_backup_and_verify_sha256_matches_recompute(db_file, tmp_path):
    assert db.save_scenario("keep", {"v": 1})
    dest = tmp_path / "backups" / "backup1.db"

    result = backup.backup_database(dest, db_path=db_file)
    assert dest.exists()
    assert result["path"] == str(dest.resolve())
    assert result["size_bytes"] == dest.stat().st_size
    assert result["integrity_ok"] is True
    assert result["schema_version"] == 2
    assert result["created_at"]
    assert result["sha256"] == _sha256(dest)

    info = backup.verify_backup(dest)
    assert info == {
        "exists": True,
        "integrity_ok": True,
        "sha256": _sha256(dest),
        "size_bytes": dest.stat().st_size,
        "schema_version": 2,
        "legacy_v1": False,
        "valid": True,
    }
    # The backup is a real, readable copy of the data.
    assert db.schema_version(dest) == 2
    assert db.get_scenario("keep")["payload"] == {"v": 1}


def test_backup_uses_configured_db_when_db_path_omitted(db_file, tmp_path):
    assert db.save_scenario("envdb", {"x": 1})
    dest = tmp_path / "env-backup.db"
    result = backup.backup_database(dest)  # EQUITY_INSIGHTS_DB -> db_file
    assert result["integrity_ok"] is True
    assert backup.verify_backup(dest)["valid"] is True


def test_verify_missing_backup(db_file, tmp_path):
    info = backup.verify_backup(tmp_path / "nope.db")
    assert info["exists"] is False
    assert info["valid"] is False
    assert info["sha256"] is None
    assert info["size_bytes"] == 0
    assert info["integrity_ok"] is False


def test_corrupt_backup_invalid_and_restore_refuses(db_file, tmp_path):
    assert db.save_scenario("orig", {"v": 1})
    garbage = tmp_path / "garbage.db"
    garbage.write_bytes(b"garbage, not sqlite" * 16)

    info = backup.verify_backup(garbage)
    assert info["exists"] is True
    assert info["valid"] is False
    assert info["integrity_ok"] is False
    assert info["sha256"] == _sha256(garbage)

    with pytest.raises(ValueError):
        backup.restore_database(garbage, db_path=db_file)
    with pytest.raises(ValueError):
        backup.restore_database(tmp_path / "missing.db", db_path=db_file)

    # Refusals happened before any mutation (and no snapshot was made).
    assert db.get_scenario("orig")["payload"] == {"v": 1}
    assert not list(tmp_path.glob("*.pre-restore-*.bak"))


# ---------------------------------------------------------------------------
# Restore
# ---------------------------------------------------------------------------

def test_backup_mutate_restore_returns_original_and_snapshots(db_file, tmp_path):
    assert db.save_scenario("orig", {"v": 1})
    backup_path = tmp_path / "backup.db"
    backup.backup_database(backup_path, db_path=db_file)

    # Mutate the live DB after the backup.
    assert db.save_scenario("later", {"v": 2})
    assert db.delete_scenario("orig") is True
    assert db.get_scenario("orig") is None

    result = backup.restore_database(backup_path, db_path=db_file)
    assert result["restored_from"] == str(backup_path.resolve())
    assert result["integrity_ok"] is True

    # Pre-restore snapshot of the mutated DB was taken and is valid.
    pre = result["pre_restore_backup"]
    assert pre is not None
    pre_path = Path(pre)
    assert pre_path.exists()
    assert ".pre-restore-" in pre_path.name and pre_path.name.endswith(".bak")
    assert backup.verify_backup(pre_path)["valid"] is True

    # Original data is back; the post-backup mutation is gone.
    # (The snapshot above still holds "later" — check via raw sqlite.)
    conn = sqlite3.connect(str(pre_path))
    try:
        names = {
            r[0] for r in conn.execute("SELECT name FROM scenarios").fetchall()
        }
    finally:
        conn.close()
    assert names == {"later"}

    assert db.get_scenario("orig")["payload"] == {"v": 1}
    assert db.get_scenario("later") is None
    assert db.schema_version() == 2


def test_restore_to_nonexistent_db_has_no_pre_restore_snapshot(db_file, tmp_path):
    assert db.save_scenario("orig", {"v": 9})
    src = tmp_path / "src.db"
    backup.backup_database(src, db_path=db_file)

    fresh = tmp_path / "fresh.db"
    result = backup.restore_database(src, db_path=fresh)
    assert result["pre_restore_backup"] is None
    assert result["integrity_ok"] is True
    assert db.get_scenario("orig")["payload"] == {"v": 9}  # live DB untouched
    conn = sqlite3.connect(str(fresh))
    try:
        row = conn.execute(
            "SELECT payload_json FROM scenarios WHERE name = 'orig'"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None


# ---------------------------------------------------------------------------
# Path traversal
# ---------------------------------------------------------------------------

def test_traversal_paths_rejected(db_file, tmp_path, monkeypatch):
    # Relative traversal: anchored at cwd (tmp_path), "../" escapes it.
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError):
        backup.safe_resolve("../escape.db")
    with pytest.raises(ValueError):
        backup.backup_database("../escape.db", db_path=db_file)
    with pytest.raises(ValueError):
        backup.restore_database("../escape.db", db_path=db_file)
    assert not (tmp_path.parent / "escape.db").exists()

    # Absolute path outside every allowed root is rejected too.
    with pytest.raises(ValueError):
        backup.safe_resolve("/etc/equity-insights-escape.db")

    # ...while ordinary paths inside cwd / tmp remain allowed.
    monkeypatch.chdir(tmp_path)
    assert backup.safe_resolve("sub/dir/backup.db") == (
        tmp_path / "sub" / "dir" / "backup.db"
    ).resolve()
    assert backup.safe_resolve(tmp_path / "ok.db") == (tmp_path / "ok.db").resolve()


def test_backup_missing_source_db_refuses(tmp_path, monkeypatch):
    monkeypatch.setenv("EQUITY_INSIGHTS_DB", str(tmp_path / "absent.db"))
    with pytest.raises(ValueError):
        backup.backup_database(tmp_path / "b.db")
    assert not (tmp_path / "b.db").exists()
