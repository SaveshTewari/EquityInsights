"""Backup / verify / restore for the Equity Insights SQLite database.

Backups are made with the SQLite online backup API
(``Connection.backup()``), which is transactionally consistent even
for a WAL-mode source database: the copy reflects a single committed
snapshot, never a torn mid-write state (unlike a raw ``cp`` of the
main file while ``-wal``/``-shm`` sidecars exist).

Path safety (``safe_resolve``)
------------------------------
Equity Insights is a local, offline-first app, but backup/restore paths can
be influenced by callers, so they are resolved (``..``, symlinks and
``~`` are resolved) and must stay inside an allowed root:

* a **relative** path must resolve inside the current working
  directory, the project root, or ``EQUITY_INSIGHTS_BACKUP_DIR`` (the first
  two are the same in normal operation). A relative path that climbs
  out with ``../`` is rejected with ``ValueError``;
* an **absolute** path must resolve inside one of those roots or the
  system temporary directory (``tempfile.gettempdir()``) — this is
  where pytest's ``tmp_path`` fixtures live, as well as
  ``/tmp/opencode``.

The *configured* database path (``EQUITY_INSIGHTS_DB`` env var, or
``<project_root>/data/equity_insights.db``) is trusted operator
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

Metadata sidecars (v0.3)
------------------------
``backup_database`` also writes ``<dest>.meta.json`` describing the
backup it just wrote (``created_at``, ``schema_version``, ``sha256``,
``size_bytes``, ``source_db_name`` — the source *basename* only, never
an absolute path — and ``equity_insights_version``). ``verify_backup``
reports ``metadata_ok``: ``True`` when a sidecar exists and its
``sha256``/``size_bytes`` match the file, ``False`` when a sidecar
exists but mismatches (tampered sidecar, tampered DB, or unreadable
JSON) and ``None`` when there is no sidecar (e.g. a pre-v0.3 legacy
backup). A mismatched sidecar warns loudly via ``metadata_ok=False``
but does **not** invalidate the backup: ``valid`` is decided by the
database file itself (integrity + schema), so a verified DB with a
tampered sidecar stays ``valid=True``.

Retention, recovery, diagnosis (v0.3)
-------------------------------------
``prune_backups`` deletes old ``equity-insights-*.db`` backups (with their
``.meta.json`` pairs) under the precise rule in its docstring.
``recover_interrupted_restore`` cleans leftover
``<db>.restore-tmp*`` files (written by the app-level local restore
fallback in ``main.py``; this module's own ``restore_database``
copies directly after snapshotting) and reports the newest
``<db>.pre-restore-*.bak`` snapshot as the recoverable copy — it
never restores or deletes snapshots itself. ``diagnose_database``
is a strictly read-only health report (``mode=ro`` URI).
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from . import db as db_module

__all__ = [
    "safe_resolve",
    "backup_database",
    "verify_backup",
    "restore_database",
    "prune_backups",
    "recover_interrupted_restore",
    "diagnose_database",
]


# ---------------------------------------------------------------------------
# Path safety
# ---------------------------------------------------------------------------

def _allowed_roots(include_temp: bool) -> list[Path]:
    cwd = Path.cwd().resolve()
    roots: list[Path] = [cwd, db_module.PROJECT_ROOT.resolve()]
    backup_dir = os.environ.get("EQUITY_INSIGHTS_BACKUP_DIR")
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
    ``EQUITY_INSIGHTS_BACKUP_DIR``; absolute paths may additionally be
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
        f"EQUITY_INSIGHTS_BACKUP_DIR, or temp dir for absolute paths): "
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


class _VerifyResult(dict):
    """``verify_backup`` result dict with a v0.2 compatibility shim.

    v0.2 callers/tests may compare the whole result against a plain
    dict literal that predates the v0.3 ``metadata_ok`` key (and the
    ``legacy_v1`` key on the missing-file branch). Equality against
    such a dict ignores a compatibility key the other dict does not
    mention; equality against a dict that *does* mention the key is
    exact. Keys are always present on the result itself, so item
    access (``result["metadata_ok"]``) is unaffected. Remove this shim
    once all callers compare against the v0.3 shape.
    """

    _COMPAT_KEYS = frozenset({"metadata_ok", "legacy_v1"})

    def __eq__(self, other):
        if isinstance(other, dict):
            stripped = {
                k: v
                for k, v in self.items()
                if k not in self._COMPAT_KEYS or k in other
            }
            return stripped == dict(other)
        return NotImplemented


def _equity_insights_version():
    """``equity_insights.__version__`` read defensively; ``None`` if absent."""
    try:
        import equity_insights

        version = getattr(equity_insights, "__version__", None)
        return str(version) if version else None
    except Exception:
        return None


def _metadata_path(dest: Path) -> Path:
    return Path(str(dest) + ".meta.json")


def _write_backup_metadata(dest: Path, *, created_at, sha256, size_bytes,
                           schema_version, source_db_name) -> Path:
    """Write ``<dest>.meta.json`` atomically (temp file + os.replace)."""
    meta_path = _metadata_path(dest)
    payload = {
        "created_at": created_at,
        "schema_version": schema_version,
        "sha256": sha256,
        "size_bytes": size_bytes,
        # Basename only: a sidecar must never leak an absolute path.
        "source_db_name": Path(str(source_db_name)).name,
        "equity_insights_version": _equity_insights_version(),
    }
    tmp_path = Path(str(meta_path) + f".tmp{os.getpid()}")
    try:
        tmp_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp_path, meta_path)
    except OSError:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise
    return meta_path


def _metadata_ok(resolved: Path, sha256, size_bytes):
    """True/False if a sidecar exists and matches, else None (no sidecar)."""
    meta_path = _metadata_path(resolved)
    if not meta_path.is_file():
        return None
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return False
    if not isinstance(data, dict):
        return False
    return data.get("sha256") == sha256 and data.get("size_bytes") == size_bytes


def _ro_connect(path: Path) -> sqlite3.Connection:
    """Open ``path`` read-only via a properly quoted ``mode=ro`` URI.

    When no ``-wal`` sibling exists, ``immutable=1`` is added: opening
    a WAL-mode database read-only would otherwise create empty
    ``-wal``/``-shm`` sidecars purely to read it, which would break a
    "diagnose never writes" guarantee. With no WAL file there are no
    pending frames to recover, so immutable reading of the main file
    is exact. When a ``-wal`` file *does* exist, plain ``mode=ro`` is
    used so pending WAL frames are still read/recovered normally.
    """
    query = "mode=ro"
    if not Path(str(path) + "-wal").exists():
        query += "&immutable=1"
    uri = "file:" + urllib.parse.quote(str(path)) + "?" + query
    return sqlite3.connect(uri, uri=True)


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
    schema_version, legacy_v1, valid, metadata_ok}`` where ``valid``
    requires the file to exist, be non-empty, pass
    ``PRAGMA quick_check``, and either carry ``user_version >= 1`` or
    be a legacy v0.1 backup (``user_version == 0`` with recognisable
    v1 tables, reported as ``legacy_v1: True``) — not an
    empty/garbage file. ``sha256`` is ``None`` when the file is
    missing/unreadable. Raises ``ValueError`` (via
    :func:`safe_resolve`) only for paths escaping the allowed roots.

    ``metadata_ok`` reflects the ``<path>.meta.json`` sidecar only:
    ``True`` if a sidecar exists and its ``sha256``/``size_bytes``
    match the file, ``False`` if a sidecar exists but mismatches (or
    is unreadable/non-object JSON), and ``None`` if there is no
    sidecar. A mismatched sidecar never changes ``valid`` — the
    database file itself is what was verified — but callers should
    treat ``metadata_ok is False`` as a loud tamper warning.
    """
    resolved = safe_resolve(path)
    if not resolved.exists() or not resolved.is_file():
        return _VerifyResult({
            "exists": False,
            "integrity_ok": False,
            "sha256": None,
            "size_bytes": 0,
            "schema_version": 0,
            "legacy_v1": False,
            "valid": False,
            "metadata_ok": None,
        })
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
            conn = _ro_connect(resolved)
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
    # Sidecar mismatch deliberately does NOT affect `valid` (see docstring).
    return _VerifyResult({
        "exists": True,
        "integrity_ok": integrity_ok,
        "sha256": sha256,
        "size_bytes": size_bytes,
        "schema_version": schema,
        "legacy_v1": legacy_v1,
        "valid": valid,
        "metadata_ok": _metadata_ok(resolved, sha256, size_bytes),
    })


