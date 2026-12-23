"""SQLite persistence for Equity Insights (offline-first).

Database path resolution (in priority order):
1. ``EQUITY_INSIGHTS_DB`` environment variable (read on every call, so tests may
   set it after import).
2. Module-level ``DB_PATH`` (monkeypatchable by tests).
3. ``<project_root>/data/equity_insights.db``.

WAL mode is enabled. ``init_db()`` creates the ``scenarios`` and
``regulatory_audit`` tables (v1-compatible) plus the v2 ``datasets`` and
``snapshots`` tables, indexes, and sets ``PRAGMA user_version = 2``
(``SCHEMA_VERSION``). Saving a scenario/dataset/snapshot NEVER overwrites
an existing row: the save functions return ``False`` when the name
already exists.

v1 -> v2 migration is in-place and idempotent: existing ``scenarios``
rows (and the whole ``regulatory_audit`` table) are preserved, the
nullable ``scenarios.archived_at`` column is added with
``ALTER TABLE ... ADD COLUMN`` only when missing, the new tables/indexes
are created with ``CREATE ... IF NOT EXISTS``, and ``user_version`` is
raised to 2. ``init_db()`` (and therefore every public function, which
calls the same migration-friendly ``_ensure_schema``) may be run any
number of times on a v1 or v2 database.

Archived scenarios are hidden from ``list_scenarios()`` by default but
never deleted by ``archive_scenario``; only an explicit
``purge_archived(older_than_days)`` call removes them, and only once
their ``archived_at`` timestamp is older than the cutoff. There is no
background retention job.

v0.3 resilience helpers (explicit-call only, no background jobs):
``safe_transaction(conn)`` commits/rolls back an existing connection,
``migrate()`` is an idempotent version-reporting wrapper over
``init_db()`` (v2 is the maximum; newer stamps are left untouched),
and ``vacuum_and_analyze()`` is an explicit ``VACUUM``/``ANALYZE``
maintenance call.

See ``DATABASE.md`` for schema, backup/restore and corruption-recovery
notes.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

SCHEMA_VERSION = 2

DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "equity_insights.db"
# Legacy path kept solely for non-destructive migration of pre-rebrand data.
LEGACY_DB_PATH = PROJECT_ROOT / "data" / "equitylens.db"

DB_PATH = Path(os.environ.get("EQUITY_INSIGHTS_DB") or DEFAULT_DB_PATH)


def _migrate_legacy_db_if_needed(target: Path) -> None:
    """Copy a pre-rebrand database to ``DEFAULT_DB_PATH`` without deleting it.

    Runs only when ``EQUITY_INSIGHTS_DB`` is unset, ``target`` is the default
    database path, ``target`` does not yet exist, and ``LEGACY_DB_PATH`` exists.
    """
    if os.environ.get("EQUITY_INSIGHTS_DB"):
        return
    try:
        if target.resolve() != DEFAULT_DB_PATH.resolve():
            return
    except OSError:
        return
    if target.exists() or not LEGACY_DB_PATH.is_file():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".{target.name}.migrate-{os.getpid()}.tmp"
    src_conn = None
    dst_conn = None
    try:
        src_conn = sqlite3.connect(str(LEGACY_DB_PATH), timeout=30.0)
        dst_conn = sqlite3.connect(str(tmp_path), timeout=30.0)
        src_conn.backup(dst_conn)
        check = dst_conn.execute("PRAGMA quick_check").fetchone()
        if not check or str(check[0]).strip().lower() != "ok":
            raise sqlite3.DatabaseError(f"legacy DB quick_check failed: {check!r}")
    except Exception:
        if dst_conn is not None:
            dst_conn.close()
            dst_conn = None
        if src_conn is not None:
            src_conn.close()
            src_conn = None
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    else:
        dst_conn.close()
        src_conn.close()
        if not target.exists():
            os.replace(tmp_path, target)
        else:
            tmp_path.unlink(missing_ok=True)


def get_db_path() -> Path:
    """Resolve the current database path (env wins, then DB_PATH)."""
    env_path = os.environ.get("EQUITY_INSIGHTS_DB")
    if env_path:
        return Path(env_path)
    return Path(DB_PATH)


def _resolve(db_path=None) -> Path:
    """Resolve an explicit ``db_path`` argument or the configured path."""
    if db_path is None:
        return get_db_path()
    return Path(db_path)


def _connect(db_path=None) -> sqlite3.Connection:
    path = _resolve(db_path)
    _migrate_legacy_db_if_needed(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
    except sqlite3.Error:
        pass
    return conn


def _connect_existing(path) -> sqlite3.Connection:
    """Connect to an existing file without creating it or its schema."""
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    return conn


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_dt(value):
    """Parse a datetime / ISO-8601 string; return aware UTC datetime or None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
        try:
            dt = datetime.fromisoformat(candidate)
        except ValueError:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    dt = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
            else:
                return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS scenarios (
        name TEXT PRIMARY KEY,
        payload_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        archived_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS regulatory_audit (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        action TEXT NOT NULL,
        package_id TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS datasets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        kind TEXT,
        payload_json TEXT NOT NULL,
        source TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        payload_json TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
)

# Indexes are created only AFTER the archived_at migration below, so a
# v1 scenarios table (which has no archived_at yet) cannot fail here.
_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_scenarios_name ON scenarios (name)",
    "CREATE INDEX IF NOT EXISTS idx_scenarios_created_at ON scenarios (created_at)",
    "CREATE INDEX IF NOT EXISTS idx_scenarios_archived_at ON scenarios (archived_at)",
    "CREATE INDEX IF NOT EXISTS idx_regulatory_audit_created_at ON regulatory_audit (created_at)",
    "CREATE INDEX IF NOT EXISTS idx_datasets_name ON datasets (name)",
    "CREATE INDEX IF NOT EXISTS idx_datasets_created_at ON datasets (created_at)",
    "CREATE INDEX IF NOT EXISTS idx_datasets_kind ON datasets (kind)",
    "CREATE INDEX IF NOT EXISTS idx_snapshots_name ON snapshots (name)",
    "CREATE INDEX IF NOT EXISTS idx_snapshots_created_at ON snapshots (created_at)",
)


