"""Small-group suppression and query-budget disclosure safeguards.

Aggregate employment-equity analysis must never disclose a group below
the suppression threshold (default 5, per project policy).  Suppression
here means the group's *label, count and share are all omitted* — only a
suppressed-group count is reported.  Replacing labels with placeholders
such as ``suppressed_group_1`` would still leak that a group exists at a
known position, so labels are removed entirely.

v0.2 API (preserved exactly): ``MIN_GROUP_SIZE``,
``DisclosureBudgetExceeded``, ``suppress_small_groups`` and the
process-local :class:`QueryBudget`.

v0.3 additions: :class:`PersistentQueryBudget` (a SQLite-backed budget
that survives process restarts), :func:`complementary_suppression`,
:func:`detect_differencing_risk` (a heuristic, not a proof) and
:func:`strip_sensitive_metadata`.  None of these is differential
privacy and no formal DP claim is made anywhere in this module.

Residual differencing risk (honest limitation): suppression of a single
response does not make repeated queries safe.  An analyst who can vary
inputs across queries (e.g. threshold, levels, totals, shares whose
denominator includes suppressed groups) may triangulate a suppressed
value by subtraction.  :class:`QueryBudget` bounds the *rate* of such
repeated querying per client key in this process, but it is a
process-level tally for a local single-user app — not authentication,
not persisted across restarts, and not shared across processes.
:class:`PersistentQueryBudget` fixes the restart/process gap by storing
timestamps in SQLite, but it is still keyed by a caller-supplied client
*string*, not by an authenticated identity.  Callers must also avoid
emitting shares/totals computed over suppressed groups (see
SECURITY.md, v0.2 EE-endpoint integration note, and PRIVACY.md).
"""

from __future__ import annotations

import copy
import re
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

try:  # Reuse redaction's delimited-component key matching when available.
    from .redaction import _is_sensitive_key as _redaction_is_sensitive_key
except Exception:  # pragma: no cover - local fallback below is used instead
    _redaction_is_sensitive_key = None  # type: ignore[assignment]

__all__ = [
    "MIN_GROUP_SIZE",
    "SENSITIVE_METADATA_KEYS",
    "DisclosureBudgetExceeded",
    "PersistentQueryBudget",
    "QueryBudget",
    "complementary_suppression",
    "detect_differencing_risk",
    "strip_sensitive_metadata",
    "suppress_small_groups",
]

MIN_GROUP_SIZE = 5


class DisclosureBudgetExceeded(RuntimeError):
    """Raised when a client exceeds its disclosure query budget."""

    def __init__(self, key: str, max_queries: int, window_seconds: float):
        self.key = key
        self.max_queries = max_queries
        self.window_seconds = window_seconds
        super().__init__(
            f"disclosure query budget exceeded for client {key!r}: "
            f"max {max_queries} queries per {window_seconds} seconds"
        )


def suppress_small_groups(
    mapping: dict[str, dict[str, float]],
    threshold: int = MIN_GROUP_SIZE,
) -> dict[str, Any]:
    """Suppress groups whose count is below *threshold*.

    *mapping* is ``level -> {group: count}`` (the EE ``representation``
    shape).  A group at a level is visible only if its count is
    ``>= threshold``.  Returns ``{"visible": {...}, "suppressed_count": n}``
    where ``visible`` contains no suppressed label, count or share, and
    levels with no visible groups are omitted entirely.  The input is
    not mutated.
    """
    if threshold is None:
        threshold = MIN_GROUP_SIZE
    threshold_value = float(threshold)
    if threshold_value < 0:
        raise ValueError("threshold must not be negative")

    visible: dict[str, dict[str, float]] = {}
    suppressed_count = 0

    for level, groups in (mapping or {}).items():
        level_visible: dict[str, float] = {}
        for group, count in (groups or {}).items():
            try:
                numeric = float(count)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                suppressed_count += 1
                continue
            if numeric < threshold_value:
                suppressed_count += 1
                continue
            level_visible[str(group)] = count  # preserve caller's numeric type
        if level_visible:
            visible[str(level)] = level_visible

    return {"visible": visible, "suppressed_count": suppressed_count}


