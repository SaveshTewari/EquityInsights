"""v0.2 regulatory tooling: EAP packages, comparison, currency, integrity.

Covers ``equity_insights/regulatory/eap.py`` and ``currency.py`` against
hand-built fixtures plus the shipped packages in ``regulatory_packages/``.
No statutory or statistical value is asserted from memory here: shipped-data
assertions re-derive the figures from the package files themselves (and the
234-target re-verification re-checks Male + Female = Total).
"""

from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path

import pytest

from equity_insights.regulatory import validate_package
from equity_insights.regulatory.currency import regulatory_currency
from equity_insights.regulatory.eap import (
    compare_packages,
    load_eap_package,
    validate_eap_package,
    verify_source_files,
)
from equity_insights.regulatory.registry import load_package

REPO_ROOT = Path(__file__).resolve().parents[1]
SHIPPED_DIR = REPO_ROOT / "regulatory_packages"
TARGETS_PATH = SHIPPED_DIR / "za-ee-sectoral-targets-2025.json"
EAP_PATH = SHIPPED_DIR / "za-eea8-eap-2024q3.json"


def make_eap_package(**overrides) -> dict:
    pkg = {
        "package_id": "test-eap-package",
        "version": "2024Q3",
        "jurisdiction": "ZA",
        "title": "Test EAP reference package",
        "kind": "eap_reference",
        "activation_ready": True,
        "status": "verified",
        "applicable_basis": (
            "Employment Equity Regulations, 2025 (Gazette No. 52515), "
            "reg. 8(5)(a), reg. 9 and EEA8: QLFS third quarter."
        ),
        "sources": [
            {
                "source_id": "test-source",
                "title": "Test source",
                "url": "https://www.example.gov.za/test.pdf",
                "gazette": "",
                "publication_date": "2024-11-12",
                "effective_date": "",
                "page_or_table": "Table 1",
                "retrieval_date": "2026-12-14",
                "checksum": "0" * 64,
                "verification_status": "verified",
            }
        ],
        "records": [
            {
                "geography": "South Africa",
                "population_group": "Black African",
                "gender": "Both sexes",
                "percentage": 81.0,
                "denominator": "Share of the national labour force",
                "reference_period": "2024Q3",
                "verification_status": "verified",
            }
        ],
    }
    pkg.update(overrides)
    return pkg


# --- EAP validation: good packages ------------------------------------------


def test_eap_validation_good_package():
    assert validate_eap_package(make_eap_package()) == []


def test_eap_validation_good_incomplete_package():
    pkg = make_eap_package(activation_ready=False, status="incomplete")
    pkg["records"].append(
        {
            "geography": "Gauteng",
            "population_group": "White",
            "gender": "Women",
            "percentage": None,
            "denominator": "not_retrieved: cross-tabulation not published",
            "reference_period": "2024Q3",
            "verification_status": "not_retrieved",
        }
    )
    # Structurally valid, but not activation-ready: flipping the flag must
    # produce errors (unverified record + source already checksummed here).
    assert validate_eap_package(pkg) == []
    pkg["activation_ready"] = True
    errors = validate_eap_package(pkg)
    assert any("activation_ready is true" in e for e in errors)


# --- EAP validation: bad packages -------------------------------------------


def test_eap_validation_bad_activation_ready_requires_applicable_basis():
    pkg = make_eap_package(applicable_basis="")
    errors = validate_eap_package(pkg)
    assert any("applicable_basis" in e for e in errors)


def test_eap_validation_bad_wrong_kind_and_jurisdiction():
    pkg = make_eap_package(kind="sectoral_targets", jurisdiction="US")
    errors = validate_eap_package(pkg)
    assert any("kind" in e for e in errors)
    assert any("jurisdiction" in e for e in errors)


def test_eap_validation_bad_verified_record_needs_numeric_percentage():
    pkg = make_eap_package()
    pkg["records"][0]["percentage"] = None
    errors = validate_eap_package(pkg)
    assert any("percentage" in e for e in errors)


def test_eap_validation_bad_not_retrieved_record_must_not_carry_number():
    pkg = make_eap_package(activation_ready=False, status="incomplete")
    pkg["records"][0]["verification_status"] = "not_retrieved"
    pkg["records"][0]["percentage"] = 12.3
    errors = validate_eap_package(pkg)
    assert any("must be null" in e for e in errors)


