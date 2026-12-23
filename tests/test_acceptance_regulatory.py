"""Regression using shipped package data and synthetic workforce cells."""
import shutil

import pytest

from equity_insights.regulatory.registry import activate_package


@pytest.fixture(autouse=True)
def shipped_targets(client, app_module, tmp_path, monkeypatch):
    base = tmp_path / "packages"
    base.mkdir()
    for item in app_module.REGULATORY_BASE_DIR.glob("za-*.json"):
        shutil.copy(item, base)
    activate_package("za-ee-sectoral-targets-2025", base)
    monkeypatch.setattr(app_module, "REGULATORY_BASE_DIR", base)


def test_target_dates_groups_and_report(client):
    active = client.get("/api/regulatory/active").json()["active"]
    target = active["targets"][0]
    level, group = target["occupational_level"], target["group"]
    data = {"as_of": "2025-04-14", "sector": target["sector"],
            "representation": {level: {group: 25, "Remaining workforce": 75}}}
    early = client.post("/api/ee/analysis", json=data).json()
    assert early["status"] == "insufficient_information"
    assert "representation_gap" not in early["levels"][level]["groups"][group]
    data["as_of"] = "2025-04-15"
    result = client.post("/api/ee/analysis", json=data).json()
    # Gazette 52514 p.6, first sector, male 18.6%. 25/100 - 0.186.
    assert result["levels"][level]["groups"][group]["representation_gap"] == pytest.approx(.064)
    html = client.post("/api/reports/ee", json={"ee": result}).text
    assert "6.4 pp" in html and "2025-04-15" in html and active["package_id"] in html
    data["representation"][level]["Designated groups — Total"] = 40
    assert client.post("/api/ee/analysis", json=data).status_code == 422


def test_eap_vintages_separate_and_read_only(client):
    before = client.get("/api/regulatory/active").json()["package_id"]
    refs = client.get("/api/regulatory/eap").json()
    records = {p["package_id"]: p["records"] for p in refs}
    def gauteng(key):
        return next(r for r in records[key] if (r["geography"], r["population_group"], r["gender"])
                    == ("Gauteng", "All population groups", "Both sexes"))
    assert gauteng("za-eea8-eap-2024q3")["percentage"] == 30.6
    assert gauteng("za-eea8-eap-2024q3-complete")["percentage"] == 100
    assert any(r["percentage"] is None for r in records["za-eea8-eap-2024q3"])
    assert client.get("/api/regulatory/active").json()["package_id"] == before