class QueryBudget:
    """Per-client sliding-window query budget (process-local).

    At most *max_queries* recorded queries per *window_seconds* per key.
    The clock is injectable for deterministic tests; it must return
    seconds as a float (``time.monotonic`` by default).

    ``allow(key)`` is a pure check (it prunes expired timestamps but
    records nothing).  ``record(key)`` appends a timestamp and raises
    :class:`DisclosureBudgetExceeded` — without recording — if the
    budget is already exhausted.  ``check_and_record(key)`` is the
    convenient integration form: check, then record, raising on excess.
    """

    def __init__(
        self,
        max_queries: int = 20,
        window_seconds: float = 60,
        clock: Callable[[], float] | None = None,
    ):
        if int(max_queries) < 1:
            raise ValueError("max_queries must be at least 1")
        if float(window_seconds) <= 0:
            raise ValueError("window_seconds must be positive")
        self.max_queries = int(max_queries)
        self.window_seconds = float(window_seconds)
        self._clock = clock or time.monotonic
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        events = self._events.setdefault(key, deque())
        cutoff = now - self.window_seconds
        while events and events[0] <= cutoff:
            events.popleft()
        return events

    def allow(self, key: str) -> bool:
        """True if *key* may make another query now (records nothing)."""
        now = float(self._clock())
        with self._lock:
            events = self._prune(str(key), now)
            return len(events) < self.max_queries

    def record(self, key: str) -> None:
        """Record one query for *key*; raise if the budget is exhausted."""
        now = float(self._clock())
        key_str = str(key)
        with self._lock:
            events = self._prune(key_str, now)
            if len(events) >= self.max_queries:
                raise DisclosureBudgetExceeded(
                    key_str, self.max_queries, self.window_seconds
                )
            events.append(now)

    def check_and_record(self, key: str) -> None:
        """Raise :class:`DisclosureBudgetExceeded` or record one query."""
        self.record(key)

    def remaining(self, key: str) -> int:
        """Queries remaining for *key* in the current window."""
        now = float(self._clock())
        with self._lock:
            events = self._prune(str(key), now)
            return max(0, self.max_queries - len(events))

    def reset(self, key: str | None = None) -> None:
        """Clear one client's tally, or all tallies if *key* is None."""
        with self._lock:
            if key is None:
                self._events.clear()
            else:
                self._events.pop(str(key), None)


_DISCLOSURE_QUERIES_SCHEMA = """
CREATE TABLE IF NOT EXISTS disclosure_queries (
    client_key TEXT,
    ts REAL
)
"""


