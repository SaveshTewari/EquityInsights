"""Independent QA (v0.3) — regulatory packages, hand/recomputed expectations.

Every figure below is recomputed from the shipped JSON / PDFs on disk (no
statutory value is taken from memory): 234-target arithmetic is rebuilt
from the JSON cells, PDF SHA-256s are recomputed from the stored files and
compared with the package records, and the proclamation checksum is parsed
loosely from REGULATORY_SOURCES.md (fallback: existence + %PDF header).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import warnings
from datetime import date
from pathlib import Path

import pytest

from equity_insights.core.workforce import PeriodAssumptions, forecast_workforce
from equity_insights.regulatory import (
    load_package,
    package_checksum,
    regulatory_currency,
    validate_eap_package,
    validate_package,
)
from equity_insights.regulatory.registry import activate_package
from equity_insights.stats.montecarlo import SimulationConfig, simulate_workforce

REPO_ROOT = Path(__file__).resolve().parents[1]
PKG_DIR = REPO_ROOT / "regulatory_packages"
SOURCES_DIR = PKG_DIR / "sources"
TARGETS_PATH = PKG_DIR / "za-ee-sectoral-targets-2025.json"
EAP_PATH = PKG_DIR / "za-eea8-eap-2024q3.json"
MD_PATH = REPO_ROOT / "REGULATORY_SOURCES.md"

DISABILITY_LEVEL = "Disability only"
DISABILITY_GROUP = "Persons with disabilities — All"
MALE = "Designated groups — Male"
FEMALE = "Designated groups — Female"
TOTAL = "Designated groups — Total"
FOUR_LEVELS = (
    "Top Management",
    "Senior Management",
    "Professionally Qualified & Middle Management",
    "Skilled Technical",
)
# source_id fragment -> stored filename (from REGULATORY_SOURCES.md §§1-4).
EXPECTED_SOURCE_FILES = {
    "52514": "52514gon6124.pdf",
    "52515": "52515gon6125.pdf",
    "amendment-act-4-of-2022": "employment-equity-amendment-act-4-2022.pdf",
    "act-55-of-1998": "employment-equity-act-55-1998-a55-98ocr.pdf",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@pytest.fixture(scope="module")
def targets_pkg() -> dict:
    return load_package(TARGETS_PATH)


@pytest.fixture(scope="module")
def eap_pkg() -> dict:
    return json.loads(EAP_PATH.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 234-target package
# ---------------------------------------------------------------------------

def test_targets_count_18_sectors_13_each(targets_pkg):
    targets = targets_pkg["targets"]
    assert len(targets) == 234  # 18 sectors x 13 rows (12 designated + disability)
    sectors = {t["sector"] for t in targets}
    assert len(sectors) == 18
    counts: dict[str, int] = {}
    for t in targets:
        counts[t["sector"]] = counts.get(t["sector"], 0) + 1
    assert set(counts.values()) == {13}
    # Group census: 72 Male + 72 Female + 72 Total + 18 disability.
    groups: dict[str, int] = {}
    for t in targets:
        groups[t["group"]] = groups.get(t["group"], 0) + 1
    assert groups == {MALE: 72, FEMALE: 72, TOTAL: 72, DISABILITY_GROUP: 18}
    levels: dict[str, int] = {}
    for t in targets:
        levels[t["occupational_level"]] = levels.get(t["occupational_level"], 0) + 1
    assert levels == {**{lvl: 54 for lvl in FOUR_LEVELS}, DISABILITY_LEVEL: 18}


def test_targets_every_percent_in_0_100_and_numeric(targets_pkg):
    for t in targets_pkg["targets"]:
        v = t["target_percent"]
        assert not isinstance(v, bool), t
        assert isinstance(v, (int, float)), t
        assert 0.0 <= float(v) <= 100.0, t


def test_targets_male_plus_female_equals_total_all_72_cells(targets_pkg):
    by_key = {
        (t["sector"], t["occupational_level"], t["group"]): float(t["target_percent"])
        for t in targets_pkg["targets"]
    }
    checked = 0
    for sector in {t["sector"] for t in targets_pkg["targets"]}:
        for level in FOUR_LEVELS:
            male = by_key[(sector, level, MALE)]
            female = by_key[(sector, level, FEMALE)]
            total = by_key[(sector, level, TOTAL)]
            # Hand recomputation from the three JSON cells (1-decimal data).
            assert abs((male + female) - total) < 1e-9, (sector, level, male, female, total)
            checked += 1
    assert checked == 72  # 18 sectors x 4 levels


def test_targets_disability_rows_all_exactly_3pct(targets_pkg):
    rows = [t for t in targets_pkg["targets"] if t["group"] == DISABILITY_GROUP]
    assert len(rows) == 18
    assert {t["sector"] for t in rows} == {t["sector"] for t in targets_pkg["targets"]}
    for t in rows:
        assert t["occupational_level"] == DISABILITY_LEVEL
        assert float(t["target_percent"]) == 3.0


def test_targets_no_duplicate_keys_and_structured(targets_pkg):
    keys = [(t["sector"], t["occupational_level"], t["group"]) for t in targets_pkg["targets"]]
    assert len(keys) == len(set(keys)) == 234


def test_targets_validate_package_empty(targets_pkg):
    assert validate_package(targets_pkg) == []
    assert targets_pkg["activation_ready"] is True


def test_targets_checksum_stable_across_loads():
    # registry exposes package_checksum; tolerate a `checksum` alias too.
    import equity_insights.regulatory.registry as registry

    fn = getattr(registry, "package_checksum", None) or getattr(registry, "checksum", None)
    assert callable(fn), "registry has neither package_checksum nor checksum"
    first = fn(load_package(TARGETS_PATH))
    second = fn(load_package(TARGETS_PATH))
    # Also via a raw json load (key order on disk must not matter: sorted keys).
    third = fn(json.loads(TARGETS_PATH.read_text(encoding="utf-8")))
    assert first == second == third
    assert isinstance(first, str) and len(first) == 64
    int(first, 16)  # hex


# ---------------------------------------------------------------------------
# Stored PDF checksums vs package records
# ---------------------------------------------------------------------------

def test_targets_package_source_pdfs_sha256_match_records(targets_pkg):
    sources = {s["source_id"]: s for s in targets_pkg["sources"]}
    assert len(sources) >= 4
    matched = 0
    for fragment, filename in EXPECTED_SOURCE_FILES.items():
        path = SOURCES_DIR / filename
        assert path.is_file(), f"stored source PDF missing: {path}"
        assert path.read_bytes()[:5] == b"%PDF-", filename
        recomputed = _sha256(path)
        ids = [sid for sid in sources if fragment in sid]
        assert len(ids) == 1, (fragment, ids)
        recorded = sources[ids[0]]["checksum"].strip().lower()
        assert recomputed == recorded, (filename, ids[0], recomputed, recorded)
        matched += 1
    assert matched == 4


def _proclamation_sha_candidates_from_md() -> list[str]:
    """Loose parse: SHA-256 row shortly after a 'Local file' line naming the PDF."""
    if not MD_PATH.is_file():
        return []
    text = MD_PATH.read_text(encoding="utf-8", errors="replace")
    candidates: list[str] = []
    for m in re.finditer(r"51684proc231\.pdf", text):
        window = text[max(0, m.start() - 200): m.start() + 800]
        if "Local file" not in window and "local file" not in window.lower():
            continue
        for sha in re.findall(r"\b[0-9a-f]{64}\b", window):
            if sha not in candidates:
                candidates.append(sha)
    return candidates


def test_proclamation_pdf_exists_and_md_checksum_agrees():
    path = SOURCES_DIR / "51684proc231.pdf"
    assert path.is_file(), "proclamation PDF 51684proc231.pdf missing"
    # Real PDF header (not a placeholder / HTML error page).
    assert path.read_bytes()[:5] == b"%PDF-"
    recomputed = _sha256(path)
    candidates = _proclamation_sha_candidates_from_md()
    if candidates:
        if recomputed not in candidates:
            # Per brief: do not hard-fail on loose doc parsing; surface it.
            warnings.warn(
                f"REGULATORY_SOURCES.md proclamation SHA candidates {candidates!r} "
                f"do not include recomputed {recomputed!r} (file starts with %PDF-)",
                UserWarning,
                stacklevel=2,
            )
        else:
            assert recomputed in candidates
    # Absent parsed candidate: existence + header above is the assertion.


# ---------------------------------------------------------------------------
# EAP 2024q3 package
# ---------------------------------------------------------------------------

def test_eap_activation_ready_is_false(eap_pkg):
    assert eap_pkg["activation_ready"] is False
    assert eap_pkg.get("status") == "incomplete"


def test_eap_not_retrieved_percentages_are_none_never_zero(eap_pkg):
    missing = [r for r in eap_pkg["records"] if r["verification_status"] == "not_retrieved"]
    assert missing, "expected not_retrieved stubs in shipped EAP package"
    for r in missing:
        assert r["percentage"] is None, r  # missing != 0
    assert len(missing) == 116


def test_eap_verified_marginals_within_0_100(eap_pkg):
    verified = [r for r in eap_pkg["records"] if r["verification_status"] == "verified"]
    assert len(verified) == 16
    for r in verified:
        v = r["percentage"]
        assert isinstance(v, (int, float)) and not isinstance(v, bool), r
        assert 0.0 <= float(v) <= 100.0, r


def test_eap_validate_does_not_crash_and_pins_landed_semantics(eap_pkg):
    errors = validate_eap_package(eap_pkg)  # must not raise
    assert isinstance(errors, list)
    # Landed semantics (eap.py docstring): activation_ready=False package may
    # be structurally valid -> []. Pin actual: [] for the shipped package.
    # If errors ever appear they must be incomplete/activation-related only.
    for e in errors:
        assert "activation_ready" in e or "not_retrieved" in e or "verified" in e, e
    assert errors == []


def test_eap_flipped_activation_ready_is_refused_by_validator(eap_pkg):
    flipped = copy.deepcopy(eap_pkg)
    flipped["activation_ready"] = True
    errors = validate_eap_package(flipped)
    assert errors, "activation_ready=True with not_retrieved records must error"
    assert any("activation_ready is true" in e for e in errors)


def test_eap_registry_activation_refused(tmp_path, eap_pkg):
    # Copy into a temp registry dir: never touch the shipped active.json.
    shutil.copyfile(EAP_PATH, tmp_path / EAP_PATH.name)
    package_id = eap_pkg["package_id"]
    try:
        activate_package(package_id, tmp_path)
    except ValueError:
        return  # expected refusal path (validation and/or activation_ready)
    except Exception as exc:  # pragma: no cover - diagnostic
        pytest.fail(f"registry activation raised {type(exc).__name__}, expected ValueError: {exc}")
    pytest.fail(
        "registry activation of the incomplete EAP package succeeded; "
        "owner: equity_insights/regulatory/registry.py (activate_package)"
    )


def test_eap_currency_is_stale_never_blindly_current(eap_pkg):
    # currency_review_due on shipped EAP package is 2025-11-11; at
    # 2026-12-14 landed semantics (currency.py) must be "stale".
    assert eap_pkg.get("currency_review_due") == "2025-11-11"
    result = regulatory_currency(eap_pkg, "2026-12-14")
    assert result["status"] in ("stale", "unknown"), result
    assert result["status"] == "stale", result
    assert result["status"] != "current"
    # age_days hand check: latest source publication_date is 2025-04-15
    # (Gazette 52515), vs CEE source (blank) and QLFS 2024-11-12.
    expected_age = (date(2026, 12, 14) - date(2025, 4, 15)).days
    assert result["age_days"] == expected_age
    assert "2025-11-11" in result["reason"]


# ---------------------------------------------------------------------------
# Historical reproducibility (compact re-asserts, core + MC)
# ---------------------------------------------------------------------------

def _pa(**kw):
    return PeriodAssumptions(
        voluntary_turnover_rate=kw.get("vr", 0.10),
        involuntary_turnover_rate=kw.get("ir", 0.02),
        retirement_rate=kw.get("rr", 0.01),
        recruitment_by_level=dict(kw.get("recruitment") or {}),
        promotions=dict(kw.get("promotions") or {}),
    )


def test_forecast_fixed_assumptions_twice_identical():
    opening = {"A": 200.0, "B": 80.0}
    periods = [
        _pa(recruitment={"A": 10, "B": 5}, promotions={("A", "B"): 4}),
        _pa(vr=0.05, recruitment={"A": 8, "B": 2}),
    ]
    r1 = forecast_workforce(dict(opening), periods)
    # Fresh equal assumptions (not the same objects).
    periods2 = [
        _pa(recruitment={"A": 10, "B": 5}, promotions={("A", "B"): 4}),
        _pa(vr=0.05, recruitment={"A": 8, "B": 2}),
    ]
    r2 = forecast_workforce(dict(opening), periods2)
    assert r1 == r2
    assert [rec.closing_total for rec in r1.records] == [rec.closing_total for rec in r2.records]
    assert r1.closing_by_level == r2.closing_by_level


def test_monte_carlo_seed_repeat_identical_compact():
    base = _pa(recruitment={"A": 20, "B": 5}, promotions={("A", "B"): 10})
    cfg1 = SimulationConfig(n_sims=100, seed=7, turnover_sd=0.02,
                            recruitment_sd_fraction=0.15, n_periods=3)
    cfg2 = SimulationConfig(n_sims=100, seed=7, turnover_sd=0.02,
                            recruitment_sd_fraction=0.15, n_periods=3)
    r1 = simulate_workforce({"A": 500, "B": 200}, base, cfg1)
    r2 = simulate_workforce({"A": 500, "B": 200}, base, cfg2)
    assert [p.closing_total_p50 for p in r1.periods] == [p.closing_total_p50 for p in r2.periods]
    assert [p.closing_total_mean for p in r1.periods] == [p.closing_total_mean for p in r2.periods]
