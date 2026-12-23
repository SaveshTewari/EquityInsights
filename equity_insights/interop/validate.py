"""File-level validation helpers for interop contract payloads."""

from __future__ import annotations

import json
from pathlib import Path

from equity_insights.interop.contracts import validate_contract
from equity_insights.interop.fixtures import AVAILABLE_FIXTURES, FIXTURES_DIR

__all__ = ["validate_file", "validate_all_fixtures"]


def validate_file(path) -> list[str]:
    """Validate one JSON file against the v1.1 contract rules.

    Returns a list of error strings ([] = valid). Missing/unreadable
    files and malformed JSON are reported as error strings rather than
    raising, so callers can surface them uniformly with contract errors.
    """
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return [f"file not found: {p}"]
    except OSError as exc:
        return [f"could not read file {p}: {exc}"]
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        return [f"invalid JSON in {p}: {exc}"]
    return validate_contract(obj)


def validate_all_fixtures() -> dict[str, list[str]]:
    """Validate every bundled fixture; keys are fixture stems.

    Returns ``{stem: [errors...]}`` for ``snapshot``, ``movements``
    and ``scenario`` ([] = valid).
    """
    return {
        stem: validate_file(FIXTURES_DIR / f"{stem}.json")
        for stem in AVAILABLE_FIXTURES
    }