class PersistentQueryBudget:
    """Per-client sliding-window query budget persisted in SQLite.

    Drop-in persistent analogue of :class:`QueryBudget` with the same
    method surface (``allow`` / ``record`` / ``check_and_record`` /
    ``remaining`` / ``reset``) and the same defaults (20 queries per 60
    seconds per key), except timestamps are stored in a
    ``disclosure_queries(client_key TEXT, ts REAL)`` table in the SQLite
    database at *db_path* (created idempotently), so counts survive a
    process restart and are shared by every process using the same file.

    Thread-safety: a fresh ``sqlite3`` connection is opened per
    operation (``":memory:"`` is the one exception — a single shared
    connection serialised by a lock, since per-call connections would
    each see a fresh database).  ``check_and_record`` runs inside
    ``BEGIN IMMEDIATE`` so pruning, counting and inserting are atomic
    with respect to other writers.  Expired rows for the queried key
    (``ts <= now - window_seconds``, matching :class:`QueryBudget`) are
    pruned on every operation for that key.

    The clock is injectable and must return epoch seconds as a float;
    it defaults to ``time.time`` (wall clock, unlike
    :class:`QueryBudget`'s ``time.monotonic``, because persisted
    timestamps must stay comparable across restarts).  The budget is
    keyed by a caller-supplied client *string* — it is not
    authentication and cannot distinguish users sharing a key.
    """

    def __init__(
        self,
        db_path: str | Path,
        max_queries: int = 20,
        window_seconds: float = 60,
        clock: Callable[[], float] | None = None,
    ):
        if int(max_queries) < 1:
            raise ValueError("max_queries must be at least 1")
        if float(window_seconds) <= 0:
            raise ValueError("window_seconds must be positive")
        if db_path is None or str(db_path).strip() == "":
            raise ValueError("db_path must not be empty")
        self.db_path = db_path
        self.max_queries = int(max_queries)
        self.window_seconds = float(window_seconds)
        self._clock = clock or time.time
        self._is_memory = str(db_path) == ":memory:"
        self._lock = threading.Lock()
        self._mem_conn: sqlite3.Connection | None = None
        if self._is_memory:
            self._mem_conn = sqlite3.connect(":memory:", timeout=30.0, check_same_thread=False)
            self._mem_conn.execute(_DISCLOSURE_QUERIES_SCHEMA)
            self._mem_conn.commit()
        else:
            # Create the parent directory / table up front so a bad path
            # fails at wiring time, not on the first protected query.
            with self._connection() as conn:
                conn.execute(_DISCLOSURE_QUERIES_SCHEMA)
                conn.commit()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        if self._is_memory:
            # One shared connection, serialised across threads.
            with self._lock:
                assert self._mem_conn is not None
                yield self._mem_conn
            return
        path = Path(str(self.db_path)).expanduser()
        if str(path.parent):
            path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=30.0)
        try:
            yield conn
        finally:
            conn.close()

    def _prune_and_count(self, conn: sqlite3.Connection, key: str, now: float) -> int:
        conn.execute(_DISCLOSURE_QUERIES_SCHEMA)
        cutoff = now - self.window_seconds
        conn.execute(
            "DELETE FROM disclosure_queries WHERE client_key = ? AND ts <= ?",
            (key, cutoff),
        )
        row = conn.execute(
            "SELECT COUNT(*) FROM disclosure_queries WHERE client_key = ? AND ts > ?",
            (key, cutoff),
        ).fetchone()
        return int(row[0]) if row else 0

    def allow(self, key: str) -> bool:
        """True if *key* may make another query now (records nothing)."""
        now = float(self._clock())
        with self._connection() as conn:
            try:
                count = self._prune_and_count(conn, str(key), now)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            return count < self.max_queries

    def record(self, key: str) -> None:
        """Record one query for *key*; raise if the budget is exhausted."""
        now = float(self._clock())
        key_str = str(key)
        with self._connection() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                count = self._prune_and_count(conn, key_str, now)
                if count >= self.max_queries:
                    conn.rollback()
                    raise DisclosureBudgetExceeded(
                        key_str, self.max_queries, self.window_seconds
                    )
                conn.execute(
                    "INSERT INTO disclosure_queries (client_key, ts) VALUES (?, ?)",
                    (key_str, now),
                )
                conn.commit()
            except DisclosureBudgetExceeded:
                raise
            except Exception:
                conn.rollback()
                raise

    def check_and_record(self, key: str) -> None:
        """Raise :class:`DisclosureBudgetExceeded` or record one query."""
        self.record(key)

    def remaining(self, key: str) -> int:
        """Queries remaining for *key* in the current window."""
        now = float(self._clock())
        with self._connection() as conn:
            try:
                count = self._prune_and_count(conn, str(key), now)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            return max(0, self.max_queries - count)

    def reset(self, key: str | None = None) -> None:
        """Clear one client's rows, or all rows if *key* is None.

        Intended for tests and admin recovery; callers must not expose
        this as an unauthenticated endpoint (see PRIVACY.md).
        """
        with self._connection() as conn:
            try:
                conn.execute(_DISCLOSURE_QUERIES_SCHEMA)
                if key is None:
                    conn.execute("DELETE FROM disclosure_queries")
                else:
                    conn.execute(
                        "DELETE FROM disclosure_queries WHERE client_key = ?",
                        (str(key),),
                    )
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def close(self) -> None:
        """Release the shared ``:memory:`` connection, if any (no-op for files)."""
        if self._is_memory and self._mem_conn is not None:
            with self._lock:
                self._mem_conn.close()
                self._mem_conn = None


