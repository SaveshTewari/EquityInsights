"""Sequential synthetic acceptance via real application routes. No user store is opened."""
from collections import Counter
import json
import math
import os
from pathlib import Path
import resource
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

from synthetic_reference import (BASE, CASES, CUT, HEADER, LEVELS, SALARY, SECTORS,
                                 fit, movement_csv, panel, representation, scores, snapshot)

sys.path.insert(0, str(BASE))
checks = Counter()
targets = json.loads((BASE/"regulatory_packages/za-ee-sectoral-targets-2025.json").read_text())["targets"]
lookup = {(t["sector"], t["occupational_level"], t["group"]): t["target_percent"] for t in targets}


def compare(area, got, expected, *, approx=False):
    ok = math.isclose(got, expected, rel_tol=1e-11, abs_tol=1e-9) if approx else got == expected
    if not ok:
        raise AssertionError(f"{area}: observed {got!r}, expected {expected!r}")
    checks[area] += 1


def query(client, path, data=None, *, timing=None, label=None):
    start = time.perf_counter()
    response = client.get("/api/"+path) if data is None else client.post("/api/"+path, json=data)
    if not response.is_success:
        raise AssertionError((path, response.status_code, response.text[:400]))
    if timing is not None:
        timing[label or path] = round(1000*(time.perf_counter()-start), 2)
    return response.text if path.startswith("reports/") else response.json()


def ee_checks(client, idx, stock):
    sector = SECTORS[idx]
    for groups in representation(stock):
        result = query(client, "ee/analysis", dict(as_of="2025-12-31", sector=sector, representation=groups))
        for level, counts in groups.items():
            record = result["levels"][level]
            visible = {k:v for k,v in counts.items() if v >= 5}
            suppressed = len(counts)-len(visible)
            compare("EE", record["suppressed_count"], suppressed)
            compare("EE", set(record["groups"]), set(visible))
            for key, count in visible.items():
                item = record["groups"][key]
                compare("EE", item["count"], count)
                compare("EE", item["representation_share"], count/sum(visible.values()), approx=True)
                share = None if suppressed else count/sum(counts.values())
                compare("EE", item["workforce_share"], share, approx=not suppressed)
                target = lookup.get((sector, level, key))
                compare("EE", item.get("target_percent"), target)
                gap = share-target/100 if target is not None and not suppressed else None
                compare("EE", item.get("representation_gap"), gap, approx=gap is not None)


def compare_presets(client, stock):
    # Survival and hires per period from the documented preset definitions.
    configs = dict(baseline=(.87, 10), hiring_freeze=(.87, 0), accelerated_growth=(.87, 15),
                   contraction=(.85, 5), increased_turnover=(.79, 10), reduced_turnover=(.92, 10),
                   retirement_wave=(.85, 10), promotion_expansion=(.87, 10), custom=(.87, 10))
    output = query(client, "scenarios/compare", dict(opening_by_level=stock, n_periods=6,
                   scenario_names=list(configs), base_recruitment_by_level={"Unskilled":10}))
    baseline = None
    for name, (survival, hires) in configs.items():
        n = sum(stock.values())
        result = output["scenarios"][name]
        for j in range(6):
            n = n*(.865 if name == "retirement_wave" and j >= 3 else survival)+hires
            compare("presets", result["closing_series"][j], n, approx=True)
        if name == "baseline":
            baseline = n
        compare("presets", result["deviation_from_baseline_final"], n-baseline, approx=True)


