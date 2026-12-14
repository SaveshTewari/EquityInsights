"""Backup / verify / restore for the EquityLens SQLite database.

Backups are made with the SQLite online backup API
(``Connection.backup()``), which is transactionally consistent even
for a WAL-mode source database: the copy reflects a single committed
snapshot, never a torn mid-write state (unlike a raw ``cp`` of the
main file while ``-wal``/``-shm`` sidecars exist).

Path safety (``safe_resolve``)
------------------------------
EquityLens is a local, offline-first app, but backup/restore paths can
be influenced by callers, so they are resolved (``..``, symlinks and
``~`` are resolved) and must stay inside an allowed root:

* a **relative** path must resolve inside the current working
  directory, the project root, or ``EQUITYLENS_BACKUP_DIR`` (the first
  two are the same in normal operation). A relative path that climbs
  out with ``../`` is rejected with ``ValueError``;
* an **absolute** path must resolve inside one of those roots or the
  system temporary directory (``tempfile.gettempdir()``) — this is
  where pytest's ``tmp_path`` fixtures live, as well as
  ``/tmp/opencode``.

The *configured* database path (``EQUITYLENS_DB`` env var, or
``<project_root>/data/equitylens.db``) is trusted operator
configuration, so when ``db_path`` is omitted it is used as resolved
without the ``safe_resolve`` gate; an explicitly passed ``db_path``
argument *is* gated by ``safe_resolve``.

This gate is deliberately simple (Agent 8 will audit it further); it
is not a sandbox against a caller who can already write arbitrary
absolute paths inside the allowed roots.

Restore safety
--------------
``restore_database`` refuses (``ValueError``) a missing, corrupt or
non-SQLite source. Before replacing an existing database it snapshots
the current file to ``<db>.pre-restore-<timestamp>.bak`` (online
backup API, falling back to a raw byte copy if the current file is
too corrupt for the API). After the copy it runs
``integrity_check``; on failure (or on a copy error) it attempts to
roll back from that pre-restore snapshot and raises ``RuntimeError``.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import db as db_module

__all__ = [
    "safe_resolve",
    "backup_database",
    "verify_backup",
    "restore_database",
]


# ---------------------------------------------------------------------------
# Path safety
# ---------------------------------------------------------------------------

def _allowed_roots(include_temp: bool) -> list[Path]:
    cwd = Path.cwd().resolve()
    roots: list[Path] = [cwd, db_module.PROJECT_ROOT.resolve()]
    backup_dir = os.environ.get("EQUITYLENS_BACKUP_DIR")
    if backup_dir:
        raw = Path(backup_dir).expanduser()
        if raw.is_absolute():
            roots.append(raw.resolve())
        else:
            roots.append((cwd / raw).resolve())
            roots.append((db_module.PROJECT_ROOT / raw).resolve())
    if include_temp:
        roots.append(Path(tempfile.gettempdir()).resolve())
        roots.append(Path("/tmp/opencode").resolve())
    # De-duplicate, preserving order.
    seen: set[Path] = set()
    unique: list[Path] = []
    for root in roots:
        if root not in seen:
            seen.add(root)
            unique.append(root)
    return unique


def _is_within(path: Path, roots: list[Path]) -> bool:
    for root in roots:
        if path == root:
            return True
        try:
            path.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def safe_resolve(p) -> Path:
    """Resolve ``p`` and require it to stay inside an allowed root.

    Relative paths must resolve inside the cwd / project root /
    ``EQUITYLENS_BACKUP_DIR``; absolute paths may additionally be
    under the system temp directory. Raises ``ValueError`` for empty
    paths and for any path (e.g. via ``../`` traversal or a symlink)
    that escapes those roots.
    """
    if p is None or (isinstance(p, (str, os.PathLike)) and not str(p).strip()):
        raise ValueError("path must not be empty")
    raw = Path(p).expanduser()
    if raw.is_absolute():
        candidate = raw
        roots = _allowed_roots(include_temp=True)
    else:
        candidate = Path.cwd() / raw
        roots = _allowed_roots(include_temp=False)
    resolved = candidate.resolve()
    if _is_within(resolved, roots):
        return resolved
    raise ValueError(
        f"path escapes allowed roots (cwd/project root, "
        f"EQUITYLENS_BACKUP_DIR, or temp dir for absolute paths): "
        f"{p!r} resolves to {resolved}"
    )


def _resolve_db_path(db_path=None) -> Path:
    """Explicit ``db_path`` is gated; the configured default is trusted."""
    if db_path is None:
        return Path(db_module.get_db_path()).resolve()
    return safe_resolve(db_path)


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------

def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_file(path: Path):
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _remove_db_files(path: Path) -> None:
    """Remove a DB file plus its ``-wal``/``-shm``/``-journal`` sidecars."""
    for suffix in ("", "-wal", "-shm", "-journal"):
        candidate = Path(str(path) + suffix)
        try:
            candidate.unlink()
        except (FileNotFoundError, IsADirectoryError, OSError):
            pass


def _sqlite_backup(src: Path, dst: Path, *, overwrite: bool = False) -> None:
    """Copy ``src`` to ``dst`` via the SQLite online backup API."""
    if overwrite:
        _remove_db_files(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(str(src), timeout=30.0)
    try:
        dst_conn = sqlite3.connect(str(dst), timeout=30.0)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()


def _snapshot_db(src: Path, dst: Path) -> None:
    """Snapshot ``src`` to ``dst``; fall back to a raw copy if corrupt."""
    try:
        _sqlite_backup(src, dst, overwrite=False)
        if not dst.exists():
            raise OSError(f"snapshot produced no file: {dst}")
    except (sqlite3.Error, OSError):
        _remove_db_files(dst)
        shutil.copy2(src, dst)


def _copy_db_file(src: Path, dst: Path) -> None:
    _remove_db_files(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def _rollback_from(snapshot: Path, dest: Path) -> bool:
    """Best-effort rollback of ``dest`` from a pre-restore snapshot."""
    try:
        _sqlite_backup(snapshot, dest, overwrite=True)
        return True
    except Exception:
        try:
            _copy_db_file(snapshot, dest)
            return True
        except Exception:
            return False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def verify_backup(path) -> dict:
    """Verify a backup file.

    Returns ``{exists, integrity_ok, sha256, size_bytes,
    schema_version, legacy_v1, valid}`` where ``valid`` requires the
    file to exist, be non-empty, pass ``PRAGMA quick_check``, and
    either carry ``user_version >= 1`` or be a legacy v0.1 backup
    (``user_version == 0`` with recognisable v1 tables, reported as
    ``legacy_v1: True``) — not an empty/garbage file. ``sha256`` is
    ``None`` when the file is
    missing/unreadable. Raises ``ValueError`` (via
    :func:`safe_resolve`) only for paths escaping the allowed roots.
    """
    resolved = safe_resolve(path)
    if not resolved.exists() or not resolved.is_file():
        return {
            "exists": False,
            "integrity_ok": False,
            "sha256": None,
            "size_bytes": 0,
            "schema_version": 0,
            "valid": False,
        }
    try:
        size_bytes = resolved.stat().st_size
    except OSError:
        size_bytes = 0
    integrity_ok = db_module.integrity_check(resolved)
    schema = db_module.schema_version(resolved)
    sha256 = _sha256_file(resolved)
    # Legacy v0.1 backups predate user_version stamping (schema == 0) but
    # carry recognisable v1 tables; accept them (restore then migrates via
    # init_db). Garbage/empty files have no such tables and stay invalid.
    legacy_v1 = False
    if integrity_ok and schema == 0 and size_bytes > 0:
        try:
            conn = sqlite3.connect(f"file:{resolved}?mode=ro", uri=True)
            try:
                rows = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            finally:
                conn.close()
            tables = {str(r[0]) for r in rows}
            legacy_v1 = {"scenarios", "regulatory_audit"} <= tables
        except Exception:
            legacy_v1 = False
    valid = bool(
        integrity_ok and (schema >= 1 or legacy_v1) and size_bytes > 0 and sha256
    )
    return {
        "exists": True,
        "integrity_ok": integrity_ok,
        "sha256": sha256,
        "size_bytes": size_bytes,
        "schema_version": schema,
        "legacy_v1": legacy_v1,
        "valid": valid,
    }


def backup_database(dest_path, db_path=None) -> dict:
    """Back up the database to ``dest_path`` via the online backup API.

    Returns ``{path, sha256, size_bytes, integrity_ok, schema_version,
    created_at}`` describing the verified backup just written.
    Raises ``ValueError`` if the source DB is missing, if ``dest_path``
    escapes the allowed roots, if dest == source, or if the backup
    copy itself fails.
    """
    dest = safe_resolve(dest_path)
    src = _resolve_db_path(db_path)
    if not src.exists() or not src.is_file():
        raise ValueError(f"database does not exist: {src}")
    if dest == src:
        raise ValueError("backup destination must differ from the source database")
    try:
        _sqlite_backup(src, dest, overwrite=True)
    except (sqlite3.Error, OSError) as exc:
        raise ValueError(f"backup failed: {exc}") from exc
    info = verify_backup(dest)
    return {
        "path": str(dest),
        "sha256": info["sha256"],
        "size_bytes": info["size_bytes"],
        "integrity_ok": info["integrity_ok"],
        "schema_version": info["schema_version"],
        "created_at": _utcnow_iso(),
    }


def restore_database(src_path, db_path=None) -> dict:
    """Restore the database from a verified backup at ``src_path``.

    Refuses with ``ValueError`` when the source is missing, corrupt,
    not a SQLite/EquityLens database, or escapes the allowed roots —
    in that case the current database is left untouched. When a
    current database exists it is first snapshotted to
    ``<db>.pre-restore-<timestamp>.bak``. After copying, integrity is
    re-checked; on failure the pre-restore snapshot is rolled back
    (if one exists) and ``RuntimeError`` is raised.

    Returns ``{restored_from, pre_restore_backup, integrity_ok}``
    (``pre_restore_backup`` is ``None`` when there was no current DB).
    Note the restored file is *not* auto-migrated: call
    ``equitylens.app.db.init_db()`` afterwards (the app does this
    lazily on every request path) to bring a v1 backup up to v2.
    """
    src = safe_resolve(src_path)
    dest = _resolve_db_path(db_path)
    if src == dest:
        raise ValueError("restore source must differ from the target database")
    info = verify_backup(src)
    if not info["exists"]:
        raise ValueError(f"restore source does not exist: {src}")
    if not info["valid"]:
        raise ValueError(
            f"restore source is not a valid database backup: {src} "
            f"(integrity_ok={info['integrity_ok']}, "
            f"schema_version={info['schema_version']}, "
            f"size_bytes={info['size_bytes']})"
        )

    dest.parent.mkdir(parents=True, exist_ok=True)

    pre_path: Path | None = None
    if dest.exists() and dest.is_file():
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        pre_path = Path(f"{dest}.pre-restore-{timestamp}.bak")
        _snapshot_db(dest, pre_path)

    try:
        _sqlite_backup(src, dest, overwrite=True)
    except Exception as exc:
        rolled_back = _rollback_from(pre_path, dest) if pre_path else False
        raise RuntimeError(
            f"restore failed ({exc}); "
            f"rollback from pre-restore snapshot "
            f"{'succeeded' if rolled_back else 'not available'}"
        ) from exc

    integrity_ok = db_module.integrity_check(dest)
    if not integrity_ok:
        if pre_path is not None and pre_path.exists():
            rolled_back = _rollback_from(pre_path, dest)
            detail = (
                "rolled back from pre-restore snapshot"
                if rolled_back
                else "rollback from pre-restore snapshot FAILED"
            )
        else:
            _remove_db_files(dest)
            detail = "removed the corrupt restored file (no pre-restore snapshot existed)"
        raise RuntimeError(f"post-restore integrity check failed; {detail}")

    return {
        "restored_from": str(src),
        "pre_restore_backup": str(pre_path) if pre_path is not None else None,
        "integrity_ok": integrity_ok,
    }
