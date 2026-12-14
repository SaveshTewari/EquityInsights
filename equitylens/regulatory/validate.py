"""Schema validation for ZA regulatory packages.

A regulatory package is plain JSON data (see ``regulatory_packages/``); no
statutory target value is hard-coded in this module.  ``validate_package``
returns a list of human-readable error strings — an empty list means the
package satisfies the shared contract:

* required top-level keys are present;
* every target has ``sector``, ``occupational_level`` and ``group``, a
  numeric ``target_percent`` in [0, 100], and a ``verification_status`` in
  the allowed set (missing is never treated as 0);
* every source has ``title`` and ``url``, an allowed
  ``verification_status``, and a ``checksum`` when it claims to be
  ``"verified"``.
"""

from __future__ import annotations

import math

ALLOWED_VERIFICATION_STATUSES = frozenset(
    {"verified", "unverified", "not_retrieved", "not_applicable"}
)
ALLOWED_PACKAGE_STATUSES = frozenset({"draft", "verified", "incomplete"})
REQUIRED_TOP_KEYS = (
    "package_id",
    "version",
    "jurisdiction",
    "title",
    "activation_ready",
    "status",
    "sources",
    "targets",
)


def _is_non_empty_string(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _validate_targets(pkg: dict) -> list[str]:
    errors: list[str] = []
    targets = pkg.get("targets")
    if not isinstance(targets, list):
        return errors  # already reported by the top-level check
    if len(targets) == 0:
        errors.append("targets: must contain at least one target")
    for index, target in enumerate(targets):
        where = f"targets[{index}]"
        if not isinstance(target, dict):
            errors.append(f"{where}: must be an object")
            continue
        for field in ("sector", "occupational_level", "group"):
            if not _is_non_empty_string(target.get(field)):
                errors.append(f"{where}.{field}: required non-empty string")
        percent = target.get("target_percent")
        if (
            isinstance(percent, bool)
            or not isinstance(percent, (int, float))
            or not math.isfinite(float(percent))
            or not 0 <= float(percent) <= 100
        ):
            errors.append(
                f"{where}.target_percent: must be a number between 0 and 100"
            )
        if target.get("verification_status") not in ALLOWED_VERIFICATION_STATUSES:
            errors.append(
                f"{where}.verification_status: must be one of "
                f"{sorted(ALLOWED_VERIFICATION_STATUSES)}"
            )
    return errors


def _validate_sources(pkg: dict) -> list[str]:
    errors: list[str] = []
    sources = pkg.get("sources")
    if not isinstance(sources, list):
        return errors  # already reported by the top-level check
    for index, source in enumerate(sources):
        where = f"sources[{index}]"
        if not isinstance(source, dict):
            errors.append(f"{where}: must be an object")
            continue
        for field in ("title", "url"):
            if not _is_non_empty_string(source.get(field)):
                errors.append(f"{where}.{field}: required non-empty string")
        status = source.get("verification_status")
        if status not in ALLOWED_VERIFICATION_STATUSES:
            errors.append(
                f"{where}.verification_status: must be one of "
                f"{sorted(ALLOWED_VERIFICATION_STATUSES)}"
            )
        elif status == "verified" and not _is_non_empty_string(
            source.get("checksum")
        ):
            errors.append(f"{where}.checksum: required when verification_status is 'verified'")
    return errors


def validate_package(pkg: dict) -> list[str]:
    """Return a list of validation error strings (empty = valid)."""
    if not isinstance(pkg, dict):
        return ["package: must be an object"]

    errors: list[str] = []
    for key in REQUIRED_TOP_KEYS:
        if key not in pkg:
            errors.append(f"package.{key}: required key missing")

    if "package_id" in pkg and not _is_non_empty_string(pkg.get("package_id")):
        errors.append("package.package_id: required non-empty string")
    if "title" in pkg and not _is_non_empty_string(pkg.get("title")):
        errors.append("package.title: required non-empty string")
    if "version" in pkg:
        version = pkg.get("version")
        if isinstance(version, bool) or not isinstance(version, (str, int, float)):
            errors.append("package.version: must be a string or number")
        elif isinstance(version, str) and not version.strip():
            errors.append("package.version: required non-empty string")
    if "jurisdiction" in pkg and pkg.get("jurisdiction") != "ZA":
        errors.append("package.jurisdiction: must be 'ZA'")
    if "activation_ready" in pkg and not isinstance(pkg.get("activation_ready"), bool):
        errors.append("package.activation_ready: must be a boolean")
    if "status" in pkg and pkg.get("status") not in ALLOWED_PACKAGE_STATUSES:
        errors.append(
            f"package.status: must be one of {sorted(ALLOWED_PACKAGE_STATUSES)}"
        )
    for key in ("sources", "targets"):
        if key in pkg and not isinstance(pkg.get(key), list):
            errors.append(f"package.{key}: must be a list")

    errors.extend(_validate_sources(pkg))
    errors.extend(_validate_targets(pkg))
    return errors
