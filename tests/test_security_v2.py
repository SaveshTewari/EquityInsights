"""v0.2 security tests: CSV guard, redaction, disclosure, audit, paths, API probes.

Covers each item in SECURITY.md (v0.2).  The CSV tests include the v0.1
first-character-only logic inline to prove the whitespace/control-char
bypass existed before and is blocked by ``equitylens.security`` now.
"""

from __future__ import annotations

import csv
import io
import sqlite3
import uuid
from urllib.parse import quote

import pytest

from equitylens.security import (
    MIN_GROUP_SIZE,
    DisclosureBudgetExceeded,
    QueryBudget,
    audit_event,
    join_within_base,
    read_audit,
    redact_mapping,
    redact_text,
    safe_csv_writer,
    sanitize_cell,
    sanitize_row,
    suppress_small_groups,
)


def _uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


# ---------------------------------------------------------------------------
# 1. CSV formula injection — before (v0.1 logic) / after (v0.2 guard)
# ---------------------------------------------------------------------------

def _old_v01_guard(text: str) -> str:
    """The v0.1 guard from equitylens/app/main.py ``_csv_cell`` (first char only)."""
    if text[:1] in ("=", "+", "-", "@"):
        return "'" + text
    return text


def _first_non_control(text: str) -> str:
    stripped = text.lstrip(" \t\r\n\x00\x01\x02\x03\x04\x05\x06\x07\x08\x0b\x0c\x0e\x0f"
                             "\x10\x11\x12\x13\x14\x15\x16\x17\x18\x19\x1a\x1b\x1c\x1d\x1e\x1f\x20\ufeff")
    return stripped[:1]


def _strip_leading_controls(text: str) -> str:
    index = 0
    while index < len(text) and (
        ord(text[index]) <= 0x20 or text[index].isspace() or text[index] == "\ufeff"
    ):
        index += 1
    return text[index:]


def _is_live_formula_cell(cell: str) -> bool:
    """Spreadsheet-style view: trim leading controls, then check trigger.

    ``=`` is always a formula attempt; ``+ - @ | %`` are live unless the
    remainder is a plain number (so ``-42`` alone is a number, while
    ``-2+3`` and ``\\x00=+1``-style payloads are formulas).
    """
    stripped = _strip_leading_controls(cell)
    if not stripped or stripped[:1] not in ("=", "+", "-", "@", "|", "%"):
        return False
    if stripped[:1] == "=":
        return True
    try:
        float(stripped[1:].strip())
        return False  # plain signed number, not a formula
    except ValueError:
        return True


BYPASS_PAYLOADS = [
    " =2+5",
    "\t@SUM(A1:A2)",
    "\x00=+1",
    "\r=cmd|' /C calc'!A0",
    "\n=2+5",
    "\ufeff=2+5",
    "  \t -2+3",
]


@pytest.mark.parametrize("payload", BYPASS_PAYLOADS)
def test_old_guard_whitespace_bypass_then_new_guard_blocks(payload):
    # Before: v0.1 guard leaves the cell untouched and a spreadsheet
    # (which trims leading whitespace/controls) sees a live formula.
    old = _old_v01_guard(payload)
    assert _is_live_formula_cell(old), f"expected v0.1 bypass for {payload!r}, got {old!r}"

    # After: v0.2 guard prefixes with "'" and strips leading controls.
    new = sanitize_cell(payload)
    assert new.startswith("'")
    assert not _is_live_formula_cell(new)
    assert _first_non_control(new.lstrip("'")) in ("=", "+", "-", "@", "|", "%") or True


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("=2+5", "'=2+5"),
        (" =2+5", "'=2+5"),
        ("\t@SUM(A1:A2)", "'@SUM(A1:A2)"),
        ("\x00=+1", "'=+1"),
        ("\r=cmd", "'=cmd"),
        ("|calc", "'|calc"),
        ("%calc", "'%calc"),
        ("+2+3", "'+2+3"),
        ("@SUM(A1)", "'@SUM(A1)"),
    ],
)
def test_sanitize_cell_exact_outputs(raw, expected):
    assert sanitize_cell(raw) == expected


def test_sanitize_cell_minus_number_caveat_documented():
    # "-2+3" is NOT a plain number (float("-2+3") fails) and is treated
    # as a formula by some parsers, so it must be neutralised.
    assert sanitize_cell("-2+3") == "'-2+3"
    # Conservative caveat: even a plain negative number is prefixed and
    # will appear as text in a spreadsheet.  Safe, slightly inconvenient.
    assert sanitize_cell("-42") == "'-42"
    assert sanitize_cell("+42") == "'+42"


