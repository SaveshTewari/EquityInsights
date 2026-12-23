"""Independent QA (v0.2) for security helpers and API abuse cases.

Covers: CSV formula guard (whitespace/control bypasses), redaction,
small-group suppression label-leak absence, QueryBudget with a fake
clock, and API-level checks (simulate validation 422, duplicate
scenario 409 with payload unchanged, restore traversal, EE suppression
end-to-end, offline homepage, unknown dataset 404).
"""

from __future__ import annotations

import csv
import io
import re
import uuid

import pytest

pytest.importorskip(
    "equity_insights.app.main", reason="equity_insights.app.main not yet available"
)

RATES = {"voluntary_turnover_rate": 0.10, "involuntary_turnover_rate": 0.02,
         "retirement_rate": 0.0}
PERIOD = {**RATES, "recruitment_by_level": {"Skilled": 10},
          "promotions": []}


def _uid(prefix="qa2"):
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def _security_module(name):
    return pytest.importorskip(
        f"equity_insights.security.{name}",
        reason=f"equity_insights.security.{name} not yet available (teammate pending)",
    )


# ===========================================================================
# CSV formula guard: equity_insights.security.csv_guard
# A spreadsheet trims leading whitespace/control chars before deciding a
# cell is a formula, so inspection must skip them.  Required bypass cells:
#   " =1+1", "\t@SUM(A1)", "\x00=cmd"  -> output must start with "'".
# ===========================================================================

def test_csv_guard_blocks_whitespace_and_control_bypasses():
    mod = _security_module("csv_guard")
    for cell in (" =1+1", "\t@SUM(A1)", "\x00=cmd"):
        out = mod.sanitize_cell(cell)
        assert isinstance(out, str), cell
        assert out.startswith("'"), (cell, out)
        # Spreadsheet-sense check: after stripping leading whitespace /
        # controls ourselves, the first character is the "'" escape.
        stripped = out.lstrip(" \t\r\n\x00\x0b\x0c")
        assert stripped.startswith("'"), (cell, out)


def test_csv_guard_blocks_plain_and_other_dangerous_prefixes():
    mod = _security_module("csv_guard")
    for cell in ("=1+1", "+SUM(A1)", "@SUM(A1)", "  \r\n-2+3", "|calc", "%cmd"):
        out = mod.sanitize_cell(cell)
        assert out.startswith("'"), (cell, out)


def test_csv_guard_benign_values_unchanged():
    mod = _security_module("csv_guard")
    assert mod.sanitize_cell("hello") == "hello"
    assert mod.sanitize_cell("  hello world") == "  hello world"
    assert mod.sanitize_cell("42") == "42"
    assert mod.sanitize_cell("") == ""
    assert mod.sanitize_cell(None) == ""
    assert mod.sanitize_cell(123) == "123"
    # Documented conservative trade-off: even a plain negative number is
    # escaped (safe text over numeric fidelity).
    assert mod.sanitize_cell("-42") == "'-42"


def test_safe_csv_writer_neutralises_formula_cells_end_to_end():
    mod = _security_module("csv_guard")
    text = mod.safe_csv_writer([
        ["name", "value"],
        [" =1+1", "\t@SUM(A1)"],
        ["\x00=cmd", "a,b"],
        ["plain", 42],
    ])
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == ["name", "value"]
    assert rows[1][0].startswith("'") and rows[1][1].startswith("'"), rows
    assert rows[2][0].startswith("'"), rows
    assert rows[2][1] == "a,b"  # quoting still intact for commas
    assert rows[3] == ["plain", "42"]


def test_csv_guard_sanitize_row():
    mod = _security_module("csv_guard")
    assert mod.sanitize_row(["=x", "ok", None]) == ["'=x", "ok", ""]
    assert mod.sanitize_row(None) == []


# ===========================================================================
# Redaction: equity_insights.security.redaction
# ===========================================================================

def test_redact_mapping_masks_nested_email_and_id():
    mod = _security_module("redaction")
    original = {
        "user": {
            "email": "person@example.com",
            "id_number": "8001015009087",
            "note": "contact person@example.com or 8001015009087",
            "name": "Public Label",
        },
        "password": "hunter2secret",
        "api_key_hint": "AKIAEXAMPLE12345",
        "count": 3,
        "tags": ["person@example.com", "plain"],
    }
    redacted = mod.redact_mapping(original)
    blob = repr(redacted)
    assert "person@example.com" not in blob
    assert "8001015009087" not in blob
    assert "hunter2secret" not in blob
    assert "AKIAEXAMPLE12345" not in blob
    # Non-sensitive structure/values survive.
    assert redacted["count"] == 3
    assert redacted["user"]["name"] == "Public Label"
    assert redacted["tags"][1] == "plain"
    assert "***" in blob
    # Input is never mutated.
    assert original["user"]["email"] == "person@example.com"
    assert original["password"] == "hunter2secret"


