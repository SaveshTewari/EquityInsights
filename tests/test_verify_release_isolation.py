"""Regression tests for database isolation in scripts/verify_release.sh (HARNESS-03)."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "verify_release.sh"
DEFAULT_DB = ROOT / "data" / "equity_insights.db"


def _file_sig(path: Path) -> tuple[bool, int | None, int | None, str | None]:
    if not path.exists():
        return (False, None, None, None)
    st = path.stat()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return (True, st.st_size, st.st_mtime_ns, digest)


def _db_bundle_sigs(db_path: Path) -> dict[str, tuple[bool, int | None, int | None, str | None]]:
    return {
        name: _file_sig(Path(f"{db_path}{suffix}"))
        for name, suffix in (("db", ""), ("wal", "-wal"), ("shm", "-shm"), ("journal", "-journal"))
    }


def test_verify_release_overrides_caller_db_and_cleans_up(tmp_path: Path) -> None:
    sentinel = tmp_path / "caller_sentinel.db"
    conn = sqlite3.connect(str(sentinel))
    conn.execute("CREATE TABLE sentinel (id INTEGER PRIMARY KEY, val TEXT)")
    conn.execute("INSERT INTO sentinel (val) VALUES ('untouched')")
    conn.commit()
    conn.close()

    iso_tmp = tmp_path / "iso_tmp"
    iso_tmp.mkdir()

    sentinel_before = _db_bundle_sigs(sentinel)
    default_before = _db_bundle_sigs(DEFAULT_DB)

    env = os.environ.copy()
    env.update(
        {
            "EQUITY_INSIGHTS_DB": str(sentinel),
            "EQUITY_INSIGHTS_PYTHON": sys.executable,
            "SKIP_TESTS": "1",
            "TMPDIR": str(iso_tmp),
        }
    )
    proc = subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"verify_release.sh failed:\n{proc.stdout}\n{proc.stderr}"
    assert "overriding caller EQUITY_INSIGHTS_DB" in proc.stdout
    assert "isolated DB verified" in proc.stdout
    assert _db_bundle_sigs(sentinel) == sentinel_before
    assert _db_bundle_sigs(DEFAULT_DB) == default_before
    assert list(iso_tmp.iterdir()) == [], f"leftover temp artifacts: {list(iso_tmp.iterdir())}"


def test_verify_release_cleans_up_on_failure(tmp_path: Path) -> None:
    iso_tmp = tmp_path / "iso_tmp_fail"
    iso_tmp.mkdir()

    default_before = _db_bundle_sigs(DEFAULT_DB)

    env = os.environ.copy()
    env.pop("EQUITY_INSIGHTS_DB", None)
    env.update(
        {
            "EQUITY_INSIGHTS_PYTHON": "/nonexistent/python-binary-for-isolation-test",
            "SKIP_TESTS": "1",
            "TMPDIR": str(iso_tmp),
        }
    )
    proc = subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert _db_bundle_sigs(DEFAULT_DB) == default_before
    assert list(iso_tmp.iterdir()) == [], f"leftover temp artifacts: {list(iso_tmp.iterdir())}"


def test_verify_release_isolates_when_env_unset(tmp_path: Path) -> None:
    iso_tmp = tmp_path / "iso_tmp_unset"
    iso_tmp.mkdir()

    default_before = _db_bundle_sigs(DEFAULT_DB)

    env = os.environ.copy()
    env.pop("EQUITY_INSIGHTS_DB", None)
    env.update(
        {
            "EQUITY_INSIGHTS_PYTHON": sys.executable,
            "SKIP_TESTS": "1",
            "TMPDIR": str(iso_tmp),
        }
    )
    proc = subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"verify_release.sh failed:\n{proc.stdout}\n{proc.stderr}"
    assert "isolated DB verified" in proc.stdout
    assert _db_bundle_sigs(DEFAULT_DB) == default_before
    assert list(iso_tmp.iterdir()) == [], f"leftover temp artifacts: {list(iso_tmp.iterdir())}"
