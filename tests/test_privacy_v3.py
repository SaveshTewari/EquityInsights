"""Privacy/disclosure v0.3 tests (Agent 6).

Covers ``equity_insights/security/disclosure.py`` additions: the persistent
SQLite query budget (restart survival, fake-clock window expiry,
thread-safety), complementary suppression, the differencing-risk
heuristic, metadata stripping for exports, and a v0.2 API regression
(suppression + process-local ``QueryBudget``) to prove the preserved
public API still behaves exactly as before.  Temporary databases only.
"""

from __future__ import annotations

import copy
import sqlite3
import threading

import pytest

from equity_insights.security.disclosure import (
    MIN_GROUP_SIZE,
    DisclosureBudgetExceeded,
    PersistentQueryBudget,
    QueryBudget,
    complementary_suppression,
    detect_differencing_risk,
    strip_sensitive_metadata,
    suppress_small_groups,
)


class _FakeClock:
    def __init__(self, start=1000.0):
        self.now = float(start)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


# ---------------------------------------------------------------------------
# 1. PersistentQueryBudget
# ---------------------------------------------------------------------------

def test_persistent_budget_survives_new_instance_same_db(tmp_path):
    db = tmp_path / "budget.db"
    clock = _FakeClock()
    first = PersistentQueryBudget(db, max_queries=3, window_seconds=60, clock=clock)
    first.check_and_record("client-a")
    first.check_and_record("client-a")
    assert first.remaining("client-a") == 1
    assert first.allow("client-a")

    # Restart simulation: a brand-new instance on the same file sees the
    # prior counts (the process-local QueryBudget would have forgotten).
    restarted = PersistentQueryBudget(db, max_queries=3, window_seconds=60, clock=clock)
    assert restarted.remaining("client-a") == 1
    restarted.check_and_record("client-a")
    assert not restarted.allow("client-a")
    assert restarted.remaining("client-a") == 0
    with pytest.raises(DisclosureBudgetExceeded):
        restarted.check_and_record("client-a")
    # The refused attempt recorded nothing: still exactly at the limit.
    assert restarted.remaining("client-a") == 0
    # Per-key isolation persists too.
    assert restarted.allow("client-b")
    restarted.record("client-b")
    assert PersistentQueryBudget(db, max_queries=3, window_seconds=60, clock=clock).remaining("client-b") == 2


def test_persistent_budget_creates_disclosure_queries_table(tmp_path):
    db = tmp_path / "schema.db"
    PersistentQueryBudget(db, clock=_FakeClock())
    conn = sqlite3.connect(str(db))
    try:
        cols = conn.execute("PRAGMA table_info(disclosure_queries)").fetchall()
    finally:
        conn.close()
    # table_info rows: (cid, name, type, notnull, dflt_value, pk)
    assert [(c[1], c[2]) for c in cols] == [("client_key", "TEXT"), ("ts", "REAL")]


def test_persistent_budget_window_expiry_with_fake_clock_persisted(tmp_path):
    db = tmp_path / "expiry.db"
    clock = _FakeClock(1000.0)
    budget = PersistentQueryBudget(db, max_queries=2, window_seconds=60, clock=clock)
    budget.record("k")            # t=1000
    clock.advance(50)
    budget.record("k")            # t=1050, budget full
    assert not budget.allow("k")

    # A new instance (restart) at t=1061: only the t=1000 row expired.
    restarted = PersistentQueryBudget(db, max_queries=2, window_seconds=60, clock=clock)
    clock.advance(11)             # t=1061
    assert restarted.allow("k")
    assert restarted.remaining("k") == 1
    restarted.record("k")         # t=1061
    assert not restarted.allow("k")

    clock.advance(61)             # t=1122: all rows expired, still in the DB file
    fresh = PersistentQueryBudget(db, max_queries=2, window_seconds=60, clock=clock)
    assert fresh.remaining("k") == 2
    fresh.record("k")
    assert fresh.remaining("k") == 1


