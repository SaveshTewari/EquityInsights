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
    assert skilled["GroupAlpha"]["representation_share"] == pytest.approx(90 / 92)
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
    assert entry["representation_share"] == pytest.approx(90 / 92)
    assert entry["target_percent"] == 40.0
    assert entry["representation_gap"] == pytest.approx(90 / 92 - 0.40)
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