def forecast_checks(client, idx, rows, closes, pooled, timing):
    train = [sum(x.values()) for x in closes[:CUT]]
    stock = closes[CUT-1]
    plan, predictions = fit(rows, closes, pooled, CUT)
    # Choose on an earlier 36+12 split only. This is an external selection rule.
    _, candidates = fit(rows, closes, pooled, 36)
    choice = min(candidates, key=lambda m: scores(train[:36], train[36:], candidates[m])["mae"])
    query_body = dict(opening_by_level=stock, periods=[plan]*12)
    output = query(client, "forecast", query_body, timing=timing)
    compare("flow", output["reconciled"], True)
    flow = [x["closing_total"] for x in output["records"]]
    for got, ref in zip(flow, predictions["Flow"], strict=True):
        compare("flow", got, ref, approx=True)
    reference_final = predictions["Flow"][-1]
    predictions["Flow"] = flow
    for model, options in [("Last", {}), ("Seasonal", {"season":12})]:
        # Call the actual point forecasters with training observations only.
        from equity_insights.stats.calibration import naive_forecast, seasonal_naive_forecast
        fn = naive_forecast if model == "Last" else seasonal_naive_forecast
        pred = fn(train, 12, **options)
        compare("point", pred, predictions[model])
        predictions[model] = pred
        roll = query(client, "backtest", dict(history=train, min_train=24, horizon=12, **options))
        pairs = []
        compare("rolling", len(roll["rolling_origin"]["origins"]), 13)
        for j, origin in enumerate(roll["rolling_origin"]["origins"], 24):
            expected = train[j-12:j] if options else [train[j-1]]*12
            compare("rolling", origin["train_end"], j)
            compare("rolling", origin["forecast"], expected)
            compare("rolling", origin["actual"], train[j:j+12])
            pairs.extend(zip(expected, train[j:j+12]))
        ref = scores(train, [a for p,a in pairs], [p for p,a in pairs])
        for key in ("mae", "rmse", "bias"):
            compare("rolling", roll[key], ref[key], approx=True)
        compare("rolling", roll["mape"], sum(abs(p/a-1) for p,a in pairs)/len(pairs), approx=True)
    costs = dict(salary_by_level=SALARY, recruitment_cost_per_hire=2500, onboarding_cost_per_hire=750,
                 training_cost_per_employee=150, replacement_cost_per_exit=1200, inflation_rate_per_period=.004)
    fin = query(client, "financials", dict(query_body, financial_assumptions=costs))
    current = stock.copy()
    total = 0
    rates = [plan[k] for k in ("voluntary_turnover_rate", "involuntary_turnover_rate", "retirement_rate")]
    hire = plan["recruitment_by_level"]
    for t, rec in enumerate(output["records"]):
        before = sum(current.values())
        for k, n in current.items():
            compare("flow", rec["opening_by_level"][k], n, approx=True)
            for label, rate in zip(("voluntary", "involuntary", "retirement"), rates):
                compare("flow", rec[label+"_exits_by_level"][k], rate*n, approx=True)
            current[k] = n*(1-sum(rates))+hire[k]
            compare("flow", rec["closing_by_level"][k], current[k], approx=True)
        components = dict(remuneration=sum(current[k]*SALARY[k] for k in current)*1.004**t,
                          training_cost=sum(current.values())*150, replacement_cost=before*sum(rates)*1200,
                          recruitment_cost=sum(hire.values())*2500, onboarding_cost=sum(hire.values())*750)
        total += sum(components.values())
        for key, val in dict(components, total=sum(components.values())).items():
            compare("cost", fin["periods"][t][key], val, approx=True)
    compare("cost", fin["total_cost"], total, approx=True)
    html = query(client, "reports/workforce", {"sections":{"forecast":output, "financial":fin},
                 "reporting_period":"2025"}, timing=timing)
    closing_display = f"{reference_final:,.2f}".rstrip("0").rstrip(".")
    compare("report", "Closing total</td><td>"+closing_display+"</td>" in html, True)
    compare("report", f"{total:,.2f}".rstrip("0").rstrip(".") in html, True)
    simulations = []
    for seed in (17, 29, 41):
        sim = query(client, "simulate", dict(opening_by_level=stock, assumptions=plan, n_sims=300,
                    n_periods=12, seed=seed, turnover_sd=0, recruitment_distribution="poisson"),
                    timing=timing, label=f"mc{seed}")
        compare("simulation", sim["deterministic_closing_total"], flow[-1], approx=True)
        # Independent thinning of opening stock and Poisson cohorts.
        surviving = 1-sum(rates)
        for h, point in enumerate(sim["periods"], 1):
            q = surviving**h
            variance = sum(stock.values())*q*(1-q)+sum(hire.values())*sum(surviving**i for i in range(h))
            compare("simulation", abs(point["mean"]-flow[h-1]) <= 5*math.sqrt(variance/300), True)
            compare("simulation", 0 <= point["p5"] <= point["p50"] <= point["p95"], True)
        simulations.append(sim["periods"])
    predictions["MC"] = [x["mean"] for x in simulations[0]]
    # Other recruitment distributions and correlated shocks are separate forecasts,
    # with all hyperparameters fixed without fifth-year observations.
    variants = {
        "Gaussian": dict(recruitment_distribution="gaussian"),
        "NegBin": dict(recruitment_distribution="negbin", negbin_dispersion=2),
        "Shock": dict(recruitment_distribution="poisson", shock={
            "enabled":True, "turnover_shock_sd":.005, "persistence":.6, "cross_level_correlation":.5}),
    }
    variant_hits = {}
    for name, options in variants.items():
        sim = query(client, "simulate", dict(opening_by_level=stock, assumptions=plan, n_sims=300,
                    n_periods=12, seed=17, turnover_sd=0, **options))
        predictions[name] = [point["mean"] for point in sim["periods"]]
        for point in sim["periods"]:
            compare("simulation", 0 <= point["p5"] <= point["p50"] <= point["p95"], True)
        variant_hits[name] = sim["periods"]
    # Only now score the sealed fifth year.
    actual = [sum(x.values()) for x in closes[CUT:]]
    coverage = [sum(p["p5"] <= a <= p["p95"] for p,a in zip(path, actual, strict=True))
                for path in simulations]
    variants_covered = {model: sum(x["p5"] <= y <= x["p95"] for x,y in zip(points,actual,strict=True))
                        for model, points in variant_hits.items()}
    return dict(variant_hits=variants_covered, origin=train[-1], actual=actual[-1], choice=choice, hits=coverage,
                metrics={k:scores(train, actual, v) for k,v in predictions.items()},
                reference_final=reference_final, prediction=flow[-1], cost=total, actual_cost=fin["total_cost"])


