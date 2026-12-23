"""Optional local authentication for Equity Insights (v0.3.0, Agent 7).

OFF by default: nothing in this module is wired into
``equity_insights/app/main.py`` by Agent 7.  The primary (who owns
``main.py``) applies the integration patch documented at the bottom
of this docstring.  This module is importable directly as
``equity_insights.security.auth``; ``equity_insights/security/__init__.py`` is
deliberately *not* modified here (outside Agent 7's ownership).

Primitives are standard library only -- no custom cryptography and no
new dependencies: ``hashlib.pbkdf2_hmac`` (PBKDF2-HMAC-SHA-256),
``hmac.compare_digest`` and ``secrets``.  Raw session tokens are
generated with ``secrets.token_urlsafe(32)`` and only their SHA-256
digest (``hashlib.sha256`` hex) is stored, so a leaked database does
not leak usable session tokens.

Password policy (documented, enforced by
:meth:`AuthStore.create_user` only): a local password must be a
string of length >= 10; shorter passwords raise ``ValueError``.
:func:`hash_password` itself only requires a non-empty password
(and >= 100_000 iterations) so it can be unit-tested / reused with
other policies; the length policy lives at account-creation time.

There is intentionally NO public registration endpoint in the
integration sketch: the first local user is provisioned out of band
by whoever has local shell access to the machine, e.g.::

    .venv/bin/python -c "from equity_insights.app.db import get_db_path; \
from equity_insights.security.auth import AuthStore; \
AuthStore(get_db_path()).create_user('operator', '<chosen password>')"

A public ``create_user`` HTTP endpoint on a localhost app would let
any local process become an admin before the real operator does.

Integration patch for the primary (apply to ``equity_insights/app/main.py``;
Agent 7 does not modify that file)
=====================================================================
1. Imports, next to the existing ``equity_insights.security`` defensive
   imports (after line ~54)::

       from equity_insights.security.auth import AuthStore, LoginRateLimiter
       from equity_insights.security.http_guard import (
           apply_security_headers,
           csrf_allows,
           is_allowed_host,
       )

2. Inside ``create_app()``, after the ``db_module.init_db()`` block
   (after line ~1371) and before ``return app`` add the state, the
   single middleware below, and the two auth endpoints.  LoginIn must
   be defined near the other Pydantic models (module level)::

       class LoginIn(BaseModel):
           username: str = Field(min_length=1)
           password: str = Field(min_length=1)

       # --- v0.3 optional auth + http guard (Agent 7) -------------------
       _login_limiter = LoginRateLimiter(max_attempts=5, window_seconds=300)
       _auth_store_cache: dict[str, AuthStore] = {}

       def _get_auth_store() -> AuthStore:
           path = str(db_module.get_db_path())
           if path not in _auth_store_cache:
               _auth_store_cache[path] = AuthStore(path)
           return _auth_store_cache[path]

       def _auth_required() -> bool:
           return os.environ.get("EQUITY_INSIGHTS_REQUIRE_AUTH", "").lower() in (
               "1", "true", "yes",
           )

       def _allowed_hosts() -> tuple[str, ...]:
           raw = os.environ.get("EQUITY_INSIGHTS_ALLOWED_HOSTS", "")
           vals = tuple(v.strip() for v in raw.split(",") if v.strip())
           return vals or ("127.0.0.1", "localhost", "[::1]")

       def _session_token(request: Request) -> str:
           tok = request.headers.get("x-session-token", "")
           if not tok:
               auth = request.headers.get("authorization", "")
               if auth.lower().startswith("bearer "):
                   tok = auth[7:].strip()
           return tok

       _AUTH_EXEMPT = {"/api/health", "/api/auth/login", "/api/auth/logout"}

       @app.middleware("http")
       async def security_middleware(request: Request, call_next):
           # (1) Host check -- 421 on a non-local Host header.
           host = request.headers.get("host")
           if not is_allowed_host(host, _allowed_hosts()):
               return apply_security_headers(JSONResponse(
                   {"detail": "host not allowed"}, status_code=421))
           # (2) CSRF check for state-changing methods (see http_guard
           #     for the documented no-Origin local-client semantics).
           if request.method.upper() not in ("GET", "HEAD", "OPTIONS"):
               if not csrf_allows(
                   request.method,
                   request.headers.get("origin"),
                   host,
                   referer=request.headers.get("referer"),
                   allowed_hosts=_allowed_hosts(),
               ):
                   return apply_security_headers(JSONResponse(
                       {"detail": "cross-origin request rejected"},
                       status_code=403))
           # (3) Optional auth: EQUITY_INSIGHTS_REQUIRE_AUTH=1 gates /api/*
           #     except health + login/logout.
           if (
               _auth_required()
               and request.url.path.startswith("/api/")
               and request.url.path not in _AUTH_EXEMPT
           ):
               tok = _session_token(request)
               if not tok or _get_auth_store().validate_session(tok) is None:
                   return apply_security_headers(JSONResponse(
                       {"detail": "authentication required"}, status_code=401))
           response = await call_next(request)
           return apply_security_headers(response)

       @app.post("/api/auth/login")
       async def auth_login(body: LoginIn, request: Request):
           client = request.client.host if request.client else "unknown"
           key = f"{body.username.strip().lower()}|{client}"
           if not _login_limiter.allow(key):
               raise HTTPException(status_code=429, detail="too many attempts")
           token = _get_auth_store().authenticate(body.username, body.password)
           if token is None:
               _login_limiter.record_failure(key)
               raise HTTPException(status_code=401, detail="invalid credentials")
           _login_limiter.record_success(key)
           return {"session_token": token}

       @app.post("/api/auth/logout")
       async def auth_logout(request: Request):
           tok = _session_token(request)
           if tok:
               _get_auth_store().revoke_session(tok)
           return {"status": "ok"}

   REQUIRED companion change (outside Agent 7 ownership): the strict
   Host check rejects Starlette TestClient's default ``testserver``
   host with 421.  ``tests/conftest.py`` (line ~90) and
   ``tests/test_api.py`` (line ~28) currently use ``TestClient(app)``;
   construct them with ``base_url="http://127.0.0.1"`` (or set
   ``EQUITY_INSIGHTS_ALLOWED_HOSTS`` to include the test host in tests
   only) or the whole existing API suite will see 421s.  Do NOT add
   ``testserver`` to the production default allow-list in
   ``http_guard``.

   Optional, not in the sketch above: call
   ``http_guard.restrict_permissions(db_module.get_db_path())``
   best-effort after ``init_db()`` (SQLite WAL sidecars ``-wal`` /
   ``-shm`` are not covered by that call), and use
   ``http_guard.validate_upload_size(len(data))`` returning 413 at
   any future multipart upload endpoint -- not on the current JSON
   import endpoints, which take ``csv_text`` instead of files.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional, Union

__all__ = [
    "DEFAULT_ITERATIONS",
    "MIN_ITERATIONS",
    "MIN_PASSWORD_LENGTH",
    "AuthStore",
    "LoginRateLimiter",
    "hash_password",
    "verify_password",
]

_ALGO = "pbkdf2_sha256"
DEFAULT_ITERATIONS = 600_000
MIN_ITERATIONS = 100_000
# Upper bound honoured by verify_password: a tampered stored string
# must not be able to turn verification into an unbounded PBKDF2 run.
_MAX_VERIFY_ITERATIONS = 10_000_000
_SALT_BYTES = 16
_DERIVED_KEY_BYTES = 32
MIN_PASSWORD_LENGTH = 10


def _coerce_now(value) -> datetime:
    """Coerce a clock return value to an aware UTC datetime.

    Accepts a ``datetime`` (naive treated as UTC), an int/float epoch
    in seconds, or an ISO-8601 string -- generous on purpose so tests
    can inject whichever fake clock is most convenient.
    """
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        dt = datetime.fromtimestamp(float(value), tz=timezone.utc)
    elif isinstance(value, str):
        text = value.strip()
        candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
        dt = datetime.fromisoformat(candidate)
    else:
        raise TypeError(f"unsupported clock value type: {type(value)!r}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _now_from_clock(clock) -> datetime:
    if clock is None:
        return datetime.now(timezone.utc)
    return _coerce_now(clock())


def hash_password(
    password: str,
    *,
    iterations: int = DEFAULT_ITERATIONS,
    salt: bytes | None = None,
) -> str:
    """Hash *password* as ``pbkdf2_sha256$<iterations>$<salt_b64>$<hash_b64>``.

    Raises ``ValueError`` for an empty password or for
    ``iterations < 100_000``.  ``salt`` is normally ``None`` (a fresh
    16-byte ``secrets`` salt is generated); an explicit salt is
    accepted mainly for deterministic tests.  This function enforces
    non-emptiness only -- the >= 10 character length policy is
    enforced in :meth:`AuthStore.create_user`.
    """
    if not isinstance(password, str):
        raise TypeError("password must be a string")
    if not password:
        raise ValueError("password must not be empty")
    if isinstance(iterations, bool) or not isinstance(iterations, int):
        raise ValueError("iterations must be an integer")
    if iterations < MIN_ITERATIONS:
        raise ValueError(f"iterations must be >= {MIN_ITERATIONS}")
    if salt is None:
        salt_bytes = secrets.token_bytes(_SALT_BYTES)
    else:
        if not isinstance(salt, (bytes, bytearray)):
            raise TypeError("salt must be bytes")
        salt_bytes = bytes(salt)
        if not salt_bytes:
            raise ValueError("salt must not be empty")
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt_bytes,
        iterations,
        dklen=_DERIVED_KEY_BYTES,
    )
    return "$".join(
        (
            _ALGO,
            str(iterations),
            base64.b64encode(salt_bytes).decode("ascii"),
            base64.b64encode(digest).decode("ascii"),
        )
    )


def verify_password(password: str, stored: str) -> bool:
    """Return True iff *password* matches the *stored* pbkdf2 string.

    Never raises for malformed/tampered stored values -- those simply
    return False.  Stored iteration counts below 100_000 (or absurdly
    large ones) are rejected rather than honoured.  The final
    comparison uses ``hmac.compare_digest``.
    """
    if not isinstance(password, str) or not password:
        return False
    if not isinstance(stored, str) or not stored.strip():
        return False
    parts = stored.strip().split("$")
    if len(parts) != 4:
        return False
    algo, iterations_text, salt_b64, hash_b64 = parts
    if algo != _ALGO:
        return False
    try:
        iterations = int(iterations_text)
    except (TypeError, ValueError):
        return False
    if iterations < MIN_ITERATIONS or iterations > _MAX_VERIFY_ITERATIONS:
        return False
    try:
        salt = base64.b64decode(salt_b64.encode("ascii"), validate=True)
        expected = base64.b64decode(hash_b64.encode("ascii"), validate=True)
    except Exception:
        return False
    if not salt or not expected:
        return False
    computed = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
        dklen=len(expected),
    )
    return hmac.compare_digest(computed, expected)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _norm_username(username) -> str:
    if username is None:
        return ""
    return str(username).strip()


class AuthStore:
    """SQLite-backed local users + sessions (single local operator).

    Parameters
    ----------
    db_path:
        SQLite file path (``str``/``Path``).  Parent directories are
        created.  ``":memory:"`` is supported via one pinned
        connection (useful only for throwaway tests).
    session_expiry_hours / session_ttl_hours:
        Session lifetime in hours (default 24).  ``session_ttl_hours``
        is an alias; if both are given ``session_ttl_hours`` wins.
        May be fractional (e.g. for tests).  0 means sessions are
        already expired at validation time; negative raises.
    clock:
        Optional callable returning a datetime / epoch float / ISO
        string "now" (see :func:`_coerce_now`).  Injectable so tests
        can advance time deterministically instead of sleeping.
    iterations:
        PBKDF2 iterations used when creating users (default 600_000,
        minimum 100_000).  Lowering it is only sensible in tests.
    """

    def __init__(
        self,
        db_path,
        *,
        session_expiry_hours: float = 24,
        session_ttl_hours: float | None = None,
        clock: Callable | None = None,
        iterations: int = DEFAULT_ITERATIONS,
    ) -> None:
        if isinstance(iterations, bool) or not isinstance(iterations, int):
            raise ValueError("iterations must be an integer")
        if iterations < MIN_ITERATIONS:
            raise ValueError(f"iterations must be >= {MIN_ITERATIONS}")
        ttl = session_expiry_hours if session_ttl_hours is None else session_ttl_hours
        if isinstance(ttl, bool) or not isinstance(ttl, (int, float)):
            raise ValueError("session expiry must be a number of hours")
        if ttl < 0:
            raise ValueError("session expiry must not be negative")
        self.db_path = str(db_path)
        self.session_expiry_hours = float(ttl)
        # Alias kept in sync for callers that use either name.
        self.session_ttl_hours = float(ttl)
        self.iterations = iterations
        self._clock = clock
        self._dummy_hash: Optional[str] = None
        self._memory_conn: Optional[sqlite3.Connection] = None
        if self.db_path == ":memory:":
            self._memory_conn = sqlite3.connect(":memory:")
            self._memory_conn.row_factory = sqlite3.Row
            self._init_schema(self._memory_conn)
        else:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
            conn = self._connect()
            try:
                self._init_schema(conn)
                conn.commit()
            finally:
                self._close(conn)

    # -- plumbing ---------------------------------------------------------

    def _now(self) -> datetime:
        return _now_from_clock(self._clock)

    def _connect(self) -> sqlite3.Connection:
        if self._memory_conn is not None:
            return self._memory_conn
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _close(self, conn: sqlite3.Connection) -> None:
        if self._memory_conn is None or conn is not self._memory_conn:
            conn.close()

    @staticmethod
    def _init_schema(conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS local_users (
                username TEXT PRIMARY KEY,
                pw_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS local_sessions (
                token_hash TEXT PRIMARY KEY,
                username TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_local_sessions_username "
            "ON local_sessions (username)"
        )

    def _dummy_hash_for_verify(self) -> str:
        """A real pbkdf2 string at this store's iteration count.

        Unknown-user authentication verifies against this so the
        missing-user path performs the same PBKDF2 work as the
        wrong-password path (timing-safe-*ish*: response times still
        leak DB/lookup differences, hence "ish").  Computed lazily
        once per store so constructing a store stays cheap.  The
        dummy password is random and never stored as a credential.
        """
        if self._dummy_hash is None:
            self._dummy_hash = hash_password(
                secrets.token_urlsafe(32),
                iterations=self.iterations,
                salt=b"\x00" * _SALT_BYTES,
            )
        return self._dummy_hash

    # -- users ------------------------------------------------------------

    def create_user(self, username: str, password: str) -> None:
        """Create a local user.  Password policy: length >= 10.

        Raises ``ValueError`` for an empty username, a password that
        is not a string of length >= 10, or a duplicate username.
        """
        name = _norm_username(username)
        if not name:
            raise ValueError("username must not be empty")
        if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
            raise ValueError(
                f"password must be at least {MIN_PASSWORD_LENGTH} characters"
            )
        pw_hash = hash_password(password, iterations=self.iterations)
        conn = self._connect()
        try:
            self._init_schema(conn)
            try:
                with conn:
                    conn.execute(
                        "INSERT INTO local_users (username, pw_hash, created_at) "
                        "VALUES (?, ?, ?)",
                        (name, pw_hash, self._now().isoformat()),
                    )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"username already exists: {name!r}") from exc
        finally:
            self._close(conn)

    def authenticate(self, username: str, password: str) -> Optional[str]:
        """Return a new raw session token, or None for bad credentials.

        Unknown users still run a full PBKDF2 verification against a
        dummy hash (see :meth:`_dummy_hash_for_verify`).  Only the
        SHA-256 of the returned token is stored.
        """
        name = _norm_username(username)
        conn = self._connect()
        try:
            self._init_schema(conn)
            conn.commit()
            row = None
            if name:
                row = conn.execute(
                    "SELECT pw_hash FROM local_users WHERE username = ?",
                    (name,),
                ).fetchone()
            stored = row["pw_hash"] if row is not None else self._dummy_hash_for_verify()
            if not verify_password(password if isinstance(password, str) else "", stored):
                return None
            if row is None:
                # Dummy verify passed only if the caller somehow knew
                # the random dummy password -- never create a session
                # for a non-existent user.
                return None
            token = secrets.token_urlsafe(32)
            now = self._now()
            expires = now + timedelta(hours=self.session_expiry_hours)
            with conn:
                conn.execute(
                    "INSERT INTO local_sessions "
                    "(token_hash, username, created_at, expires_at) "
                    "VALUES (?, ?, ?, ?)",
                    (_token_hash(token), name, now.isoformat(), expires.isoformat()),
                )
            return token
        finally:
            self._close(conn)

    # -- sessions ---------------------------------------------------------

    def validate_session(self, token: str) -> Optional[str]:
        """Return the username for a live session token, else None.

        A session is valid only while ``now < expires_at``; expired
        rows are deleted opportunistically on lookup.
        """
        if not isinstance(token, str) or not token:
            return None
        digest = _token_hash(token)
        conn = self._connect()
        try:
            self._init_schema(conn)
            conn.commit()
            row = conn.execute(
                "SELECT username, expires_at FROM local_sessions "
                "WHERE token_hash = ?",
                (digest,),
            ).fetchone()
            if row is None:
                return None
            try:
                expires = _coerce_now(row["expires_at"])
            except Exception:
                expires = None
            if expires is None or not (self._now() < expires):
                with conn:
                    conn.execute(
                        "DELETE FROM local_sessions WHERE token_hash = ?",
                        (digest,),
                    )
                return None
            return str(row["username"])
        finally:
            self._close(conn)

    def revoke_session(self, token: str) -> None:
        """Delete one session by raw token (its hash is looked up)."""
        if not isinstance(token, str) or not token:
            return
        conn = self._connect()
        try:
            self._init_schema(conn)
            with conn:
                conn.execute(
                    "DELETE FROM local_sessions WHERE token_hash = ?",
                    (_token_hash(token),),
                )
        finally:
            self._close(conn)

    def revoke_all(self, username: str) -> None:
        """Delete every session for *username* (no error if none)."""
        name = _norm_username(username)
        if not name:
            return
        conn = self._connect()
        try:
            self._init_schema(conn)
            with conn:
                conn.execute(
                    "DELETE FROM local_sessions WHERE username = ?",
                    (name,),
                )
        finally:
            self._close(conn)

    def close(self) -> None:
        """Close the pinned ``:memory:`` connection, if any."""
        if self._memory_conn is not None:
            self._memory_conn.close()
            self._memory_conn = None


class LoginRateLimiter:
    """In-process sliding-window login failure limiter.

    ``allow(key)`` is False once *max_attempts* failures for the key
    are inside the last *window_seconds*.  ``record_success`` clears
    the key immediately.  *clock* is injectable (defaults to
    ``time.time``) and may return epoch seconds or a datetime -- tests
    drive it with a fake instead of sleeping.  This is per-process
    memory only (a restart clears it), which matches the single
    local-process deployment; it is a speed bump, not a lockout
    oracle.
    """

    def __init__(
        self,
        max_attempts: int = 5,
        window_seconds: float = 300,
        clock: Callable | None = None,
    ) -> None:
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int):
            raise ValueError("max_attempts must be an integer")
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if isinstance(window_seconds, bool) or not isinstance(window_seconds, (int, float)):
            raise ValueError("window_seconds must be a number")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")
        self.max_attempts = max_attempts
        self.window_seconds = float(window_seconds)
        self._clock = clock
        self._failures: dict[object, list[float]] = {}
        self._lock = threading.Lock()

    def _now_epoch(self) -> float:
        if self._clock is None:
            return time.time()
        value = self._clock()
        if isinstance(value, datetime):
            return _coerce_now(value).timestamp()
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        # Last resort: let _coerce_now parse strings etc.
        return _coerce_now(value).timestamp()

    @staticmethod
    def _key(key) -> object:
        try:
            hash(key)
        except Exception:
            return str(key)
        return key

    def _prune_locked(self, key, now: float) -> list[float]:
        cutoff = now - self.window_seconds
        kept = [t for t in self._failures.get(key, []) if t > cutoff]
        if kept:
            self._failures[key] = kept
        else:
            self._failures.pop(key, None)
        return kept

    def allow(self, key) -> bool:
        """True if another attempt may be made for *key* right now."""
        k = self._key(key)
        with self._lock:
            kept = self._prune_locked(k, self._now_epoch())
            return len(kept) < self.max_attempts

    def record_failure(self, key) -> None:
        """Record one failed attempt for *key* at the current time."""
        k = self._key(key)
        with self._lock:
            now = self._now_epoch()
            kept = self._prune_locked(k, now)
            kept.append(now)
            self._failures[k] = kept

    def record_success(self, key) -> None:
        """Clear all recorded failures for *key*."""
        k = self._key(key)
        with self._lock:
            self._failures.pop(k, None)


# Backwards-friendly type alias for annotations in callers.
ClockFn = Union[Callable[[], datetime], Callable[[], float]]
