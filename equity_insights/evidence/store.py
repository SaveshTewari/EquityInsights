"""SQLite-backed store for employment-equity evidence items.

``EvidenceStore`` creates its own tables idempotently
(``evidence_items``, ``evidence_notes``, ``evidence_audit``) in the SQLite
file/connection it is given, so it does not depend on (or modify)
``equity_insights/app/db.py``.  Pass ``db_path`` or a ``sqlite3`` connection
(``conn`` wins if both are given); with neither, the path is the
``EQUITY_INSIGHTS_DB`` environment variable if set, else
``<project_root>/data/equity_insights.db``.

This module only *records* documented circumstances for qualified human
review.  It never concludes that reasonable grounds exist or that an
employer is legally compliant — see
``equity_insights.evidence.categories.DISCLAIMER``, carried on every report.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from .categories import DISCLAIMER, REASONABLE_GROUND_CATEGORIES, STATUSES

PROJECT_ROOT = Path(__file__).resolve().parents[2]

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS evidence_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        category TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        source_ref TEXT NOT NULL DEFAULT '',
        scenario_name TEXT,
        status TEXT NOT NULL DEFAULT 'draft',
        review_due TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS evidence_notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id INTEGER NOT NULL REFERENCES evidence_items(id),
        note TEXT NOT NULL,
        author_role TEXT NOT NULL DEFAULT 'system',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS evidence_audit (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id INTEGER NOT NULL REFERENCES evidence_items(id),
        action TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
)

_ITEM_COLUMNS = (
    "id, title, category, description, source_ref, scenario_name, "
    "status, review_due, created_at, updated_at"
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalise_today(today) -> str:
    """Return an ISO date string (YYYY-MM-DD) for *today*.

    ``None`` means the current UTC date.  Date/datetime objects and ISO
    datetime strings are truncated to their date part, since
    ``review_due`` values are ISO dates compared lexicographically.
    """
    if today is None:
        return datetime.now(timezone.utc).date().isoformat()
    try:
        return datetime.fromisoformat(str(today).strip()).date().isoformat()
    except ValueError as exc:
        raise ValueError("today must be an ISO date or datetime") from exc


def _normalise_due(value):
    if value is None:
        return None
    try:
        return datetime.fromisoformat(str(value).strip()).date().isoformat()
    except ValueError as exc:
        raise ValueError("review_due must be a valid ISO date") from exc


def default_db_path() -> Path:
    """Env ``EQUITY_INSIGHTS_DB`` if set, else ``<root>/data/equity_insights.db``."""
    env_path = os.environ.get("EQUITY_INSIGHTS_DB")
    if env_path:
        return Path(env_path)
    return PROJECT_ROOT / "data" / "equity_insights.db"


@dataclass
class EvidenceItem:
    id: int | None = None
    title: str = ""
    category: str = ""
    description: str = ""
    source_ref: str = ""
    scenario_name: str | None = None
    status: str = "draft"
    review_due: str | None = None
    created_at: str = ""
    updated_at: str = ""


class EvidenceStore:
    """Evidence items, notes and audit trail in a SQLite database."""

    def __init__(self, db_path=None, conn=None):
        # Tolerate a connection passed positionally as the first argument.
        if conn is None and isinstance(db_path, sqlite3.Connection):
            conn, db_path = db_path, None
        self._lock = threading.RLock()
        self._owns_conn = conn is None
        if conn is not None:
            self._conn = conn
            self.db_path = Path(db_path) if db_path is not None else None
        else:
            path = Path(db_path) if db_path is not None else default_db_path()
            self.db_path = path
            if str(path) not in (":memory:", "") and not str(path).startswith("file:"):
                path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(
                str(path), timeout=30.0, check_same_thread=False
            )
        with self._lock:
            try:
                self._conn.execute("PRAGMA foreign_keys=ON;")
            except sqlite3.Error:
                pass
            if self._owns_conn:
                try:
                    self._conn.execute("PRAGMA journal_mode=WAL;")
                except sqlite3.Error:
                    pass
            self._ensure_schema()

    # -- lifecycle -------------------------------------------------------

    def _ensure_schema(self) -> None:
        for statement in _SCHEMA:
            self._conn.execute(statement)
        self._conn.commit()

    def close(self) -> None:
        """Close the connection if this store created it (idempotent)."""
        with self._lock:
            if self._owns_conn and self._conn is not None:
                self._conn.close()

    def __enter__(self) -> "EvidenceStore":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # -- internal helpers --------------------------------------------------

    @staticmethod
    def _row_to_item(row) -> EvidenceItem:
        return EvidenceItem(
            id=row[0],
            title=row[1],
            category=row[2],
            description=row[3],
            source_ref=row[4],
            scenario_name=row[5],
            status=row[6],
            review_due=row[7],
            created_at=row[8],
            updated_at=row[9],
        )

    def _fetch_item(self, id):
        return self._conn.execute(
            f"SELECT {_ITEM_COLUMNS} FROM evidence_items WHERE id = ?", (id,)
        ).fetchone()

    def _record_audit(self, item_id, action, detail, created_at=None) -> None:
        self._conn.execute(
            "INSERT INTO evidence_audit (item_id, action, detail, created_at) "
            "VALUES (?, ?, ?, ?)",
            (item_id, action, detail, created_at or _now_iso()),
        )

    @staticmethod
    def _validate_item(item: EvidenceItem) -> None:
        if not isinstance(item.title, str) or not item.title.strip():
            raise ValueError("title: required non-empty string")
        if item.category not in REASONABLE_GROUND_CATEGORIES:
            raise ValueError(
                f"category: must be one of {sorted(REASONABLE_GROUND_CATEGORIES)}"
            )
        if item.status not in STATUSES:
            raise ValueError(f"status: must be one of {STATUSES}")

    # -- items -------------------------------------------------------------

    def add_item(self, item: EvidenceItem) -> EvidenceItem:
        """Validate and store *item*, audit ``created``, return it stored."""
        self._validate_item(item)
        title = item.title.strip()
        description = "" if item.description is None else str(item.description)
        source_ref = "" if item.source_ref is None else str(item.source_ref)
        scenario_name = (
            None if item.scenario_name is None else str(item.scenario_name)
        )
        review_due = _normalise_due(item.review_due)
        now = _now_iso()
        created_at = item.created_at or now
        updated_at = item.updated_at or created_at
        with self._lock:
            with self._conn:
                cursor = self._conn.execute(
                    "INSERT INTO evidence_items "
                    "(title, category, description, source_ref, scenario_name, "
                    "status, review_due, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        title,
                        item.category,
                        description,
                        source_ref,
                        scenario_name,
                        item.status,
                        review_due,
                        created_at,
                        updated_at,
                    ),
                )
                item_id = cursor.lastrowid
                self._record_audit(
                    item_id,
                    "created",
                    f"category={item.category}; status={item.status}; title={title}",
                    created_at=created_at,
                )
        item.id = item_id
        item.title = title
        item.description = description
        item.source_ref = source_ref
        item.scenario_name = scenario_name
        item.review_due = review_due
        item.created_at = created_at
        item.updated_at = updated_at
        return item

    def list_items(self, status=None, category=None) -> list[EvidenceItem]:
        clauses = []
        params: list = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if category is not None:
            clauses.append("category = ?")
            params.append(category)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {_ITEM_COLUMNS} FROM evidence_items{where} ORDER BY id ASC",
                params,
            ).fetchall()
        return [self._row_to_item(row) for row in rows]

    def get_item(self, id) -> EvidenceItem | None:
        with self._lock:
            row = self._fetch_item(id)
        return self._row_to_item(row) if row is not None else None

    def update_status(self, id, new_status, author_role="system") -> EvidenceItem:
        """Set a new status, audit ``status_changed``, return the item.

        Raises ``ValueError`` for an unknown status or unknown item id.
        """
        if new_status not in STATUSES:
            raise ValueError(f"status: must be one of {STATUSES}")
        with self._lock:
            with self._conn:
                row = self._fetch_item(id)
                if row is None:
                    raise ValueError(f"evidence item not found: {id!r}")
                old_status = row[6]
                now = _now_iso()
                self._conn.execute(
                    "UPDATE evidence_items SET status = ?, updated_at = ? WHERE id = ?",
                    (new_status, now, id),
                )
                self._record_audit(
                    row[0],
                    "status_changed",
                    f"status {old_status} -> {new_status}; "
                    f"author_role={author_role}",
                    created_at=now,
                )
        item = self.get_item(row[0])
        assert item is not None  # just updated above
        return item

    # -- notes -------------------------------------------------------------

    def add_note(self, id, note, author_role="system") -> dict:
        """Append a note to an item, audit ``note``, return the note dict."""
        if not isinstance(note, str) or not note.strip():
            raise ValueError("note: required non-empty string")
        author = str(author_role).strip() if author_role else "system"
        text = note.strip()
        with self._lock:
            with self._conn:
                row = self._fetch_item(id)
                if row is None:
                    raise ValueError(f"evidence item not found: {id!r}")
                item_id = row[0]
                created_at = _now_iso()
                cursor = self._conn.execute(
                    "INSERT INTO evidence_notes (item_id, note, author_role, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (item_id, text, author, created_at),
                )
                note_id = cursor.lastrowid
                self._record_audit(
                    item_id,
                    "note",
                    f"author_role={author}; note_id={note_id}; note={text}",
                    created_at=created_at,
                )
        return {
            "id": note_id,
            "item_id": item_id,
            "note": text,
            "author_role": author,
            "created_at": created_at,
        }

    def notes_for(self, id) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, item_id, note, author_role, created_at "
                "FROM evidence_notes WHERE item_id = ? ORDER BY id ASC",
                (id,),
            ).fetchall()
        return [
            {
                "id": row[0],
                "item_id": row[1],
                "note": row[2],
                "author_role": row[3],
                "created_at": row[4],
            }
            for row in rows
        ]

    def audit_for(self, id) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, item_id, action, detail, created_at "
                "FROM evidence_audit WHERE item_id = ? ORDER BY id ASC",
                (id,),
            ).fetchall()
        return [
            {
                "id": row[0],
                "item_id": row[1],
                "action": row[2],
                "detail": row[3],
                "created_at": row[4],
            }
            for row in rows
        ]

    # -- reporting -----------------------------------------------------------

    def completeness(self, today=None) -> dict:
        """Counts for human review as of *today* (ISO date; default UTC today).

        ``by_status``/``by_category`` are zero-filled for every known
        status/category.  ``overdue_review`` counts items still in
        ``draft``/``in_review`` whose ``review_due`` is strictly before
        *today*.  ``coverage_ratio`` is categories with at least one item
        divided by the number of categories (9).
        """
        today_str = _normalise_today(today)
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, category, review_due FROM evidence_items ORDER BY id ASC"
            ).fetchall()
        by_status = {status: 0 for status in STATUSES}
        by_category = {category: 0 for category in REASONABLE_GROUND_CATEGORIES}
        overdue_review = 0
        for status, category, review_due in rows:
            by_status[status] = by_status.get(status, 0) + 1
            by_category[category] = by_category.get(category, 0) + 1
            if (
                status in ("draft", "in_review")
                and review_due
                and str(review_due) < today_str
            ):
                overdue_review += 1
        categories_with_items = sum(
            1
            for category in REASONABLE_GROUND_CATEGORIES
            if by_category.get(category, 0) > 0
        )
        return {
            "total": len(rows),
            "by_status": by_status,
            "by_category": by_category,
            "overdue_review": overdue_review,
            "expired_count": by_status.get("expired", 0),
            "coverage_ratio": categories_with_items
            / len(REASONABLE_GROUND_CATEGORIES),
        }

    def expire_overdue(self, today=None) -> int:
        """Expire draft/in-review items whose review is overdue as of *today*.

        Explicit call only — nothing else expires items implicitly.
        Returns the number of items transitioned; audits each one.
        """
        today_str = _normalise_today(today)
        with self._lock:
            with self._conn:
                rows = self._conn.execute(
                    "SELECT id, status, review_due FROM evidence_items "
                    "WHERE review_due IS NOT NULL AND review_due <> '' "
                    "AND review_due < ? AND status IN ('draft', 'in_review') "
                    "ORDER BY id ASC",
                    (today_str,),
                ).fetchall()
                now = _now_iso()
                for item_id, old_status, review_due in rows:
                    self._conn.execute(
                        "UPDATE evidence_items SET status = 'expired', "
                        "updated_at = ? WHERE id = ?",
                        (now, item_id),
                    )
                    self._record_audit(
                        item_id,
                        "expired",
                        f"status {old_status} -> expired; review_due={review_due}",
                        created_at=now,
                    )
        return len(rows)

    def export_report(self, today=None) -> dict:
        """JSON-serialisable report for qualified human review.

        Carries the disclaimer verbatim; makes no compliance determination.
        """
        items = [asdict(item) for item in self.list_items()]
        with self._lock:
            audit_trail_count = self._conn.execute(
                "SELECT COUNT(*) FROM evidence_audit"
            ).fetchone()[0]
        return {
            "generated_for": "human_review",
            "disclaimer": DISCLAIMER,
            "items": items,
            "completeness": self.completeness(today),
            "audit_trail_count": int(audit_trail_count),
        }


__all__ = ["DISCLAIMER", "EvidenceItem", "EvidenceStore", "default_db_path"]
