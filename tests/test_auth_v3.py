"""Agent 7 (v0.3.0): optional local auth + HTTP guard tests.

Covers ``equity_insights/security/auth.py`` and
``equity_insights/security/http_guard.py`` only -- the integration into
``main.py`` is the primary's patch (see those modules' docstrings),
so nothing here touches the running app.  PBKDF2 is run at the
100_000-iteration floor in almost every test to keep the suite fast;
one default-parameter roundtrip exercises the real 600_000.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from equity_insights.security.auth import (
    MIN_ITERATIONS,
    AuthStore,
    LoginRateLimiter,
    hash_password,
    verify_password,
)
from equity_insights.security.http_guard import (
    MAX_UPLOAD_BYTES,
    SECURITY_HEADERS,
    apply_security_headers,
    csrf_allows,
    is_allowed_host,
    is_allowed_origin,
    restrict_permissions,
    validate_upload_size,
)

FAST = MIN_ITERATIONS  # 100_000 -- the minimum hash_password will accept
GOOD_PW = "correct horse battery"  # >= 10 chars, satisfies create_user policy


def _tamper_b64(segment: str) -> str:
    """Flip the first base64 character of a segment to a different one."""
    first = "A" if segment[0] != "A" else "B"
    return first + segment[1:]


# ---------------------------------------------------------------------------
# hash_password / verify_password
# ---------------------------------------------------------------------------

def test_hash_verify_roundtrip_default_iterations():
    stored = hash_password("some-password-123")
    algo, iterations, salt_b64, hash_b64 = stored.split("$")
    assert algo == "pbkdf2_sha256"
    assert int(iterations) == 600_000
    assert len(base64.b64decode(salt_b64)) == 16
    assert len(base64.b64decode(hash_b64)) == 32
    assert verify_password("some-password-123", stored) is True


def test_hash_verify_roundtrip_explicit_salt_is_deterministic():
    salt = b"0123456789abcdef"
    a = hash_password("pw-one-two", iterations=FAST, salt=salt)
    b = hash_password("pw-one-two", iterations=FAST, salt=salt)
    assert a == b
    assert verify_password("pw-one-two", a) is True


def test_hash_random_salts_differ():
    a = hash_password("pw-one-two", iterations=FAST)
    b = hash_password("pw-one-two", iterations=FAST)
    assert a != b
    assert verify_password("pw-one-two", a)
    assert verify_password("pw-one-two", b)


def test_verify_wrong_password_false():
    stored = hash_password("right-password", iterations=FAST)
    assert verify_password("wrong-password", stored) is False
    assert verify_password("", stored) is False


def test_verify_tampered_stored_hash_false():
    stored = hash_password("right-password", iterations=FAST)
    parts = stored.split("$")
    tampered_hash = "$".join([*parts[:3], _tamper_b64(parts[3])])
    assert verify_password("right-password", tampered_hash) is False
    tampered_salt = "$".join(
        [parts[0], parts[1], _tamper_b64(parts[2]), parts[3]]
    )
    assert verify_password("right-password", tampered_salt) is False


@pytest.mark.parametrize(
    "stored",
    [
        "",
        "not-a-valid-string",
        "pbkdf2_sha256$100000$onlythree",
        "pbkdf2_sha256$100000$AAAA$BBBB$extra",
        "bcrypt$100000$AAAA$BBBB",
        "pbkdf2_sha256$notanint$AAAA$BBBB",
        "pbkdf2_sha256$100000$!!!notb64!!!$BBBB",
        "pbkdf2_sha256$100000$AAAA$!!!notb64!!!",
        None,
        12345,
    ],
)
def test_verify_malformed_stored_false(stored):
    assert verify_password("whatever-password", stored) is False


def test_verify_rejects_stored_below_min_iterations():
    # Craft a well-formed but weak stored string by hand; verify must
    # refuse to honour it even though the digest itself is correct.
    salt = b"0123456789abcdef"
    digest = hashlib.pbkdf2_hmac("sha256", b"pw-one-two", salt, 99_999, dklen=32)
    stored = "$".join(
        [
            "pbkdf2_sha256",
            "99999",
            base64.b64encode(salt).decode("ascii"),
            base64.b64encode(digest).decode("ascii"),
        ]
    )
    assert verify_password("pw-one-two", stored) is False


@pytest.mark.parametrize("iterations", [0, -1, 1, 99_999])
def test_hash_rejects_low_iterations(iterations):
    with pytest.raises(ValueError):
        hash_password("pw-one-two", iterations=iterations)


def test_hash_rejects_empty_password():
    with pytest.raises(ValueError):
        hash_password("", iterations=FAST)


def test_hash_accepts_exactly_min_iterations():
    stored = hash_password("pw-one-two", iterations=MIN_ITERATIONS)
    assert int(stored.split("$")[1]) == MIN_ITERATIONS


# ---------------------------------------------------------------------------
# AuthStore
# ---------------------------------------------------------------------------

class FakeClock:
    """Mutable datetime clock for AuthStore -- advance instead of sleep."""

    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now += timedelta(**kwargs)


def _store(tmp_path, clock=None, **kwargs) -> AuthStore:
    kwargs.setdefault("iterations", FAST)
    return AuthStore(tmp_path / "auth.db", clock=clock, **kwargs)


def _rows(db_path: Path, sql: str, params=()):
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def test_create_user_and_authenticate_ok(tmp_path):
    store = _store(tmp_path)
    store.create_user("alice", GOOD_PW)
    token = store.authenticate("alice", GOOD_PW)
    assert isinstance(token, str) and token
    assert store.validate_session(token) == "alice"
    # Stored password is a pbkdf2 string, never the plaintext.
    rows = _rows(tmp_path / "auth.db", "SELECT pw_hash FROM local_users")
    assert rows and GOOD_PW not in rows[0][0]
    assert verify_password(GOOD_PW, rows[0][0])


def test_create_user_duplicate_raises(tmp_path):
    store = _store(tmp_path)
    store.create_user("alice", GOOD_PW)
    with pytest.raises(ValueError):
        store.create_user("alice", "another-password-1")


@pytest.mark.parametrize("short", ["", "short", "123456789"])  # all < 10 chars
def test_create_user_password_policy_min_length_10(tmp_path, short):
    store = _store(tmp_path)
    with pytest.raises(ValueError):
        store.create_user("bob", short)
    # ...and the rejected user really was not created.
    assert store.authenticate("bob", short) is None


def test_create_user_exactly_10_chars_ok(tmp_path):
    store = _store(tmp_path)
    store.create_user("bob", "1234567890")
    assert store.authenticate("bob", "1234567890")


@pytest.mark.parametrize("bad_name", ["", "   ", None])
def test_create_user_empty_username_raises(tmp_path, bad_name):
    store = _store(tmp_path)
    with pytest.raises(ValueError):
        store.create_user(bad_name, GOOD_PW)


def test_authenticate_bad_password_and_unknown_user_return_none(tmp_path):
    store = _store(tmp_path)
    store.create_user("alice", GOOD_PW)
    assert store.authenticate("alice", "wrong-password") is None
    assert store.authenticate("alice", "") is None
    # Unknown user: goes through the dummy-verify path, still None,
    # and must not create a session row.
    assert store.authenticate("mallory", GOOD_PW) is None
    assert _rows(tmp_path / "auth.db", "SELECT COUNT(*) FROM local_sessions") == [(0,)]


def test_session_token_stored_only_as_sha256(tmp_path):
    store = _store(tmp_path)
    store.create_user("alice", GOOD_PW)
    token = store.authenticate("alice", GOOD_PW)
    rows = _rows(
        tmp_path / "auth.db", "SELECT token_hash, username FROM local_sessions"
    )
    assert len(rows) == 1
    assert token not in [r[0] for r in rows]
    assert rows[0][0] == hashlib.sha256(token.encode("utf-8")).hexdigest()
    assert rows[0][1] == "alice"


def test_session_expiry_with_fake_clock_session_ttl_hours(tmp_path):
    clock = FakeClock()
    store = _store(tmp_path, clock=clock, session_ttl_hours=1)
    store.create_user("alice", GOOD_PW)
    token = store.authenticate("alice", GOOD_PW)
    assert store.validate_session(token) == "alice"
    clock.advance(minutes=59)
    assert store.validate_session(token) == "alice"
    clock.advance(hours=2)  # now well past expires_at
    assert store.validate_session(token) is None
    # Expired row is cleaned up, not left behind.
    assert _rows(tmp_path / "auth.db", "SELECT COUNT(*) FROM local_sessions") == [(0,)]


def test_session_expiry_param_name_session_expiry_hours(tmp_path):
    clock = FakeClock()
    store = _store(tmp_path, clock=clock, session_expiry_hours=0.5)
    store.create_user("alice", GOOD_PW)
    token = store.authenticate("alice", GOOD_PW)
    clock.advance(hours=1)
    assert store.validate_session(token) is None


def test_session_expiry_via_direct_db_manipulation(tmp_path):
    store = _store(tmp_path)
    store.create_user("alice", GOOD_PW)
    token = store.authenticate("alice", GOOD_PW)
    assert store.validate_session(token) == "alice"
    conn = sqlite3.connect(str(tmp_path / "auth.db"))
    try:
        conn.execute("UPDATE local_sessions SET expires_at = ?", ("2000-01-01T00:00:00+00:00",))
        conn.commit()
    finally:
        conn.close()
    assert store.validate_session(token) is None


def test_validate_session_rejects_empty_and_forged_tokens(tmp_path):
    store = _store(tmp_path)
    store.create_user("alice", GOOD_PW)
    assert store.validate_session("") is None
    assert store.validate_session(None) is None
    assert store.validate_session("forged-token-value") is None


def test_revoke_session(tmp_path):
    store = _store(tmp_path)
    store.create_user("alice", GOOD_PW)
    token = store.authenticate("alice", GOOD_PW)
    store.revoke_session(token)
    assert store.validate_session(token) is None
    # Revoking again / revoking junk is a silent no-op.
    store.revoke_session(token)
    store.revoke_session("")
    store.revoke_session("never-existed")


def test_revoke_all_only_that_user(tmp_path):
    store = _store(tmp_path)
    store.create_user("alice", GOOD_PW)
    store.create_user("bob", GOOD_PW)
    a1 = store.authenticate("alice", GOOD_PW)
    a2 = store.authenticate("alice", GOOD_PW)
    b1 = store.authenticate("bob", GOOD_PW)
    store.revoke_all("alice")
    assert store.validate_session(a1) is None
    assert store.validate_session(a2) is None
    assert store.validate_session(b1) == "bob"
    store.revoke_all("nobody")  # no error for an absent user


def test_auth_store_default_ttl_is_24h(tmp_path):
    store = _store(tmp_path)
    assert store.session_expiry_hours == 24


# ---------------------------------------------------------------------------
# LoginRateLimiter
# ---------------------------------------------------------------------------

class FloatClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t


def test_limiter_blocks_after_max_attempts():
    clock = FloatClock()
    limiter = LoginRateLimiter(max_attempts=5, window_seconds=300, clock=clock)
    assert limiter.allow("alice") is True
    for _ in range(4):
        limiter.record_failure("alice")
    assert limiter.allow("alice") is True  # 4 < 5
    limiter.record_failure("alice")  # 5th failure
    assert limiter.allow("alice") is False


def test_limiter_record_success_resets():
    clock = FloatClock()
    limiter = LoginRateLimiter(max_attempts=5, window_seconds=300, clock=clock)
    for _ in range(5):
        limiter.record_failure("alice")
    assert limiter.allow("alice") is False
    limiter.record_success("alice")
    assert limiter.allow("alice") is True


def test_limiter_window_expiry_with_fake_clock():
    clock = FloatClock()
    limiter = LoginRateLimiter(max_attempts=5, window_seconds=300, clock=clock)
    for _ in range(5):
        limiter.record_failure("alice")
    assert limiter.allow("alice") is False
    clock.t += 299
    assert limiter.allow("alice") is False  # still inside the window
    clock.t += 2  # 301s after the failures: window has slid past them
    assert limiter.allow("alice") is True


def test_limiter_keys_are_independent():
    clock = FloatClock()
    limiter = LoginRateLimiter(max_attempts=2, window_seconds=60, clock=clock)
    limiter.record_failure("alice")
    limiter.record_failure("alice")
    assert limiter.allow("alice") is False
    assert limiter.allow("bob") is True


def test_limiter_accepts_datetime_clock():
    clock = FakeClock()
    limiter = LoginRateLimiter(max_attempts=1, window_seconds=60, clock=clock)
    limiter.record_failure("alice")
    assert limiter.allow("alice") is False
    clock.advance(seconds=61)
    assert limiter.allow("alice") is True


# ---------------------------------------------------------------------------
# http_guard: hosts / origins / CSRF
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "host,expected",
    [
        ("localhost", True),
        ("localhost:8000", True),
        ("LOCALHOST", True),
        ("LocalHost:8000", True),
        ("127.0.0.1", True),
        ("127.0.0.1:8000", True),
        ("[::1]", True),
        ("[::1]:8000", True),
        ("evil.com", False),
        ("evil.com:8000", False),
        ("localhost.evil.com", False),
        ("evil-localhost.com", False),
        ("192.168.1.1", False),
        ("", False),
        ("   ", False),
        (None, False),
    ],
)
def test_is_allowed_host_cases(host, expected):
    assert is_allowed_host(host) is expected


def test_is_allowed_host_custom_allowed_and_bare_ipv6():
    assert is_allowed_host("example.test:9000", allowed=("example.test",)) is True
    assert is_allowed_host("example.test", allowed=()) is False
    assert is_allowed_host("::1", allowed=("[::1]",)) is True


@pytest.mark.parametrize(
    "origin,expected",
    [
        ("http://localhost:8000", True),
        ("http://127.0.0.1:8000", True),
        ("https://[::1]:8000", True),
        ("http://evil.com", False),
        ("https://localhost.evil.com", False),
        ("null", False),
        ("", False),
        (None, False),
        ("localhost:8000", True),  # bare host[:port] tolerated
    ],
)
def test_is_allowed_origin_cases(origin, expected):
    assert is_allowed_origin(origin) is expected


def test_csrf_safe_methods_always_allowed():
    for method in ("GET", "HEAD", "OPTIONS", "get"):
        assert csrf_allows(method, None, "localhost:8000") is True
        # Even a cross-origin Origin cannot make a safe method unsafe.
        assert csrf_allows(method, "http://evil.com", "localhost:8000") is True


def test_csrf_post_cross_origin_rejected():
    assert csrf_allows("POST", "http://evil.com", "localhost:8000") is False
    assert csrf_allows("PUT", "https://evil.com:8000", "127.0.0.1:8000") is False
    assert csrf_allows("DELETE", "null", "localhost:8000") is False


def test_csrf_post_same_origin_allowed():
    assert csrf_allows("POST", "http://localhost:8000", "localhost:8000") is True
    assert csrf_allows("POST", "http://127.0.0.1:8000", "127.0.0.1") is True


def test_csrf_post_localhost_alias_allowed():
    # Origin host is in the allowed localhost set even though it is
    # not string-equal to the Host header host.
    assert csrf_allows("POST", "http://127.0.0.1:8000", "localhost:8000") is True
    assert csrf_allows("POST", "http://localhost:8000", "127.0.0.1:8000") is True


def test_csrf_post_no_origin_no_referer_allowed_documented_local_contract():
    # Chosen semantics (http_guard docstring): browsers always send
    # Origin on cross-origin POSTs, so an origin-less request is a
    # non-browser local client -- allowed under the localhost contract.
    assert csrf_allows("POST", None, "localhost:8000") is True
    assert csrf_allows("DELETE", "", "127.0.0.1:8000") is True
    assert csrf_allows("POST", None, None) is True


def test_csrf_referer_fallback_when_origin_missing():
    assert csrf_allows("POST", None, "localhost:8000", referer="http://localhost:8000/page") is True
    assert csrf_allows("POST", None, "localhost:8000", referer="http://evil.com/page") is False
    # A present Origin wins over the Referer.
    assert csrf_allows("POST", "http://evil.com", "localhost:8000", referer="http://localhost/") is False


# ---------------------------------------------------------------------------
# http_guard: headers / uploads / permissions
# ---------------------------------------------------------------------------

def test_security_headers_exact_contents():
    assert SECURITY_HEADERS == {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; img-src 'self' data:; object-src 'none'; "
            "base-uri 'self'"
        ),
    }


def test_csp_script_src_has_no_unsafe_inline():
    # The template has no inline script (see test below); the CSP
    # must not weaken script-src.  'unsafe-inline' appears exactly
    # once, for style-src only (one style= attribute, index.html:257).
    csp = SECURITY_HEADERS["Content-Security-Policy"]
    assert "script-src 'self';" in csp
    assert csp.count("'unsafe-inline'") == 1
    assert "style-src 'self' 'unsafe-inline'" in csp


def test_template_has_no_inline_script_requiring_unsafe_inline():
    template = (
        Path(__file__).resolve().parents[1]
        / "equity_insights" / "app" / "templates" / "index.html"
    )
    text = template.read_text(encoding="utf-8")
    script_tags = re.findall(r"<script\b[^>]*>", text, flags=re.IGNORECASE)
    assert script_tags, "expected the external app.js script tag"
    assert all("src=" in tag for tag in script_tags)  # no inline <script>
    assert "<style" not in text.lower()  # styling is external + style= attrs


def test_apply_security_headers_on_plain_dict():
    headers: dict[str, str] = {}
    out = apply_security_headers(headers)
    assert out is headers
    assert headers == SECURITY_HEADERS


def test_apply_security_headers_on_object_with_headers_attr():
    class FakeResponse:
        def __init__(self):
            self.headers = {"X-Content-Type-Options": "stale-value"}

    resp = FakeResponse()
    out = apply_security_headers(resp)
    assert out is resp
    assert resp.headers == SECURITY_HEADERS  # stale value overwritten


def test_apply_security_headers_on_starlette_response():
    starlette = pytest.importorskip("starlette.responses")
    resp = starlette.Response(content="ok")
    out = apply_security_headers(resp)
    assert out is resp
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "no-referrer"
    assert "Content-Security-Policy" in resp.headers


def test_validate_upload_size_at_and_under_limit_ok():
    assert validate_upload_size(0) is None
    assert validate_upload_size(1) is None
    assert validate_upload_size(MAX_UPLOAD_BYTES) is None


def test_validate_upload_size_over_limit_raises():
    with pytest.raises(ValueError):
        validate_upload_size(MAX_UPLOAD_BYTES + 1)
    with pytest.raises(ValueError):
        validate_upload_size(MAX_UPLOAD_BYTES * 10)


def test_validate_upload_size_negative_raises():
    with pytest.raises(ValueError):
        validate_upload_size(-1)


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode bits only")
def test_restrict_permissions_sets_0600(tmp_path):
    target = tmp_path / "secret.db"
    target.write_text("synthetic", encoding="utf-8")
    target.chmod(0o644)
    assert restrict_permissions(target) is True
    assert (target.stat().st_mode & 0o777) == 0o600
    # Idempotent, and accepts string paths too.
    assert restrict_permissions(str(target)) is True
    assert (target.stat().st_mode & 0o777) == 0o600


def test_restrict_permissions_missing_file_returns_false_never_raises(tmp_path):
    assert restrict_permissions(tmp_path / "does-not-exist.db") is False
    assert restrict_permissions(None) is False