def _ensure_schema(conn: sqlite3.Connection) -> None:
    """Create/migrate all tables and indexes; idempotent for v1 and v2.

    Existing v1 ``scenarios`` tables lack ``archived_at`` (their
    ``CREATE TABLE IF NOT EXISTS`` is a no-op), so the column is added
    via a migration-friendly ``ALTER TABLE`` guarded by a
    ``PRAGMA table_info`` check. No rows are ever dropped or rewritten.
    """
    for statement in _SCHEMA:
        conn.execute(statement)
    columns = [
        row[1] for row in conn.execute("PRAGMA table_info(scenarios)").fetchall()
    ]
    # table_info rows are (cid, name, type, notnull, dflt, pk); with
    # row_factory=Row, positional access still works. Fall back to the
    # mapping form defensively in case of a different factory.
    if columns and isinstance(columns[0], dict):
        columns = [c["name"] for c in columns]
    if columns and "archived_at" not in columns:
        conn.execute("ALTER TABLE scenarios ADD COLUMN archived_at TEXT")
    for statement in _INDEXES:
        conn.execute(statement)
    conn.execute(f"PRAGMA user_version = {int(SCHEMA_VERSION)}")


# ---------------------------------------------------------------------------
# Initialisation / introspection
# ---------------------------------------------------------------------------

def init_db(db_path=None) -> Path:
    """Create/migrate tables if needed. Returns the database path as v1 did.

    ``db_path`` is optional and additive (v0.2 callers pass nothing):
    when given, that database is initialised/migrated and its path is
    returned; when omitted, the configured path is used exactly as
    before.
    """
    conn = _connect(db_path)
    try:
        with conn:
            _ensure_schema(conn)
    finally:
        conn.close()
    return get_db_path() if db_path is None else _resolve(db_path)


def schema_version(db_path=None) -> int:
    """Return ``PRAGMA user_version`` for the DB (0 if missing/unreadable).

    A missing file yields 0 (no file is created). A corrupt/non-SQLite
    file also yields 0 rather than leaking ``sqlite3.DatabaseError``;
    use :func:`integrity_check` to distinguish the two cases. A fresh
    v1 database (pre-v0.2 code) has ``user_version`` 0 until
    :func:`init_db` migrates it to 2.
    """
    path = _resolve(db_path)
    if not path.exists() or not path.is_file():
        return 0
    try:
        conn = _connect_existing(path)
        try:
            row = conn.execute("PRAGMA user_version").fetchone()
            if row is None:
                return 0
            value = row[0]
            return int(value)
        finally:
            conn.close()
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return 0


