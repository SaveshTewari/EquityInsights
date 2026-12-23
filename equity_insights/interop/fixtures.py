"""Static JSON fixtures for the v1.1 interoperability contracts.

``snapshot.json``, ``movements.json`` and ``scenario.json`` in the
``fixtures/`` directory next to this module are static files, generated
once from the synthetic hospitality demo numbers in
``equity_insights.synthetic`` (provenance ``source: "synthetic-fixture"``,
``generated_at: "2026-12-14"``). They are fictional aggregate data —
no real employees — and are not regenerated at import or load time.
"""

from __future__ import annotations

import json
from pathlib import Path

__all__ = ["FIXTURES_DIR", "AVAILABLE_FIXTURES", "load_fixture"]

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

AVAILABLE_FIXTURES = ("snapshot", "movements", "scenario")


def load_fixture(name: str) -> dict:
    """Load a fixture by stem (``"snapshot"``) or filename (``"snapshot.json"``).

    Names must be a bare fixture name: path separators and ``..`` are
    rejected with ``ValueError``. A missing fixture raises
    ``FileNotFoundError`` listing the available fixtures. Each call
    re-reads the file, so callers may mutate the returned dict freely.
    """
    if not isinstance(name, str) or not name.strip():
        raise ValueError("fixture name must be a non-empty string")
    raw = name.strip()
    if "/" in raw or "\\" in raw or raw in (".", "..") or ".." in Path(raw).parts:
        raise ValueError(f"fixture name must not contain a path: {name!r}")
    stem = raw[:-5] if raw.casefold().endswith(".json") else raw
    if not stem or stem.strip(".") == "":
        raise ValueError(f"fixture name must not contain a path: {name!r}")
    path = FIXTURES_DIR / f"{stem}.json"
    if not path.is_file():
        raise FileNotFoundError(
            f"unknown interop fixture {name!r}; available: {list(AVAILABLE_FIXTURES)}"
        )
    with path.open(encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"fixture {name!r} must contain a JSON object")
    return data