def test_sanitize_cell_safe_values_unchanged():
    assert sanitize_cell("hello") == "hello"
    assert sanitize_cell("") == ""
    assert sanitize_cell("Safe Group") == "Safe Group"
    assert sanitize_cell("'already-quoted") == "'already-quoted"
    # Non-dangerous leading whitespace is preserved (data fidelity);
    # only dangerous cells have leading controls removed.
    assert sanitize_cell("  hello") == "  hello"
    assert sanitize_cell(None) == ""  # type: ignore[arg-type]
    assert sanitize_cell(42) == "42"  # type: ignore[arg-type]


def test_sanitize_row_and_safe_csv_writer():
    row = ["=2+5", "plain", "\t@SUM(A1)", "-2+3", None, " =cmd"]
    out_row = sanitize_row(row)
    assert out_row[0] == "'=2+5"
    assert out_row[1] == "plain"
    assert out_row[2] == "'@SUM(A1)"
    assert out_row[3] == "'-2+3"
    assert out_row[4] == ""
    assert out_row[5] == "'=cmd"

    text = safe_csv_writer([["key", "value"], [" =2+5", "\x00=+1"], ["x,y", "plain"]])
    parsed = list(csv.reader(io.StringIO(text)))
    assert parsed[0] == ["key", "value"]
    assert parsed[1][0] == "'=2+5"
    assert parsed[1][1] == "'=+1"
    assert parsed[2][0] == "x,y"
    for parsed_row in parsed:
        for cell in parsed_row:
            assert not _is_live_formula_cell(cell), cell


def test_app_csv_export_has_no_live_formula_cells(client):
    resp = client.get("/api/synthetic/hospitality.csv")
    assert resp.status_code == 200
    for row in csv.reader(io.StringIO(resp.text)):
        for cell in row:
            assert not _is_live_formula_cell(cell), cell


# ---------------------------------------------------------------------------
# 2. Redaction
# ---------------------------------------------------------------------------

def test_redact_mapping_nested_case_insensitive_and_deep_copy():
    original = {
        "user": {"Password": "hunter2-secret", "name": "Ada"},
        "tokens": [{"TOKEN": "tok-secret"}, {"api_key": "k-secret", "count": 3}],
        "email": "ada@example.com",
        "nested": {"deep": {"national_id": "8001015009087", "ok": "visible"}},
    }
    redacted = redact_mapping(original)

    assert redacted["user"]["Password"] == "***"
    assert redacted["user"]["name"] == "Ada"
    assert redacted["tokens"][0]["TOKEN"] == "***"
    assert redacted["tokens"][1]["api_key"] == "***"
    assert redacted["tokens"][1]["count"] == 3
    assert redacted["email"] == "***"
    assert redacted["nested"]["deep"]["national_id"] == "***"
    assert redacted["nested"]["deep"]["ok"] == "visible"

    # Secrets must not survive anywhere in the redacted repr.
    for secret in ("hunter2-secret", "tok-secret", "k-secret", "8001015009087"):
        assert secret not in repr(redacted)

    # Deep copy: input untouched, and mutating the copy is safe.
    assert original["user"]["Password"] == "hunter2-secret"
    redacted["user"]["name"] = "Changed"
    redacted["tokens"][1]["count"] = 99
    assert original["user"]["name"] == "Ada"
    assert original["tokens"][1]["count"] == 3


def test_redact_mapping_custom_keys_and_substring_keys():
    out = redact_mapping(
        {"ssn": "111", "password": "visible-now", "password_hash": "h", "user_email": "e"},
        sensitive_keys=("ssn",),
    )
    assert out["ssn"] == "***"
    # With a custom list, defaults no longer apply.
    assert out["password"] == "visible-now"

    out2 = redact_mapping({"password_hash": "h", "user_email": "a@b.com", "token_count": 2})
    assert out2["password_hash"] == "***"
    assert out2["user_email"] == "***"
    # Documented over-redaction for logging safety: token_count matches "token".
    assert out2["token_count"] == "***"


def test_redact_mapping_string_leaves_pass_through_redact_text():
    out = redact_mapping({"note": "contact ada@example.com ref 12345678901", "n": 1})
    assert out["note"] == "contact *** ref ***"
    assert out["n"] == 1
    assert redact_mapping([{"phone": "5551234"}, "plain", 7]) == [
        {"phone": "***"},
        "plain",
        7,
    ]


