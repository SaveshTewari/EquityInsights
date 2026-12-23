"""Append-only security audit log (v0.2).

Writes redacted events to a ``security_audit`` table in the application
SQLite database (or a caller-supplied connection/path).  Detail payloads
are passed through :func:`equity_insights.security.redaction.redact_mapping`
again on write — defence in depth, so a caller that forgets to redact
cannot leak a sensitive key into the log via this helper.  Audit rows
are a local accountability record, not tamper-proof storage: anyone
with write access to the DB file can alter them (see SECURITY.md).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .redaction import redact_mapping

__all__ = ["audit_event", "read_audit"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS security_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    action TEXT NOT NULL,
    detail_json TEXT NOT NULL
)
"""


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _default_db_path() -> Path:
    try:
        from equity_insights.app.db import get_db_path

        return Path(get_db_path())
    except Exception:
        return Path(__file__).resolve().parents[2] / "data" / "equity_insights.db"


def _resolve_target(conn_or_path):
    """Return (connection, owned?) for a Connection, path, or None."""
    if conn_or_path is None:
        return sqlite3.connect(str(_default_db_path()), timeout=30.0), True
    if isinstance(conn_or_path, sqlite3.Connection):
        return conn_or_path, False
    path = Path(conn_or_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(str(path), timeout=30.0), True


def _ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute(_SCHEMA)


def audit_event(conn_or_path, action, detail_redacted=None, **kwargs) -> None:
    """Append one redacted audit event.

    ``conn_or_path`` is a ``sqlite3.Connection`` (not closed here) or a
    filesystem path (opened and closed here).  ``detail_redacted`` is a
    dict (``detail=`` accepted as an alias); it is redacted again before
    storage.  Callers should still only pass low-sensitivity context —
    never a raw request payload.
    """
    if detail_redacted is None and "detail" in kwargs:
        detail_redacted = kwargs.pop("detail")
    if kwargs:
        raise TypeError(f"unexpected audit_event arguments: {sorted(kwargs)}")
    if not action or not str(action).strip():
        raise ValueError("audit action must not be empty")

    detail = detail_redacted if isinstance(detail_redacted, dict) else (
        {} if detail_redacted is None else {"value": detail_redacted}
    )
    redacted = redact_mapping(detail)
    detail_json = json.dumps(redacted, default=str, sort_keys=True)[:10000]

    conn, owned = _resolve_target(conn_or_path)
    try:
        with conn:
            _ensure_table(conn)
            conn.execute(
                "INSERT INTO security_audit (ts, action, detail_json) VALUES (?, ?, ?)",
                (_utcnow_iso(), str(action), detail_json),
            )
    finally:
        if owned:
            conn.close()


def read_audit(conn_or_path=None, limit: int = 100, **kwargs) -> list[dict]:
    """Return recent audit events, newest first.

    Accepts ``read_audit(path_or_conn, limit)``, ``read_audit(path)``,
    or ``read_audit(limit)`` / ``read_audit()`` against the application
    database.  Each row is ``{id, ts, action, detail, detail_json}``
    with ``detail`` parsed from the stored (already redacted) JSON.
    """
    # read_audit(10) form: first positional is the limit.
    if isinstance(conn_or_path, int) and not isinstance(conn_or_path, bool):
        limit = conn_or_path
        conn_or_path = None
    if "conn_or_path" in kwargs:
        if conn_or_path is not None:
            raise TypeError("conn_or_path supplied twice")
        conn_or_path = kwargs.pop("conn_or_path")
    if kwargs:
        raise TypeError(f"unexpected read_audit arguments: {sorted(kwargs)}")
    limit_value = max(0, int(limit))

    conn, owned = _resolve_target(conn_or_path)
    try:
        _ensure_table(conn)
        conn.commit()
        rows = conn.execute(
            "SELECT id, ts, action, detail_json FROM security_audit "
            "ORDER BY id DESC LIMIT ?",
            (limit_value,),
        ).fetchall()
        out = []
        for row in rows:
            row_id, ts, action, detail_json = row
            try:
                detail = json.loads(detail_json)
            except (TypeError, ValueError):
                detail = {}
            out.append(
                {
                    "id": row_id,
                    "ts": ts,
                    "action": action,
                    "detail": detail,
                    "detail_json": detail_json,
                }
            )
        return out
    finally:
        if owned:
            conn.close()
