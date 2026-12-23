"""Redaction helpers for safe logging / audit details (v0.2).

Equity Insights must never log raw request payloads.  Anything written to an
audit log or server log should pass through these helpers first:
structured values via :func:`redact_mapping`, free text via
:func:`redact_text`.  Redaction here is a *logging* safeguard; it is not
encryption and the original values still exist in the working request.
"""

from __future__ import annotations

import copy
import re
from typing import Any

__all__ = [
    "DEFAULT_SENSITIVE_KEYS",
    "redact_mapping",
    "redact_text",
]

DEFAULT_SENSITIVE_KEYS = (
    "password",
    "token",
    "secret",
    "api_key",
    "national_id",
    "id_number",
    "email",
    "phone",
)

REDACTED = "***"

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_LONG_DIGITS_RE = re.compile(r"\d{9,}")


def redact_text(text: Any) -> str:
    """Mask email addresses and long digit runs (>= 9 digits) in *text*.

    Emails are replaced with ``***`` first, then any remaining run of
    nine or more consecutive digits (national IDs, phone numbers, card
    fragments) is replaced with ``***``.  This is a best-effort mask for
    logs, not a parser: digit runs separated by spaces/hyphens are not
    matched, so never log raw personal data and rely on this alone.
    """
    if text is None:
        return ""
    result = text if isinstance(text, str) else str(text)
    result = _EMAIL_RE.sub(REDACTED, result)
    result = _LONG_DIGITS_RE.sub(REDACTED, result)
    return result


def _is_sensitive_key(key: Any, sensitive_lower: tuple[str, ...]) -> bool:
    # Normalise camelCase and separators, then require a delimited match
    # (exact key, or sensitive phrase as a whole "_" component) so that
    # ``password_hash``, ``user_email`` and ``api_key_id`` are redacted
    # while a container key such as ``tokens`` (a list of token dicts) is
    # recursed into instead of being blanked wholesale.
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(key))
    normalised = re.sub(r"[^a-z0-9]+", "_", spaced.lower()).strip("_")
    padded = f"_{normalised}_"
    return any(f"_{sensitive}_" in padded for sensitive in sensitive_lower)


def redact_mapping(obj: Any, sensitive_keys=DEFAULT_SENSITIVE_KEYS) -> Any:
    """Return a deep-copied, redacted copy of *obj*.

    Dict values whose key matches a sensitive key (case-insensitive;
    delimited-component match, so ``password_hash``/``user_email``
    match but a ``tokens`` container is recursed into) are replaced
    with ``"***"`` and are not recursed into.  Nested dicts/lists/tuples
    under non-sensitive keys are recursed into; string leaves also pass
    through :func:`redact_text` so embedded emails / long digit runs do
    not leak through an innocuous-looking key.  The input is never
    mutated.
    """
    sensitive_lower = tuple(str(k).lower() for k in (sensitive_keys or ()))

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            out = {}
            for key, value in node.items():
                if _is_sensitive_key(key, sensitive_lower):
                    out[key] = REDACTED
                else:
                    out[key] = walk(value)
            return out
        if isinstance(node, list):
            return [walk(item) for item in node]
        if isinstance(node, tuple):
            return tuple(walk(item) for item in node)
        if isinstance(node, str):
            return redact_text(node)
        # Immutable scalars pass through; anything else is deep-copied so
        # callers cannot mutate the original via the returned structure.
        return copy.deepcopy(node)

    return walk(obj)