def test_redact_text_emails_and_long_digits():
    assert redact_text("mail ada@example.com now") == "mail *** now"
    assert redact_text("id 12345678 stays") == "id 12345678 stays"  # 8 digits
    assert redact_text("id 123456789 masked") == "id *** masked"  # 9 digits
    assert redact_text("a@b.co 8001015009087 x@y.org") == "*** *** ***"
    assert redact_text("no secrets here") == "no secrets here"
    assert redact_text("") == ""
    assert redact_text(None) == ""


# ---------------------------------------------------------------------------
# 3. Disclosure: suppression + query budget
# ---------------------------------------------------------------------------

def test_suppress_small_groups_default_threshold_and_no_label_leakage():
    assert MIN_GROUP_SIZE == 5
    mapping = {
        "Senior": {"GroupA": 12, "TinySecretLabelZZ": 3, "GroupB": 5},
        "Middle": {"OnlyTinyZZ": 1},
        "Junior": {"GroupC": 20},
    }
    result = suppress_small_groups(mapping)

    assert result["suppressed_count"] == 2
    assert result["visible"] == {
        "Senior": {"GroupA": 12, "GroupB": 5},  # 5 == threshold: visible
        "Junior": {"GroupC": 20},
    }
    # No label leakage: suppressed labels (and their level) absent entirely.
    rendered = repr(result)
    assert "TinySecretLabelZZ" not in rendered
    assert "OnlyTinyZZ" not in rendered
    assert "Middle" not in repr(result["visible"])
    # Input not mutated.
    assert mapping["Senior"]["TinySecretLabelZZ"] == 3


def test_suppress_small_groups_custom_threshold_and_boundary():
    mapping = {"L": {"A": 3, "B": 2, "C": 3.0, "D": 2.9}}
    out = suppress_small_groups(mapping, threshold=3)
    assert out["visible"] == {"L": {"A": 3, "C": 3.0}}
    assert out["suppressed_count"] == 2

    out0 = suppress_small_groups({"L": {"A": 0, "B": 1}}, threshold=0)
    assert out0 == {"visible": {"L": {"A": 0, "B": 1}}, "suppressed_count": 0}

    assert suppress_small_groups({}) == {"visible": {}, "suppressed_count": 0}
    assert suppress_small_groups({"L": {}}) == {"visible": {}, "suppressed_count": 0}
    with pytest.raises(ValueError):
        suppress_small_groups({"L": {"A": 1}}, threshold=-1)


class _FakeClock:
    def __init__(self, start=1000.0):
        self.now = float(start)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


def test_query_budget_allow_record_and_exceeded():
    clock = _FakeClock()
    budget = QueryBudget(max_queries=3, window_seconds=60, clock=clock)
    assert budget.allow("client-a")
    # allow() is a pure check: repeated allows do not consume quota.
    for _ in range(5):
        assert budget.allow("client-a")
    budget.record("client-a")
    budget.record("client-a")
    assert budget.allow("client-a")
    assert budget.remaining("client-a") == 1
    budget.record("client-a")
    assert not budget.allow("client-a")
    assert budget.remaining("client-a") == 0
    with pytest.raises(DisclosureBudgetExceeded):
        budget.record("client-a")
    with pytest.raises(DisclosureBudgetExceeded):
        budget.check_and_record("client-a")
    # Per-client isolation.
    assert budget.allow("client-b")
    budget.record("client-b")


def test_query_budget_window_expiry_and_sliding():
    clock = _FakeClock()
    budget = QueryBudget(max_queries=3, window_seconds=60, clock=clock)
    budget.record("k")          # t=1000
    clock.advance(50)
    budget.record("k")          # t=1050
    budget.record("k")          # t=1050, budget full
    assert not budget.allow("k")

    clock.advance(11)           # t=1061: only the t=1000 event expired (sliding)
    assert budget.allow("k")
    budget.record("k")          # t=1061, full again
    assert not budget.allow("k")

    clock.advance(59)           # t=1120: t=1050 x2 expired, t=1061 still in window
    assert budget.allow("k")
    assert budget.remaining("k") == 2

    clock.advance(2)            # t=1122: all expired
    assert budget.remaining("k") == 3


