"""Shared pytest fixtures for EquityLens QA tests.

Project root is inserted into ``sys.path`` and ``EQUITYLENS_DB`` is set at
the top of conftest *before* any ``equitylens.app.*`` module is imported,
so the app never touches the real ``data/equitylens.db`` during tests.
The ``client`` fixture additionally reloads the app module defensively
after pointing ``EQUITYLENS_DB`` at a per-test temporary database.
"""

from __future__ import annotations

import importlib
import os
import sys
import tempfile
from pathlib import Path

# --- sys.path + env must happen before importing app modules ---------------
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Default test DB (the ``client`` fixture overrides this per-test).
_DEFAULT_TEST_DIR = Path(tempfile.mkdtemp(prefix="equitylens-qa-"))
os.environ.setdefault("EQUITYLENS_DB", str(_DEFAULT_TEST_DIR / "equitylens-test.db"))

import pytest  # noqa: E402


def _load_app():
    """Import (or reload) the FastAPI app module, defensively."""
    module = importlib.import_module("equitylens.app.main")
    # Reload so a changed EQUITYLENS_DB / DB_PATH binding is picked up even
    # if another test module already imported the app.
    try:
        module = importlib.reload(module)
    except Exception:
        pass
    # Also reload the db helper if present so it re-reads the env var;
    # db.get_db_path() reads env on every call, so this is belt-and-braces.
    try:
        db = importlib.import_module("equitylens.app.db")
        importlib.reload(db)
    except Exception:
        pass
    return module


@pytest.fixture()
def app_module():
    """The ``equitylens.app.main`` module (skips if teammates have not landed it)."""
    pytest.importorskip(
        "equitylens.app.main", reason="equitylens.app.main not yet available"
    )
    return _load_app()


@pytest.fixture()
def client(app_module, tmp_path, monkeypatch):
    """FastAPI TestClient backed by a fresh temporary SQLite DB."""
    TestClient = pytest.importorskip(
        "fastapi.testclient", reason="fastapi.testclient not available"
    ).TestClient
    db_path = tmp_path / "equitylens-test.db"
    monkeypatch.setenv("EQUITYLENS_DB", str(db_path))
    # Reload defensively after the env change.
    try:
        app_module = _load_app()
    except Exception:
        pass
    # Initialise schema if the app exposes it (best effort; routes may
    # also initialise lazily on first use).
    for _name in ("init_db", "_init_db", "startup"):
        _fn = getattr(app_module, "init_db", None) or getattr(
            getattr(app_module, "app", None), "_init_db", None
        )
        if callable(_fn):
            try:
                _fn()
            except Exception:
                pass
            break
    try:
        from equitylens.app import db as _db

        if callable(getattr(_db, "init_db", None)):
            _db.init_db()
    except Exception:
        pass
    with TestClient(app_module.app, base_url="http://127.0.0.1") as test_client:
        yield test_client


@pytest.fixture()
def db_path(tmp_path, monkeypatch):
    """Path to a fresh temp DB with EQUITYLENS_DB pointing at it."""
    path = tmp_path / "equitylens-test.db"
    monkeypatch.setenv("EQUITYLENS_DB", str(path))
    return path
