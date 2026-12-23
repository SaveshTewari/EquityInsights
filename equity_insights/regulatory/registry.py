"""Registry for ZA regulatory packages stored as JSON files.

Pure standard library.  Package files live directly under a base directory
(conventionally ``regulatory_packages/``); activation state lives in
``<base_dir>/active.json`` with shape
``{"active_package_id": ..., "history": [{package_id, action, timestamp}]}``.

No statutory target values are hard-coded here — targets are data inside the
package JSON files only.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .validate import validate_package

ACTIVE_FILENAME = "active.json"


def package_checksum(pkg: dict) -> str:
    """SHA-256 of the canonical JSON encoding of *pkg* (keys sorted)."""
    canonical = json.dumps(
        pkg, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_package(path) -> dict:
    """Load a package JSON file and return it as a dict.

    Raises ``FileNotFoundError`` for a missing file and ``ValueError`` for
    invalid JSON or a top-level value that is not an object.
    """
    text = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path}: package JSON must be an object")
    return data


def _iter_package_files(base_dir) -> list[Path]:
    base = Path(base_dir)
    if not base.is_dir():
        return []
    return sorted(
        p
        for p in base.glob("*.json")
        if p.name != ACTIVE_FILENAME and not p.name.startswith(".")
    )


def _find_package(package_id: str, base_dir) -> tuple[Path, dict] | None:
    for path in _iter_package_files(base_dir):
        try:
            pkg = load_package(path)
        except (OSError, ValueError):
            continue
        if pkg.get("package_id") == package_id:
            return path, pkg
    return None


def list_packages(base_dir) -> list[dict]:
    """Summaries of every readable package under *base_dir*, sorted by id."""
    summaries: list[dict] = []
    for path in _iter_package_files(base_dir):
        try:
            pkg = load_package(path)
        except (OSError, ValueError):
            continue
        if not pkg.get("package_id"):
            continue
        targets = pkg.get("targets")
        sources = pkg.get("sources")
        summaries.append(
            {
                "package_id": pkg.get("package_id"),
                "version": pkg.get("version", ""),
                "title": pkg.get("title", ""),
                "kind": pkg.get("kind", "sector_targets"),
                "activation_ready": bool(pkg.get("activation_ready", False)),
                "status": pkg.get("status", ""),
                "target_count": len(targets) if isinstance(targets, list) else 0,
                "source_count": len(sources) if isinstance(sources, list) else 0,
            }
        )
    summaries.sort(key=lambda item: str(item["package_id"]))
    return summaries


def eap_references(base_dir) -> list[dict]:
    """Separate read-only vintages. Never merge provincial denominators."""
    from .eap import validate_eap_package

    references = []
    for path in _iter_package_files(base_dir):
        pkg = load_package(path)
        if pkg.get("kind") == "eap_reference":
            errors = validate_eap_package(pkg)
            if errors:
                raise ValueError(f"{path.name}: {errors[0]}")
            references.append(pkg)
    return references


def _read_active(base_dir) -> dict | None:
    path = Path(base_dir) / ACTIVE_FILENAME
    try:
        data = load_package(path)
    except FileNotFoundError:
        return None
    history = data.get("history")
    if ("active_package_id" not in data or not isinstance(history, list)
            or any(not isinstance(entry, dict) or "package_id" not in entry for entry in history)
            or (data["active_package_id"] is not None and not history)):
        raise ValueError("Invalid active registry state. Restore active.json before making changes.")
    return data


def _write_active(base_dir, record: dict) -> dict:
    base = Path(base_dir)
    base.mkdir(parents=True, exist_ok=True)
    path = base / ACTIVE_FILENAME
    tmp_path = base / (ACTIVE_FILENAME + ".tmp")
    tmp_path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(tmp_path, path)
    return record


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def activate_package(package_id, base_dir) -> dict:
    """Activate a package, returning the ``active.json`` record written.

    Raises ``ValueError`` if the package is not found, fails validation, or
    its ``activation_ready`` flag is not true.
    """
    found = _find_package(package_id, base_dir)
    if found is None:
        raise ValueError(f"package not found: {package_id!r}")
    _path, pkg = found
    errors = validate_package(pkg)
    if errors:
        raise ValueError(
            f"package {package_id!r} is invalid: " + "; ".join(errors)
        )
    if not pkg.get("activation_ready"):
        raise ValueError(f"package {package_id!r} is not activation_ready")

    existing = _read_active(base_dir) or {}
    history = list(existing.get("history", []))
    history.append(
        {"package_id": package_id, "action": "activate", "timestamp": _now_iso()}
    )
    record = {"active_package_id": package_id, "history": history}
    return _write_active(base_dir, record)


def rollback_package(base_dir) -> dict:
    """Restore the previously active package from ``active.json`` history.

    The previous package is the most recent history entry whose
    ``package_id`` differs from the currently active one; a ``rollback``
    entry is appended to the history and the written record is returned.
    When the current package is the only one ever activated, rollback
    restores the no-active-package state (``active_package_id`` is
    ``None``).  Raises ``ValueError`` when there is no active package (or
    no activation history) to roll back.
    """
    record = _read_active(base_dir)
    if not record or not record.get("active_package_id"):
        raise ValueError("no active package to roll back")
    history = record.get("history")
    if not isinstance(history, list) or not history:
        raise ValueError("no activation history to roll back")

    current = record["active_package_id"]
    previous = None
    for entry in reversed(history):
        if isinstance(entry, dict) and entry.get("package_id") not in (None, current):
            previous = entry["package_id"]
            break

    new_history = list(history)
    new_history.append(
        {"package_id": previous, "action": "rollback", "timestamp": _now_iso()}
    )
    return _write_active(
        base_dir, {"active_package_id": previous, "history": new_history}
    )


def get_active_package(base_dir) -> dict | None:
    """The currently active package dict, or ``None``.

    Returns ``None`` when no package has been activated, the active record
    is unreadable, the package file is missing, the package is invalid, or
    it is not activation-ready (i.e. incomplete packages are never returned
    as active).
    """
    try:
        record = _read_active(base_dir)
    except (OSError, ValueError):
        # Preserve the public read-only lookup contract. Mutations must fail
        # instead of overwriting unreadable history.
        return None
    if not record or not record.get("active_package_id"):
        return None
    found = _find_package(record["active_package_id"], base_dir)
    if found is None:
        return None
    _path, pkg = found
    if validate_package(pkg) or not pkg.get("activation_ready"):
        return None
    return pkg
