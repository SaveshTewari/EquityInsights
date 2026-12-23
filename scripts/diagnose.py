#!/usr/bin/env python3
"""Equity Insights environment diagnostics — stdlib-only, never raises.

Prints (or, with ``--json``, emits as JSON) a snapshot of the local
environment: Python version, platform, key package versions, the
Equity Insights version, database path/schema/integrity (read-only), installed
regulatory packages, filesystem/memory headroom, and git HEAD.

Usage:
    .venv/bin/python scripts/diagnose.py
    .venv/bin/python scripts/diagnose.py --json

Design notes:
* Standard library only at import time; third-party / equity_insights imports
  are attempted lazily via importlib and every failure is reported as
  data (``error`` field), never raised.
* Exit code is 0 always, unless something catastrophic happens before
  diagnostics can be collected at all (then a minimal JSON/text stub is
  emitted and the exit code is still 0 if at all possible).
* No secrets are read or printed. The database path is printed as an
  absolute path: this is the operator's own machine, and the location
  matters when filing a bug report. Environment variables other than
  ``EQUITY_INSIGHTS_DB`` are not printed.
* The database is opened read-only (SQLite URI ``mode=ro``); a missing
  database is reported, never created.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Per pyproject.toml: requires-python = ">=3.11".
MIN_PYTHON = (3, 11)
# Documented policy range (see REPRODUCIBILITY.md); not enforced here.
POLICY_PYTHON = ((3, 11), (3, 13))

KEY_PACKAGES = (
    ("fastapi", "fastapi"),
    ("numpy", "numpy"),
    ("scipy", "scipy"),
    ("pydantic", "pydantic"),
    ("uvicorn", "uvicorn"),
    ("jinja2", "Jinja2"),
)


def _safe(fn, default=None):
    """Run *fn*, returning *default* on any exception (never raises)."""
    try:
        return fn()
    except Exception:  # noqa: BLE001 - diagnostics must never raise
        return default


def _python_info() -> dict:
    version = sys.version_info[:3]
    supported = version >= MIN_PYTHON
    within_policy = POLICY_PYTHON[0] <= version[:2] <= POLICY_PYTHON[1]
    return {
        "version": platform.python_version(),
        "implementation": platform.python_implementation(),
        "executable": sys.executable,
        "supported": supported,
        "minimum_supported": ".".join(str(p) for p in MIN_PYTHON),
        "within_policy_range": within_policy,
        "policy_range": "3.11-3.13",
    }


def _platform_info() -> dict:
    return {
        "platform": platform.platform(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python_compiler": platform.python_compiler(),
    }


def _package_info() -> dict:
    """Importable? + version for each key package (lazy, never raises)."""
    out: dict = {}
    for import_name, dist_name in KEY_PACKAGES:
        entry: dict = {"importable": False, "version": None, "error": None}
        try:
            module = importlib.import_module(import_name)
            entry["importable"] = True
            entry["version"] = getattr(module, "__version__", None)
        except Exception as exc:  # noqa: BLE001
            entry["error"] = f"{type(exc).__name__}: {exc}"
        if entry["version"] is None:
            entry["version"] = _safe(
                lambda d=dist_name: importlib.metadata.version(d)
            )
        out[dist_name] = entry
    return out


def _equity_insights_version() -> dict:
    entry = {"version": None, "importable": False, "error": None}
    # Running as scripts/diagnose.py puts scripts/ first on sys.path, not the
    # project root; add it so the local package is importable uninstalled.
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    try:
        module = importlib.import_module("equity_insights")
        entry["importable"] = True
        entry["version"] = getattr(module, "__version__", None)
    except Exception as exc:  # noqa: BLE001
        entry["error"] = f"{type(exc).__name__}: {exc}"
    if entry["version"] is None:
        entry["version"] = _safe(lambda: importlib.metadata.version("equity-insights"))
    return entry


def _db_path() -> Path:
    env_path = os.environ.get("EQUITY_INSIGHTS_DB")
    if env_path:
        return Path(env_path)
    return PROJECT_ROOT / "data" / "equity_insights.db"


def _database_info() -> dict:
    path = _db_path()
    info: dict = {
        "path": str(path),
        "exists": path.is_file(),
        "schema_version": None,
        "integrity": None,
        "error": None,
    }
    if not info["exists"]:
        info["integrity"] = "not_checked_missing"
        return info
    conn = None
    try:
        # Read-only URI: never create the file, never write WAL/schema.
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        row = conn.execute("PRAGMA user_version").fetchone()
        if row is not None:
            info["schema_version"] = row[0]
        rows = conn.execute("PRAGMA integrity_check").fetchall()
        values = [str(r[0]) for r in rows if r and r[0] is not None]
        info["integrity"] = values[0] if values and len(values) == 1 else values
    except Exception as exc:  # noqa: BLE001
        info["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if conn is not None:
            _safe(conn.close)
    return info


def _regulatory_info() -> dict:
    base = PROJECT_ROOT / "regulatory_packages"
    info: dict = {"directory": str(base), "packages": [], "active_package_id": None}
    if not base.is_dir():
        info["error"] = "regulatory_packages directory not found"
        return info
    active_file = base / "active.json"
    if active_file.is_file():
        data = _safe(lambda: json.loads(active_file.read_text(encoding="utf-8")), {})
        if isinstance(data, dict):
            info["active_package_id"] = data.get("active_package_id")
    for path in sorted(base.glob("*.json")):
        if path.name == "active.json" or path.name.startswith("."):
            continue
        package_id = None
        data = _safe(lambda p=path: json.loads(p.read_text(encoding="utf-8")), None)
        if isinstance(data, dict):
            package_id = data.get("package_id")
        info["packages"].append(
            {"file": path.name, "package_id": package_id or path.stem}
        )
    return info


def _disk_info() -> dict:
    data_dir = PROJECT_ROOT / "data"
    target = data_dir if data_dir.is_dir() else PROJECT_ROOT
    usage = _safe(lambda: shutil.disk_usage(target))
    if usage is None:
        return {"path": str(target), "error": "disk_usage unavailable"}
    total, used, free = usage
    return {
        "path": str(target),
        "total_bytes": total,
        "used_bytes": used,
        "free_bytes": free,
        "free_percent": round(100.0 * free / total, 2) if total else None,
    }


def _memory_info() -> dict:
    info: dict = {"total_bytes": None, "available_bytes": None, "error": None}
    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        info["total_bytes"] = page_size * os.sysconf("SC_PHYS_PAGES")
    except Exception as exc:  # noqa: BLE001
        info["error"] = f"{type(exc).__name__}: {exc}"
    if info["total_bytes"] is not None:
        avail_pages = _safe(lambda: os.sysconf("SC_AVPHYS_PAGES"))
        if avail_pages is not None:
            info["available_bytes"] = avail_pages * _safe(
                lambda: os.sysconf("SC_PAGE_SIZE"), 0
            )
    return info


def _git_info() -> dict:
    info: dict = {"present": (PROJECT_ROOT / ".git").exists(), "head_short": None}
    if not info["present"]:
        return info

    def _head() -> str:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "git rev-parse failed")
        return result.stdout.strip()

    info["head_short"] = _safe(_head)
    return info


def collect_diagnostics() -> dict:
    return {
        "python": _safe(_python_info, {}),
        "platform": _safe(_platform_info, {}),
        "packages": _safe(_package_info, {}),
        "equity_insights": _safe(_equity_insights_version, {}),
        "database": _safe(_database_info, {}),
        "regulatory_packages": _safe(_regulatory_info, {}),
        "disk": _safe(_disk_info, {}),
        "memory": _safe(_memory_info, {}),
        "git": _safe(_git_info, {}),
        "project_root": str(PROJECT_ROOT),
    }


def _fmt_bytes(value) -> str:
    if value is None:
        return "unknown"
    try:
        n = float(value)
    except (TypeError, ValueError):
        return str(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(n) < 1024.0:
            return f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} PiB"


def render_text(info: dict) -> str:
    lines: list[str] = []
    lines.append("Equity Insights diagnostics")
    lines.append("=" * 40)

    py = info.get("python") or {}
    lines.append(f"Python:            {py.get('version')} ({py.get('implementation')})")
    lines.append(f"  executable:      {py.get('executable')}")
    support = "supported" if py.get("supported") else "NOT supported (>=3.11 required)"
    policy = "within" if py.get("within_policy_range") else "outside"
    lines.append(f"  range check:     {support}; {policy} policy range {py.get('policy_range')}")

    pf = info.get("platform") or {}
    lines.append(f"Platform:          {pf.get('platform')}")

    lines.append("Key packages:")
    for name, entry in (info.get("packages") or {}).items():
        status = "OK" if entry.get("importable") else "NOT importable"
        version = entry.get("version") or "unknown"
        extra = f" ({entry['error']})" if entry.get("error") else ""
        lines.append(f"  {name:<14} {status:<15} {version}{extra}")

    ei = info.get("equity_insights") or {}
    lines.append(f"Equity Insights version: {ei.get('version') or 'unknown'}")

    db = info.get("database") or {}
    lines.append(f"Database path:     {db.get('path')}")
    lines.append(
        f"  exists={db.get('exists')} schema_version={db.get('schema_version')} "
        f"integrity={db.get('integrity')}"
    )
    if db.get("error"):
        lines.append(f"  error: {db['error']}")

    reg = info.get("regulatory_packages") or {}
    pkgs = reg.get("packages") or []
    lines.append(f"Regulatory packages ({len(pkgs)}):")
    for pkg in pkgs:
        lines.append(f"  {pkg.get('package_id')} ({pkg.get('file')})")
    lines.append(f"  active_package_id: {reg.get('active_package_id')}")
    if reg.get("error"):
        lines.append(f"  error: {reg['error']}")

    disk = info.get("disk") or {}
    lines.append(
        f"Disk ({disk.get('path')}): free {_fmt_bytes(disk.get('free_bytes'))} "
        f"of {_fmt_bytes(disk.get('total_bytes'))} ({disk.get('free_percent')}%)"
    )

    mem = info.get("memory") or {}
    lines.append(
        f"Memory: total {_fmt_bytes(mem.get('total_bytes'))}, "
        f"available {_fmt_bytes(mem.get('available_bytes'))}"
    )

    git = info.get("git") or {}
    lines.append(
        f"Git: present={git.get('present')} HEAD={git.get('head_short') or 'unknown'}"
    )
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Equity Insights environment diagnostics (stdlib-only, never raises)."
    )
    parser.add_argument(
        "--json", action="store_true", help="Emit machine-readable JSON instead of text."
    )
    args = parser.parse_args(argv)
    info = collect_diagnostics()
    if args.json:
        print(json.dumps(info, indent=2, sort_keys=True, default=str))
    else:
        print(render_text(info))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - last-resort guard: exit 0 with a stub
        try:
            if "--json" in sys.argv:
                print(
                    json.dumps(
                        {"error": f"{type(exc).__name__}: {exc}"},
                        indent=2,
                        sort_keys=True,
                    )
                )
            else:
                print(f"Equity Insights diagnostics failed: {type(exc).__name__}: {exc}")
        except Exception:  # noqa: BLE001
            pass
        sys.exit(0)
