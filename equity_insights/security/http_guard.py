"""HTTP guard helpers for the local Equity Insights app (v0.3.0, Agent 7).

OFF / not wired in by Agent 7: nothing here is applied to
``equity_insights/app/main.py``, templates or ``db.py`` (those belong to
other agents).  The primary applies the integration patch documented
below; import directly as ``equity_insights.security.http_guard``
(``equity_insights/security/__init__.py`` is outside Agent 7's ownership
and is deliberately not modified).

CSP decision -- evidence, not a guess
=====================================================================
Inspected ``equity_insights/app/templates/index.html`` before choosing
``SECURITY_HEADERS``:

* Scripts: exactly one ``<script>`` tag (line 329),
  ``<script src="/static/app.js"></script>`` -- an external,
  same-origin file.  There is NO inline ``<script>`` block and NO
  inline event-handler attribute (``onclick=`` etc.: none found).
  ``app.js`` contains no ``eval`` / ``new Function`` (grep: no
  matches).  Therefore ``script-src 'self'`` (NO ``'unsafe-inline'``,
  NO ``'unsafe-eval'``) keeps the UI working.
* Styles: external ``/static/app.css`` (line 7), no ``<style>``
  element, BUT one inline style *attribute* at line 257:
  ``style="display:inline;width:auto"`` on the succession checkbox.
  Style attributes are governed by ``style-src`` and would be
  blocked without ``'unsafe-inline'`` there.
* Assets: system fonts only (``app.css`` line 1 comment), canvas
  charts drawn by ``app.js`` (no external images; ``data:`` is kept
  for safety), ``fetch()`` calls from ``app.js`` are same-origin
  (``connect-src`` falls back to ``default-src 'self'``).

Chosen CSP (keeps the UI working; only ONE deliberate weakening)::

    default-src 'self'; style-src 'self' 'unsafe-inline';
    script-src 'self'; img-src 'self' data:; object-src 'none';
    base-uri 'self'

TRADE-OFF, stated plainly: ``style-src 'unsafe-inline'`` permits
injected ``<style>``/``style=`` content.  That is a much smaller
hole than ``script-src 'unsafe-inline'`` (style injection cannot
run code in modern browsers, though it can aid UI redress), and it
is required by the one inline style attribute above.  The clean fix
belongs to whoever owns the template: move that attribute to a
class in ``app.css`` and then drop ``'unsafe-inline'`` from
``style-src``.  ``script-src`` must NOT gain ``'unsafe-inline'``
unless a template inline script is deliberately added -- and if one
ever is, that CSP change is a security decision to document, not a
silent edit.  Note ``app.js`` makes heavy use of ``innerHTML`` with
its own ``esc()`` helper: under this CSP, inline event handlers an
attacker might smuggle through ``innerHTML`` are blocked, which is
defence in depth -- not a substitute for escaping in ``app.js``.

CSRF / no-Origin semantics (chosen, documented)
=====================================================================
:func:`csrf_allows` treats safe methods (GET/HEAD/OPTIONS) as always
allowed.  For state-changing methods:

* An ``Origin`` (or fallback ``Referer``) whose host equals the
  request ``Host`` host, or is in the allowed localhost set, passes.
  Anything else -- including a serialised ``null`` origin -- fails.
* If NEITHER ``Origin`` nor ``Referer`` is present, the request
  PASSES.  Rationale: browsers always send ``Origin`` on cross-site
  (and same-site state-changing) POSTs, so a browser CSRF cannot
  present itself as origin-less; origin-less requests are
  non-browser local clients (curl, scripts, tests) against an app
  that binds to loopback only.  This is the documented localhost
  contract, NOT a general CSRF token scheme: if this app is ever
  exposed beyond loopback, bearer-token auth on every state-changing
  call (or real CSRF tokens) becomes mandatory and this branch must
  be revisited.  ``tests/test_auth_v3.py`` asserts this choice.

The Host check is a separate layer (DNS-rebinding defence):
:func:`is_allowed_host` only knows the allow-list, while
:func:`csrf_allows` following the literal rule "origin host ==
request host OR origin host is an allowed localhost" relies on the
middleware applying the Host check first.  The integration snippet
below does exactly that, in that order.

Integration patch for the primary (apply to ``equity_insights/app/main.py``;
Agent 7 does not modify that file)
=====================================================================
See the full ready-to-paste snippet in ``equity_insights/security/auth.py``'s
docstring.  In short, inside ``create_app()``::

    @app.middleware("http")
    async def security_middleware(request: Request, call_next):
        host = request.headers.get("host")
        if not is_allowed_host(host, _allowed_hosts()):
            return apply_security_headers(JSONResponse(
                {"detail": "host not allowed"}, status_code=421))
        if request.method.upper() not in ("GET", "HEAD", "OPTIONS"):
            if not csrf_allows(request.method,
                               request.headers.get("origin"), host,
                               referer=request.headers.get("referer"),
                               allowed_hosts=_allowed_hosts()):
                return apply_security_headers(JSONResponse(
                    {"detail": "cross-origin request rejected"}, status_code=403))
        # ... optional EQUITY_INSIGHTS_REQUIRE_AUTH gate (see auth.py) ...
        return apply_security_headers(await call_next(request))

REQUIRED companion change: Starlette's ``TestClient(app)`` defaults
to host ``testserver``, which the Host check rejects with 421.
Update ``tests/conftest.py`` / ``tests/test_api.py`` to
``TestClient(app, base_url="http://127.0.0.1")`` (or set
``EQUITY_INSIGHTS_ALLOWED_HOSTS`` in tests only) when integrating -- do
not add ``testserver`` to the production defaults below.
"""

