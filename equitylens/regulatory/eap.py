"""EEA8 / EAP reference packages: loading, validation, comparison, integrity.

An EAP package is plain JSON data (see ``regulatory_packages/``); no statutory
or statistical value is hard-coded in this module.  The applicable-basis rule
itself is documented per package in its ``applicable_basis`` field (for the
shipped South African package: Employment Equity Regulations, 2025,
Gazette No. 52515 — reg. 8(5)(a), reg. 9 and the EEA8 annexure, which directs
designated employers to the Statistics South Africa Quarterly Labour Force
Survey of the third quarter).

Pure standard library.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from .validate import (
    ALLOWED_PACKAGE_STATUSES,
    ALLOWED_VERIFICATION_STATUSES,
)

REQUIRED_TOP_KEYS = (
    "package_id",
    "version",
    "jurisdiction",
    "title",
    "kind",
    "activation_ready",
    "status",
    "applicable_basis",
    "sources",
    "records",
)

EAP_KIND = "eap_reference"


def _is_non_empty_string(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def load_eap_package(path) -> dict:
    """Load an EAP package JSON file and return it as a dict.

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


def _record_key(record: dict) -> str:
    return (
        f"{record.get('geography')}"
        f"|{record.get('population_group')}"
        f"|{record.get('gender')}"
    )


def _target_key(target: dict) -> str:
    return (
        f"{target.get('sector')}"
        f"|{target.get('occupational_level')}"
        f"|{target.get('group')}"
    )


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
            errors.append(
                f"{where}.checksum: required when verification_status is 'verified'"
            )
    return errors


def _validate_records(pkg: dict) -> list[str]:
    errors: list[str] = []
    records = pkg.get("records")
    if not isinstance(records, list):
        return errors  # already reported by the top-level check
    if len(records) == 0:
        errors.append("records: must contain at least one record")
    seen: set[str] = set()
    for index, record in enumerate(records):
        where = f"records[{index}]"
        if not isinstance(record, dict):
            errors.append(f"{where}: must be an object")
            continue
        for field in ("geography", "population_group", "gender", "denominator",
                      "reference_period"):
            if not _is_non_empty_string(record.get(field)):
                errors.append(f"{where}.{field}: required non-empty string")
        status = record.get("verification_status")
        if status not in ALLOWED_VERIFICATION_STATUSES:
            errors.append(
                f"{where}.verification_status: must be one of "
                f"{sorted(ALLOWED_VERIFICATION_STATUSES)}"
            )
        percentage = record.get("percentage")
        if status == "verified":
            if (
                isinstance(percentage, bool)
                or not isinstance(percentage, (int, float))
                or not math.isfinite(float(percentage))
                or not 0 <= float(percentage) <= 100
            ):
                errors.append(
                    f"{where}.percentage: must be a number between 0 and 100 "
                    "when verification_status is 'verified'"
                )
        elif status == "not_retrieved":
            # Missing is never encoded as 0, and a not-retrieved figure must
            # not masquerade as data.
            if percentage is not None:
                errors.append(
                    f"{where}.percentage: must be null when "
                    "verification_status is 'not_retrieved'"
                )
        elif isinstance(percentage, bool) or (
            percentage is not None
            and (
                not isinstance(percentage, (int, float))
                or not math.isfinite(float(percentage))
                or not 0 <= float(percentage) <= 100
            )
        ):
            errors.append(
                f"{where}.percentage: must be null or a number between 0 and 100"
            )
        if all(
            _is_non_empty_string(record.get(field))
            for field in ("geography", "population_group", "gender")
        ):
            key = _record_key(record)
            if key in seen:
                errors.append(f"{where}: duplicate record key {key!r}")
            seen.add(key)
    return errors


def validate_eap_package(pkg: dict) -> list[str]:
    """Return validation error strings for an EAP package (empty = valid).

    Structural rules mirror ``validate_package`` for sectoral-target
    packages.  Additionally, when ``activation_ready`` is true:

    * every record must have ``verification_status == "verified"`` (with a
      numeric percentage);
    * every source must carry a non-empty ``checksum``;
    * ``applicable_basis`` must be a non-empty string citing the exact
      regulation relied on.

    An incomplete package (``activation_ready`` false) may therefore be
    structurally valid — its ``not_retrieved`` records carry a null
    percentage — while still being refused for activation.
    """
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
    if "kind" in pkg and pkg.get("kind") != EAP_KIND:
        errors.append(f"package.kind: must be {EAP_KIND!r}")
    if "activation_ready" in pkg and not isinstance(pkg.get("activation_ready"), bool):
        errors.append("package.activation_ready: must be a boolean")
    if "status" in pkg and pkg.get("status") not in ALLOWED_PACKAGE_STATUSES:
        errors.append(
            f"package.status: must be one of {sorted(ALLOWED_PACKAGE_STATUSES)}"
        )
    if "applicable_basis" in pkg and not _is_non_empty_string(
        pkg.get("applicable_basis")
    ):
        errors.append("package.applicable_basis: required non-empty string")
    for key in ("sources", "records"):
        if key in pkg and not isinstance(pkg.get(key), list):
            errors.append(f"package.{key}: must be a list")

    errors.extend(_validate_sources(pkg))
    errors.extend(_validate_records(pkg))

    if pkg.get("activation_ready") is True:
        records = pkg.get("records")
        if isinstance(records, list):
            for index, record in enumerate(records):
                if isinstance(record, dict) and (
                    record.get("verification_status") != "verified"
                ):
                    errors.append(
                        f"records[{index}].verification_status: must be "
                        "'verified' when activation_ready is true"
                    )
        sources = pkg.get("sources")
        if isinstance(sources, list):
            for index, source in enumerate(sources):
                if isinstance(source, dict) and not _is_non_empty_string(
                    source.get("checksum")
                ):
                    errors.append(
                        f"sources[{index}].checksum: required for every "
                        "source when activation_ready is true"
                    )
        if not _is_non_empty_string(pkg.get("applicable_basis")):
            # Already reported above when the key is present but empty; this
            # also covers a missing key without duplicating the message when
            # it was already emitted.
            if "package.applicable_basis: required key missing" not in errors and (
                "package.applicable_basis: required non-empty string" not in errors
            ):
                errors.append(
                    "package.applicable_basis: required non-empty string "
                    "when activation_ready is true"
                )
    return errors