def complementary_suppression(
    mapping: dict[str, dict[str, float]],
    threshold: int = MIN_GROUP_SIZE,
    min_visible_per_level: int = 2,
) -> dict[str, Any]:
    """Primary suppression plus complementary (secondary) suppression.

    Rule, applied independently per level:

    1. *Primary suppression* exactly as :func:`suppress_small_groups`:
       groups with count ``< threshold`` (or a non-numeric count) are
       suppressed — label, count and share omitted entirely.
    2. *Complementary suppression*: if the level has at least one
       primary-suppressed group and its visible-group count is below
       *min_visible_per_level*, the largest visible group is also
       suppressed (ties broken by group label, ascending), repeatedly,
       until the visible count reaches *min_visible_per_level* or no
       visible groups remain.  Because removing a group can only shrink
       the visible count, a level that starts below
       *min_visible_per_level* can never reach it this way: such a level
       (1 .. ``min_visible_per_level - 1`` visible groups, with >= 1
       suppressed) always ends fully suppressed.  Rationale: with a
       single visible group, a visible-only share / known complement
       exposes the sum of what was suppressed; withholding the last
       visible group(s) removes that subtraction anchor.  Levels with
       no primary suppression are never altered, and levels already at
       or above *min_visible_per_level* visible groups are unchanged.
       Complementary-suppressed labels are removed entirely, exactly
       like primary-suppressed ones.

    Returns ``{"visible": {...}, "suppressed_count": n,
    "complementary_suppressed_count": m, "levels_fully_suppressed": k}``
    where ``suppressed_count`` is the *total* number of groups withheld
    (primary + complementary, so it matches :func:`suppress_small_groups`
    accounting plus the complementary subset reported separately),
    ``complementary_suppressed_count`` is the complementary subset, and
    ``levels_fully_suppressed`` counts non-empty input levels with zero
    visible groups in the result (omitted entirely from ``visible``) —
    whether they were emptied by primary suppression alone or by the
    complementary step.  The input is not mutated.
    """
    if threshold is None:
        threshold = MIN_GROUP_SIZE
    threshold_value = float(threshold)
    if threshold_value < 0:
        raise ValueError("threshold must not be negative")
    min_visible = int(min_visible_per_level)
    if min_visible < 0:
        raise ValueError("min_visible_per_level must not be negative")

    visible: dict[str, dict[str, float]] = {}
    primary_suppressed = 0
    complementary_suppressed = 0
    levels_fully_suppressed = 0

    for level, groups in (mapping or {}).items():
        level_visible: dict[str, float] = {}
        level_primary_suppressed = 0
        for group, count in (groups or {}).items():
            try:
                numeric = float(count)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                level_primary_suppressed += 1
                continue
            if numeric < threshold_value:
                level_primary_suppressed += 1
                continue
            level_visible[str(group)] = count  # preserve caller's numeric type
        primary_suppressed += level_primary_suppressed

        if level_primary_suppressed > 0:
            while level_visible and len(level_visible) < min_visible:
                # Largest visible first; deterministic label tie-break.
                victim = sorted(
                    level_visible.items(),
                    key=lambda item: (-float(item[1]), str(item[0])),
                )[0][0]
                del level_visible[victim]
                complementary_suppressed += 1

        if level_visible:
            visible[str(level)] = level_visible
        elif groups:
            levels_fully_suppressed += 1

    return {
        "visible": visible,
        "suppressed_count": primary_suppressed + complementary_suppressed,
        "complementary_suppressed_count": complementary_suppressed,
        "levels_fully_suppressed": levels_fully_suppressed,
    }


