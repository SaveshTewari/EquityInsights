"""v0.3 regulatory QA: effective dates, update reports, shipped integrity.

Hand-built fixtures plus the shipped packages in ``regulatory_packages/``.
No statutory value is asserted from memory: shipped-data assertions
re-derive counts/checksums from the package files and stored PDFs.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from equity_insights.regulatory.currency import effective_status, regulatory_currency
from equity_insights.regulatory.eap import validate_eap_package, verify_source_files
from equity_insights.regulatory.registry import load_package
from equity_insights.regulatory.update_report import (
    build_update_report,
    unresolved_questions,
)
from equity_insights.regulatory.validate import validate_package

REPO_ROOT = Path(__file__).resolve().parents[1]
SHIPPED_DIR = REPO_ROOT / "regulatory_packages"
TARGETS_PATH = SHIPPED_DIR / "za-ee-sectoral-targets-2025.json"
EAP_PATH = SHIPPED_DIR / "za-eea8-eap-2024q3.json"
ACTIVE_PATH = SHIPPED_DIR / "active.json"


def make_amendment_act_package() -> dict:
    """Minimal package whose only source is the Amendment Act."""
    return {
        "package_id": "test-amendment-act-package",
        "sources": [
            {
                "source_id": "employment-equity-amendment-act-4-of-2022",
                "title": "Employment Equity Amendment Act, 2022 (Act No. 4 of 2022)",
                "effective_date": "2025-01-01",
                "effective_date_basis": (
                    "Proclamation Notice 231 of 2024, Gazette 51684 "
                    "(2024-11-28): listed sections including s15A commenced "
                    "1 Jan 2025."
                ),
                "publication_date": "2023-04-14",
            }
        ],
    }


def make_targets_package(package_id: str = "test-targets") -> dict:
    return {
        "package_id": package_id,
        "version": "1",
        "jurisdiction": "ZA",
        "title": "Hand-built targets package",
        "activation_ready": True,
        "status": "verified",
        "sources": [
            {
                "source_id": "test-source",
                "title": "Test source",
                "url": "https://www.gov.za/test.pdf",
                "publication_date": "2025-04-15",
                "effective_date": "2025-04-15",
                "checksum": "0" * 64,
                "verification_status": "verified",
            }
        ],
        "targets": [
            {"sector": "S1", "occupational_level": "L1", "group": "G1",
             "target_percent": 10.0, "verification_status": "verified"},
            {"sector": "S1", "occupational_level": "L1", "group": "G2",
             "target_percent": 20.0, "verification_status": "verified"},
        ],
    }


# --- effective_status -----------------------------------------------------------


def test_effective_status_before_amendment_act_commencement():
    result = effective_status(make_amendment_act_package(), "2024-12-31")
    assert result["status"] == "not_yet_effective"
    assert result["effective_dates"] == ["2025-01-01"]
    assert "2025-01-01" in result["basis"]
    assert "51684" in result["basis"]


def test_effective_status_on_and_after_amendment_act_commencement():
    pkg = make_amendment_act_package()
    for today in ("2025-01-01", "2025-01-02", "2026-12-14"):
        result = effective_status(pkg, today)
        assert result["status"] == "in_force", today
        assert result["effective_dates"] == ["2025-01-01"]


def test_effective_status_shipped_targets_package():
    pkg = load_package(TARGETS_PATH)
    amendment = [
        s for s in pkg["sources"]
        if s["source_id"] == "employment-equity-amendment-act-4-of-2022"
    ]
    assert amendment and amendment[0]["effective_date"] == "2025-01-01"

    before = effective_status(pkg, "2024-12-31")
    assert before["status"] == "not_yet_effective"
    assert "2025-01-01" in before["effective_dates"]
    assert "2025-04-15" in before["effective_dates"]

    # Package-level rule: not fully in force until the latest documented
    # source effective date (the 2025-04-15 Determination/Regulations).
    between = effective_status(pkg, "2025-01-01")
    assert between["status"] == "not_yet_effective"

    after = effective_status(pkg, "2026-12-14")
    assert after["status"] == "in_force"
    assert after["effective_dates"] == ["2025-01-01", "2025-04-15"]
    # The 1998 Act source documents no effective_date and is excluded, named.
    assert "employment-equity-act-55-of-1998-as-published" in after["basis"]


def test_effective_status_unknown_cases():
    assert effective_status({}, "2026-12-14")["status"] == "unknown"
    assert effective_status({}, "2026-12-14")["effective_dates"] == []
    undated = {"sources": [{"source_id": "x", "effective_date": ""}]}
    result = effective_status(undated, "2026-12-14")
    assert result["status"] == "unknown"
    assert effective_status(make_amendment_act_package(), "not-a-date")["status"] == "unknown"
    assert effective_status("not-a-package", "2026-12-14")["status"] == "unknown"


def test_regulatory_currency_backward_compatible():
    # v0.2 behaviour is unchanged by the v0.3 addition.
    assert regulatory_currency({}, "2026-12-14")["status"] == "unknown"
    targets = load_package(TARGETS_PATH)
    result = regulatory_currency(targets, "2026-12-14")
    assert result["status"] == "unknown"  # no currency_review_due recorded
    assert result["age_days"] is not None
    eap = load_package(EAP_PATH)
    stale = regulatory_currency(eap, "2026-12-14")
    assert stale["status"] == "stale"  # currency_review_due 2025-11-11
    assert "2025-11-11" in stale["reason"]


# --- build_update_report ----------------------------------------------------------


def test_build_update_report_one_changed_target_requires_review():
    old = make_targets_package("old-pkg")
    new = copy.deepcopy(old)
    new["package_id"] = "new-pkg"
    new["targets"][1]["target_percent"] = 25.0

    report = build_update_report(old, new, "2026-12-14")

    assert report["generated"] == "2026-12-14"
    assert report["package_ids"] == {"old": "old-pkg", "new": "new-pkg"}
    assert report["recommendation"] == "review_required"
    assert report["changes"]["added"] == []
    assert report["changes"]["removed"] == []
    assert report["changes"]["changed"] == [
        {"key": "S1|L1|G2", "old": 20.0, "new": 25.0}
    ]
    assert report["currency_old"]["status"] == regulatory_currency(old, "2026-12-14")["status"]
    assert report["currency_new"]["status"] == regulatory_currency(new, "2026-12-14")["status"]
    assert report["notes"]
    assert any("never activates" in note for note in report["notes"])
    json.dumps(report)  # must be JSON serializable


def test_build_update_report_identical_packages_no_change():
    old = make_targets_package()
    report = build_update_report(old, copy.deepcopy(old), "2026-12-14")
    assert report["recommendation"] == "no_change_detected"
    assert report["changes"] == {"added": [], "removed": [], "changed": []}
    json.dumps(report)


def test_build_update_report_identical_shipped_package_no_change():
    pkg = load_package(TARGETS_PATH)
    report = build_update_report(pkg, copy.deepcopy(pkg), "2026-12-14")
    assert report["recommendation"] == "no_change_detected"
    assert report["package_ids"] == {
        "old": "za-ee-sectoral-targets-2025",
        "new": "za-ee-sectoral-targets-2025",
    }


def test_build_update_report_insufficient_information():
    report = build_update_report({}, {}, "2026-12-14")
    assert report["recommendation"] == "insufficient_information"
    report = build_update_report(None, None, "2026-12-14")
    assert report["recommendation"] == "insufficient_information"
    report = build_update_report(
        make_targets_package(), make_targets_package(), "not-a-date"
    )
    assert report["recommendation"] == "insufficient_information"
    assert report["generated"] == "not-a-date"
    json.dumps(report)


def test_build_update_report_added_and_removed_require_review():
    old = make_targets_package("old-pkg")
    new = copy.deepcopy(old)
    new["targets"].pop(0)
    new["targets"].append(
        {"sector": "S2", "occupational_level": "L1", "group": "G1",
         "target_percent": 5.0, "verification_status": "verified"}
    )
    report = build_update_report(old, new, "2026-12-14")
    assert report["recommendation"] == "review_required"
    assert report["changes"]["added"] == ["S2|L1|G1"]
    assert report["changes"]["removed"] == ["S1|L1|G1"]


# --- unresolved_questions ---------------------------------------------------------


def test_unresolved_questions_non_empty_and_json_serializable():
    questions = unresolved_questions()
    assert isinstance(questions, list)
    assert len(questions) >= 3
    for entry in questions:
        assert set(entry) == {"question", "why_it_matters", "what_would_resolve"}
        assert all(isinstance(value, str) and value.strip() for value in entry.values())
    json.dumps(questions)
    # Documented topics must be present.
    joined = " ".join(q["question"] + " " + q["why_it_matters"] for q in questions)
    assert "Part B" in joined
    assert "CEE" in joined
    assert "QLFS" in joined or "vintage" in joined.lower()


def test_unresolved_questions_returns_fresh_copies():
    first = unresolved_questions()
    first[0]["question"] = "mutated"
    assert unresolved_questions()[0]["question"] != "mutated"


# --- shipped packages: validation, checksums, arithmetic, active ------------------


def test_shipped_packages_validate_with_appropriate_validator():
    targets_pkg = load_package(TARGETS_PATH)
    assert validate_package(targets_pkg) == []
    assert targets_pkg["activation_ready"] is True
    assert len(targets_pkg["targets"]) == 234

    eap_pkg = load_package(EAP_PATH)
    assert validate_eap_package(eap_pkg) == []
    assert eap_pkg["activation_ready"] is False  # incomplete by design
    assert len(eap_pkg["records"]) == 132


def test_shipped_packages_verified_source_checksums_verify_true():
    for path, validator in ((TARGETS_PATH, validate_package), (EAP_PATH, validate_eap_package)):
        pkg = load_package(path)
        assert validator(pkg) == []
        results = verify_source_files(pkg, SHIPPED_DIR)
        verified_ids = {
            s["source_id"] for s in pkg["sources"]
            if s["verification_status"] == "verified"
        }
        assert verified_ids
        for source_id in verified_ids:
            assert results[source_id] is True, (path, source_id)


def test_shipped_targets_234_male_plus_female_equals_total():
    pkg = load_package(TARGETS_PATH)
    assert len(pkg["targets"]) == 234
    assert len({t["sector"] for t in pkg["targets"]}) == 18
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


def test_active_json_points_at_shipped_targets_package():
    active = json.loads(ACTIVE_PATH.read_text(encoding="utf-8"))
    assert active["active_package_id"] == "za-ee-sectoral-targets-2025"
    pkg = load_package(TARGETS_PATH)
    assert pkg["package_id"] == active["active_package_id"]
    assert len(pkg["targets"]) == 234