def test_redact_text_masks_email_and_long_digit_runs():
    mod = _security_module("redaction")
    out = mod.redact_text(
        "email person@example.com id 8001015009087 phone 0123456789 short 12345")
    assert "person@example.com" not in out
    assert "8001015009087" not in out
    assert "0123456789" not in out
    assert "***" in out
    assert "12345" in out  # short digit runs are not over-redacted
    assert "email" in out  # surrounding context preserved
    assert mod.redact_text(None) == ""


# ===========================================================================
# Disclosure: equity_insights.security.disclosure
# ===========================================================================

def test_suppress_small_groups_no_label_leak():
    mod = _security_module("disclosure")
    mapping = {
        "Skilled": {"LargeGroupZZ": 12, "TinyGroupZZ": 3},
        "Senior": {"OnlyTinyZZ": 2},
    }
    result = mod.suppress_small_groups(mapping)  # default threshold 5
    blob = repr(result)
    # Suppressed labels, counts and shares must all be absent (no placeholders).
    assert "TinyGroupZZ" not in blob
    assert "OnlyTinyZZ" not in blob
    assert result["visible"] == {"Skilled": {"LargeGroupZZ": 12}}
    assert result["suppressed_count"] == 2
    # Input not mutated.
    assert mapping["Skilled"]["TinyGroupZZ"] == 3
    assert mapping["Senior"] == {"OnlyTinyZZ": 2}


def test_suppress_small_groups_threshold_boundary():
    mod = _security_module("disclosure")
    mapping = {"Skilled": {"ExactFiveZZ": 5, "FourZZ": 4}}
    # Default threshold 5: count == threshold is visible (>=), 4 suppressed.
    result = mod.suppress_small_groups(mapping)
    assert result["visible"] == {"Skilled": {"ExactFiveZZ": 5}}
    assert result["suppressed_count"] == 1
    assert "FourZZ" not in repr(result)
    # Explicit threshold 3 admits both.
    result3 = mod.suppress_small_groups(mapping, threshold=3)
    assert result3["visible"] == {"Skilled": {"ExactFiveZZ": 5, "FourZZ": 4}}
    assert result3["suppressed_count"] == 0
    with pytest.raises(ValueError):
        mod.suppress_small_groups(mapping, threshold=-1)


def test_query_budget_blocks_after_limit_with_fake_clock():
    mod = _security_module("disclosure")
    now = [1000.0]
    budget = mod.QueryBudget(max_queries=3, window_seconds=60,
                              clock=lambda: now[0])
    key = "qa-client"
    # allow() is a pure check: it must not consume budget.
    for _ in range(5):
        assert budget.allow(key) is True
    assert budget.remaining(key) == 3

    budget.record(key)
    budget.record(key)
    assert budget.remaining(key) == 1
    budget.check_and_record(key)
    assert budget.remaining(key) == 0
    assert budget.allow(key) is False
    with pytest.raises(mod.DisclosureBudgetExceeded):
        budget.record(key)
    with pytest.raises(mod.DisclosureBudgetExceeded):
        budget.check_and_record(key)

    # Per-client isolation: another key still has its full budget.
    assert budget.allow("other-client") is True
    budget.record("other-client")

    # Window expiry under the fake clock frees the first client again.
    now[0] += 61.0
    assert budget.allow(key) is True
    budget.record(key)
    assert budget.remaining(key) == 2

    # reset() clears a single client's tally.
    budget.reset(key)
    assert budget.remaining(key) == 3


def test_join_within_base_traversal_refused():
    mod = _security_module("paths")
    from pathlib import Path

    base = Path("/tmp/qa-backup-base")
    ok = mod.join_within_base(base, "backup-2026.db")
    assert ok.name == "backup-2026.db"
    assert ok.parent == base.resolve()
    for evil in ("../evil.db", "..\\evil.db", "/etc/passwd", "a/b.db",
                 "..", ".", "", "C:\\evil.db"):
        with pytest.raises(ValueError):
            mod.join_within_base(base, evil)


def test_audit_event_redacts_before_storage(tmp_path):
    mod = _security_module("audit")
    db_path = tmp_path / "audit.db"
    mod.audit_event(str(db_path), "qa.action", {
        "email": "person@example.com",
        "id_number": "8001015009087",
        "note": "routine event",
    })
    rows = mod.read_audit(str(db_path))
    assert rows and rows[0]["action"] == "qa.action"  # newest first
    assert "person@example.com" not in rows[0]["detail_json"]
    assert "8001015009087" not in rows[0]["detail_json"]
    assert rows[0]["detail"]["note"] == "routine event"


# ===========================================================================
# API: simulate validation (422), duplicate scenario (409), EE suppression,
# offline homepage, unknown dataset (404), restore traversal
# ===========================================================================

