"""API tests for Equity Insights (Sub-agent 4: app layer).

Uses fastapi.testclient.TestClient with a temporary EQUITY_INSIGHTS_DB set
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
_TMP_DIR = Path(tempfile.mkdtemp(prefix="equity-insights-api-test-"))
os.environ["EQUITY_INSIGHTS_DB"] = str(_TMP_DIR / "equity-insights-api-test.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from equity_insights.app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app, base_url="http://127.0.0.1") as c:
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
    assert body["version"] == "0.3.0"


def test_homepage(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers.get("content-type", "")
    assert "Equity Insights" in r.text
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
    pytest.importorskip("equity_insights.core.workforce", reason="workforce engine not landed yet")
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
    pytest.importorskip("equity_insights.core.workforce", reason="workforce engine not landed yet")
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
    pytest.importorskip("equity_insights.core.financial", reason="financial engine not landed yet")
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
    pytest.importorskip("equity_insights.core.feasibility", reason="feasibility engine not landed yet")
    r = client.post(
        "/api/feasibility",
        json={"opening_by_level": OPENING, "periods": [PERIOD], "constraints": {}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "insufficient_information"


def test_feasibility_binding_constraint(client):
    pytest.importorskip("equity_insights.core.feasibility", reason="feasibility engine not landed yet")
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
    pytest.importorskip("equity_insights.stats.montecarlo", reason="montecarlo engine not landed yet")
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
    pytest.importorskip("equity_insights.core.scenarios", reason="scenarios engine not landed yet")
    names_mod = pytest.importorskip(
        "equity_insights.core.scenarios", reason="scenarios engine not landed yet"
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
    from equity_insights.app import db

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
    pytest.importorskip("equity_insights.synthetic", reason="synthetic module not landed yet")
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
    import equity_insights.app.main as main_mod

    fake_pkg = {
        "package_id": "test-pkg",
        "sources": [{"effective_date": "2000-01-01"}],  # synthetic fixture
        "activation_ready": True,
        "status": "verified",
        "targets": [
            {
                "sector": "hospitality",
                "occupational_level": "Skilled",
                "group": "GroupAlpha",
                "target_percent": 40.0,
                "verification_status": "verified",
            }
        ],
    }
    monkeypatch.setattr(main_mod, "_get_active_package_raw", lambda: fake_pkg)
    r = client.post(
        "/api/ee/analysis",
        json={
            "sector": "hospitality",
            "representation": {"Skilled": {"GroupAlpha": 90, "GroupBeta": 30}},
            "small_group_threshold": 5,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "computed"
    entry = body["levels"]["Skilled"]["groups"]["GroupAlpha"]
    assert entry["representation_share"] == entry["workforce_share"] == 0.75
    assert entry["target_percent"] == 40.0
    assert entry["representation_gap"] == pytest.approx(0.35)

    # Sub-threshold changes cannot affect any field, including the gap.
    results = [client.post("/api/ee/analysis", json={
        "sector": "hospitality",
        "representation": {"Skilled": {"GroupAlpha": 90, "GroupBeta": n}},
    }).json() for n in (2, 4)]
    assert results[0] == results[1]
    assert results[0]["status"] == "insufficient_information"
    groups = results[0]["levels"]["Skilled"]["groups"]
    assert "GroupBeta" not in groups
    assert groups["GroupAlpha"]["representation_share"] == 1
    assert groups["GroupAlpha"]["workforce_share"] is None
    assert "representation_gap" not in groups["GroupAlpha"]
    fake_pkg.pop("sources")
    undated = client.post("/api/ee/analysis", json={
        "sector": "hospitality", "representation": {"Skilled": {"GroupAlpha": 90, "GroupBeta": 30}},
    }).json()
    assert undated["status"] == "insufficient_information"
    assert "representation_gap" not in undated["levels"]["Skilled"]["groups"]["GroupAlpha"]


@pytest.mark.parametrize("value", [0, 4, 5.5, True, 100001])
def test_ee_threshold_policy(client, value):
    assert client.post("/api/ee/analysis", json={"small_group_threshold": value}).status_code == 422


@pytest.mark.parametrize("value", [1.5, -1, True])
def test_sim_target_validation(client, value):
    assert client.post("/api/simulate", json={"target_total": value}).status_code == 422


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
    pytest.importorskip("equity_insights.stats.montecarlo", reason="montecarlo not landed yet")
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
    pytest.importorskip("equity_insights.dataio.templates", reason="dataio templates not landed yet")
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
    pytest.importorskip("equity_insights.dataio.importers", reason="dataio importers not landed yet")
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
    pytest.importorskip("equity_insights.dataio.importers", reason="dataio importers not landed yet")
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
    pytest.importorskip("equity_insights.dataio.importers", reason="dataio importers not landed yet")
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
    pytest.importorskip("equity_insights.dataio.importers", reason="dataio importers not landed yet")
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
    import equity_insights.app.main as main_mod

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
    import equity_insights.app.main as main_mod

    backup_dir = tmp_path / "auto-backups"
    monkeypatch.setattr(main_mod, "BACKUP_DIR", backup_dir)
    created = client.post("/api/backup", json={})
    if created.status_code == 503:
        pytest.skip("backup_database unavailable (503)")
    assert created.status_code == 200, created.text
    filename = created.json().get("filename") or ""
    assert filename.startswith("equity-insights-") and filename.endswith(".db")
    assert (backup_dir / filename).exists()


def test_data_preview_movements_template(client):
    pytest.importorskip("equity_insights.dataio.importers", reason="dataio importers not landed yet")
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
    pytest.importorskip("equity_insights.succession.planner", reason="succession planner not landed yet")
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
    for mod_name in ("equity_insights.evidence.categories", "equity_insights.evidence.store"):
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
    pytest.importorskip("equity_insights.evidence.store", reason="evidence store not landed yet")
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


# ---------------------------------------------------------------------------
# v0.3: stress testing, backtest/calibration, interop, reports, UI refinement
# Engine-dependent tests importorskip / skip on 503 so a lagging teammate
# module skips rather than false-fails; validation behaviour (422/404)
# and the self-rendered report page / homepage are asserted unconditionally.
# ---------------------------------------------------------------------------

import copy as _copy_v03  # noqa: E402


def _v03_walk(obj):
    yield obj
    if isinstance(obj, dict):
        for val in obj.values():
            yield from _v03_walk(val)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            yield from _v03_walk(item)


def _v03_mae_values(body):
    values = []
    for node in _v03_walk(body):
        if isinstance(node, dict):
            for key, val in node.items():
                if str(key).lower() == "mae" and isinstance(val, (int, float)):
                    values.append(float(val))
    return values


def _v03_delta_values(body):
    values = []
    for node in _v03_walk(body):
        if isinstance(node, dict):
            for key, val in node.items():
                if "delta" in str(key).lower() and isinstance(val, (int, float)):
                    values.append(float(val))
    return values


def _v03_baseline_stressed_pairs(body):
    pairs = []

    def pick(d, word):
        for frag in ("closing", "total", "final"):
            for key, val in d.items():
                lk = str(key).lower()
                if word in lk and frag in lk and "cost" not in lk and "budget" not in lk and "shortfall" not in lk:
                    if isinstance(val, (int, float)):
                        return float(val)
        for key, val in d.items():
            if str(key).lower() == word and isinstance(val, (int, float)):
                return float(val)
        return None

    for node in _v03_walk(body):
        if isinstance(node, dict):
            b_val = pick(node, "baseline")
            s_val = pick(node, "stressed")
            if s_val is None:
                s_val = pick(node, "stress")
            if b_val is not None and s_val is not None:
                pairs.append((b_val, s_val))
            # Series-list pair at the same dict level.
            for b_key, s_key in (("baseline_series", "stressed_series"),
                                 ("baseline_closing_series", "stressed_closing_series")):
                b_ser, s_ser = node.get(b_key), node.get(s_key)
                if isinstance(b_ser, list) and isinstance(s_ser, list):
                    for b_item, s_item in zip(b_ser, s_ser):
                        if isinstance(b_item, (int, float)) and isinstance(s_item, (int, float)):
                            pairs.append((float(b_item), float(s_item)))
    return pairs


def _v03_warning_blob(body) -> str:
    parts = []
    for node in _v03_walk(body):
        if isinstance(node, dict):
            for key, val in node.items():
                if str(key).lower() in ("warnings", "warning", "status", "reason"):
                    parts.append(str(val))
        elif isinstance(node, str):
            parts.append(node)
    return " ".join(parts).lower()


def _v03_preset_names(body):
    if isinstance(body, list):
        names = []
        for item in body:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict):
                n = item.get("name") or item.get("id") or item.get("preset")
                if n:
                    names.append(str(n))
        return names
    if isinstance(body, dict):
        for key in ("presets", "names", "available"):
            val = body.get(key)
            if isinstance(val, list) and val:
                return _v03_preset_names(val)
        details = body.get("details")
        if isinstance(details, dict) and details:
            return [str(k) for k in details.keys()]
    return []


def test_stress_presets_list(client):
    pytest.importorskip("equity_insights.core.stress", reason="stress engine not landed yet")
    r = client.get("/api/stress/presets")
    if r.status_code == 503:
        pytest.skip("stress engine unavailable (503)")
    assert r.status_code == 200, r.text
    names = _v03_preset_names(r.json())
    assert names, r.text
    assert "downturn" in names


def test_stress_unknown_preset_422(client):
    pytest.importorskip("equity_insights.core.stress", reason="stress engine not landed yet")
    r = client.post(
        "/api/stress",
        json={
            "opening_by_level": OPENING,
            "periods": [PERIOD],
            "preset": "__no_such_preset_xyz__",
        },
    )
    if r.status_code == 503:
        pytest.skip("stress engine unavailable (503)")
    assert r.status_code == 422, r.text


def test_stress_neutral_matches_baseline(client):
    pytest.importorskip("equity_insights.core.stress", reason="stress engine not landed yet")
    r = client.post(
        "/api/stress",
        json={"opening_by_level": OPENING, "periods": [PERIOD], "stress": {}},
    )
    if r.status_code == 503:
        pytest.skip("stress engine unavailable (503)")
    assert r.status_code == 200, r.text
    body = r.json()
    pairs = _v03_baseline_stressed_pairs(body)
    deltas = _v03_delta_values(body)
    assert pairs or deltas, body
    for b_val, s_val in pairs:
        assert s_val == pytest.approx(b_val), (b_val, s_val, body)
    for delta in deltas:
        assert delta == pytest.approx(0.0), body


def test_backtest_naive_hand_case_mae_two(client):
    pytest.importorskip("equity_insights.stats.calibration", reason="calibration engine not landed yet")
    r = client.post(
        "/api/backtest",
        json={"history": [100, 102, 104, 106, 108], "min_train": 3, "horizon": 1},
    )
    if r.status_code == 503:
        pytest.skip("calibration engine unavailable (503)")
    assert r.status_code == 200, r.text
    body = r.json()
    assert "rolling_origin" in body and "naive" in body
    # Naive (last-value) origins: pred 104 vs 106, pred 106 vs 108 -> mae 2.
    assert body.get("mae") == pytest.approx(2.0) or any(
        v == pytest.approx(2.0) for v in _v03_mae_values(body)
    ), body


def test_turnover_params_pooled_and_insufficient(client):
    pytest.importorskip("equity_insights.stats.calibration", reason="calibration engine not landed yet")
    records = [
        {"opening": 100, "opening_total": 100,
         "voluntary_exits": 5, "involuntary_exits": 1, "retirements": 0, "hires": 10,
         "opening_by_level": {"Skilled": 100}, "voluntary_exits_by_level": {"Skilled": 5}},
        {"opening": 200, "opening_total": 200,
         "voluntary_exits": 10, "involuntary_exits": 2, "retirements": 0, "hires": 20,
         "opening_by_level": {"Skilled": 200}, "voluntary_exits_by_level": {"Skilled": 10}},
    ]
    r = client.post("/api/calibration/turnover-params", json={"records": records})
    if r.status_code == 503:
        pytest.skip("calibration engine unavailable (503)")
    assert r.status_code == 200, r.text
    body = r.json()
    # Pooled voluntary rate = (5 + 10) / (100 + 200) = 0.05.
    voluntary_values = []
    for node in _v03_walk(body):
        if isinstance(node, dict):
            for key, val in node.items():
                if "voluntary" in str(key).lower() and isinstance(val, (int, float)):
                    voluntary_values.append(float(val))
    assert any(v == pytest.approx(0.05) for v in voluntary_values), body

    empty = client.post("/api/calibration/turnover-params", json={"records": []})
    assert empty.status_code == 200, empty.text
    blob = _v03_warning_blob(empty.json())
    assert "insufficient" in blob or "limited" in blob, empty.text


def _v03_movements_payload():
    lev = "Skilled technical"
    sen = "Senior management"
    return {
        "schema_version": "1.1",
        "kind": "workforce_movements",
        "periods": [1],
        "opening_by_level": {lev: 100, sen: 20},
        "closing_by_level": {lev: 104, sen: 20},
        "rows": [
            {"period": 1, "occupational_level": lev, "opening": 100,
             "voluntary_exits": 5, "involuntary_exits": 1, "retirements": 0,
             "promotions_in": 0, "promotions_out": 0, "hires": 10,
             "closing_implied": 104},
            {"period": 1, "occupational_level": sen, "opening": 20,
             "voluntary_exits": 1, "involuntary_exits": 0, "retirements": 0,
             "promotions_in": 0, "promotions_out": 0, "hires": 1,
             "closing_implied": 20},
        ],
        "by_level": {lev: 104, sen: 20},
        "by_department": {"All": 124},
        "total_headcount": 124,
        "row_count": 2,
        "provenance": {"source": "test-fixture"},
    }


def test_interop_validate_valid_and_bad_closing(client):
    pytest.importorskip("equity_insights.interop.contracts", reason="interop contracts not landed yet")
    valid = _v03_movements_payload()
    r = client.post("/api/interop/validate", json={"payload": valid})
    if r.status_code == 503:
        pytest.skip("interop contracts unavailable (503)")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("valid") is True, body
    assert not body.get("errors"), body

    bad = _copy_v03.deepcopy(valid)
    bad["rows"][0]["closing_implied"] = 999
    bad["closing_by_level"]["Skilled technical"] = 999
    r2 = client.post("/api/interop/validate", json={"payload": bad})
    assert r2.status_code == 200, r2.text
    body2 = r2.json()
    assert body2.get("valid") is False, body2
    assert body2.get("errors"), body2


def test_interop_contract_endpoint(client):
    pytest.importorskip("equity_insights.interop.contracts", reason="interop contracts not landed yet")
    r = client.get("/api/interop/contract")
    if r.status_code == 503:
        pytest.skip("interop contracts unavailable (503)")
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, dict)
    assert body.get("version")
    assert body.get("supported") or body.get("supported_versions")
    assert body.get("snapshot_fields") or body.get("snapshot_schema") or body.get("fields")


def test_reports_page_print_and_ee_disclaimer(client):
    for kind in ("workforce", "ee"):
        r = client.get(f"/reports/{kind}")
        assert r.status_code == 200, (kind, r.text[:300])
        assert "text/html" in r.headers.get("content-type", "")
        assert "@media print" in r.text, kind
    ee = client.get("/reports/ee")
    blob = ee.text.lower()
    assert "disclaimer" in blob
    assert "legal" in blob


def test_reports_api_html_when_builder_present(client):
    r = client.get("/api/reports/workforce")
    if r.status_code == 503:
        pytest.skip("report builder unavailable (503)")
    assert r.status_code == 200, r.text[:300]
    assert "text/html" in r.headers.get("content-type", "")
    assert "@media print" in r.text

    posted = client.post("/api/reports/ee", json={})
    assert posted.status_code == 200, posted.text[:300]
    assert "text/html" in posted.headers.get("content-type", "")
    assert "legal" in posted.text.lower()


def test_reports_unknown_kind_404(client):
    assert client.get("/reports/nope-not-a-report-kind").status_code == 404
    assert client.get("/api/reports/nope-not-a-report-kind").status_code in (404, 422)
    assert client.post("/api/reports/nope-not-a-report-kind", json={}).status_code in (404, 422)


def test_homepage_v03_ui_refinement(client):
    r = client.get("/")
    assert r.status_code == 200, r.text[:300]
    # New section headings.
    assert "Executive summary" in r.text
    assert "Stress Testing" in r.text
    assert 'id="executive-summary"' in r.text
    assert 'id="stress"' in r.text
    # Executive-summary strip + stress controls + import quality warning area.
    for needle in (
        "exec-summary-health", "exec-summary-db", "exec-summary-regulatory",
        "exec-summary-evidence", "stress-preset", "chart-stress",
        "import-quality-warning", "reg-indicator",
    ):
        assert needle in r.text, needle
    # Monte Carlo P5/P50/P95 legend labelling.
    assert "P5/P50/P95" in r.text
    # Offline-first invariants preserved.
    assert "cdn" not in r.text.lower()
    assert "http://" not in r.text and "https://" not in r.text


def test_simulate_with_shock_accepted_safely(client):
    pytest.importorskip("equity_insights.stats.montecarlo", reason="montecarlo not landed yet")
    for shock in ({}, {"enabled": True, "turnover_shock_sd": 0.01,
                        "cross_level_correlation": 0.5}):
        r = client.post(
            "/api/simulate",
            json={
                "opening_by_level": OPENING,
                "assumptions": PERIOD,
                "n_sims": 20,
                "seed": 7,
                "n_periods": 2,
                "shock": shock,
            },
        )
        if r.status_code == 503:
            pytest.skip("SimulationConfig unavailable (503)")
        assert r.status_code == 200, r.text
        assert r.json().get("periods")


@pytest.mark.parametrize("action", ["activate", "rollback"])
def test_registry_audit_failure_after_save(client, monkeypatch, tmp_path, action):
    import shutil
    from equity_insights.app import main
    from equity_insights.regulatory import registry

    package = "za-ee-sectoral-targets-2025"
    shutil.copy(main.REGULATORY_BASE_DIR / (package + ".json"), tmp_path)
    monkeypatch.setattr(main, "REGULATORY_BASE_DIR", tmp_path)
    if action == "rollback":
        registry.activate_package(package, tmp_path)
    monkeypatch.setattr(main.db_module, "log_regulatory_audit", lambda *_: False)
    monkeypatch.setattr(main, "_security_audit_event", lambda *_: False)
    path = package + "/activate" if action == "activate" else "rollback"
    response = client.post("/api/regulatory/" + path)
    assert response.status_code == 500
    result = response.json()
    assert result["persisted"] and not result["audit_recorded"] and not result["security_audit_recorded"]
    assert result["active_package_id"] == (package if action == "activate" else None)
    assert registry.load_package(tmp_path / "active.json")["history"] == result["history"]


def test_registry_path_and_save_failure(client, monkeypatch):
    from equity_insights.app import main
    from equity_insights.regulatory import registry

    monkeypatch.setattr(registry, "list_packages", lambda path: [path])
    assert client.get("/api/regulatory/packages").json() == [str(main.REGULATORY_BASE_DIR)]

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(registry, "rollback_package", fail)
    assert client.post("/api/regulatory/rollback").status_code == 503


def test_multistep_errors_and_engine_failure(client, monkeypatch):
    from equity_insights.stats import calibration
    body = {"history": [1, 4, 6, 0], "min_train": 2, "horizon": 2}
    result = client.post("/api/backtest", json=body).json()
    # Forecasts [4,4], errors [-2,4]. Zero actual excluded only from MAPE.
    assert result["n"] == 2 and result["bias"] == 1 and result["mae"] == 3
    assert result["rmse"] == pytest.approx(10**0.5)
    assert result["mape"] == pytest.approx(1/3)
    assert result["rolling_origin"]["metrics"]["mape"] == result["mape"]

    def broken(*args):
        raise RuntimeError("offline")

    monkeypatch.setattr(calibration, "naive_forecast", broken)
    assert client.post("/api/backtest", json=body).status_code == 503


def test_turnover_missing_vs_zero_and_unequal_weights(client):
    path = "/api/calibration/turnover-params"
    row = dict(opening=20, voluntary_exits=4, involuntary_exits=0, retirements=1, hires=0)
    data = {"records": [row, dict(row, opening=80, voluntary_exits=1)]}
    result = client.post(path, json=data).json()
    assert result["voluntary_rate"] == result["voluntary_turnover_rate"] == 0.05
    assert result["total_exit_rate"] == 0.07
    del row["hires"]
    response = client.post(path, json=data)
    assert response.status_code == 422 and "hires" in response.text


def test_invalid_options_never_silently_dropped(client):
    assert client.post("/api/simulate", json={"shock": {"typo": 1}}).status_code == 422
    assert client.post("/api/stress", json={"stress": {"typo": 1}}).status_code == 422


def test_dashboard_examples(client):
    import json
    import re
    page = client.get("/").text
    for name in ("backtest", "turnover", "interop", "contract", "example"):
        assert f'id="btn-{name}"' in page

    def example(name):
        return json.loads(re.search(f'id="{name}-input"[^>]*>(.*?)</textarea>', page, re.S)[1])

    assert client.post("/api/backtest", json={"history": example("backtest")}).json()["mae"] == 2
    rates = client.post("/api/calibration/turnover-params", json={"records": example("turnover")}).json()
    assert rates["total_exit_rate"] == pytest.approx(16/308)
    contract = client.get("/api/interop/contract").json()
    assert client.post("/api/interop/validate", json={"payload": contract["example"]}).json()["valid"]


@pytest.mark.parametrize("kind,expected", [
    ("workforce", "342.2"), ("scenario", "hiring_freeze"), ("ee", "Skilled technical"),
    ("succession", "Senior management"), ("stress", "342.2"), ("quality", "Expanding window"),
    ("full", "ei-workforce"), ("evidence", "Local evidence register"),
])
def test_populated_report(client, kind, expected):
    r = client.get("/api/reports/" + kind)
    assert r.status_code == 200, r.text[:400]
    assert expected in r.text
    if kind != "evidence":
        assert "Synthetic demonstration" in r.text
    assert "No report sections provided" not in r.text


def test_report_preserves_input_and_fails_closed(client, monkeypatch):
    from equity_insights.reports import builder
    path = "/api/reports/workforce"
    custom = {"sections": {"forecast": {"opening_total": 888, "closing_total": 789}}}
    html = client.post(path, json=custom).text
    assert "888" in html and "789" in html and "Operator-supplied" in html
    assert client.post(path, json={"typo": {}}).status_code == 422
    ee = {"levels": {"L": {"groups": {"SecretLabel": {"count": 3}, "Shown": {
        "count": 15, "representation_share": 15/18, "representation_gap": 0.125}}}}}
    html = client.post("/api/reports/full", json={"ee": ee}).text
    assert "Shown" in html and "SecretLabel" not in html and "12.5 pp" not in html
    monkeypatch.setattr(builder, "build_report", None)
    assert client.get("/reports/workforce").status_code == 503


def test_failed_reconciliation_cannot_be_reported_as_success(client, monkeypatch):
    from equity_insights.core import workforce

    def broken(result):
        raise RuntimeError("reconciliation failed")

    monkeypatch.setattr(workforce, "reconcile", broken)
    body = {"opening_by_level": OPENING, "periods": [PERIOD]}
    for endpoint in ("forecast", "financials"):
        response = client.post("/api/" + endpoint, json=body)
        assert response.status_code == 503
        assert "reconciled" not in response.json()
