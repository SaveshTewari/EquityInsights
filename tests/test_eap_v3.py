"""v0.3 EEA8/EAP: completed QLFS Q3 2024 cross-tabulations (CEE 25th report).

The shipped ``za-eea8-eap-2024q3.json`` remains the incomplete marginals-only
package: structurally valid (``validate_eap_package(...) == []``) but refused
for activation while its 116 ``not_retrieved`` stubs remain, each carrying a
null percentage (missing is never 0).  The completed superseding package
``za-eea8-eap-2024q3-complete.json`` encodes the EEA8 race x gender profile
as published in the Commission for Employment Equity 25th Annual Report
2024/25, section 6, Tables 1-2 (Stats SA QLFS Quarter 3: 2024): national
records are shares of the national EAP, provincial records are
within-province shares of the regional EAP (different denominator from the
provincial marginals in the incomplete package - see record denominators).
"""

from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest

from equity_insights.regulatory.eap import (
    compare_packages,
    load_eap_package,
    validate_eap_package,
    verify_source_files,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SHIPPED_DIR = REPO_ROOT / "regulatory_packages"
INCOMPLETE_PATH = SHIPPED_DIR / "za-eea8-eap-2024q3.json"
COMPLETE_PATH = SHIPPED_DIR / "za-eea8-eap-2024q3-complete.json"

GROUPS = ("Black African", "Coloured", "Indian/Asian", "White")
PROVINCES = (
    "Western Cape", "Eastern Cape", "Northern Cape", "Free State",
    "KwaZulu-Natal", "North West", "Gauteng", "Mpumalanga", "Limpopo",
)


def _by_key(pkg: dict) -> dict[tuple[str, str, str], dict]:
    return {
        (r["geography"], r["population_group"], r["gender"]): r
        for r in pkg["records"]
    }


@pytest.fixture(scope="module")
def incomplete() -> dict:
    return load_eap_package(INCOMPLETE_PATH)


@pytest.fixture(scope="module")
def complete() -> dict:
    return load_eap_package(COMPLETE_PATH)


# --- shipped incomplete package: still validates, still not activatable ------


def test_shipped_2024q3_validates_in_incomplete_status(incomplete):
    assert incomplete["activation_ready"] is False
    assert incomplete["status"] == "incomplete"
    # Structurally valid as an incomplete package.
    assert validate_eap_package(incomplete) == []


def test_shipped_2024q3_activation_refused_while_stubs_remain(incomplete):
    flipped = copy.deepcopy(incomplete)
    flipped["activation_ready"] = True
    errors = validate_eap_package(flipped)
    assert errors
    assert any("activation_ready is true" in e for e in errors)


def test_not_retrieved_records_have_null_percentage_never_zero(incomplete):
    missing = [
        r for r in incomplete["records"]
        if r["verification_status"] == "not_retrieved"
    ]
    assert len(missing) == 116
    assert all(r["percentage"] is None for r in missing)
    assert all(r["percentage"] != 0 for r in incomplete["records"])


def test_shipped_2024q3_marginal_counts_cross_sum_to_published_total(incomplete):
    """Counts embedded in verified denominators sum to the 24,957k total."""

    def count_of(record: dict) -> int:
        m = re.search(r"count ([\d,]+) thousand", record["denominator"])
        assert m, record["denominator"][:80]
        return int(m.group(1).replace(",", ""))

    by_key = _by_key(incomplete)
    national_groups = sum(
        count_of(by_key[("South Africa", g, "Both sexes")]) for g in GROUPS
    )
    assert national_groups == 24957
    sexes = (
        count_of(by_key[("South Africa", "All population groups", "Women")])
        + count_of(by_key[("South Africa", "All population groups", "Men")])
    )
    assert sexes == 24957
    provinces = sum(
        count_of(by_key[(p, "All population groups", "Both sexes")])
        for p in PROVINCES
    )
    assert provinces == 24957
    # And the published percentages are those counts over 24,957k, to 1 dp.
    for g in GROUPS:
        pct = count_of(by_key[("South Africa", g, "Both sexes")]) / 24957 * 100
        assert by_key[("South Africa", g, "Both sexes")]["percentage"] == (
            round(pct + 1e-9, 1)
        )


def test_shipped_2024q3_verified_sources_match_stored_files(incomplete):
    results = verify_source_files(incomplete, SHIPPED_DIR)
    verified_ids = {
        s["source_id"] for s in incomplete["sources"]
        if s["verification_status"] == "verified"
    }
    assert verified_ids
    for source_id in verified_ids:
        assert results[source_id] is True
    # CEE source was not retrieved at v0.2: no checksum, verifies False.
    assert results["cee-annual-report-eea8-demographic-profile"] is False


# --- completed package --------------------------------------------------------


def test_completed_package_validates_and_is_activation_ready(complete):
    assert complete["kind"] == "eap_reference"
    assert complete["activation_ready"] is True
    assert complete["status"] == "verified"
    assert validate_eap_package(complete) == []
    assert len(complete["records"]) == 150
    assert all(
        r["verification_status"] == "verified" for r in complete["records"]
    )
    assert all(
        isinstance(r["percentage"], (int, float)) for r in complete["records"]
    )
    assert all(s["checksum"].strip() for s in complete["sources"])


def test_completed_package_sources_match_stored_files(complete):
    results = verify_source_files(complete, SHIPPED_DIR)
    assert set(results) == {s["source_id"] for s in complete["sources"]}
    assert all(results.values()) is True


def test_completed_package_activation_refused_if_a_record_regresses(complete):
    regressed = copy.deepcopy(complete)
    regressed["records"][0]["verification_status"] = "not_retrieved"
    regressed["records"][0]["percentage"] = None
    errors = validate_eap_package(regressed)
    assert any("activation_ready is true" in e for e in errors)


def test_completed_national_cross_tab_cross_sums(complete):
    by_key = _by_key(complete)
    # Men + Women = Both sexes for every national group and the all-groups row.
    for group in GROUPS + ("All population groups",):
        men = by_key[("South Africa", group, "Men")]["percentage"]
        women = by_key[("South Africa", group, "Women")]["percentage"]
        both = by_key[("South Africa", group, "Both sexes")]["percentage"]
        assert men + women == pytest.approx(both, abs=0.05)
    # Group shares sum to the national total; gender totals partition it.
    assert sum(
        by_key[("South Africa", g, "Both sexes")]["percentage"] for g in GROUPS
    ) == pytest.approx(100.0, abs=0.05)
    assert by_key[("South Africa", "All population groups", "Both sexes")][
        "percentage"
    ] == 100.0


def test_completed_national_totals_agree_with_qlfs_marginals(complete, incomplete):
    """CEE national totals == shares computed from QLFS Q3 2024 counts."""
    complete_by_key = _by_key(complete)
    incomplete_by_key = _by_key(incomplete)
    for g in GROUPS:
        assert (
            complete_by_key[("South Africa", g, "Both sexes")]["percentage"]
            == incomplete_by_key[("South Africa", g, "Both sexes")]["percentage"]
        )
    for gender in ("Men", "Women"):
        assert (
            complete_by_key[("South Africa", "All population groups", gender)][
                "percentage"
            ]
            == incomplete_by_key[("South Africa", "All population groups", gender)][
                "percentage"
            ]
        )
    # The previously-stubbed national race x gender cells are now filled.
    for g in GROUPS:
        for gender in ("Men", "Women"):
            assert incomplete_by_key[("South Africa", g, gender)][
                "percentage"
            ] is None
            assert isinstance(
                complete_by_key[("South Africa", g, gender)]["percentage"],
                (int, float),
            )


def test_completed_provincial_within_province_cross_sums(complete):
    by_key = _by_key(complete)
    for prov in PROVINCES:
        # Within-province: group Both-sex shares sum to 100.
        assert sum(
            by_key[(prov, g, "Both sexes")]["percentage"] for g in GROUPS
        ) == pytest.approx(100.0, abs=0.05)
        # Men/Women group shares sum to the published all-groups gender share.
        for gender in ("Men", "Women"):
            assert sum(
                by_key[(prov, g, gender)]["percentage"] for g in GROUPS
            ) == pytest.approx(
                by_key[(prov, "All population groups", gender)]["percentage"],
                abs=0.05,
            )
        # Men + Women = Both within every provincial group row.
        for g in GROUPS + ("All population groups",):
            assert (
                by_key[(prov, g, "Men")]["percentage"]
                + by_key[(prov, g, "Women")]["percentage"]
            ) == pytest.approx(
                by_key[(prov, g, "Both sexes")]["percentage"], abs=0.15
            )
        assert by_key[(prov, "All population groups", "Both sexes")][
            "percentage"
        ] == 100.0


def test_completed_provincial_denominator_is_within_province(complete, incomplete):
    """Same-shaped key, different denominator: documented, not merged."""
    complete_by_key = _by_key(complete)
    incomplete_by_key = _by_key(incomplete)
    for prov in PROVINCES:
        rec = complete_by_key[(prov, "All population groups", "Both sexes")]
        assert rec["percentage"] == 100.0
        assert "within" in rec["denominator"]
        # Incomplete package encodes the province's share of the NATIONAL EAP.
        assert incomplete_by_key[(prov, "All population groups", "Both sexes")][
            "percentage"
        ] != 100.0


def test_completed_package_supersedes_incomplete_diff(complete, incomplete):
    diff = compare_packages(incomplete, complete)
    changed_keys = {c["key"] for c in diff["changed"]}
    # National marginals unchanged (same denominator, same values)...
    assert "South Africa|Black African|Both sexes" not in changed_keys
    assert "South Africa|All population groups|Women" not in changed_keys
    # ...while provincial all-groups Both-sexes keys changed denominator
    # (national share -> within-province total), which the diff surfaces.
    assert "Gauteng|All population groups|Both sexes" in changed_keys
    # Previously stubbed cells are filled, not removed.
    assert "South Africa|Black African|Men" in {
        c["key"] for c in diff["changed"]
    }
    assert diff["removed"] == []
    # Identity diff is empty.
    assert compare_packages(complete, copy.deepcopy(complete)) == {
        "added": [],
        "removed": [],
        "changed": [],
    }