def test_persistent_budget_allow_is_pure_and_reset_scopes(tmp_path):
    db = tmp_path / "reset.db"
    clock = _FakeClock()
    budget = PersistentQueryBudget(db, max_queries=2, window_seconds=60, clock=clock)
    for _ in range(5):
        assert budget.allow("a")  # pure check: records nothing
    budget.record("a")
    budget.record("a")
    budget.record("b")
    assert not budget.allow("a")

    budget.reset("a")
    assert budget.remaining("a") == 2
    assert budget.remaining("b") == 1  # other key untouched

    budget.reset()  # all keys
    assert budget.remaining("b") == 2
    # Reset is persisted, not just in-process state.
    assert PersistentQueryBudget(db, max_queries=2, window_seconds=60, clock=clock).remaining("a") == 2


def test_persistent_budget_defaults_validation_and_exception_type(tmp_path):
    budget = PersistentQueryBudget(tmp_path / "defaults.db")
    assert budget.max_queries == 20
    assert budget.window_seconds == 60
    with pytest.raises(ValueError):
        PersistentQueryBudget(tmp_path / "x.db", max_queries=0)
    with pytest.raises(ValueError):
        PersistentQueryBudget(tmp_path / "x.db", window_seconds=0)
    with pytest.raises(ValueError):
        PersistentQueryBudget("")
    small = PersistentQueryBudget(tmp_path / "small.db", max_queries=1, clock=_FakeClock())
    small.check_and_record("only")
    with pytest.raises(DisclosureBudgetExceeded) as excinfo:
        small.check_and_record("only")
    assert excinfo.value.key == "only"
    assert excinfo.value.max_queries == 1


def test_persistent_budget_thread_safe_under_contention(tmp_path):
    db = tmp_path / "threads.db"
    clock = _FakeClock()
    budget = PersistentQueryBudget(db, max_queries=5, window_seconds=60, clock=clock)
    outcomes: list[str] = []
    lock = threading.Lock()

    def attempt():
        try:
            budget.check_and_record("shared-key")
            outcome = "ok"
        except DisclosureBudgetExceeded:
            outcome = "exceeded"
        with lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=attempt) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert outcomes.count("ok") == 5
    assert outcomes.count("exceeded") == 7
    assert budget.remaining("shared-key") == 0


# ---------------------------------------------------------------------------
# 2. Complementary suppression
# ---------------------------------------------------------------------------

def test_complementary_single_visible_with_suppressed_becomes_empty():
    mapping = {"Senior": {"BigVisibleZZ": 12, "TinyZZ": 3}}
    result = complementary_suppression(mapping)
    assert result["visible"] == {}
    assert result["complementary_suppressed_count"] == 1
    # suppressed_count is the total withheld (primary 1 + complementary 1).
    assert result["suppressed_count"] == 2
    assert result["levels_fully_suppressed"] == 1
    # Complementary-suppressed label removed entirely, like primary ones.
    assert "BigVisibleZZ" not in repr(result)
    assert "TinyZZ" not in repr(result)
    assert mapping == {"Senior": {"BigVisibleZZ": 12, "TinyZZ": 3}}  # not mutated


def test_complementary_three_visible_with_suppressed_unchanged():
    mapping = {"Senior": {"A": 12, "B": 20, "C": 30, "TinyZZ": 2}}
    result = complementary_suppression(mapping)
    assert result["visible"] == {"Senior": {"A": 12, "B": 20, "C": 30}}
    assert result["suppressed_count"] == 1
    assert result["complementary_suppressed_count"] == 0
    assert result["levels_fully_suppressed"] == 0
    assert "TinyZZ" not in repr(result)


def test_complementary_no_primary_suppression_never_alters_level():
    # A lone visible group with nothing suppressed reveals no complement.
    result = complementary_suppression({"Only": {"Solo": 9}})
    assert result["visible"] == {"Only": {"Solo": 9}}
    assert result["suppressed_count"] == 0
    assert result["complementary_suppressed_count"] == 0
    assert result["levels_fully_suppressed"] == 0