def detect_differencing_risk(
    query_history: list[dict],
    threshold: int = MIN_GROUP_SIZE,
) -> list[str]:
    """Heuristic differencing-risk warnings over a query history.

    *query_history* items are ``{"level": ..., "groups": {group: count}}``
    dicts, optionally carrying a per-query ``"threshold"``.  A group is
    treated as suppressed in a query when its count is ``<`` that
    query's effective threshold (the item's ``"threshold"`` if present,
    otherwise the *threshold* argument; non-numeric counts count as
    suppressed, mirroring :func:`suppress_small_groups`).

    Deterministic warnings are emitted when, for some level:

    (a) the level was queried with two or more distinct thresholds;
    (b) the level was queried three or more times; or
    (c) two queries have disjoint suppressed-group sets with at least
        one of them non-empty (a cell suppressed in one query is left
        visible in the other, or each suppresses a different cell —
        the classic cross-filter differencing shape).

    This is a heuristic lint over the queries it is shown, **not a
    proof of safety or of disclosure**: it cannot see queries outside
    the supplied history, externally known totals, or arithmetic across
    levels, and the absence of warnings does not mean differencing is
    impossible.  Warnings are human-readable strings in first-seen
    level order.
    """
    if threshold is None:
        threshold = MIN_GROUP_SIZE
    default_threshold = float(threshold)
    if default_threshold < 0:
        raise ValueError("threshold must not be negative")

    # Per-level collected evidence, in first-seen level order.
    levels: dict[str, dict[str, Any]] = {}

    def _entry(level: str) -> dict[str, Any]:
        return levels.setdefault(
            level, {"count": 0, "thresholds": set(), "suppressed_sets": []}
        )

    for item in query_history or []:
        if not isinstance(item, dict) or "level" not in item:
            continue
        level = str(item["level"])
        raw_threshold = item.get("threshold", threshold)
        if raw_threshold is None:
            raw_threshold = threshold
        try:
            effective = float(raw_threshold)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            effective = default_threshold
        groups = item.get("groups") or {}
        if not isinstance(groups, dict):
            groups = {}
        suppressed: set[str] = set()
        for group, count in groups.items():
            try:
                numeric = float(count)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                suppressed.add(str(group))
                continue
            if numeric < effective:
                suppressed.add(str(group))
        entry = _entry(level)
        entry["count"] += 1
        entry["thresholds"].add(effective)
        entry["suppressed_sets"].append(suppressed)

    warnings: list[str] = []
    for level, entry in levels.items():
        distinct = sorted(entry["thresholds"])
        if len(distinct) >= 2:
            rendered = ", ".join(
                str(int(t)) if float(t).is_integer() else str(t) for t in distinct
            )
            warnings.append(
                f"level {level!r} was queried with different thresholds "
                f"({rendered}); varying the suppression threshold across "
                f"queries can reveal groups suppressed at the stricter "
                f"threshold by differencing the visible sets"
            )
        if entry["count"] >= 3:
            warnings.append(
                f"level {level!r} was queried {entry['count']} times "
                f"(>= 3); repeated queries to the same level increase "
                f"differencing risk even at a fixed threshold"
            )
        suppressed_sets: list[set[str]] = entry["suppressed_sets"]
        disjoint_pair = False
        for i in range(len(suppressed_sets)):
            for j in range(i + 1, len(suppressed_sets)):
                first, second = suppressed_sets[i], suppressed_sets[j]
                if (first or second) and first.isdisjoint(second):
                    disjoint_pair = True
                    break
            if disjoint_pair:
                break
        if disjoint_pair:
            warnings.append(
                f"level {level!r} was queried with disjoint suppressed "
                f"group sets; the visible complements of such queries "
                f"could isolate a suppressed cell by subtraction"
            )
    return warnings


SENSITIVE_METADATA_KEYS = (
    "password",
    "passwd",
    "token",
    "secret",
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "credentials",
    "access_key",
    "private_key",
    "cookie",
    "session_id",
    "client_ip",
    "ip_address",
    "remote_addr",
    "client_host",
    "raw_query",
    "raw_queries",
    "source_row_ids",
    "source_row_id",
    "source_ids",
)


def _local_is_sensitive_key(key: Any, sensitive_lower: tuple[str, ...]) -> bool:
    # Local copy of redaction's delimited-component matching, used only
    # if equity_insights.security.redaction cannot be imported.
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(key))
    normalised = re.sub(r"[^a-z0-9]+", "_", spaced.lower()).strip("_")
    padded = f"_{normalised}_"
    return any(f"_{sensitive}_" in padded for sensitive in sensitive_lower)


def _is_stripped_metadata_key(key: Any) -> bool:
    sensitive_lower = tuple(k.lower() for k in SENSITIVE_METADATA_KEYS)
    matcher = _redaction_is_sensitive_key or _local_is_sensitive_key
    return bool(matcher(key, sensitive_lower))


def strip_sensitive_metadata(payload: dict) -> dict:
    """Deep-copy *payload* with sensitive-metadata keys omitted entirely.

    Any dict key matching :data:`SENSITIVE_METADATA_KEYS`
    (case-insensitive, delimited-component match like
    ``equity_insights.security.redaction`` — so ``client_ip``, ``api_key_id``
    and ``source_row_ids`` match, while ``tokens``-style containers are
    recursed into rather than dropped wholesale) is *removed* from the
    copy; this is omission for export, not the ``"***"`` replacement
    used for logging.  Nested dicts inside lists/tuples are stripped
    the same way; all other values are deep-copied unchanged.  The
    input is never mutated.  Like redaction matching, this
    over-strips by design (e.g. a ``token_count`` key matches
    ``token``): when in doubt, omit.
    """
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise TypeError("payload must be a dict")

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            return {
                key: walk(value)
                for key, value in node.items()
                if not _is_stripped_metadata_key(key)
            }
        if isinstance(node, list):
            return [walk(item) for item in node]
        if isinstance(node, tuple):
            return tuple(walk(item) for item in node)
        return copy.deepcopy(node)

    return walk(payload)