def integrity_check(db_path=None) -> bool:
    """True iff ``PRAGMA quick_check`` returns ``"ok"`` for the DB.

    Missing files and corrupt/non-SQLite files return ``False``; no
    ``sqlite3`` exception leaks (only the documented return value).
    Note a 0-byte file is a valid empty SQLite database per SQLite
    itself, so ``quick_check`` is ``"ok"`` for it; callers needing a
    real Equity Insights backup should also check :func:`schema_version`
    (see ``equity_insights.app.backup.verify_backup``, which requires
    ``schema_version >= 1``).
    """
    path = _resolve(db_path)
    if not path.exists() or not path.is_file():
        return False
    try:
        conn = _connect_existing(path)
        try:
            row = conn.execute("PRAGMA quick_check").fetchone()
            if row is None:
                return False
            return str(row[0]).strip().lower() == "ok"
        finally:
            conn.close()
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return False


def database_status(db_path=None) -> dict:
    """Return ``{path, schema_version, integrity_ok, size_bytes, tables}``.

    ``path`` is a string. ``tables`` lists user tables (``sqlite_%``
    internals excluded), sorted; it is ``[]`` for a missing/corrupt DB.
    """
    path = _resolve(db_path)
    tables: list[str] = []
    if path.exists() and path.is_file():
        try:
            conn = _connect_existing(path)
            try:
                rows = conn.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                    "ORDER BY name ASC"
                ).fetchall()
                tables = [str(r[0]) for r in rows]
            finally:
                conn.close()
        except (sqlite3.Error, OSError, ValueError, TypeError):
            tables = []
    try:
        size_bytes = path.stat().st_size if path.exists() and path.is_file() else 0
    except OSError:
        size_bytes = 0
    return {
        "path": str(path),
        "schema_version": schema_version(path),
        "integrity_ok": integrity_check(path),
        "size_bytes": size_bytes,
        "tables": tables,
    }


@contextlib.contextmanager
def safe_transaction(conn):
    """Run a block inside a transaction on an existing connection.

    Commits on clean exit; on any exception rolls back and re-raises
    the original exception. The caller owns ``conn`` (it is not
    closed). If the connection is not already in a transaction, an
    explicit ``BEGIN`` is issued first so the helper also works for
    autocommit connections (``isolation_level=None``), where a bare
    ``rollback()`` would otherwise have nothing to undo.

    This is not savepoint-aware: commit/rollback applies to the
    connection's current transaction, so do not nest it inside an
    outer transaction you expect to survive an inner failure.
    """
    if conn is None:
        raise ValueError("conn must not be None")
    if not getattr(conn, "in_transaction", False):
        try:
            conn.execute("BEGIN")
        except Exception:
            pass  # a transaction may have begun concurrently; proceed
    try:
        yield conn
    except BaseException:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    try:
        conn.commit()
    except BaseException:
        try:
            conn.rollback()
        except Exception:
            pass
        raise


def migrate(db_path=None) -> dict:
    """Migrate the database to ``SCHEMA_VERSION``; idempotent.

    Returns ``{from_version, to_version, applied}``:

    * ``from_version`` is ``PRAGMA user_version`` before the call
      (0 for a missing/fresh file and for an unstamped legacy v1 file).
    * ``to_version`` is ``user_version`` after the call.
    * ``applied`` lists what this call did: ``["create_schema_v2"]``
      for a freshly created database, ``["migrate_v1_to_v2"]`` for a
      pre-existing database below v2, and ``[]`` when the database was
      already at v2 (``init_db`` is still run, so missing tables on a
      v2-stamped file are healed, but no version step is reported).

    This is a thin wrapper over :func:`init_db` (``SCHEMA_VERSION``,
    currently 2, is the maximum). A database stamped with a *higher*
    version than this code understands is left completely untouched
    (no downgrade) and reported as ``applied == []`` with
    ``to_version == from_version``. A corrupt/non-SQLite file raises
    ``sqlite3.Error`` from ``init_db``; use
    ``equity_insights.app.backup.diagnose_database`` to inspect such a file.
    """
    target = _resolve(db_path)
    from_version = schema_version(target)
    if from_version > SCHEMA_VERSION:
        return {"from_version": from_version, "to_version": from_version, "applied": []}
    existed = target.exists() and target.is_file()
    init_db(target)
    to_version = schema_version(target)
    if from_version == SCHEMA_VERSION:
        applied: list[str] = []
    elif existed:
        applied = ["migrate_v1_to_v2"]
    else:
        applied = ["create_schema_v2"]
    return {"from_version": from_version, "to_version": to_version, "applied": applied}


