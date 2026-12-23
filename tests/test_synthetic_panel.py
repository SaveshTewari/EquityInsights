"""Independent generator invariants, holdout isolation and numerical edge cases."""
import math
import statistics

import pytest

from scripts.synthetic_reference import CASES, CUT, LEVELS, fit, movement_csv, panel, scores, snapshot
from equity_insights.dataio.importers import preview_import
from equity_insights.core.workforce import PeriodAssumptions, forecast_workforce
from equity_insights.stats.montecarlo import SimulationConfig, simulate_workforce


@pytest.mark.parametrize("index", range(8))
def test_reconcile_and_shuffle(index):
    rows, closes, pooled = panel(index)
    assert panel(index) == (rows, closes, pooled)
    assert len(rows) == 360 and pooled[0]["opening"] == CASES[index][1]
    for t, closing in enumerate(closes):
        group = rows[6*t:6*t+6]
        assert sum(x[6] for x in group) == sum(x[7] for x in group)
        for date, key, start, v, i, r, up, down, hires in group:
            if t:
                assert start == closes[t-1][key]
            assert date == f"{2021+t//12}-{t%12+1:02}"
            assert closing[key] == start+hires+up-down-v-i-r >= 0
    assert fit(rows, closes, pooled, CUT) == fit(rows[:288], closes[:48], pooled[:48], CUT)
    for data in (rows, reversed(rows)):
        result = preview_import(movement_csv(data), "workforce_movements")
        assert not result.issues
        assert result.payload["by_level"] == closes[-1]
    snap = preview_import(snapshot(closes[-1]), "workforce_snapshot")
    assert snap.payload["by_level"] == closes[-1]


def test_scoring_hand_examples():
    s = scores([1, 2], [0]*12, [3, -4]*6)
    assert s["wape"] is None and s["mae"] == s["mase"] == 3.5
    assert s["rmse"] == math.sqrt(12.5) and s["bias"] == -.5
    assert scores([1, 1], [1]*12, [1]*12)["mase"] is None


@pytest.mark.parametrize("n,hires,rate", [(0, 0, 0), (1, 100000, 1), (10000000, 0, 0),
                                         (300, 0, 1), (500, 0, .9)])
def test_single_level_boundaries(n, hires, rate):
    p = PeriodAssumptions(voluntary_turnover_rate=rate, recruitment_by_level={"A": hires})
    assert forecast_workforce({"A": n}, [p]).closing_total == n-round(n*rate)+hires


@pytest.mark.parametrize("dist,extra", [("gaussian", 0), ("poisson", 10), ("negbin", 60)])
@pytest.mark.parametrize("seed", [17, 29, 41])
def test_independent_distribution(dist, extra, seed):
    # Binomial(100,.8) survivors plus independent hires. Population SD, linear quantiles.
    cfg = SimulationConfig(n_sims=1200, n_periods=1, seed=seed, turnover_sd=0,
                           recruitment_distribution=dist, recruitment_sd_fraction=0,
                           negbin_dispersion=2)
    p = PeriodAssumptions(voluntary_turnover_rate=.2, recruitment_by_level={"A": 10})
    run = simulate_workforce({"A": 100}, p, cfg)
    samples = sorted(run._closing_totals[0])
    assert samples == sorted(simulate_workforce({"A": 100}, p, cfg)._closing_totals[0])
    assert samples[0] >= 0
    record = run.periods[0]
    assert record.closing_total_mean == pytest.approx(90, abs=5*math.sqrt((16+extra)/1200))
    assert record.closing_total_std == pytest.approx(statistics.pstdev(samples), rel=1e-12)
    assert record.closing_total_std**2 == pytest.approx(16+extra, rel=.30)
    qs = statistics.quantiles(samples, n=100, method="inclusive")
    assert [record.closing_total_p5, record.closing_total_p50, record.closing_total_p95] == pytest.approx(
        [qs[4], qs[49], qs[94]], abs=1e-9)
    assert run.probability_below(90) == sum(x < 90 for x in samples)/1200
    assert run.probability_at_least(90)+run.probability_below(90) == 1


def test_missing_month_is_visible_without_synthesizing_data():
    rows, _, _ = panel(0)
    # December through March, omitting February of leap year 2024.
    incomplete = rows[35*6:37*6] + rows[38*6:39*6]
    report = preview_import(movement_csv(reversed(incomplete)), "workforce_movements")
    assert report.payload["periods"] == ["2023-12", "2024-01", "2024-03"]
    assert any(x.severity == "warning" and "2024-01" in x.message and "2024-03" in x.message
               for x in report.issues)


def test_stress_api_distinguishes_zero_cost_from_undefined_unit_cost(client):
    for count in (0, 20):
        data = {"opening_by_level": {"A": count}, "periods": [{}],
                "financial_assumptions": {"salary_by_level": {"A": 0}}}
        result = client.post("/api/stress", json=data).json()
        assert result["baseline_total"] == result["total_delta"] == 0
        assert result["delta_percent"] is None
        for side in ("baseline", "stressed"):
            assert result["cost_per_output_"+side] == (0 if count else None)


def test_succession_api_exposes_only_defined_ratios(client):
    data = {"opening_by_level": {"A": 0, "B": 10}, "periods": [{}]}
    result = client.post("/api/succession", json=data).json()
    levels = {row["level"]: row for row in result["levels"]}
    assert levels["A"]["retirement_exposure"] is None
    assert levels["B"]["retirement_exposure"] == 0
    assert levels["B"]["coverage_ratio"] is None
    assert levels["A"]["coverage_ratio"] is None
    report = client.post("/api/reports/succession", json={"succession": result})
    assert report.status_code == 200 and "99.00" not in report.text