def test_eap_validation_bad_missing_fields_and_duplicate_key():
    pkg = make_eap_package()
    del pkg["records"]
    assert any("records" in e for e in validate_eap_package(pkg))

    pkg = make_eap_package()
    pkg["records"].append(copy.deepcopy(pkg["records"][0]))
    errors = validate_eap_package(pkg)
    assert any("duplicate record key" in e for e in errors)


def test_eap_validation_bad_verified_source_needs_checksum():
    pkg = make_eap_package()
    pkg["sources"][0]["checksum"] = ""
    errors = validate_eap_package(pkg)
    assert any("checksum" in e for e in errors)


def test_load_eap_package_rejects_non_object_and_bad_json(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(ValueError):
        load_eap_package(bad)
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        load_eap_package(bad)


# --- shipped EAP package ------------------------------------------------------


def test_shipped_eap_package_is_incomplete_and_refuses_activation():
    pkg = load_eap_package(EAP_PATH)
    assert pkg["kind"] == "eap_reference"
    assert pkg["activation_ready"] is False
    assert pkg["status"] == "incomplete"
    assert pkg["applicable_basis"].strip()
    assert "52515" in pkg["applicable_basis"]
    assert validate_eap_package(pkg) == []

    flipped = copy.deepcopy(pkg)
    flipped["activation_ready"] = True
    errors = validate_eap_package(flipped)
    # 116 not_retrieved records + the checksum-less CEE source.
    assert any("activation_ready is true" in e for e in errors)


def test_shipped_eap_package_records_are_marginals_plus_missing_crosstabs():
    pkg = load_eap_package(EAP_PATH)
    verified = [r for r in pkg["records"] if r["verification_status"] == "verified"]
    missing = [r for r in pkg["records"] if r["verification_status"] == "not_retrieved"]
    assert len(verified) == 16
    assert len(missing) == 116
    assert all(r["percentage"] is None for r in missing)
    assert all(
        isinstance(r["percentage"], (int, float)) for r in verified
    )
    by_key = {
        (r["geography"], r["population_group"], r["gender"]): r["percentage"]
        for r in verified
    }
    # National population-group shares computed from QLFS Q3 2024 Table 2.1
    # published labour-force counts (thousands): 20225/2188/669/1875 of 24957.
    assert by_key[("South Africa", "Black African", "Both sexes")] == 81.0
    assert by_key[("South Africa", "Coloured", "Both sexes")] == 8.8
    assert by_key[("South Africa", "Indian/Asian", "Both sexes")] == 2.7
    assert by_key[("South Africa", "White", "Both sexes")] == 7.5
    # National sex shares from Table 2: Women 11505, Men 13452 of 24957.
    assert by_key[("South Africa", "All population groups", "Women")] == 46.1
    assert by_key[("South Africa", "All population groups", "Men")] == 53.9
    national_groups = sum(
        by_key[("South Africa", group, "Both sexes")]
        for group in ("Black African", "Coloured", "Indian/Asian", "White")
    )
    assert national_groups == pytest.approx(100.0, abs=0.05)


def test_shipped_eap_package_verified_sources_match_stored_files():
    pkg = load_eap_package(EAP_PATH)
    results = verify_source_files(pkg, SHIPPED_DIR)
    verified_ids = {
        s["source_id"] for s in pkg["sources"] if s["verification_status"] == "verified"
    }
    assert verified_ids
    for source_id in verified_ids:
        assert results[source_id] is True
    # The CEE EEA8 profile source is documented as not retrieved.
    assert results["cee-annual-report-eea8-demographic-profile"] is False


# --- compare_packages ---------------------------------------------------------


def test_compare_packages_targets_hand_case():
    a = {
        "targets": [
            {"sector": "S1", "occupational_level": "L1", "group": "G1",
             "target_percent": 10.0},
            {"sector": "S1", "occupational_level": "L1", "group": "G2",
             "target_percent": 20.0},
            {"sector": "S2", "occupational_level": "L1", "group": "G1",
             "target_percent": 5.0},
        ]
    }
    b = {
        "targets": [
            {"sector": "S1", "occupational_level": "L1", "group": "G1",
             "target_percent": 10.0},
            {"sector": "S1", "occupational_level": "L1", "group": "G2",
             "target_percent": 25.0},
            {"sector": "S3", "occupational_level": "L1", "group": "G1",
             "target_percent": 7.0},
        ]
    }
    diff = compare_packages(a, b)
    assert diff["added"] == ["S3|L1|G1"]
    assert diff["removed"] == ["S2|L1|G1"]
    assert diff["changed"] == [
        {"key": "S1|L1|G2", "old": 20.0, "new": 25.0}
    ]


def test_compare_packages_eap_hand_case():
    a = {
        "records": [
            {"geography": "South Africa", "population_group": "White",
             "gender": "Men", "percentage": 4.0},
            {"geography": "Gauteng", "population_group": "White",
             "gender": "Men", "percentage": None},
        ]
    }
    b = {
        "records": [
            {"geography": "South Africa", "population_group": "White",
             "gender": "Men", "percentage": 4.1},
            {"geography": "Gauteng", "population_group": "White",
             "gender": "Women", "percentage": 3.0},
        ]
    }
    diff = compare_packages(a, b)
    assert diff["added"] == ["Gauteng|White|Women"]
    assert diff["removed"] == ["Gauteng|White|Men"]
    assert diff["changed"] == [
        {"key": "South Africa|White|Men", "old": 4.0, "new": 4.1}
    ]


def test_compare_packages_identical_shipped_targets_is_empty_diff():
    pkg = load_package(TARGETS_PATH)
    assert compare_packages(pkg, copy.deepcopy(pkg)) == {
        "added": [],
        "removed": [],
        "changed": [],
    }


# --- regulatory_currency --------------------------------------------------------


def test_currency_unknown_without_dates_or_review_due():
    result = regulatory_currency({}, "2026-12-14")
    assert result["status"] == "unknown"
    assert result["age_days"] is None

    result = regulatory_currency(
        {"sources": [{"publication_date": "2024-11-12"}]}, "2026-12-14"
    )
    assert result["status"] == "unknown"
    assert result["age_days"] == (date(2026, 12, 14) - date(2024, 11, 12)).days


def test_currency_stale_after_review_due():
    pkg = {
        "sources": [{"publication_date": "2024-11-12"}],
        "currency_review_due": "2025-11-11",
    }
    result = regulatory_currency(pkg, "2026-12-14")
    assert result["status"] == "stale"
    assert result["age_days"] == (date(2026, 12, 14) - date(2024, 11, 12)).days
    assert "2025-11-11" in result["reason"]


def test_currency_current_on_or_before_review_due():
    pkg = {
        "sources": [{"publication_date": "2024-11-12"}],
        "currency_review_due": "2025-11-11",
    }
    result = regulatory_currency(pkg, "2025-11-11")
    assert result["status"] == "current"


def test_currency_unknown_for_unparseable_today():
    result = regulatory_currency(make_eap_package(), "not-a-date")
    assert result["status"] == "unknown"
    assert result["age_days"] is None


# --- verify_source_files + shipped 234 package re-verification -------------------


def test_verify_source_files_shipped_targets_all_true():
    pkg = load_package(TARGETS_PATH)
    results = verify_source_files(pkg, SHIPPED_DIR)
    assert set(results) == {s["source_id"] for s in pkg["sources"]}
    assert all(results.values()) is True


def test_verify_source_files_detects_checksum_tampering():
    pkg = load_package(TARGETS_PATH)
    tampered = copy.deepcopy(pkg)
    tampered["sources"][0]["checksum"] = "f" * 64
    results = verify_source_files(tampered, SHIPPED_DIR)
    assert results[tampered["sources"][0]["source_id"]] is False


def test_shipped_234_package_still_validates():
    pkg = load_package(TARGETS_PATH)
    assert validate_package(pkg) == []
    assert len(pkg["targets"]) == 234
    assert pkg["activation_ready"] is True


def test_shipped_234_package_male_plus_female_equals_total():
    pkg = load_package(TARGETS_PATH)
    by_key = {
        (t["sector"], t["occupational_level"], t["group"]): t["target_percent"]
        for t in pkg["targets"]
    }
    checked = 0
    for (sector, level, group), total in by_key.items():
        if group != "Designated groups — Total":
            continue
        male = by_key[(sector, level, "Designated groups — Male")]
        female = by_key[(sector, level, "Designated groups — Female")]
        assert male + female == pytest.approx(total, abs=1e-9)
        checked += 1
    assert checked == 18 * 4


def test_shipped_packages_are_valid_json_on_disk():
    for path in (TARGETS_PATH, EAP_PATH):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict)
