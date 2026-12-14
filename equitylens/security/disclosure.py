"""Small-group suppression and query-budget disclosure safeguards (v0.2).

Aggregate employment-equity analysis must never disclose a group below
the suppression threshold (default 5, per project policy).  Suppression
here means the group's *label, count and share are all omitted* — only a
suppressed-group count is reported.  Replacing labels with placeholders
such as ``suppressed_group_1`` would still leak that a group exists at a
known position, so labels are removed entirely.

Residual differencing risk (honest limitation): suppression of a single
response does not make repeated queries safe.  An analyst who can vary
inputs across queries (e.g. threshold, levels, totals, shares whose
denominator includes suppressed groups) may triangulate a suppressed
value by subtraction.  :class:`QueryBudget` bounds the *rate* of such
repeated querying per client key in this process, but it is a
process-level tally for a local single-user app — not authentication,
not persisted across restarts, and not shared across processes.  Callers
must also avoid emitting shares/totals computed over suppressed groups
(see SECURITY.md, v0.2 EE-endpoint integration note).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

__all__ = [
    "MIN_GROUP_SIZE",
    "DisclosureBudgetExceeded",
    "QueryBudget",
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
