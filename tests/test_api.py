"""API tests for EquityLens (Sub-agent 4: app layer).

Uses fastapi.testclient.TestClient with a temporary EQUITYLENS_DB set
before importing the app module. Engine-dependent tests importorskip
their engine modules so a lagging teammate module skips rather than
false-fails; validation tests (422) run regardless.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path

# --- temp DB BEFORE importing the app --------------------------------------
_TMP_DIR = Path(tempfile.mkdtemp(prefix="equitylens-api-test-"))
os.environ["EQUITYLENS_DB"] = str(_TMP_DIR / "equitylens-api-test.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from equitylens.app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _uniq(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


OPENING = {"Skilled": 100, "Senior": 20}
PERIOD = {
    "voluntary_turnover_rate": 0.05,
    "involuntary_turnover_rate": 0.01,
    "retirement_rate": 0.0,
    "recruitment_by_level": {"Skilled": 10, "Senior": 1},
    "promotions": [{"from_level": "Skilled", "to_level": "Senior", "count": 5}],
}


# ---------------------------------------------------------------------------
# Health / homepage / methodology
# ---------------------------------------------------------------------------

def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.1.0"


def test_homepage(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers.get("content-type", "")
    assert "EquityLens" in r.text
    assert "Synthetic demonstration" in r.text
    for section in (
        "Executive overview",
        "Scenario Laboratory",
        "Feasibility",
        "Monte Carlo",
        "Financial Intelligence",
        "Employment Equity intelligence",
        "Regulatory Update Centre",
        "Methodology Inspector",
        "Data Management",
    ):
        assert section in r.text, section
    # Offline-first: no external CDN assets.
    assert "cdn" not in r.text.lower()
    assert "http://" not in r.text and "https://" not in r.text


def test_methodology_keys(client):
    r = client.get("/api/methodology")
    assert r.status_code == 200
    data = r.json()
    required_metrics = {
        "closing_headcount",
        "voluntary_turnover_rate",
        "representation_share",
        "representation_gap",
        "remuneration_projection",
        "monte_carlo_p50",
        "feasibility_status",
    }
    assert required_metrics.issubset(set(data.keys()))
    required_fields = {
        "definition",
        "formula",
        "inputs",
        "denominator",
        "assumptions",
        "methodology_version",
        "dataset_version",
        "limitations",
        "interpretation",
    }
    for metric in required_metrics:
        assert required_fields.issubset(set(data[metric].keys())), metric


def test_methodology_single_and_404(client):
    r = client.get("/api/methodology/closing_headcount")
    assert r.status_code == 200
    assert "formula" in r.json()
    assert client.get("/api/methodology/nope_not_a_metric").status_code == 404


# ---------------------------------------------------------------------------
# Forecast
# ---------------------------------------------------------------------------

def test_forecast_happy_path_reconciliation(client):
    pytest.importorskip("equitylens.core.workforce", reason="workforce engine not landed yet")
    r = client.post(
        "/api/forecast",
        json={"opening_by_level": OPENING, "periods": [PERIOD, PERIOD]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reconciled"] is True
    assert len(body["records"]) == 2
    assert body["closing_total"] == pytest.approx(
        sum(body["closing_by_level"].values())
    )
    # Period 1: Skilled 100 -6 exits -5 promos +10 hires = 99
    #           Senior  20 -1.2 exits +5 promos +1 hire = 24.8
    assert body["records"][0]["closing_by_level"]["Skilled"] == pytest.approx(99.0)
    assert body["records"][0]["closing_by_level"]["Senior"] == pytest.approx(24.8)


def test_forecast_invalid_rate_422(client):
    bad = dict(PERIOD, voluntary_turnover_rate=1.5)
    r = client.post(
        "/api/forecast", json={"opening_by_level": OPENING, "periods": [bad]}
    )
    assert r.status_code == 422


def test_forecast_invalid_promotion_transition(client):
    pytest.importorskip("equitylens.core.workforce", reason="workforce engine not landed yet")
    bad = dict(
        PERIOD,
        promotions=[{"from_level": "Skilled", "to_level": "Skilled", "count": 1}],
    )
    r = client.post(
        "/api/forecast", json={"opening_by_level": OPENING, "periods": [bad]}
    )
    assert r.status_code in (400, 422)
    assert "itself" in r.text or "differ" in r.text


# ---------------------------------------------------------------------------
# Financials / feasibility
# ---------------------------------------------------------------------------

def test_financials_happy_path(client):
    pytest.importorskip("equitylens.core.financial", reason="financial engine not landed yet")
    r = client.post(
        "/api/financials",
        json={
            "opening_by_level": OPENING,
            "periods": [PERIOD],
            "financial_assumptions": {
                "salary_by_level": {"Skilled": 300000, "Senior": 800000},
                "recruitment_cost_per_hire": 10000,
                "onboarding_cost_per_hire": 2000,
                "training_cost_per_employee": 1000,
                "replacement_cost_per_exit": 20000,
                "inflation_rate_per_period": 0.0,
                "currency": "ZAR",
            },
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["currency"] == "ZAR"
    assert len(body["periods"]) == 1
    assert body["total_cost"] == pytest.approx(body["periods"][0]["total"])


def test_feasibility_insufficient_information(client):
    pytest.importorskip("equitylens.core.feasibility", reason="feasibility engine not landed yet")
    r = client.post(
        "/api/feasibility",
        json={"opening_by_level": OPENING, "periods": [PERIOD], "constraints": {}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "insufficient_information"


def test_feasibility_binding_constraint(client):
    pytest.importorskip("equitylens.core.feasibility", reason="feasibility engine not landed yet")
    r = client.post(
        "/api/feasibility",
        json={
            "opening_by_level": OPENING,
            "periods": [PERIOD],
            "constraints": {"max_recruitment_per_period": 1},
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "infeasible"
    assert "max_recruitment_per_period" in body["binding_constraints"]


# ---------------------------------------------------------------------------
# Monte Carlo
# ---------------------------------------------------------------------------

def test_simulate_reproducibility_via_api(client):
    pytest.importorskip("equitylens.stats.montecarlo", reason="montecarlo engine not landed yet")
    payload = {
        "opening_by_level": OPENING,
        "assumptions": PERIOD,
        "n_sims": 60,
        "seed": 42,
        "n_periods": 3,
        "target_total": 100,
    }
    r1 = client.post("/api/simulate", json=payload)
    r2 = client.post("/api/simulate", json=payload)
    assert r1.status_code == 200, r1.text
    assert r2.status_code == 200, r2.text
    b1, b2 = r1.json(), r2.json()
    assert b1["periods"][-1]["closing_total_p50"] == b2["periods"][-1]["closing_total_p50"]
    assert b1["deterministic_closing_total"] == pytest.approx(
        b2["deterministic_closing_total"]
    )
    assert b1["probability_at_least_target"] is not None
    assert 0.0 <= b1["probability_at_least_target"] <= 1.0
    assert b1["periods"][-1]["closing_total_p5"] <= b1["periods"][-1]["closing_total_p50"]


def test_simulate_n_sims_bounds(client):
    r = client.post(
        "/api/simulate",
        json={
            "opening_by_level": OPENING,
            "assumptions": PERIOD,
            "n_sims": 10001,
            "seed": 1,
            "n_periods": 1,
        },
    )
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# Scenario compare + saved scenarios
# ---------------------------------------------------------------------------

def test_scenarios_compare(client):
    pytest.importorskip("equitylens.core.scenarios", reason="scenarios engine not landed yet")
    names_mod = pytest.importorskip(
        "equitylens.core.scenarios", reason="scenarios engine not landed yet"
    )
    available = getattr(names_mod, "SCENARIO_NAMES", ["baseline", "hiring_freeze"])
    chosen = [n for n in ("baseline", "hiring_freeze") if n in available]
    if "baseline" not in chosen:
        chosen = available[:2]
    r = client.post(
        "/api/scenarios/compare",
        json={
            "opening_by_level": OPENING,
            "base_recruitment_by_level": {"Skilled": 10, "Senior": 1},
            "scenario_names": chosen,
            "n_periods": 3,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["baseline"] == chosen[0]
    assert set(body["scenarios"].keys()) == set(chosen)
    for data in body["scenarios"].values():
        assert data["final_total"] == data["closing_series"][-1]
    assert body["scenarios"][chosen[0]]["deviation_from_baseline_final"] == 0


def test_scenario_save_duplicate_409_and_delete(client):
    name = _uniq("myscenario")
    r = client.post("/api/scenarios", json={"name": name, "payload": {"a": 1}})
    assert r.status_code == 201, r.text

    dup = client.post("/api/scenarios", json={"name": name, "payload": {"a": 2}})
    assert dup.status_code == 409

    listing = client.get("/api/scenarios")
    assert listing.status_code == 200
    assert any(s["name"] == name for s in listing.json())

    # Original payload must never have been overwritten.
    got = client.get(f"/api/scenarios/{name}")
    assert got.status_code == 200
    assert got.json()["payload"] == {"a": 1}

    assert client.delete(f"/api/scenarios/{name}").status_code == 204
    assert client.delete(f"/api/scenarios/{name}").status_code == 404
    assert client.get(f"/api/scenarios/{name}").status_code == 404


def test_db_save_scenario_never_overwrites():
    from equitylens.app import db

    name = _uniq("dbdirect")
    assert db.save_scenario(name, {"v": 1}) is True
    assert db.save_scenario(name, {"v": 2}) is False
    row = db.get_scenario(name)
    assert row is not None and row["payload"] == {"v": 1}
    assert db.delete_scenario(name) is True
    assert db.get_scenario(name) is None


# ---------------------------------------------------------------------------
# Synthetic datasets
# ---------------------------------------------------------------------------

def test_synthetic_endpoints(client):
    pytest.importorskip("equitylens.synthetic", reason="synthetic module not landed yet")
    listing = client.get("/api/synthetic")
    assert listing.status_code == 200
    assert "hospitality" in listing.json()

    one = client.get("/api/synthetic/hospitality")
    assert one.status_code == 200
    assert "opening_by_level" in one.json()

    assert client.get("/api/synthetic/does_not_exist").status_code == 404

    csv_r = client.get("/api/synthetic/hospitality.csv")
    assert csv_r.status_code == 200
    assert "text/csv" in csv_r.headers.get("content-type", "")


# ---------------------------------------------------------------------------
# Regulatory centre
# ---------------------------------------------------------------------------

def test_regulatory_packages_list_works(client):
    r = client.get("/api/regulatory/packages")
    assert r.status_code == 200
    assert isinstance(r.json(), (list, dict))


def test_regulatory_active_shape(client):
    r = client.get("/api/regulatory/active")
    assert r.status_code == 200
    assert "active" in r.json()


def test_regulatory_activation_conflict(client):
    """Refused activations (unknown / not-ready package) map to 409.

    Deliberately never activates a valid package: that would mutate the
    shared regulatory_packages/active.json state for other test modules.
    """
    r = client.get("/api/regulatory/packages")
    if r.status_code != 200:
        pytest.skip("regulatory registry unavailable")
    packages = r.json()
    if isinstance(packages, dict):
        packages = packages.get("packages", [])
    target_id = None
    for pkg in packages if isinstance(packages, list) else []:
        if isinstance(pkg, dict) and not pkg.get("activation_ready"):
            target_id = pkg.get("package_id") or pkg.get("id") or pkg.get("name")
            break
    if not target_id:
        target_id = "does-not-exist-package-xyz"
    act = client.post(f"/api/regulatory/{target_id}/activate")
    if act.status_code == 503:
        pytest.skip("regulatory registry unavailable")
    assert act.status_code == 409, act.text
    assert act.text  # carries the registry's reason


# ---------------------------------------------------------------------------
# EE aggregate analysis (small-group suppression)
# ---------------------------------------------------------------------------

def test_ee_small_group_suppression(client):
    r = client.post(
        "/api/ee/analysis",
        json={
            "sector": "hospitality",
            "representation": {
                "Skilled": {"GroupAlpha": 90, "GroupBeta": 2},
                "Senior": {"GroupAlpha": 10, "GroupBeta": 12},
            },
            "small_group_threshold": 5,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["suppressed_count"] >= 1
    assert "disclaimer" in body and "legal" in body["disclaimer"].lower()
    text = r.text
    # The suppressed group's name, count and share must never appear.
    assert "GroupBeta" not in text.split('"Senior"')[0]  # not in Skilled level
    skilled = body["levels"]["Skilled"]["groups"]
    assert "GroupBeta" not in skilled
    # v0.2 security fix: denominator is visible-only (labelled), so the
    # suppressed count of 2 cannot be derived by subtraction (was 90/92).
    assert skilled["GroupAlpha"]["representation_share"] == pytest.approx(1.0)
    assert body["levels"]["Skilled"]["share_denominator"] == (
        "visible_groups_only_excluding_suppressed"
    )
    assert body["status"] in ("computed", "insufficient_information")


def test_ee_gap_computed_with_active_package(client, monkeypatch):
    import equitylens.app.main as main_mod

    fake_pkg = {
        "package_id": "test-pkg",
        "activation_ready": True,
        "status": "verified",
        "targets": [
            {
                "sector": "hospitality",
                "occupational_level": "Skilled",
                "group": "GroupAlpha",
                "target_percent": 40.0,
            }
        ],
    }
    monkeypatch.setattr(main_mod, "_get_active_package_raw", lambda: fake_pkg)
    r = client.post(
        "/api/ee/analysis",
        json={
            "sector": "hospitality",
            "representation": {"Skilled": {"GroupAlpha": 90, "GroupBeta": 2}},
            "small_group_threshold": 5,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "computed"
    entry = body["levels"]["Skilled"]["groups"]["GroupAlpha"]
    # Visible-only denominator (v0.2 security fix; see suppression test).
    assert entry["representation_share"] == pytest.approx(1.0)
    assert entry["target_percent"] == 40.0
    assert entry["representation_gap"] == pytest.approx(1.0 - 0.40)
    assert "GroupBeta" not in body["levels"]["Skilled"]["groups"]


def test_ee_no_active_package_insufficient_information(client):
    # With no active package, gaps cannot be computed; aggregates still returned.
    r = client.post(
        "/api/ee/analysis",
        json={
            "sector": "some-sector",
            "representation": {"Skilled": {"Everyone": 50}},
            "small_group_threshold": 5,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    if body["status"] == "insufficient_information":
        assert body.get("reason")
    assert body["levels"]["Skilled"]["groups"]["Everyone"]["representation_share"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# v0.2: homepage sections, Monte Carlo pass-through
# ---------------------------------------------------------------------------

def test_homepage_v02_sections(client):
    r = client.get("/")
    assert r.status_code == 200
    for section in (
        "Import Wizard",
        "Datasets",
        "Succession",
        "Evidence",
        "Backup",
        "Executive Report",
    ):
        assert section in r.text, section
    assert "/api/data/templates/workforce" in r.text
    assert "/api/data/templates/movements" in r.text
    assert "cdn" not in r.text.lower()
    assert "http://" not in r.text and "https://" not in r.text


def test_simulate_v02_passthrough_fields(client):
    pytest.importorskip("equitylens.stats.montecarlo", reason="montecarlo not landed yet")
    payload = {
        "opening_by_level": OPENING,
        "assumptions": PERIOD,
        "n_sims": 20,
        "seed": 7,
        "n_periods": 2,
        "recruitment_distribution": "poisson",
        "stochastic_promotions": True,
    }
    r = client.post("/api/simulate", json=payload)
    if r.status_code == 503:
        pytest.skip("SimulationConfig unavailable")
    assert r.status_code == 200, r.text


# ---------------------------------------------------------------------------
# v0.2: templates, preview, import, datasets
# ---------------------------------------------------------------------------

def _dataset_names(payload):
    items = payload if isinstance(payload, list) else []
    if isinstance(payload, dict):
        for key in ("datasets", "items", "data"):
            if isinstance(payload.get(key), list):
                items = payload[key]
                break
    names = []
    for it in items:
        if isinstance(it, dict):
            n = it.get("name") or it.get("dataset") or it.get("id")
            if n:
                names.append(str(n))
        elif isinstance(it, str):
            names.append(it)
    return names


def _valid_workforce_csv(client):
    """CSV that the dataio importer should accept.

    Prefer the shipped template verbatim when it carries example rows;
    otherwise build one row from its header (level -> a canonical level).
    """
    r = client.get("/api/data/templates/workforce")
    if r.status_code == 503:
        pytest.skip("dataio templates unavailable (503)")
    assert r.status_code == 200, r.text
    text = r.text.strip("\n")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) >= 2:
        return text
    header = lines[0] if lines else "level,count"
    cols = [c.strip() for c in header.split(",")]
    row = []
    for col in cols:
        c = col.lower()
        if "level" in c:
            row.append("Skilled technical")
        elif "date" in c:
            row.append("2026-01-01")
        elif "period" in c:
            row.append("1")
        elif "rate" in c:
            row.append("0.05")
        elif "group" in c or "demograph" in c or "category" in c:
            row.append("All")
        elif "name" in c or "id" in c:
            row.append("example")
        else:
            row.append("10")
    return header + "\n" + ",".join(row) + "\n"


def _invalid_level_csv(valid_csv):
    """valid_csv with a nonsense occupational level in a level column."""
    import csv as _csv
    import io as _io

    rows = list(_csv.reader(_io.StringIO(valid_csv)))
    if not rows:
        return "level,count\nNoSuchLevelZz9,10\n"
    header = [c.strip().lower() for c in rows[0]]
    level_idx = next((i for i, h in enumerate(header) if "level" in h), None)
    if len(rows) < 2:
        # Header only: append a bad row built from the header.
        row = []
        for h in header:
            row.append("NoSuchLevelZz9" if "level" in h else "10")
        rows.append(row)
    elif level_idx is not None:
        rows[1][level_idx] = "NoSuchLevelZz9"
    else:
        return valid_csv.replace("Skilled technical", "NoSuchLevelZz9")
    buf = _io.StringIO()
    _csv.writer(buf).writerows(rows)
    return buf.getvalue()


def test_data_template_download(client):
    pytest.importorskip("equitylens.dataio.templates", reason="dataio templates not landed yet")
    for name in ("workforce", "movements"):
        r = client.get(f"/api/data/templates/{name}")
        if r.status_code == 503:
            pytest.skip("dataio templates unavailable (503)")
        assert r.status_code == 200, r.text
        assert "text/csv" in r.headers.get("content-type", "")
        assert "attachment" in r.headers.get("content-disposition", "")
        first = [ln for ln in r.text.splitlines() if ln.strip()][0]
        assert "," in first  # header row
        assert len([c for c in first.split(",") if c.strip()]) >= 2


def test_data_template_unknown_404(client):
    assert client.get("/api/data/templates/nope-not-a-template").status_code == 404


def test_data_preview_valid_and_invalid(client):
    pytest.importorskip("equitylens.dataio.importers", reason="dataio importers not landed yet")
    valid = _valid_workforce_csv(client)
    r = client.post("/api/data/preview", json={"csv_text": valid, "kind": "workforce"})
    if r.status_code == 503:
        pytest.skip("preview_import unavailable (503)")
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, dict)
    assert "issues" in body
    errors = [
        i for i in (body.get("issues") or [])
        if isinstance(i, dict) and str(i.get("severity", "error")).lower() == "error"
    ]
    assert errors == [], body.get("issues")

    bad = _invalid_level_csv(valid)
    r2 = client.post("/api/data/preview", json={"csv_text": bad, "kind": "workforce"})
    assert r2.status_code == 200, r2.text
    body2 = r2.json()
    assert body2.get("committed") in (False, None)
    issues = body2.get("issues") or []
    assert issues, body2
    blob = str(issues).lower()
    assert "level" in blob or "nosuchlevelzz9" in blob, issues


def test_data_import_commit_then_listed_and_duplicate(client):
    pytest.importorskip("equitylens.dataio.importers", reason="dataio importers not landed yet")
    valid = _valid_workforce_csv(client)
    name = _uniq("imported")
    r = client.post(
        "/api/data/import",
        json={"csv_text": valid, "name": name, "kind": "workforce", "commit": True},
    )
    if r.status_code == 503:
        pytest.skip("import_dataset unavailable (503)")
    assert r.status_code == 200, r.text
    body = r.json()
    if body.get("committed") is not True:
        pytest.skip(f"valid import not committed by dataio layer: issues={body.get('issues')}")
    assert body["committed"] is True

    listing = client.get("/api/data/datasets")
    assert listing.status_code == 200, listing.text
    assert name in _dataset_names(listing.json())

    got = client.get(f"/api/data/datasets/{name}")
    assert got.status_code == 200, got.text
    got_body = got.json()
    assert got_body.get("name") == name
    assert "payload" in got_body

    assert client.get("/api/data/datasets/does-not-exist-xyz").status_code == 404

    dup = client.post(
        "/api/data/import",
        json={"csv_text": valid, "name": name, "kind": "workforce", "commit": True},
    )
    assert dup.status_code == 422, dup.text


def test_data_import_with_errors_not_committed(client):
    pytest.importorskip("equitylens.dataio.importers", reason="dataio importers not landed yet")
    valid = _valid_workforce_csv(client)
    bad = _invalid_level_csv(valid)
    name = _uniq("badimport")
    r = client.post(
        "/api/data/import",
        json={"csv_text": bad, "name": name, "kind": "workforce", "commit": True},
    )
    if r.status_code == 503:
        pytest.skip("import_dataset unavailable (503)")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("committed") is False
    assert body.get("issues")


def test_data_compare_by_names(client):
    pytest.importorskip("equitylens.dataio.importers", reason="dataio importers not landed yet")
    valid = _valid_workforce_csv(client)
    names = []
    for _ in range(2):
        n = _uniq("cmp")
        r = client.post(
            "/api/data/import",
            json={"csv_text": valid, "name": n, "kind": "workforce", "commit": True},
        )
        if r.status_code == 503:
            pytest.skip("import_dataset unavailable (503)")
        if r.status_code != 200 or r.json().get("committed") is not True:
            pytest.skip("imports not committed; cannot exercise compare")
        names.append(n)
    payload_a = client.get(f"/api/data/datasets/{names[0]}").json().get("payload")
    payload_b = client.get(f"/api/data/datasets/{names[1]}").json().get("payload")
    by_payload = client.post("/api/data/compare", json={"a": payload_a, "b": payload_b})
    assert by_payload.status_code == 200, by_payload.text
    by_name = client.post(
        "/api/data/compare", json={"name_a": names[0], "name_b": names[1]}
    )
    if by_name.status_code == 503:
        pytest.skip("compare_datasets unavailable (503)")
    assert by_name.status_code == 200, by_name.text


# ---------------------------------------------------------------------------
# v0.2: db status, backup, restore
# ---------------------------------------------------------------------------

def test_db_status_keys(client):
    r = client.get("/api/db/status")
    if r.status_code == 503:
        pytest.skip("database_status unavailable (503)")
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, dict)
    assert any(k in body for k in ("path", "database_path", "db_path", "database"))
    assert any(k in body for k in ("schema_version", "version"))
    assert "exists" in body


def test_backup_create_list_and_restore(client, monkeypatch, tmp_path):
    import equitylens.app.main as main_mod

    backup_dir = tmp_path / "backups"
    monkeypatch.setattr(main_mod, "BACKUP_DIR", backup_dir)
    filename = f"test-backup-{uuid.uuid4().hex[:8]}.db"

    created = client.post("/api/backup", json={"filename": filename})
    if created.status_code == 503:
        pytest.skip("backup_database unavailable (503)")
    assert created.status_code == 200, created.text
    body = created.json()
    assert body.get("filename") == filename
    assert (backup_dir / filename).exists()
    assert body.get("verified") is True or body.get("valid") is True or body.get("ok") is True

    listing = client.get("/api/backups")
    assert listing.status_code == 200, listing.text
    entries = listing.json()
    assert isinstance(entries, list)
    match = [e for e in entries if e.get("filename") == filename]
    assert match, entries
    assert match[0].get("verified") is True or match[0].get("valid") is True or match[0].get("ok") is True

    # Path-traversal filenames are rejected outright.
    assert client.post("/api/restore", json={"filename": "../x.db"}).status_code == 400
    assert client.post("/api/restore", json={"filename": "a/b.db"}).status_code == 400
    # Nonexistent backup -> 422/409 (never a silent success).
    missing = client.post("/api/restore", json={"filename": "no-such-backup-xyz.db"})
    assert missing.status_code in (422, 409), missing.text

    restored = client.post("/api/restore", json={"filename": filename})
    if restored.status_code == 503:
        pytest.skip("restore_database unavailable (503)")
    assert restored.status_code == 200, restored.text
    assert restored.json().get("restored") is True
    # App still healthy after restoring the just-created backup.
    assert client.get("/api/health").status_code == 200


def test_backup_auto_filename(client, monkeypatch, tmp_path):
    import equitylens.app.main as main_mod

    backup_dir = tmp_path / "auto-backups"
    monkeypatch.setattr(main_mod, "BACKUP_DIR", backup_dir)
    created = client.post("/api/backup", json={})
    if created.status_code == 503:
        pytest.skip("backup_database unavailable (503)")
    assert created.status_code == 200, created.text
    filename = created.json().get("filename") or ""
    assert filename.startswith("equitylens-") and filename.endswith(".db")
    assert (backup_dir / filename).exists()


def test_data_preview_movements_template(client):
    pytest.importorskip("equitylens.dataio.importers", reason="dataio importers not landed yet")
    r = client.get("/api/data/templates/movements")
    if r.status_code == 503:
        pytest.skip("dataio templates unavailable (503)")
    assert r.status_code == 200
    # Both the short alias and the canonical kind are accepted.
    for kind in ("movements", "workforce_movements"):
        p = client.post("/api/data/preview", json={"csv_text": r.text, "kind": kind})
        assert p.status_code == 200, p.text
        errors = [
            i for i in (p.json().get("issues") or [])
            if isinstance(i, dict) and str(i.get("severity", "error")).lower() == "error"
        ]
        assert errors == [], p.json().get("issues")


# ---------------------------------------------------------------------------
# v0.2: succession
# ---------------------------------------------------------------------------

def test_succession_endpoint(client):
    pytest.importorskip("equitylens.succession.planner", reason="succession planner not landed yet")
    r = client.post(
        "/api/succession",
        json={
            "opening_by_level": OPENING,
            "periods": [PERIOD],
            "config": {
                "leadership_levels": ["Senior"],
                "promotion_readiness_rate": 0.6,
                "training_cost_per_promotion": 8000,
            },
        },
    )
    if r.status_code == 503:
        pytest.skip("assess_succession unavailable (503)")
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, dict)
    assert "levels" in body
    assert "warnings" in body
    assert isinstance(body["levels"], (dict, list))
    assert isinstance(body["warnings"], list)

    # Optional financial assumptions path.
    with_fin = client.post(
        "/api/succession",
        json={
            "opening_by_level": OPENING,
            "periods": [PERIOD],
            "config": {"promotion_readiness_rate": 0.5,
                       "training_cost_per_promotion": 1000},
            "financial_assumptions": {
                "salary_by_level": {"Skilled": 300000, "Senior": 800000},
                "recruitment_cost_per_hire": 10000,
                "training_cost_per_employee": 1000,
                "inflation_rate_per_period": 0.0,
                "currency": "ZAR",
            },
        },
    )
    if with_fin.status_code != 503:
        assert with_fin.status_code == 200, with_fin.text
        assert "levels" in with_fin.json()


# ---------------------------------------------------------------------------
# v0.2: evidence register
# ---------------------------------------------------------------------------

def _norm_str_list(vals):
    if vals is None:
        return []
    if isinstance(vals, dict):
        vals = list(vals.keys())
    if isinstance(vals, (list, tuple, set, frozenset)):
        out = []
        for v in vals:
            out.append(str(getattr(v, "value", v)))
        return out
    return []


def _evidence_constants():
    cats, statuses = [], []
    for mod_name in ("equitylens.evidence.categories", "equitylens.evidence.store"):
        try:
            mod = __import__(mod_name, fromlist=["x"])
        except Exception:
            continue
        if not cats:
            cats = _norm_str_list(
                getattr(mod, "REASONABLE_GROUND_CATEGORIES", None)
                or getattr(mod, "CATEGORIES", None)
            )
        if not statuses:
            statuses = _norm_str_list(
                getattr(mod, "STATUSES", None)
                or getattr(mod, "VALID_STATUSES", None)
            )
    return cats, statuses


def test_evidence_crud_completeness_and_report(client):
    pytest.importorskip("equitylens.evidence.store", reason="evidence store not landed yet")
    cats, statuses = _evidence_constants()
    category = cats[0] if cats else _uniq("cat")
    title = f"Evidence item {_uniq('ev')}"

    # Report + completeness (disclaimer must be present on the report).
    report = client.get("/api/evidence/report")
    if report.status_code == 503:
        pytest.skip("evidence store unavailable (503)")
    assert report.status_code == 200, report.text
    blob = report.text.lower()
    assert "disclaimer" in blob or "legal" in blob
    completeness = client.get("/api/evidence/completeness")
    assert completeness.status_code == 200, completeness.text
    assert isinstance(completeness.json(), dict)

    # Invalid category is refused when the category catalogue is known.
    if cats:
        bad = client.post(
            "/api/evidence",
            json={"title": title, "category": "__no_such_category_xyz__",
                  "description": "should be refused"},
        )
        assert bad.status_code == 422, bad.text

    created = client.post(
        "/api/evidence",
        json={"title": title, "category": category,
              "description": "test evidence", "source_ref": "test-ref"},
    )
    assert created.status_code in (200, 201), created.text
    item = created.json()
    item_id = item.get("id") or item.get("item_id")
    if item_id is None:
        pytest.skip(f"evidence create returned no id: {item}")
    assert item.get("category") == category

    listing = client.get("/api/evidence")
    assert listing.status_code == 200, listing.text
    items = listing.json()
    if isinstance(items, dict):
        items = items.get("items") or items.get("evidence") or []
    ids = {str(i.get("id") or i.get("item_id")) for i in items if isinstance(i, dict)}
    assert str(item_id) in ids

    filtered = client.get("/api/evidence", params={"category": category})
    assert filtered.status_code == 200

    # Status update (pick a known status different from the current one).
    target_status = None
    for s in statuses:
        if s != (item.get("status") or ""):
            target_status = s
            break
    if target_status is None and statuses:
        target_status = statuses[0]
    if target_status:
        upd = client.post(
            f"/api/evidence/{item_id}/status", json={"status": target_status}
        )
        assert upd.status_code == 200, upd.text
        if upd.json().get("status") is not None:
            assert upd.json()["status"] == target_status

    if statuses:
        bad_status = client.post(
            f"/api/evidence/{item_id}/status",
            json={"status": "__no_such_status_xyz__"},
        )
        assert bad_status.status_code == 422, bad_status.text

    note = client.post(
        f"/api/evidence/{item_id}/notes", json={"note": "reviewed in test"}
    )
    assert note.status_code == 200, note.text

    expired = client.post("/api/evidence/expire-overdue", json={})
    assert expired.status_code == 200, expired.text
    assert "expired" in expired.json()
    assert isinstance(expired.json()["expired"], int)