def test_complementary_min_visible_and_primary_only_levels():
    # min_visible=3: 2 visible + 1 suppressed can never reach 3 by
    # removal, so the level ends fully suppressed (documented rule).
    result = complementary_suppression(
        {"L": {"A": 10, "B": 20, "TinyZZ": 1}}, min_visible_per_level=3
    )
    assert result["visible"] == {}
    assert result["complementary_suppressed_count"] == 2
    assert result["suppressed_count"] == 3
    assert result["levels_fully_suppressed"] == 1

    # min_visible=1: a single visible group already meets the minimum.
    result1 = complementary_suppression(
        {"L": {"A": 10, "TinyZZ": 1}}, min_visible_per_level=1
    )
    assert result1["visible"] == {"L": {"A": 10}}
    assert result1["complementary_suppressed_count"] == 0

    # Primary-only fully suppressed level counts as fully suppressed,
    # with no complementary removals.
    result2 = complementary_suppression({"L": {"TinyZZ": 1}, "M": {"Ok": 50}})
    assert result2["visible"] == {"M": {"Ok": 50}}
    assert result2["suppressed_count"] == 1
    assert result2["complementary_suppressed_count"] == 0
    assert result2["levels_fully_suppressed"] == 1

    with pytest.raises(ValueError):
        complementary_suppression({"L": {"A": 1}}, min_visible_per_level=-1)


# ---------------------------------------------------------------------------
# 3. Differencing-risk detector (heuristic)
# ---------------------------------------------------------------------------

def test_detect_differencing_flags_threshold_change():
    history = [
        {"level": "Senior", "groups": {"A": 12, "B": 3}, "threshold": 5},
        {"level": "Senior", "groups": {"A": 12, "B": 3}, "threshold": 2},
    ]
    warnings = detect_differencing_risk(history)
    assert warnings, "expected a threshold-change warning"
    assert any("Senior" in w and "threshold" in w.lower() for w in warnings)


def test_detect_differencing_quiet_cases():
    assert detect_differencing_risk([]) == []
    single = [{"level": "L", "groups": {"A": 12, "B": 3}}]
    assert detect_differencing_risk(single) == []
    # Two identical queries: same threshold, same suppressed set, count < 3.
    identical = [
        {"level": "L", "groups": {"A": 12, "B": 3}},
        {"level": "L", "groups": {"A": 12, "B": 3}},
    ]
    assert detect_differencing_risk(identical) == []
    # Different levels do not combine into a same-level warning.
    different_levels = [
        {"level": "L1", "groups": {"A": 1}},
        {"level": "L2", "groups": {"A": 1}},
    ]
    assert detect_differencing_risk(different_levels) == []


def test_detect_differencing_flags_repeated_and_disjoint_queries():
    repeated = [{"level": "L", "groups": {"A": 12, "B": 3}}] * 3
    warnings = detect_differencing_risk(repeated)
    assert any("queried 3 times" in w for w in warnings)

    disjoint = [
        {"level": "L", "groups": {"A": 12, "B": 2, "C": 20}},   # suppresses B
        {"level": "L", "groups": {"A": 2, "B": 12, "C": 20}},   # suppresses A
    ]
    warnings2 = detect_differencing_risk(disjoint)
    assert any("disjoint" in w.lower() and "L" in w for w in warnings2)

    # Suppressed in one query, visible in the next (disjoint, one empty).
    visible_vs_suppressed = [
        {"level": "L", "groups": {"A": 12, "B": 2}},   # suppresses B
        {"level": "L", "groups": {"A": 12, "B": 9}},   # suppresses nothing
    ]
    warnings3 = detect_differencing_risk(visible_vs_suppressed)
    assert any("disjoint" in w.lower() for w in warnings3)


# ---------------------------------------------------------------------------
# 4. strip_sensitive_metadata
# ---------------------------------------------------------------------------