def planning(client, stock):
    period = dict(recruitment_by_level={"Unskilled": 3}, promotions=[
        dict(from_level="Skilled technical", to_level="Senior management", count=2)])
    body = dict(opening_by_level=stock, periods=[period])
    forecast = query(client, "forecast", body)
    expected = stock.copy()
    expected["Senior management"] += 2
    expected["Skilled technical"] -= 2
    expected["Unskilled"] += 3
    compare("planning", forecast["closing_by_level"], expected)
    pay = sum(n*SALARY[k] for k,n in expected.items())
    partial = query(client, "feasibility", dict(body, constraints={"max_recruitment_per_period":3}))
    compare("planning", partial["status"], "conditionally_feasible")
    for cap, outcome in [(2, "infeasible"), (3, "feasible")]:
        limits = dict(max_recruitment_per_period=cap, max_promotions_per_period=2,
                      training_capacity_per_period=2, max_budget_per_period=pay,
                      min_total_headcount=sum(stock.values()), max_total_headcount=sum(expected.values()))
        feasibility = query(client, "feasibility", dict(body, constraints=limits,
                            financial_assumptions={"salary_by_level": SALARY}))
        compare("planning", feasibility["status"], outcome)
    succession = query(client, "succession", dict(body, config={
        "promotion_readiness_rate":.6, "training_cost_per_promotion":2000}))
    senior = next(row for row in succession["levels"] if row["level"] == "Senior management")
    compare("planning", senior["pipeline_capacity"], 1.2)
    compare("planning", succession["training_investment_estimate"], 4000)
    stress = query(client, "stress", dict(body, financial_assumptions={"salary_by_level": SALARY},
                   stress={"hiring_freeze": True, "staffing_shortfall_cost_per_vacancy":5000,
                           "budget_reduction_fraction":.1}))
    compare("planning", stress["baseline_total"], pay)
    compare("planning", stress["total_delta"], -28500)
    compare("planning", stress["shortfall_total"], 15000)
    compare("planning", stress["budget_excess"], max(0,pay-28500-.9*pay), approx=True)
    compare("planning", stress["cost_per_output_stressed"], (pay-28500)/sum(stock.values()), approx=True)