def vacuum_and_analyze(db_path=None) -> dict:
    """Run ``VACUUM`` then ``ANALYZE`` on the database (explicit call only).

    Maintenance utility; nothing calls this automatically. Returns
    ``{ok, freed_pages_before, freed_pages_after, freelist_count_before,
    freelist_count_after, freed_pages}`` where the ``*_before`` values
    are ``PRAGMA freelist_count`` (pages on the freelist, available to
    reclaim) before the vacuum, the ``*_after`` values are the same
    pragma afterwards, and ``freed_pages`` is ``before - after``.
    Unavailable values (missing/corrupt database) are ``None`` — never
    silently reported as 0 — and ``error`` then carries the reason.

    A missing database is *not* created: ``ok`` is False and no file
    appears. A corrupt database also yields ``ok`` False (the
    ``sqlite3`` error is captured, not leaked). ``ANALYZE`` creates
    SQLite's ``sqlite_stat1`` bookkeeping table, as usual.
    """
    path = _resolve(db_path)
    result = {
        "ok": False,
        "freed_pages_before": None,
        "freed_pages_after": None,
        "freelist_count_before": None,
        "freelist_count_after": None,
        "freed_pages": None,
    }
    if not path.exists() or not path.is_file():
        result["error"] = "database does not exist"
        return result
    conn = None
    try:
        conn = _connect(path)
        conn.commit()
        before_row = conn.execute("PRAGMA freelist_count").fetchone()
        before = int(before_row[0]) if before_row is not None else None
        result["freed_pages_before"] = before
        result["freelist_count_before"] = before
        # VACUUM cannot run inside a transaction; autocommit mode
        # guarantees the (already committed) connection is not in one.
        conn.isolation_level = None
        conn.execute("VACUUM")
        conn.execute("ANALYZE")
        after_row = conn.execute("PRAGMA freelist_count").fetchone()
        after = int(after_row[0]) if after_row is not None else None
        result["freed_pages_after"] = after
        result["freelist_count_after"] = after
        if before is not None and after is not None:
            result["freed_pages"] = before - after
        result["ok"] = True
        return result
    except (sqlite3.Error, OSError, ValueError, TypeError) as exc:
        result["error"] = str(exc)
        return result
    finally:
        if conn is not None:
            conn.close()


def _loads(raw):
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return raw


def _validate_name(name, what: str) -> str:
    if not name or not str(name).strip():
        raise ValueError(f"{what} name must not be empty")
    return str(name)


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------

def save_scenario(name: str, payload) -> bool:
    """Save a scenario. Returns False (never overwrites) if name exists."""
    _validate_name(name, "scenario")
    payload_json = json.dumps(payload, default=str)
    created_at = _utcnow_iso()
    conn = _connect()
    try:
        with conn:
            _ensure_schema(conn)
            try:
                conn.execute(
                    "INSERT INTO scenarios (name, payload_json, created_at) VALUES (?, ?, ?)",
                    (str(name), payload_json, created_at),
                )
            except sqlite3.IntegrityError:
                return False
        return True
    finally:
        conn.close()


def get_scenario(name: str):
    """Return {'name', 'payload', 'created_at', 'archived_at'} or None."""
    conn = _connect()
    try:
        _ensure_schema(conn)
        conn.commit()
        row = conn.execute(
            "SELECT name, payload_json, created_at, archived_at "
            "FROM scenarios WHERE name = ?",
            (str(name),),
        ).fetchone()
        if row is None:
            return None
        return {
            "name": row["name"],
            "payload": _loads(row["payload_json"]),
            "created_at": row["created_at"],
            "archived_at": row["archived_at"],
        }
    finally:
        conn.close()