from __future__ import annotations

import math
import operator
from pathlib import Path
from typing import Any, Iterable, Optional
from urllib.parse import urlparse

__all__ = [
    "DEFAULT_ALLOWED_HOSTS",
    "MAX_UPLOAD_BYTES",
    "SECURITY_HEADERS",
    "apply_security_headers",
    "csrf_allows",
    "is_allowed_host",
    "is_allowed_origin",
    "restrict_permissions",
    "validate_upload_size",
]

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; img-src 'self' data:; object-src 'none'; "
        "base-uri 'self'"
    ),
}

DEFAULT_ALLOWED_HOSTS = ("127.0.0.1", "localhost", "[::1]")

MAX_UPLOAD_BYTES = 5 * 1024 * 1024

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _normalize_host(value: Any) -> Optional[str]:
    """Normalise a Host-ish value to a bare lowercase hostname or None.

    Strips whitespace, any port, IPv6 brackets and a trailing root
    dot; lower-cases.  ``"LOCALHOST:8000"`` -> ``"localhost"``,
    ``"[::1]:8000"`` -> ``"::1"``, ``"::1"`` -> ``"::1"`` (multiple
    colons with no brackets are treated as a bare IPv6 literal, never
    split as host:port).  None/empty/non-string-ish -> None.
    """
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    # Drop any scheme / userinfo if a full URL slipped in.
    if "://" in text:
        text = text.split("://", 1)[1]
    if "@" in text:
        text = text.rsplit("@", 1)[1]
    # Cut any path/query/fragment a URL-ish value may carry.
    for sep in ("/", "?", "#"):
        idx = text.find(sep)
        if idx != -1:
            text = text[:idx]
    if not text:
        return None
    if text.startswith("["):
        end = text.find("]")
        if end == -1:
            return None
        host = text[1:end]
    elif text.count(":") == 1:
        host = text.split(":", 1)[0]
    else:
        host = text
    host = host.strip().rstrip(".")
    return host or None


def _normalized_allowed(allowed: Iterable[Any] | None) -> set[str]:
    if allowed is None:
        return set()
    if isinstance(allowed, (str, bytes)):
        # A single host string was passed instead of an iterable of
        # hosts; treat it as one entry, not as a bag of characters.
        allowed = (allowed,)
    out: set[str] = set()
    for entry in allowed:
        norm = _normalize_host(entry)
        if norm:
            out.add(norm)
    return out


def is_allowed_host(
    host: str | None,
    allowed: Iterable[str] = DEFAULT_ALLOWED_HOSTS,
    *,
    allowed_hosts: Iterable[str] | None = None,
) -> bool:
    """True iff *host* (port ignored, case-insensitive) is allow-listed.

    ``None``/empty hosts are False -- a missing Host is not silently
    trusted here; callers that must tolerate a missing header (the
    test client always sends one) decide that explicitly.
    ``allowed_hosts`` is accepted as an alias for ``allowed`` (when
    given it wins) because the origin helper uses that name.
    """
    norm = _normalize_host(host)
    if norm is None:
        return False
    return norm in _normalized_allowed(
        allowed if allowed_hosts is None else allowed_hosts
    )