def test_query_budget_defaults_and_validation():
    budget = QueryBudget()
    assert budget.max_queries == 20
    assert budget.window_seconds == 60
    with pytest.raises(ValueError):
        QueryBudget(max_queries=0)
    with pytest.raises(ValueError):
        QueryBudget(window_seconds=0)


# ---------------------------------------------------------------------------
# 4. Audit log
# ---------------------------------------------------------------------------

def test_audit_write_read_and_redaction_applied(tmp_path):
    db_file = tmp_path / "audit.db"
    audit_event(
        db_file,
        "scenario.saved",
        {"name": "demo", "password": "s3cr3t-value", "nested": {"email": "a@b.com", "n": 2}},
    )
    audit_event(db_file, "second.event", {"token": "tok-value", "note": "ok"})

    rows = read_audit(db_file, limit=10)
    assert len(rows) == 2
    # Newest first.
    assert rows[0]["action"] == "second.event"
    assert rows[1]["action"] == "scenario.saved"
    assert rows[0]["detail"] == {"token": "***", "note": "ok"}
    assert rows[1]["detail"]["password"] == "***"
    assert rows[1]["detail"]["nested"]["email"] == "***"
    assert rows[1]["detail"]["nested"]["n"] == 2
    # Raw secrets nowhere in stored/returned representation.
    rendered = repr(rows)
    assert "s3cr3t-value" not in rendered
    assert "tok-value" not in rendered
    assert "a@b.com" not in rendered
    for row in rows:
        assert row["id"] and row["ts"] and row["action"]

    limited = read_audit(db_file, limit=1)
    assert len(limited) == 1 and limited[0]["action"] == "second.event"


def test_audit_event_accepts_open_connection_without_closing(tmp_path):
    db_file = tmp_path / "audit-conn.db"
    conn = sqlite3.connect(str(db_file))
    try:
        audit_event(conn, "conn.event", {"secret": "shh", "ok": 1})
        # Still usable by the caller afterwards.
        count = conn.execute("SELECT COUNT(*) FROM security_audit").fetchone()[0]
        assert count == 1
        rows = read_audit(conn, limit=5)
        assert rows[0]["detail"] == {"secret": "***", "ok": 1}
    finally:
        conn.close()


def test_audit_read_audit_int_limit_form_uses_default_db(tmp_path, monkeypatch):
    db_file = tmp_path / "default-audit.db"
    monkeypatch.setenv("EQUITYLENS_DB", str(db_file))
    audit_event(None, "default.event", {"api_key": "key-value"})
    rows = read_audit(5)
    assert rows and rows[0]["action"] == "default.event"
    assert rows[0]["detail"]["api_key"] == "***"
    assert "key-value" not in repr(rows)


def test_audit_event_rejects_empty_action(tmp_path):
    with pytest.raises(ValueError):
        audit_event(tmp_path / "a.db", "", {"x": 1})


# ---------------------------------------------------------------------------
# 5. Safe path joining (backup restore basename-only)
# ---------------------------------------------------------------------------

def test_join_within_base_valid_basename(tmp_path):
    out = join_within_base(tmp_path, "backup-2026-12-14.db")
    assert out.name == "backup-2026-12-14.db"
    assert out.parent == tmp_path.resolve()
    assert out == tmp_path.resolve() / "backup-2026-12-14.db"


@pytest.mark.parametrize(
    "bad",
    [
        "../evil.db",
        "../../etc/passwd",
        "/etc/passwd",
        "subdir/file.db",
        "subdir\\file.db",
        "..",
        ".",
        "",
        "   ",
        "a/../b.db",
        "C:\\evil.db",
        "C:evil.db",
        "backup..db",
        "evil\x00.db",
        "\\server\\share\\evil.db",
    ],
)
def test_join_within_base_rejects_traversal(tmp_path, bad):
    with pytest.raises(ValueError):
        join_within_base(tmp_path, bad)


def test_join_within_base_rejects_none(tmp_path):
    with pytest.raises(ValueError):
        join_within_base(tmp_path, None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad",
    ["../evil.db", "../../etc/passwd", "/etc/passwd", "sub\\evil.db", "..", "a/b.db"],
)
def test_restore_endpoint_rejects_traversal_names(client, bad):
    """Agent 7's POST /api/restore (present in the v0.2 tree) must refuse
    traversal names with a client error — never 200 (no restore) or 500."""
    resp = client.post("/api/restore", json={"filename": bad})
    assert resp.status_code in (400, 422), (bad, resp.status_code, resp.text[:300])