def test_strip_sensitive_metadata_nested_omission_and_deep_copy():
    original = {
        "report": "Q4 aggregate",
        "password": "hunter2-secret",
        "Password_Hash": "hash-secret",
        "nested": {
            "client_ip": "203.0.113.9",
            "Client_IP_Address": "203.0.113.10",
            "ok": 2,
            "deep": {"api_key": "key-secret", "user": "Ada"},
        },
        "items": [
            {"SOURCE_ROW_IDS": [101, 202], "raw_query": "SELECT secret", "count": 7},
            {"token": "tok-secret", "visible": True},
        ],
        "secret_hint": "hint-secret",
        "tokens": [{"token": "tok2-secret", "id": 1}],
        "tuple_note": ({"secret": "tuple-secret", "keep": "yes"},),
    }
    snapshot = copy.deepcopy(original)
    stripped = strip_sensitive_metadata(original)

    assert stripped["report"] == "Q4 aggregate"
    assert "password" not in stripped
    assert "Password_Hash" not in stripped
    assert stripped["nested"] == {"ok": 2, "deep": {"user": "Ada"}}
    assert stripped["items"] == [{"count": 7}, {"visible": True}]
    assert "secret_hint" not in stripped
    # Container keys are recursed into, not dropped wholesale.
    assert stripped["tokens"] == [{"id": 1}]
    assert stripped["tuple_note"] == ({"keep": "yes"},)
    # Omission, not "***": no secret value survives anywhere.
    blob = repr(stripped)
    for secret in (
        "hunter2-secret", "hash-secret", "203.0.113.9", "203.0.113.10",
        "key-secret", "tok-secret", "hint-secret", "tuple-secret", "SELECT secret",
    ):
        assert secret not in blob, secret
    # Input untouched; mutating the copy cannot affect the original.
    assert original == snapshot
    stripped["nested"]["ok"] = 99
    assert original["nested"]["ok"] == 2


def test_strip_sensitive_metadata_delimited_matching_and_type_errors():
    # Delimited-component match like redaction: compound keys match,
    # and (documented over-strip) token_count matches "token".
    out = strip_sensitive_metadata(
        {"my_api_key_id": "x", "token_count": 42, "source_row_id": 5, "kept": "v"}
    )
    assert out == {"kept": "v"}
    assert strip_sensitive_metadata({}) == {}
    assert strip_sensitive_metadata(None) == {}  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        strip_sensitive_metadata(["not-a-dict"])  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 5. v0.2 API regression (preserved public API, re-asserted)
# ---------------------------------------------------------------------------

def test_v02_suppress_small_groups_regression():
    assert MIN_GROUP_SIZE == 5
    mapping = {
        "Senior": {"GroupA": 12, "TinySecretLabelZZ": 3, "GroupB": 5},
        "Middle": {"OnlyTinyZZ": 1},
        "Junior": {"GroupC": 20},
    }
    result = suppress_small_groups(mapping)
    assert result["suppressed_count"] == 2
    assert result["visible"] == {
        "Senior": {"GroupA": 12, "GroupB": 5},
        "Junior": {"GroupC": 20},
    }
    assert "TinySecretLabelZZ" not in repr(result)
    assert "OnlyTinyZZ" not in repr(result)
    assert mapping["Senior"]["TinySecretLabelZZ"] == 3  # not mutated
    with pytest.raises(ValueError):
        suppress_small_groups({"L": {"A": 1}}, threshold=-1)


def test_v02_query_budget_regression():
    clock = _FakeClock()
    budget = QueryBudget(max_queries=3, window_seconds=60, clock=clock)
    for _ in range(5):
        assert budget.allow("client-a")  # pure check, consumes nothing
    budget.record("client-a")
    budget.record("client-a")
    assert budget.remaining("client-a") == 1
    budget.check_and_record("client-a")
    assert not budget.allow("client-a")
    with pytest.raises(DisclosureBudgetExceeded):
        budget.record("client-a")
    assert budget.allow("client-b")  # per-client isolation
    clock.advance(61)  # window expiry frees the first client
    assert budget.allow("client-a")
    budget.reset("client-a")
    assert budget.remaining("client-a") == 3
    defaults = QueryBudget()
    assert defaults.max_queries == 20
    assert defaults.window_seconds == 60