def evaluate(client, idx):
    name = "Synthetic"+CASES[idx][0]
    rows, closes, pooled = panel(idx)
    timing = {}
    body = dict(csv_text=movement_csv(rows), kind="workforce_movements", name=name)
    compare("import", query(client, "data/preview", body)["issues"], [])
    stored = query(client, "data/import", body, timing=timing)
    compare("import", stored["committed"], True)
    exported = query(client, f"data/datasets/{name}/export")
    stock = closes[-1]
    for source in (stored["payload"], exported):
        compare("balance", source["by_level"], stock)
        compare("balance", source["total_headcount"], sum(stock.values()))
        for t, item in enumerate(source["rows"]):
            original = rows[t]
            compare("row", tuple(item[k] for k in HEADER.strip().split(",")), original)
            compare("balance", item["closing_implied"], closes[t//6][original[1]])
    snap = query(client, "data/import", dict(csv_text=snapshot(stock), name=name+"Snapshot"))
    compare("balance", snap["payload"]["by_level"], stock)
    compare("balance", query(client, "data/compare", dict(name_a=name, name_b=name+"Snapshot"))["delta_total"], 0)
    rates = query(client, "calibration/turnover-params", {"records":pooled})
    totals = {k:sum(r[k] for r in pooled) for k in pooled[0]}
    compare("pooled", rates["opening_total"], totals["opening"])
    for field, key in zip(("voluntary_exits","involuntary_exits","retirements","hires"),
                          ("voluntary_rate","involuntary_rate","retirement_rate","hire_ratio")):
        compare("pooled", rates[key], totals[field]/totals["opening"], approx=True)
    compare("pooled", rates["total_exit_rate"], (totals["hires"]+CASES[idx][1]-
            sum(stock.values()))/totals["opening"], approx=True)
    # Replay the last transition from observed source-level rates, excluding new hires.
    matrix, opening, expected = {}, {}, {"EXIT":0}
    for j, (_, key, n, v, i, r, incoming, up, hires) in enumerate(rows[-6:]):
        opening[key] = n
        expected[key] = stock[key]-hires
        expected["EXIT"] += v+i+r
        matrix[key] = {key:1-(v+i+r+up)/n, "EXIT":(v+i+r)/n}
        if up:
            matrix[key][LEVELS[j-1]] = up/n
    trans = query(client, "transitions", dict(counts=opening, matrix=matrix))
    compare("transition", trans["conserved"], True)
    for k, n in expected.items():
        compare("transition", trans["expected"].get(k,0), n, approx=True)
    ee_checks(client, idx, stock)
    compare_presets(client, stock)
    planning(client, stock)
    output = forecast_checks(client, idx, rows, closes, pooled, timing)
    query(client, "scenarios", dict(name=name, payload=dict(stock=stock)))
    return dict(output, final=sum(stock.values()), timing=timing,
                peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def boundaries(client):
    moves = dict(counts={"East":100, "West":50},
                 matrix={"East":{"East":.8, "West":.15, "EXIT":.05},
                         "West":{"West":.9, "East":.1}})
    compare("transfer", query(client, "transitions", moves)["expected"], {"East":85,"West":60,"EXIT":5})
    for n in (0, 10000000):
        plan = dict(opening_by_level={"A":n}, periods=[{}]*12)
        compare("boundary", query(client, "forecast", plan)["closing_total"], n)
        for salary in (0, 1000000):
            fin = query(client, "financials", dict(plan, financial_assumptions={"salary_by_level":{"A":salary}}))
            compare("boundary", fin["total_cost"], 12*n*salary)
    for scale in (1, 5):
        result = query(client, "ee/analysis", {"representation":{"Level":{"X":scale*5,"Y":scale*15}}})
        compare("scaling", result["levels"]["Level"]["groups"]["X"]["workforce_share"], .25)
    history = [10,20]*12+[20,10]*6
    result = query(client, "backtest", {"history": history, "min_train":24, "horizon":12, "season":12})
    compare("boundary", result["rmse"], 10)
    compare("boundary", client.post("/api/backtest", json={"history":[3,4],"min_train":2}).status_code, 422)
    for date, valid in [("2024-02-29",True),("2025-02-29",False)]:
        csv = HEADER+date+",Unskilled,10,0,0,0,0,0,0\n"
        report = query(client, "data/preview", {"csv_text":csv,"kind":"movements"})
        compare("boundary", not report["issues"], valid)


def scorecard(results, stream):
    """Compact, timing-independent evidence for all synthetic model paths."""
    import csv
    out = csv.writer(stream, lineterminator="\n")
    out.writerow(["synthetic_case", "model", "mae", "rmse", "bias", "wape_fraction", "mase",
                  "error_h1", "error_h3", "error_h6", "error_h12", "p5_p95_hits_of_12"])
    for name, result in results.items():
        hits = dict(result["variant_hits"], MC=result["hits"][0])
        for model, metrics in result["metrics"].items():
            values = [metrics[key] for key in ("mae", "rmse", "bias", "wape", "mase")]
            out.writerow([name, model, *["" if x is None else f"{round(x, 6) or 0:.6f}"
                                         for x in values+metrics["errors"]], hits.get(model)])


def restart():
    from fastapi.testclient import TestClient
    from equity_insights.app.main import create_app
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        for idx, (name, *_) in enumerate(CASES):
            stock = panel(idx)[1][-1]
            scenario = query(client, "scenarios/Synthetic"+name)
            compare("restart", scenario["payload"]["stock"], stock)
            compare("restart", query(client, "data/datasets/Synthetic"+name)["payload"]["by_level"], stock)
        compare("restart", client.get("/api/scenarios/AfterBackup").status_code, 404)
    print(json.dumps(checks))


def validate(work):
    os.environ.update(EQUITY_INSIGHTS_DB=str(work/"validation.db"), EQUITY_INSIGHTS_REQUIRE_AUTH="0")
    from fastapi.testclient import TestClient
    from equity_insights.app import main
    from equity_insights.regulatory.registry import activate_package
    main.BACKUP_DIR = work/"backups"
    base = work/"regulatory_packages"
    base.mkdir()
    for package in main.REGULATORY_BASE_DIR.glob("za-*.json"):
        shutil.copy(package, base)
    activate_package("za-ee-sectoral-targets-2025", base)
    main.REGULATORY_BASE_DIR = base
    results = {}
    with TestClient(main.create_app(), base_url="http://127.0.0.1") as client:
        boundaries(client)
        for idx, (name,*_) in enumerate(CASES):
            print("Validating", name, file=sys.stderr, flush=True)
            results[name] = evaluate(client, idx)
        backup = query(client, "backup", {})
        compare("backup", backup["verified"], True)
        query(client, "scenarios", dict(name="AfterBackup", payload={"flag":1}))
        compare("backup", query(client, "scenarios/AfterBackup")["payload"]["flag"], 1)
        query(client, "restore", dict(filename=backup["filename"]))
        compare("backup", client.get("/api/scenarios/AfterBackup").status_code, 404)
    with sqlite3.connect(work/"validation.db") as db:
        compare("backup", db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
    child = subprocess.check_output([sys.executable, __file__, "--restart"], text=True)
    checks.update(json.loads(child))
    print(json.dumps(dict(checks=checks, total=sum(checks.values()), results=results), allow_nan=False))


if __name__ == "__main__":
    if "--scorecard" in sys.argv:
        scorecard(json.load(sys.stdin)["results"], sys.stdout)
    elif "--restart" in sys.argv:
        if not os.environ.get("EQUITY_INSIGHTS_DB", "").endswith("/validation.db"):
            raise SystemExit("Run the parent validation first.")
        restart()
    else:
        with tempfile.TemporaryDirectory(dir=BASE, prefix=".panel-") as temp:
            validate(Path(temp))