def _origin_host(value: Any) -> Optional[str]:
    """Extract the normalised host from an Origin/Referer value."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() == "null":
        return None
    if "://" in text:
        try:
            hostname = urlparse(text).hostname
        except ValueError:
            return None
        return _normalize_host(hostname) if hostname else None
    return _normalize_host(text)


def is_allowed_origin(
    origin: str | None,
    allowed_hosts: Iterable[str] = DEFAULT_ALLOWED_HOSTS,
) -> bool:
    """True iff *origin*'s host is in *allowed_hosts*.

    Missing/empty/unparseable origins (including the serialised
    ``"null"`` origin) are False: this helper answers "is this
    presented origin allowed?", and a caller that accepts absent
    origins must do so itself -- :func:`csrf_allows` is that caller
    (safe methods, and the documented no-Origin local-client rule).
    A bare ``"localhost:8000"`` and a full ``"http://localhost:8000"``
    are both accepted; the port is ignored.
    """
    host = _origin_host(origin)
    if host is None:
        return False
    return host in _normalized_allowed(allowed_hosts)


def csrf_allows(
    method: str | None,
    origin: str | None,
    host: str | None,
    *,
    referer: str | None = None,
    allowed_hosts: Iterable[str] = DEFAULT_ALLOWED_HOSTS,
) -> bool:
    """True iff a request with this method/Origin/Host passes CSRF checks.

    Rules (see module docstring for the full rationale):

    * GET/HEAD/OPTIONS: always True.
    * Origin present (else Referer, else neither): its host must
      equal the request host's host (ports ignored, ``localhost``
      vs ``127.0.0.1`` are NOT conflated by equality -- they both
      pass via the next clause) or be in *allowed_hosts*.
    * Neither Origin nor Referer present: True -- documented
      localhost contract for non-browser local clients.  Browsers
      cannot be tricked into an origin-less cross-origin POST.
    * An Origin/Referer that is present but unparseable (e.g.
      ``"null"``): False.
    * Missing/empty method: False.
    """
    if method is None:
        return False
    verb = str(method).strip().upper()
    if not verb:
        return False
    if verb in _SAFE_METHODS:
        return True

    presented = origin if (origin is not None and str(origin).strip()) else referer
    if presented is None or not str(presented).strip():
        # No Origin and no Referer: non-browser local client (see
        # module docstring).  Documented -- and asserted in tests.
        return True

    origin_host = _origin_host(presented)
    if origin_host is None:
        return False
    request_host = _normalize_host(host)
    if request_host is not None and origin_host == request_host:
        return True
    return origin_host in _normalized_allowed(allowed_hosts)


def apply_security_headers(response):
    """Set every ``SECURITY_HEADERS`` entry on *response* and return it.

    Works on a Starlette ``Response`` (mutates ``response.headers``),
    on any object exposing a mutable ``headers`` mapping, and on a
    plain dict acting as the headers mapping itself.  Existing
    values for these header names are overwritten -- the security
    policy must not be silently weakened by a handler.
    """
    headers = getattr(response, "headers", response)
    for name, value in SECURITY_HEADERS.items():
        try:
            headers[name] = value
        except Exception:
            # A read-only/frozen headers object must not turn a
            # successful response into a 500; other headers in the
            # dict are still best-effort.  (Starlette MutableHeaders
            # and plain dicts both take the assignment path.)
            continue
    return response


def validate_upload_size(
    n: Any,
    *,
    max_bytes: int = MAX_UPLOAD_BYTES,
) -> None:
    """Raise ``ValueError`` if byte count *n* exceeds the upload limit.

    Exactly ``MAX_UPLOAD_BYTES`` (5 MiB) is allowed; over the limit
    or a negative count raises ``ValueError``.  Integer byte counts
    (a real ``len(...)``) are the expected input; other real numbers
    are compared as-is, while bools/strings/etc. raise ``TypeError``
    -- callers must parse headers themselves, not pass raw strings.
    """
    if isinstance(n, bool):
        raise TypeError("upload size must be a byte count")
    if isinstance(n, (int, float)):
        size = n
    else:
        try:
            size = operator.index(n)
        except TypeError as exc:
            raise TypeError("upload size must be a byte count") from exc
    if isinstance(size, float) and not math.isfinite(size):
        raise ValueError("upload size must be finite")
    if size < 0:
        raise ValueError("upload size must not be negative")
    if size > max_bytes:
        raise ValueError(
            f"upload too large: {size} bytes exceeds limit of {max_bytes} bytes"
        )
    return None


def restrict_permissions(path) -> bool:
    """Best-effort ``chmod 0o600`` on *path*; True on success, else False.

    Never raises: missing files, permission errors and unsupported
    platforms all return False so callers can use this opportunistically
    (e.g. on a freshly-created local DB/backup) without a failure here
    breaking the request.  On POSIX a successful call leaves the file
    owner-read/write only.
    """
    try:
        Path(path).chmod(0o600)
    except Exception:
        return False
    return True