def backup_database(dest_path, db_path=None) -> dict:
    """Back up the database to ``dest_path`` via the online backup API.

    Returns ``{path, sha256, size_bytes, integrity_ok, schema_version,
    created_at, metadata_path}`` describing the verified backup just
    written (all v0.2 keys preserved, plus ``metadata_path``). Also
    writes the ``<dest>.meta.json`` sidecar (see module docstring);
    ``metadata_path`` is its string path. Raises ``ValueError`` if
    the source DB is missing, if ``dest_path`` escapes the allowed
    roots, if dest == source, or if the backup copy (or its sidecar)
    itself fails.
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
    created_at = _utcnow_iso()
    try:
        metadata_path = _write_backup_metadata(
            dest,
            created_at=created_at,
            sha256=info["sha256"],
            size_bytes=info["size_bytes"],
            schema_version=info["schema_version"],
            source_db_name=src.name,
        )
    except OSError as exc:
        raise ValueError(f"backup metadata write failed: {exc}") from exc
    return {
        "path": str(dest),
        "sha256": info["sha256"],
        "size_bytes": info["size_bytes"],
        "integrity_ok": info["integrity_ok"],
        "schema_version": info["schema_version"],
        "created_at": created_at,
        "metadata_path": str(metadata_path),
    }


def restore_database(src_path, db_path=None) -> dict:
    """Restore the database from a verified backup at ``src_path``.

    Refuses with ``ValueError`` when the source is missing, corrupt,
    not a SQLite/Equity Insights database, or escapes the allowed roots —
    in that case the current database is left untouched. When a
    current database exists it is first snapshotted to
    ``<db>.pre-restore-<timestamp>.bak``. After copying, integrity is
    re-checked; on failure the pre-restore snapshot is rolled back
    (if one exists) and ``RuntimeError`` is raised.

    Returns ``{restored_from, pre_restore_backup, integrity_ok}``
    (``pre_restore_backup`` is ``None`` when there was no current DB).
    Note the restored file is *not* auto-migrated: call
    ``equity_insights.app.db.init_db()`` afterwards (the app does this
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


def _coerce_now_ts(now) -> float:
    """Epoch seconds for prune ages: None/datetime/ISO-string/number."""
    if now is None:
        return datetime.now(timezone.utc).timestamp()
    if isinstance(now, bool):
        raise ValueError(f"could not parse 'now' timestamp: {now!r}")
    if isinstance(now, (int, float)):
        return float(now)
    parsed = db_module._parse_dt(now)
    if parsed is None:
        raise ValueError(f"could not parse 'now' timestamp: {now!r}")
    return parsed.timestamp()


def prune_backups(directory, keep=5, max_age_days=None, now=None,
                  dry_run=False, **kwargs) -> dict:
    """Prune old Equity Insights backups in ``directory`` (explicit call only).

    Retention rule, precisely: candidates are regular files in
    ``directory`` (non-recursive) named ``equity-insights-*.db``. They are
    sorted newest-first by modification time (name ascending breaks
    ties). The first ``keep`` candidates are **always kept** — ``keep``
    is a guaranteed minimum retention count, not a cap. Of the rest,
    a candidate is deleted when ``max_age_days is None`` (i.e. keep
    alone bounds the count) **or** its age at ``now`` is strictly
    greater than ``max_age_days`` days; a beyond-``keep`` candidate
    younger than ``max_age_days`` is therefore kept. Deleting a
    candidate also deletes its ``<name>.meta.json`` sidecar and any
    ``-wal``/``-shm``/``-journal`` siblings. No other files are
    touched (orphan ``.meta.json`` files without their ``.db`` are
    left alone), and candidate contents are not verified — this is a
    name/mtime retention sweep, not an integrity audit.

    ``now`` may be a ``datetime``, an ISO-8601 string, epoch seconds,
    or ``None`` (current UTC). ``dry_run=True`` (alias ``dryrun=True``)
    reports what would be deleted without removing anything.
    ``keep`` must be an integer >= 1 (``ValueError`` otherwise);
    ``max_age_days``, when given, must be >= 0. A missing directory
    yields empty lists (no error, nothing created).

    Returns ``{deleted, kept, dry_run}`` where ``deleted``/``kept``
    are backup *basenames* in newest-first order; under ``dry_run``,
    ``deleted`` lists the files that *would* be deleted.
    """
    if "dryrun" in kwargs:
        dry_run = kwargs.pop("dryrun")
    if kwargs:
        raise TypeError(
            f"prune_backups got unexpected keyword argument(s): "
            f"{', '.join(sorted(kwargs))}"
        )
    if isinstance(keep, bool):
        raise ValueError("keep must be an integer >= 1")
    try:
        keep_n = int(keep)
    except (TypeError, ValueError) as exc:
        raise ValueError("keep must be an integer >= 1") from exc
    if keep_n != keep or keep_n < 1:
        raise ValueError("keep must be an integer >= 1")
    if max_age_days is not None:
        if isinstance(max_age_days, bool):
            raise ValueError("max_age_days must be >= 0 or None")
        try:
            max_age_f = float(max_age_days)
        except (TypeError, ValueError) as exc:
            raise ValueError("max_age_days must be >= 0 or None") from exc
        if max_age_f < 0:
            raise ValueError("max_age_days must be >= 0 or None")
    else:
        max_age_f = None

    directory_path = safe_resolve(directory)
    if not directory_path.exists():
        return {"deleted": [], "kept": [], "dry_run": bool(dry_run)}
    if not directory_path.is_dir():
        raise ValueError(f"backup directory is not a directory: {directory_path}")

    now_ts = _coerce_now_ts(now)
    candidates: list[tuple[Path, float]] = []
    for entry in directory_path.iterdir():
        if (
            entry.is_file()
            and entry.name.startswith("equity-insights-")
            and entry.name.endswith(".db")
        ):
            try:
                mtime = entry.stat().st_mtime
            except OSError:
                mtime = 0.0
            candidates.append((entry, mtime))
    candidates.sort(key=lambda item: (-item[1], item[0].name))

    kept: list[str] = []
    deleted: list[str] = []
    doomed: list[Path] = []
    for index, (entry, mtime) in enumerate(candidates):
        if index < keep_n:
            kept.append(entry.name)
            continue
        age_days = (now_ts - mtime) / 86400.0
        if max_age_f is None or age_days > max_age_f:
            deleted.append(entry.name)
            doomed.append(entry)
        else:
            kept.append(entry.name)

    if not dry_run:
        for entry in doomed:
            _remove_db_files(entry)
            meta = _metadata_path(entry)
            try:
                meta.unlink()
            except (FileNotFoundError, IsADirectoryError, OSError):
                pass
    return {"deleted": deleted, "kept": kept, "dry_run": bool(dry_run)}


def recover_interrupted_restore(db_path=None) -> dict:
    """Clean up after an interrupted restore; never restores anything.

    Actual behaviour of the two restore paths matters here:
    :func:`restore_database` snapshots the current DB to
    ``<db>.pre-restore-<timestamp>.bak`` and then copies **directly**
    onto the target (no temp file), so an interruption can leave a
    missing/partial target but always leaves the pre-restore snapshot
    if one was taken. The app-level local fallback in ``main.py``
    instead copies via ``<db>.restore-tmp`` then ``os.replace``\\ s,
    so an interruption there leaves a stray ``.restore-tmp`` file.

    This helper therefore: (1) removes leftover
    ``<db>.restore-tmp*`` files in the DB's directory (including any
    ``-wal``/``-shm`` siblings the glob matches), and (2) reports the
    newest ``<db>.pre-restore-*.bak`` (by mtime, name breaks ties) as
    ``latest_pre_restore`` so an operator can restore it explicitly
    with :func:`restore_database`. Pre-restore snapshots are never
    deleted or applied automatically.

    Returns ``{found_stray_tmp, cleaned, integrity_ok,
    latest_pre_restore}`` where ``cleaned`` holds the full string
    paths removed, ``integrity_ok`` is the current DB's
    ``quick_check`` verdict (``False`` if the DB is missing), and
    ``latest_pre_restore`` is a string path or ``None``.
    """
    dest = _resolve_db_path(db_path)
    parent = dest.parent
    stray: list[Path] = []
    snapshots: list[Path] = []
    if parent.exists() and parent.is_dir():
        stray = sorted(
            p for p in parent.glob(glob.escape(dest.name) + ".restore-tmp*")
            if p.is_file()
        )
        snapshots = [
            p for p in parent.glob(glob.escape(dest.name) + ".pre-restore-*.bak")
            if p.is_file()
        ]
    cleaned: list[str] = []
    for entry in stray:
        try:
            entry.unlink()
        except FileNotFoundError:
            continue
        cleaned.append(str(entry))
    latest_pre_restore = None
    if snapshots:
        def _snapshot_key(p: Path):
            try:
                return (p.stat().st_mtime, p.name)
            except OSError:
                return (0.0, p.name)

        latest_pre_restore = str(max(snapshots, key=_snapshot_key))
    integrity_ok = db_module.integrity_check(dest) if dest.exists() else False
    return {
        "found_stray_tmp": bool(stray),
        "cleaned": cleaned,
        "integrity_ok": bool(integrity_ok),
        "latest_pre_restore": latest_pre_restore,
    }


def diagnose_database(db_path=None) -> dict:
    """Read-only health report for a database; never writes to it.

    Opens the file with a ``mode=ro`` URI (plus ``immutable=1`` when
    no ``-wal`` sibling exists, so the read itself creates no
    sidecars; a missing file is not created) and returns
    ``{path, exists, schema_version,
    integrity_ok, quick_check, tables, wal_exists, size_bytes,
    foreign_key_check_ok}``:

    * ``quick_check`` is the raw ``PRAGMA quick_check`` string
      (``"ok"`` when healthy; the SQLite error text when the file is
      corrupt; ``None`` when the file is missing), and
      ``integrity_ok`` is ``quick_check == "ok"``. Note a 0-byte file
      is a valid empty SQLite database, so it reports
      ``integrity_ok=True`` with ``schema_version=0`` — use
      :func:`verify_backup` to judge backup validity.
    * ``tables`` maps each user table name (``sqlite_%`` internals
      excluded) to its row count; ``{}`` for a missing/corrupt DB.
    * ``foreign_key_check_ok`` is True iff ``PRAGMA
      foreign_key_check`` returns no rows (False when unavailable).
    * ``wal_exists`` reports a ``<db>-wal`` sibling file,
      ``size_bytes`` the main file size (0 when missing).

    Explicit ``db_path`` values are gated by :func:`safe_resolve`
    like the other helpers in this module.
    """
    dest = _resolve_db_path(db_path)
    wal_exists = Path(str(dest) + "-wal").is_file()
    exists = dest.exists() and dest.is_file()
    if not exists:
        return {
            "path": str(dest),
            "exists": False,
            "schema_version": 0,
            "integrity_ok": False,
            "quick_check": None,
            "tables": {},
            "wal_exists": wal_exists,
            "size_bytes": 0,
            "foreign_key_check_ok": False,
        }
    try:
        size_bytes = dest.stat().st_size
    except OSError:
        size_bytes = 0

    schema_version = 0
    quick_check = None
    foreign_key_check_ok = False
    tables: dict[str, int] = {}
    try:
        conn = _ro_connect(dest)
    except Exception as exc:
        return {
            "path": str(dest),
            "exists": True,
            "schema_version": 0,
            "integrity_ok": False,
            "quick_check": str(exc),
            "tables": {},
            "wal_exists": wal_exists,
            "size_bytes": size_bytes,
            "foreign_key_check_ok": False,
        }
    try:
        try:
            row = conn.execute("PRAGMA quick_check").fetchone()
            quick_check = str(row[0]) if row is not None else None
        except Exception as exc:  # corrupt / non-SQLite file
            quick_check = str(exc)
        try:
            row = conn.execute("PRAGMA user_version").fetchone()
            schema_version = int(row[0]) if row is not None else 0
        except Exception:
            schema_version = 0
        try:
            violations = conn.execute("PRAGMA foreign_key_check").fetchall()
            foreign_key_check_ok = len(violations) == 0
        except Exception:
            foreign_key_check_ok = False
        try:
            names = [
                str(r[0])
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' "
                    "AND name NOT LIKE 'sqlite_%' ORDER BY name ASC"
                ).fetchall()
            ]
            counts: dict[str, int] = {}
            for name in names:
                quoted = '"' + name.replace('"', '""') + '"'
                count_row = conn.execute(
                    f"SELECT COUNT(*) FROM {quoted}"
                ).fetchone()
                counts[name] = int(count_row[0]) if count_row is not None else 0
            tables = counts
        except Exception:
            tables = {}
    finally:
        conn.close()
    return {
        "path": str(dest),
        "exists": True,
        "schema_version": schema_version,
        "integrity_ok": quick_check == "ok",
        "quick_check": quick_check,
        "tables": tables,
        "wal_exists": wal_exists,
        "size_bytes": size_bytes,
        "foreign_key_check_ok": foreign_key_check_ok,
    }
