"""Report parity with hand-calculated synthetic examples."""
import pytest

from equity_insights.reports.builder import build_report


def test_incomplete_workforce_does_not_impute_flat_growth_or_partial_cost():
    page = build_report("workforce", forecast={"opening_total": 40, "closing_by_level": {"A": 12, "B": None}},
                        financial={"periods": [{"total": 120}, {}]})
    assert "Closing total</td><td>Not provided" in page
    assert "Net change</td><td>Not provided" in page
    assert "Total</td><td></td><td></td><td></td><td></td><td></td><td>Not provided" in page
    assert "Closing total</td><td>Not provided" in build_report("workforce", forecast={"opening_total": 40})


def test_dashboard_quality_report(client):
    history = {"history": [10, 20, 10, 20, 10], "min_train": 2, "season": 2}
    sections = {
        "backtest": client.post("/api/backtest", json=history).json(),
        "turnover": client.post("/api/calibration/turnover-params", json={"records": [
            {"opening": 20, "voluntary_exits": 2, "involuntary_exits": 0, "retirements": 0, "hires": 1}, {"opening": 19, "voluntary_exits": 1, "involuntary_exits": 0, "retirements": 0, "hires": 2}]}).json(),
        "simulation": client.post("/api/simulate", json={
            "opening_by_level": {"A": 20}, "n_periods": 2, "n_sims": 10,
            "seed": 0, "target_total": 20, "turnover_sd": 0}).json(),
        "reporting_period": "FY26 <sample>", "source_note": "Synthetic & illustrative",
    }
    for kind in ("quality", "full"):
        report = client.post("/api/reports/" + kind, json={"sections": sections})
        assert report.status_code == 200
        for term in ("FY26 &lt;sample&gt;", "Synthetic &amp; illustrative", "Last-value RMSE</td><td>10",
                     "Skill</td><td>100%", "Total exit rate</td><td>7.69%", "Target</td><td>20",
                     "Seed</td><td>0", "Probability at least target</td><td>100%", "P95"):
            assert term in report.text
    for field in ("turnover", "simulation"):
        assert client.post("/api/reports/quality", json={field: sections[field]}).status_code == 200


@pytest.mark.parametrize("kind", ["workforce", "scenario", "ee", "succession", "evidence", "stress", "quality", "full"])
def test_print_pages_identify_origin_period_and_repeat_headers(client, kind):
    page = client.get("/reports/" + kind)
    assert page.status_code == 200
    assert ("Local evidence register" if kind == "evidence" else "Synthetic demonstration") in page.text
    assert "Reporting period" in page.text and "table-header-group" in page.text


def test_stress_costs_and_headcounts_have_separate_units(client):
    r = client.post("/api/stress", json={
        "opening_by_level": {"A": 50}, "periods": [{"recruitment_by_level": {"A": 10}}],
        "financial_assumptions": {"salary_by_level": {"A": 100}, "currency": "ZAR"},
        "stress": {"hiring_freeze": True, "staffing_shortfall_cost_per_vacancy": 20},
    }).json()
    # 60 × 100 vs 50 × 100. The separate vacancy proxy is 10 × 20.
    assert (r["delta_total"], r["total_delta"], r["shortfall_total"]) == (-10, -1000, 200)
    page = client.post("/api/reports/stress", json={"stress": r}).text
    for row in ("Period 1</td><td>60</td><td>50</td><td>-10",
                "Baseline cost (ZAR)</td><td>6,000", "Stressed cost (ZAR)</td><td>5,000",
                "Cost change (ZAR)</td><td>-1,000", "Vacancy proxy (ZAR)</td><td>200"):
        assert row in page
