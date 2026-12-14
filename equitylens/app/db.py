"""SQLite persistence for EquityLens (offline-first).

Database path resolution (in priority order):
1. ``EQUITYLENS_DB`` environment variable (read on every call, so tests may
   set it after import).
2. Module-level ``DB_PATH`` (monkeypatchable by tests).
3. ``<project_root>/data/equitylens.db``.

WAL mode is enabled. ``init_db()`` creates the ``scenarios`` and
``regulatory_audit`` tables. Saving a scenario NEVER overwrites an existing
row: ``save_scenario`` returns ``False`` when the name already exists.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

DB_PATH = Path(os.environ.get("EQUITYLENS_DB") or (PROJECT_ROOT / "data" / "equitylens.db"))


def get_db_path() -> Path:
    """Resolve the current database path (env wins, then DB_PATH)."""
    env_path = os.environ.get("EQUITYLENS_DB")
    if env_path:
        return Path(env_path)
    return Path(DB_PATH)


def _connect() -> sqlite3.Connection:
    path = get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
    except sqlite3.Error:
        pass
    return conn


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS scenarios (
        name TEXT PRIMARY KEY,
        payload_json TEXT NOT NULL,
        created_at TEXT NOT NULL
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
)


def init_db() -> Path:
    """Create tables if needed. Returns the database path."""
    conn = _connect()
    try:
        with conn:
            for statement in _SCHEMA:
                conn.execute(statement)
    finally:
        conn.close()
    return get_db_path()


def _ensure_schema(conn: sqlite3.Connection) -> None:
    for statement in _SCHEMA:
        conn.execute(statement)


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------

def save_scenario(name: str, payload) -> bool:
    """Save a scenario. Returns False (never overwrites) if name exists."""
    if not name or not str(name).strip():
        raise ValueError("scenario name must not be empty")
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
    """Return {'name', 'payload', 'created_at'} or None if not found."""
    conn = _connect()
    try:
        _ensure_schema(conn)
        row = conn.execute(
            "SELECT name, payload_json, created_at FROM scenarios WHERE name = ?",
            (str(name),),
        ).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(row["payload_json"])
        except (TypeError, ValueError):
            payload = row["payload_json"]
        return {
            "name": row["name"],
            "payload": payload,
            "created_at": row["created_at"],
        }
    finally:
        conn.close()


def list_scenarios() -> list[dict]:
    """Return [{'name': ..., 'created_at': ...}, ...] ordered by name."""
    conn = _connect()
    try:
        _ensure_schema(conn)
        rows = conn.execute(
            "SELECT name, created_at FROM scenarios ORDER BY name ASC"
        ).fetchall()
        return [{"name": r["name"], "created_at": r["created_at"]} for r in rows]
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