SIMULATE_PAYLOAD = {
    "opening_by_level": {"Skilled": 100, "Senior": 20},
    "assumptions": {
        "voluntary_turnover_rate": 0.05,
        "involuntary_turnover_rate": 0.01,
        "retirement_rate": 0.0,
        "recruitment_by_level": {"Skilled": 10},
        "promotions": [],
    },
    "n_sims": 20,
    "seed": 42,
    "n_periods": 2,
}


def _mutated_simulate(**changes):
    import copy

    payload = copy.deepcopy(SIMULATE_PAYLOAD)
    payload.update(changes)
    return payload


def test_api_simulate_negative_opening_422(client):
    payload = _mutated_simulate(opening_by_level={"Skilled": -5, "Senior": 20})
    resp = client.post("/api/simulate", json=payload)
    assert resp.status_code == 422, resp.text[:500]


def test_api_simulate_negative_recruitment_422(client):
    payload = _mutated_simulate()
    payload["assumptions"] = {**payload["assumptions"],
                              "recruitment_by_level": {"Skilled": -1}}
    resp = client.post("/api/simulate", json=payload)
    assert resp.status_code == 422, resp.text[:500]


def test_api_simulate_oversize_422(client):
    for changes in ({"n_sims": 10001}, {"n_sims": 999999}, {"n_periods": 121}):
        resp = client.post("/api/simulate", json=_mutated_simulate(**changes))
        assert resp.status_code == 422, (changes, resp.text[:300])


def test_api_duplicate_scenario_409_payload_unchanged(client):
    name = _uid("qa2-dup-scenario")
    first = client.post("/api/scenarios", json={"name": name, "payload": {"a": 1}})
    assert first.status_code == 201, first.text[:500]
    dup = client.post("/api/scenarios", json={"name": name, "payload": {"a": 2}})
    assert dup.status_code == 409, dup.text[:500]
    got = client.get(f"/api/scenarios/{name}")
    assert got.status_code == 200
    assert got.json()["payload"] == {"a": 1}  # original never overwritten


def test_api_restore_traversal_never_succeeds(client):
    paths = {}
    try:
        resp = client.get("/openapi.json")
        if resp.status_code == 200:
            paths = resp.json().get("paths", {})
    except Exception:
        paths = {}
    if not any("restore" in p for p in paths):
        pytest.skip("no restore endpoint advertised in /openapi.json")

    traversal_names = [
        "../equity_insights.db",
        "../../etc/passwd",
        "..\\..\\evil.db",
        "/etc/passwd",
        "subdir/backup.db",
    ]
    for evil in traversal_names:
        resp = client.post("/api/restore", json={"filename": evil})
        assert resp.status_code in (400, 422), (evil, resp.status_code, resp.text[:300])
        assert resp.status_code != 200
        assert "root:" not in resp.text  # /etc/passwd contents never leaked

    # Backup creation traversal is refused too.
    resp = client.post("/api/backup", json={"filename": "../evil.db"})
    assert resp.status_code in (400, 422), (resp.status_code, resp.text[:300])
    assert resp.status_code != 200

    # A well-formed basename that simply does not exist: still never 200.
    resp = client.post("/api/restore", json={"filename": "qa-nonexistent-backup.db"})
    assert resp.status_code in (400, 404, 422), resp.text[:300]
    assert resp.status_code != 200


def test_api_ee_suppresses_small_group_label_and_count(client):
    resp = client.post(
        "/api/ee/analysis",
        json={
            "sector": "hospitality",
            "representation": {
                "Skilled": {"GroupAlphaZZ": 90, "TinyGroupZZQA": 2},
                "Senior": {"GroupAlphaZZ": 10, "TinyGroupZZQA": 3},
            },
            "small_group_threshold": 5,
        },
    )
    assert resp.status_code == 200, resp.text[:500]
    body = resp.json()
    assert body["suppressed_count"] >= 2
    # Label-leak absence in the whole response text.
    assert "TinyGroupZZQA" not in resp.text
    skilled_groups = body["levels"]["Skilled"]["groups"]
    assert "TinyGroupZZQA" not in skilled_groups
    assert "GroupAlphaZZ" in skilled_groups  # >= threshold still disclosed


def test_api_homepage_has_no_external_src_or_href(client):
    resp = client.get("/")
    assert resp.status_code == 200, resp.status_code
    html = resp.text
    refs = re.findall(r'(?:src|href)\s*=\s*["\']([^"\']*)["\']', html, flags=re.I)
    external = [r for r in refs if re.match(r"\s*(?:https?:)?//", r, flags=re.I)]
    assert external == [], f"external resource refs on homepage: {external[:5]}"


def test_api_unknown_dataset_404(client):
    resp = client.get("/api/data/datasets/qa-unknown-dataset-xyz")
    assert resp.status_code == 404, resp.text[:300]
    # Synthetic unknown dataset route agrees (v0.1 surface).
    resp2 = client.get("/api/synthetic/qa-unknown-dataset-xyz")
    assert resp2.status_code == 404, resp2.text[:300]
