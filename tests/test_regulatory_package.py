"""Tests for the ZA regulatory package schema, checksum and registry.

Synthetic fixtures use invented ``Test Sector`` values only; no statutory
target is hard-coded here (targets live in ``regulatory_packages/*.json``).
The shipped-package tests check structure and provenance (file checksums),
not individual percentages.
"""

import copy
import hashlib
import json
from pathlib import Path

import pytest

from equity_insights.regulatory import (
    activate_package,
    get_active_package,
    list_packages,
    load_package,
    package_checksum,
    rollback_package,
    validate_package,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SHIPPED_DIR = REPO_ROOT / "regulatory_packages"


def make_target(**overrides):
    target = {
        "sector": "Test Sector",
        "occupational_level": "Top Management",
        "group": "Designated groups — Male",
        "target_percent": 10.0,
        "denominator": "Share of the sector workforce at that occupational level",
        "unit": "percent",
        "footnote": "synthetic test fixture",
        "verification_status": "verified",
    }
    target.update(overrides)
    return target


def make_source(**overrides):
    source = {
        "source_id": "test-source",
        "title": "Test Source",
        "url": "https://www.gov.za/test",
        "gazette": "00000",
        "publication_date": "2025-01-01",
        "effective_date": "2025-01-01",
        "page_or_table": "test table",
        "retrieval_date": "2026-12-14",
        "checksum": "0" * 64,
        "verification_status": "verified",
    }
    source.update(overrides)
    return source


def make_package(package_id="test-pkg-a", activation_ready=True, status="verified", **overrides):
    pkg = {
        "package_id": package_id,
        "version": "1.0.0",
        "jurisdiction": "ZA",
        "title": "Synthetic test package",
        "activation_ready": activation_ready,
        "status": status,
        "sources": [make_source()],
        "targets": [make_target()],
    }
    pkg.update(overrides)
    return pkg


def write_pkg(base_dir: Path, pkg: dict, filename: str | None = None) -> Path:
    base_dir.mkdir(parents=True, exist_ok=True)
    path = base_dir / (filename or f"{pkg['package_id']}.json")
    path.write_text(json.dumps(pkg), encoding="utf-8")
    return path


# --- schema validation -----------------------------------------------------

def test_good_package_is_valid():
    assert validate_package(make_package()) == []


def test_missing_top_level_key_is_invalid():
    pkg = make_package()
    del pkg["targets"]
    errors = validate_package(pkg)
    assert any("targets" in e for e in errors)


@pytest.mark.parametrize("field", ["sector", "occupational_level", "group"])
def test_target_missing_required_field_is_invalid(field):
    pkg = make_package(targets=[make_target(**{field: ""})])
    errors = validate_package(pkg)
    assert any(field in e for e in errors)


@pytest.mark.parametrize(
    "bad_percent", [None, "10.0", True, -0.1, 100.1, float("inf")]
)
def test_target_percent_must_be_number_in_range(bad_percent):
    pkg = make_package(targets=[make_target(target_percent=bad_percent)])
    errors = validate_package(pkg)
    assert any("target_percent" in e for e in errors)


@pytest.mark.parametrize("ok_percent", [0, 0.0, 10.5, 100])
def test_target_percent_boundaries_are_valid(ok_percent):
    pkg = make_package(targets=[make_target(target_percent=ok_percent)])
    assert validate_package(pkg) == []


def test_target_bogus_verification_status_is_invalid():
    pkg = make_package(targets=[make_target(verification_status="invented")])
    errors = validate_package(pkg)
    assert any("verification_status" in e for e in errors)


def test_source_missing_title_or_url_is_invalid():
    for field in ("title", "url"):
        pkg = make_package(sources=[make_source(**{field: ""})])
        errors = validate_package(pkg)
        assert any(field in e for e in errors), field


def test_verified_source_requires_checksum():
    pkg = make_package(sources=[make_source(checksum="")])
    errors = validate_package(pkg)
    assert any("checksum" in e for e in errors)
    # An unverified/not-retrieved source may legitimately lack a checksum.
    pkg = make_package(
        sources=[make_source(checksum="", verification_status="not_retrieved")]
    )
    assert validate_package(pkg) == []


def test_wrong_jurisdiction_and_status_are_invalid():
    errors = validate_package(make_package(jurisdiction="XX"))
    assert any("jurisdiction" in e for e in errors)
    errors = validate_package(make_package(status="bogus"))
    assert any("status" in e for e in errors)


def test_non_dict_and_non_list_shapes_are_invalid():
    assert validate_package(["not", "a", "dict"])  # error list, no exception
    errors = validate_package(make_package(targets={"not": "a list"}))
    assert any("targets" in e for e in errors)


# --- checksum --------------------------------------------------------------

def test_checksum_is_deterministic_and_key_order_invariant():
    pkg = make_package()
    reordered = dict(reversed(list(pkg.items())))
    assert package_checksum(pkg) == package_checksum(reordered)
    assert len(package_checksum(pkg)) == 64


def test_checksum_detects_tampering():
    pkg = make_package()
    tampered = copy.deepcopy(pkg)
    tampered["targets"][0]["target_percent"] = 99.9
    assert package_checksum(pkg) != package_checksum(tampered)


# --- shipped package -------------------------------------------------------

def test_shipped_package_valid_and_complete_structure():
    summaries = list_packages(SHIPPED_DIR)
    by_id = {s["package_id"]: s for s in summaries}
    assert "za-ee-sectoral-targets-2025" in by_id
    summary = by_id["za-ee-sectoral-targets-2025"]
    assert summary["activation_ready"] is True
    assert summary["status"] == "verified"

    pkg = load_package(SHIPPED_DIR / "za-ee-sectoral-targets-2025.json")
    assert validate_package(pkg) == []
    sectors = {t["sector"] for t in pkg["targets"]}
    assert len(sectors) == 18
    # Published structure per sector: 4 levels x (Male, Female, Total)
    # plus the disability-only row = 13 values per sector.
    assert summary["target_count"] == 18 * 13
    assert all(t["verification_status"] == "verified" for t in pkg["targets"])
    assert all(t["unit"] == "percent" for t in pkg["targets"])


def test_shipped_package_male_plus_female_equals_total():
    pkg = load_package(SHIPPED_DIR / "za-ee-sectoral-targets-2025.json")
    grouped: dict[tuple[str, str], dict[str, float]] = {}
    for target in pkg["targets"]:
        grouped.setdefault(
            (target["sector"], target["occupational_level"]), {}
        )[target["group"]] = target["target_percent"]
    checked = 0
    for (sector, level), groups in grouped.items():
        male = groups.get("Designated groups — Male")
        female = groups.get("Designated groups — Female")
        total = groups.get("Designated groups — Total")
        if male is None and female is None and total is None:
            continue  # disability-only row has no gender split
        assert None not in (male, female, total), (sector, level)
        assert round(male + female, 1) == total, (sector, level)
        checked += 1
    assert checked == 18 * 4


@pytest.mark.parametrize(
    "source_id, filename",
    [
        ("gazette-52514-determination-sectoral-targets", "52514gon6124.pdf"),
        ("gazette-52515-employment-equity-regulations-2025", "52515gon6125.pdf"),
    ],
)
def test_shipped_source_checksums_match_retrieved_pdfs(source_id, filename):
    pkg = load_package(SHIPPED_DIR / "za-ee-sectoral-targets-2025.json")
    source = next(s for s in pkg["sources"] if s["source_id"] == source_id)
    assert source["verification_status"] == "verified"
    pdf_bytes = (SHIPPED_DIR / "sources" / filename).read_bytes()
    assert hashlib.sha256(pdf_bytes).hexdigest() == source["checksum"]


# --- registry: activation / rollback --------------------------------------

def test_list_packages_summaries_and_active_excluded(tmp_path):
    write_pkg(tmp_path, make_package("test-pkg-a"))
    write_pkg(
        tmp_path,
        make_package("test-pkg-b", activation_ready=False, status="incomplete"),
    )
    summaries = {s["package_id"]: s for s in list_packages(tmp_path)}
    assert summaries["test-pkg-a"]["target_count"] == 1
    assert summaries["test-pkg-a"]["source_count"] == 1
    assert summaries["test-pkg-b"]["activation_ready"] is False
    activate_package("test-pkg-a", tmp_path)
    # active.json is state, not a package.
    assert {s["package_id"] for s in list_packages(tmp_path)} == {
        "test-pkg-a",
        "test-pkg-b",
    }


def test_activation_refused_for_incomplete_package(tmp_path):
    write_pkg(
        tmp_path,
        make_package(
            "test-incomplete",
            activation_ready=False,
            status="incomplete",
            targets=[make_target(verification_status="not_retrieved")],
        ),
    )
    with pytest.raises(ValueError):
        activate_package("test-incomplete", tmp_path)
    assert get_active_package(tmp_path) is None


def test_activation_refused_for_invalid_or_unknown_package(tmp_path):
    write_pkg(tmp_path, make_package("test-bad", targets=[make_target(sector="")]))
    with pytest.raises(ValueError):
        activate_package("test-bad", tmp_path)
    with pytest.raises(ValueError):
        activate_package("no-such-package", tmp_path)
    assert get_active_package(tmp_path) is None


def test_activate_then_rollback_restores_previous(tmp_path):
    write_pkg(tmp_path, make_package("test-pkg-a"))
    write_pkg(tmp_path, make_package("test-pkg-b"))

    record = activate_package("test-pkg-a", tmp_path)
    assert record["active_package_id"] == "test-pkg-a"
    activate_package("test-pkg-b", tmp_path)
    assert get_active_package(tmp_path)["package_id"] == "test-pkg-b"

    rolled = rollback_package(tmp_path)
    assert rolled["active_package_id"] == "test-pkg-a"
    assert rolled["history"][-1]["action"] == "rollback"
    assert get_active_package(tmp_path)["package_id"] == "test-pkg-a"


def test_empty_targets_are_invalid():
    assert validate_package(make_package(targets=[]))


def test_rollback_without_active_package_raises(tmp_path):
    with pytest.raises(ValueError):
        rollback_package(tmp_path)  # nothing active at all


def test_rollback_after_single_activation_clears_active(tmp_path):
    write_pkg(tmp_path, make_package("test-pkg-a"))
    activate_package("test-pkg-a", tmp_path)
    rolled = rollback_package(tmp_path)
    # No earlier package: rollback restores the no-active-package state.
    assert rolled["active_package_id"] is None
    assert rolled["history"][-1]["action"] == "rollback"
    assert get_active_package(tmp_path) is None
    with pytest.raises(ValueError):
        rollback_package(tmp_path)  # nothing active any more


def test_get_active_package_none_when_nothing_activated(tmp_path):
    write_pkg(tmp_path, make_package("test-pkg-a"))
    assert get_active_package(tmp_path) is None
    assert get_active_package(tmp_path / "does-not-exist") is None


def test_load_package_rejects_invalid_json(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        load_package(bad)


@pytest.mark.parametrize("damaged", ["{", '{"active_package_id":"test-pkg-a","history":{}}'])
def test_registry_mutations_preserve_damaged_history(tmp_path, damaged):
    write_pkg(tmp_path, make_package("test-pkg-a"))
    path = tmp_path / "active.json"
    path.write_text(damaged, encoding="utf-8")
    with pytest.raises(ValueError):
        activate_package("test-pkg-a", tmp_path)
    with pytest.raises(ValueError):
        rollback_package(tmp_path)
    assert path.read_text(encoding="utf-8") == damaged
    assert get_active_package(tmp_path) is None