def _package_values(pkg: object) -> dict[str, object]:
    """Map comparison key -> numeric value for targets- or records-shaped packages."""
    values: dict[str, object] = {}
    if not isinstance(pkg, dict):
        return values
    records = pkg.get("records")
    if isinstance(records, list):
        for record in records:
            if not isinstance(record, dict):
                continue
            if not all(
                _is_non_empty_string(record.get(field))
                for field in ("geography", "population_group", "gender")
            ):
                continue
            values[_record_key(record)] = record.get("percentage")
        return values
    targets = pkg.get("targets")
    if isinstance(targets, list):
        for target in targets:
            if not isinstance(target, dict):
                continue
            if not all(
                _is_non_empty_string(target.get(field))
                for field in ("sector", "occupational_level", "group")
            ):
                continue
            values[_target_key(target)] = target.get("target_percent")
    return values


def compare_packages(a: dict, b: dict) -> dict:
    """Diff two packages by record key.

    Works for sectoral-target packages (key
    ``sector|occupational_level|group``, value ``target_percent``) and for
    EAP packages (key ``geography|population_group|gender``, value
    ``percentage``); a package shaped with ``records`` is keyed as EAP.  If a
    key appears more than once in a package, the later entry wins.

    Returns ``{"added": [...], "removed": [...], "changed": [{"key": ...,
    "old": ..., "new": ...}]}`` with every list sorted by key.  ``added``
    holds keys present only in *b*, ``removed`` keys present only in *a*,
    and ``changed`` keys present in both whose values differ.
    """
    old_values = _package_values(a)
    new_values = _package_values(b)
    added = sorted(key for key in new_values if key not in old_values)
    removed = sorted(key for key in old_values if key not in new_values)
    changed = [
        {"key": key, "old": old_values[key], "new": new_values[key]}
        for key in sorted(old_values.keys() & new_values.keys())
        if old_values[key] != new_values[key]
    ]
    return {"added": added, "removed": removed, "changed": changed}


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_source_files(pkg: dict, base_dir) -> dict[str, bool]:
    """Verify stored source files against the checksums recorded in *pkg*.

    Returns ``{source_id: bool}``.  A source verifies ``True`` when its
    recorded ``checksum`` (SHA-256, case-insensitive) matches the recomputed
    hash of a stored file under *base_dir* (searched recursively, which
    covers the conventional ``<base_dir>/sources/`` layout).  When a source
    carries an explicit ``local_file`` (or ``file``/``filename``) field, that
    path — relative to *base_dir*, or to ``<base_dir>/sources/`` — is
    authoritative and must match.  Sources without a checksum, or with no
    matching stored file, verify ``False``.  Sources without a ``source_id``
    are keyed ``sources[<index>]``.
    """
    results: dict[str, bool] = {}
    if not isinstance(pkg, dict):
        return results
    sources = pkg.get("sources")
    if not isinstance(sources, list):
        return results

    base = Path(base_dir)
    by_checksum: dict[str, Path] = {}
    if base.is_dir():
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            try:
                by_checksum[_sha256_of(path)] = path
            except OSError:
                continue

    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            results[f"sources[{index}]"] = False
            continue
        source_id = source.get("source_id")
        key = source_id if _is_non_empty_string(source_id) else f"sources[{index}]"
        checksum = source.get("checksum")
        if not _is_non_empty_string(checksum):
            results[key] = False
            continue
        expected = checksum.strip().lower()
        local = (
            source.get("local_file")
            or source.get("file")
            or source.get("filename")
        )
        if _is_non_empty_string(local):
            candidates = [Path(local), base / local, base / "sources" / Path(local).name]
            verified = False
            for candidate in candidates:
                if candidate.is_file():
                    try:
                        verified = _sha256_of(candidate) == expected
                    except OSError:
                        verified = False
                    break
            results[key] = verified
        else:
            results[key] = expected in by_checksum
    return results