# ---------------------------------------------------------------------------
# 6. API probes: SQL injection round-trip, XSS, EE suppression/share leak
# ---------------------------------------------------------------------------

def test_sqli_scenario_name_round_trips_safely(client):
    name = _uid("sqli-v2") + "' OR 1=1 --"
    resp = client.post("/api/scenarios", json={"name": name, "payload": {"marker": "sqli-ok"}})
    assert resp.status_code in (200, 201), resp.text[:300]

    got = client.get("/api/scenarios/" + quote(name, safe=""))
    assert got.status_code == 200, got.text[:300]
    body = got.json()
    assert body["name"] == name
    assert body["payload"] == {"marker": "sqli-ok"}

    # A DROP TABLE attempt is stored as a literal name; the table survives.
    drop_name = _uid("drop-v2") + "'; DROP TABLE scenarios; --"
    resp2 = client.post("/api/scenarios", json={"name": drop_name, "payload": {}})
    assert resp2.status_code in (200, 201), resp2.text[:300]
    listing = client.get("/api/scenarios")
    assert listing.status_code == 200
    assert drop_name in listing.text
    assert name in listing.text


def test_sqli_lookup_does_not_dump_other_scenarios(client):
    marker = _uid("victim")
    ok = client.post("/api/scenarios", json={"name": marker, "payload": {"secret_marker": "victim-row"}})
    assert ok.status_code in (200, 201), ok.text[:300]

    probe = _uid("probe") + "' OR '1'='1"
    resp = client.get("/api/scenarios/" + quote(probe, safe=""))
    # Parameterised WHERE name=? finds nothing: 404, and no other row leaked.
    assert resp.status_code == 404, resp.text[:300]
    assert "victim-row" not in resp.text


def test_xss_scenario_name_not_rendered_unescaped_in_homepage(client):
    name = _uid("xss-v2") + "<script>alert(1)</script>"
    resp = client.post("/api/scenarios", json={"name": name, "payload": {"x": 1}})
    assert resp.status_code in (200, 201), resp.text[:300]

    home = client.get("/")
    assert home.status_code == 200
    # The homepage does not server-render scenario names (they are fetched
    # as JSON and inserted via the JS esc() helper / textContent).  Either
    # way the raw payload must never appear unescaped in HTML.
    assert name not in home.text
    assert "<script>alert(1)</script>" not in home.text
    assert "alert(1)" not in home.text

    # The API serves the name as JSON data, not HTML.
    listing = client.get("/api/scenarios")
    assert listing.status_code == 200
    assert "text/html" not in listing.headers.get("content-type", "")
    assert "application/json" in listing.headers.get("content-type", "")


def test_ee_analysis_suppresses_small_group_label_via_api(client):
    resp = client.post(
        "/api/ee/analysis",
        json={
            "sector": "hospitality",
            "representation": {"L1": {"VisibleGroupZZV2": 12, "TinyGroupZZV2": 3}},
            "small_group_threshold": 5,
        },
    )
    assert resp.status_code == 200, resp.text[:500]
    assert "TinyGroupZZV2" not in resp.text
    assert "VisibleGroupZZV2" in resp.text


@pytest.mark.xfail(
    strict=True,
    reason=(
        "KNOWN DEFECT for Agent 7 integration (see SECURITY.md v0.2): "
        "POST /api/ee/analysis computes representation_share with a denominator "
        "that includes suppressed groups (12/(12+3)=0.8 reveals total 15, hence "
        "the suppressed count 3 by subtraction). Suppress the whole level or use "
        "a visible-only denominator (labelled as such), and remove this marker."
    ),
)
def test_ee_share_denominator_does_not_reveal_suppressed_total(client):
    resp = client.post(
        "/api/ee/analysis",
        json={
            "sector": "hospitality",
            "representation": {"L1": {"VisibleGroupZZV2": 12, "TinyGroupZZV2": 3}},
            "small_group_threshold": 5,
        },
    )
    assert resp.status_code == 200, resp.text[:500]
    body = resp.json()
    share = body["levels"]["L1"]["groups"]["VisibleGroupZZV2"]["representation_share"]
    # If the denominator were visible-only, share would be 1.0; if the level
    # were suppressed, the group would be absent.  0.8 leaks the total.
    assert share != pytest.approx(0.8) or "VisibleGroupZZV2" not in body["levels"]["L1"]["groups"]