def list_scenarios(include_archived: bool = False) -> list[dict]:
    """Return [{'name', 'created_at', 'archived_at'}] ordered by name.

    Archived scenarios are excluded unless ``include_archived=True``.
    The no-argument call is exactly the v0.1 behaviour for databases
    with no archived rows.
    """
    conn = _connect()
    try:
        _ensure_schema(conn)
        conn.commit()
        if include_archived:
            rows = conn.execute(
                "SELECT name, created_at, archived_at FROM scenarios "
                "ORDER BY name ASC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT name, created_at, archived_at FROM scenarios "
                "WHERE archived_at IS NULL ORDER BY name ASC"
            ).fetchall()
        return [
            {
                "name": r["name"],
                "created_at": r["created_at"],
                "archived_at": r["archived_at"],
            }
            for r in rows
        ]
    finally:
        conn.close()


def delete_scenario(name: str) -> bool:
    """Delete a scenario. Returns True if a row was removed."""
    conn = _connect()
    try:
        with conn:
            _ensure_schema(conn)
            cursor = conn.execute(
                "DELETE FROM scenarios WHERE name = ?", (str(name),)
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def archive_scenario(name: str) -> bool:
    """Mark a scenario archived (sets ``archived_at``); never deletes it.

    Returns True only when an active row was newly archived; False when
    the scenario does not exist or is already archived.
    """
    if not name or not str(name).strip():
        raise ValueError("scenario name must not be empty")
    conn = _connect()
    try:
        with conn:
            _ensure_schema(conn)
            cursor = conn.execute(
                "UPDATE scenarios SET archived_at = ? "
                "WHERE name = ? AND archived_at IS NULL",
                (_utcnow_iso(), str(name)),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def purge_archived(older_than_days: int, now=None) -> int:
    """Delete archived scenarios older than ``older_than_days`` days.

    Explicit-call only (no background job). A scenario is deleted only
    when its ``archived_at`` parses as a timestamp and is strictly
    before ``now - older_than_days``; active scenarios and recently
    archived ones are never touched, and rows with unparseable
    ``archived_at`` values are left in place. ``now`` may be a
    ``datetime`` or an ISO-8601 string (default: current UTC time).
    Returns the number of rows deleted.
    """
    if isinstance(older_than_days, bool):
        raise ValueError("older_than_days must be a non-negative integer")
    try:
        days = int(older_than_days)
    except (TypeError, ValueError) as exc:
        raise ValueError("older_than_days must be a non-negative integer") from exc
    if days < 0:
        raise ValueError("older_than_days must be a non-negative integer")
    now_dt = _parse_dt(now) if now is not None else datetime.now(timezone.utc)
    if now_dt is None:
        raise ValueError(f"could not parse 'now' timestamp: {now!r}")
    cutoff = now_dt - timedelta(days=days)

    conn = _connect()
    try:
        _ensure_schema(conn)
        conn.commit()
        rows = conn.execute(
            "SELECT name, archived_at FROM scenarios "
            "WHERE archived_at IS NOT NULL"
        ).fetchall()
        doomed = []
        for row in rows:
            archived_at = _parse_dt(row["archived_at"])
            if archived_at is not None and archived_at < cutoff:
                doomed.append(str(row["name"]))
        if doomed:
            with conn:
                for scenario_name in doomed:
                    conn.execute(
                        "DELETE FROM scenarios WHERE name = ? "
                        "AND archived_at IS NOT NULL",
                        (scenario_name,),
                    )
        return len(doomed)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Datasets
# ---------------------------------------------------------------------------

def save_dataset(name: str, kind, payload, source: str = "api") -> bool:
    """Save a named dataset. Returns False (never overwrites) if name exists."""
    _validate_name(name, "dataset")
    payload_json = json.dumps(payload, default=str)
    conn = _connect()
    try:
        with conn:
            _ensure_schema(conn)
            try:
                conn.execute(
                    "INSERT INTO datasets (name, kind, payload_json, source, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        str(name),
                        None if kind is None else str(kind),
                        payload_json,
                        None if source is None else str(source),
                        _utcnow_iso(),
                    ),
                )
            except sqlite3.IntegrityError:
                return False
        return True
    finally:
        conn.close()


def get_dataset(name: str):
    """Return {'id','name','kind','payload','source','created_at'} or None."""
    conn = _connect()
    try:
        _ensure_schema(conn)
        conn.commit()
        row = conn.execute(
            "SELECT id, name, kind, payload_json, source, created_at "
            "FROM datasets WHERE name = ?",
            (str(name),),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "kind": row["kind"],
            "payload": _loads(row["payload_json"]),
            "source": row["source"],
            "created_at": row["created_at"],
        }
    finally:
        conn.close()


def list_datasets() -> list[dict]:
    """Return dataset metadata (no payload) ordered by name."""
    conn = _connect()
    try:
        _ensure_schema(conn)
        conn.commit()
        rows = conn.execute(
            "SELECT id, name, kind, source, created_at FROM datasets "
            "ORDER BY name ASC"
        ).fetchall()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "kind": r["kind"],
                "source": r["source"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
    finally:
        conn.close()


def delete_dataset(name: str) -> bool:
    """Delete a dataset. Returns True if a row was removed."""
    conn = _connect()
    try:
        with conn:
            _ensure_schema(conn)
            cursor = conn.execute(
                "DELETE FROM datasets WHERE name = ?", (str(name),)
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Snapshots
# ---------------------------------------------------------------------------

def save_snapshot(name: str, payload) -> bool:
    """Save a named snapshot. Returns False (never overwrites) if name exists."""
    _validate_name(name, "snapshot")
    payload_json = json.dumps(payload, default=str)
    conn = _connect()
    try:
        with conn:
            _ensure_schema(conn)
            try:
                conn.execute(
                    "INSERT INTO snapshots (name, payload_json, created_at) "
                    "VALUES (?, ?, ?)",
                    (str(name), payload_json, _utcnow_iso()),
                )
            except sqlite3.IntegrityError:
                return False
        return True
    finally:
        conn.close()


def get_snapshot(name: str):
    """Return {'id', 'name', 'payload', 'created_at'} or None."""
    conn = _connect()
    try:
        _ensure_schema(conn)
        conn.commit()
        row = conn.execute(
            "SELECT id, name, payload_json, created_at FROM snapshots "
            "WHERE name = ?",
            (str(name),),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "payload": _loads(row["payload_json"]),
            "created_at": row["created_at"],
        }
    finally:
        conn.close()


def list_snapshots() -> list[dict]:
    """Return snapshot metadata (no payload) ordered by name."""
    conn = _connect()
    try:
        _ensure_schema(conn)
        conn.commit()
        rows = conn.execute(
            "SELECT id, name, created_at FROM snapshots ORDER BY name ASC"
        ).fetchall()
        return [
            {"id": r["id"], "name": r["name"], "created_at": r["created_at"]}
            for r in rows
        ]
    finally:
        conn.close()


def delete_snapshot(name: str) -> bool:
    """Delete a snapshot. Returns True if a row was removed."""
    conn = _connect()
    try:
        with conn:
            _ensure_schema(conn)
            cursor = conn.execute(
                "DELETE FROM snapshots WHERE name = ?", (str(name),)
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Regulatory audit trail
# ---------------------------------------------------------------------------

def log_regulatory_audit(action: str, package_id: str | None = None) -> bool:
    """Append a regulatory audit row. Best-effort; returns success."""
    try:
        conn = _connect()
        try:
            with conn:
                _ensure_schema(conn)
                conn.execute(
                    "INSERT INTO regulatory_audit (action, package_id, created_at) "
                    "VALUES (?, ?, ?)",
                    (str(action), str(package_id) if package_id is not None else None, _utcnow_iso()),
                )
            return True
        finally:
            conn.close()
    except Exception:
        return False


# Backwards/alternate names some callers may expect.
add_regulatory_audit = log_regulatory_audit
record_regulatory_audit = log_regulatory_audit


def list_regulatory_audit(limit: int = 100) -> list[dict]:
    conn = _connect()
    try:
        _ensure_schema(conn)
        conn.commit()
        rows = conn.execute(
            "SELECT id, action, package_id, created_at FROM regulatory_audit "
            "ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "action": r["action"],
                "package_id": r["package_id"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
    finally:
        conn.close()


__all__ = [
    "SCHEMA_VERSION",
    "PROJECT_ROOT",
    "DB_PATH",
    "get_db_path",
    "init_db",
    "migrate",
    "safe_transaction",
    "vacuum_and_analyze",
    "schema_version",
    "database_status",
    "integrity_check",
    "save_scenario",
    "get_scenario",
    "list_scenarios",
    "delete_scenario",
    "archive_scenario",
    "purge_archived",
    "save_dataset",
    "get_dataset",
    "list_datasets",
    "delete_dataset",
    "save_snapshot",
    "get_snapshot",
    "list_snapshots",
    "delete_snapshot",
    "log_regulatory_audit",
    "add_regulatory_audit",
    "record_regulatory_audit",
    "list_regulatory_audit",
]
