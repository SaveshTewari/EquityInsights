"""Fictional aggregate panel and independent references. Standard library only."""
import json
import math
import random
from pathlib import Path

LEVELS = ["Top management", "Senior management", "Professionally qualified",
          "Skilled technical", "Semi-skilled", "Unskilled"]
EE_LEVELS = ["Top Management", "Senior Management", "Professionally Qualified & Middle Management",
             "Skilled Technical"]
SALARY = dict(zip(LEVELS, [105000, 72000, 47000, 28000, 15500, 9500]))
HEADER = ("period,occupational_level,opening,voluntary_exits,involuntary_exits,"
          "retirements,promotions_in,promotions_out,hires\n")
# name, starting size, Gazette sector column, monthly voluntary risk, hiring intensity
CASES = [
    ("Retail", 55, 18, .025, .029),
    ("Manufacturing", 350, 11, .012, .017),
    ("Finance", 1200, 8, .009, .014),
    ("Logistics", 5000, 16, .016, .020),
    ("Stable", 600, 6, .010, .014),
    ("Expansion", 450, 10, .012, .038),
    ("Restructuring", 1500, 12, .013, .012),
    ("Seasonal", 800, 1, .015, .019),
]
SECTORS = ["Wholesale and Retail Trade; Repair of Motor Vehicles and Motorcycles",
           "Manufacturing", "Financial and Insurance Activities", "Transportation and Storage",
           "Education", "Information and Communication", "Mining and Quarrying",
           "Accommodation and Food Service Activities"]
CUT = 48
BASE = Path(__file__).resolve().parents[1]


def allocate(n, weights):
    bounds = [round(n * sum(weights[:i]) / sum(weights)) for i in range(len(weights)+1)]
    return [b-a for a, b in zip(bounds, bounds[1:])]


def panel(index):
    name, size, _, voluntary, hire = CASES[index]
    rng = random.Random(4700 + index)
    weights = [2, 7, 18, 33, 25, 15] if index != 2 else [3, 12, 42, 30, 10, 3]
    stock = allocate(size, weights)
    rows, closes, pooled = [], [], []
    for t in range(60):
        month = t % 12 + 1
        date = f"{2021+t//12}-{month:02}"
        n = sum(stock)
        shock = index == 6 and t in (33, 49, 50, 51)
        winter = index == 7 and month in (1, 2)
        peak = index == 7 and month in (10, 11)
        # Stochastic rounding of aggregate volumes, without creating employee records.
        def draw(x):
            return math.floor(x + rng.random())
        v, i, r, up, hires = [], [], [], [], []
        for j, count in enumerate(stock):
            v.append(draw(count * (voluntary + .062 * winter) * rng.uniform(.7, 1.3)))
            i.append(draw(count * (.003 + .065 * shock)))
            r.append(draw(count * .001))
            up.append(min(count-v[-1]-i[-1]-r[-1], draw(count*.003)) if j else 0)
            hires.append(draw(count * (hire + .068 * peak) * rng.uniform(.75, 1.25)))
        incoming = up[1:] + [0]
        if index == 4:
            up = incoming = [0]*6
            hires = [sum(x) for x in zip(v, i, r)]
        after = []
        for j, level in enumerate(LEVELS):
            out = v[j]+i[j]+r[j]+up[j]
            assert out <= stock[j]
            after.append(stock[j]-out+incoming[j]+hires[j])
            rows.append((date, level, stock[j], v[j], i[j], r[j], incoming[j], up[j], hires[j]))
        assert sum(after) == n + sum(hires)-sum(v)-sum(i)-sum(r)
        pooled.append(dict(opening=n, voluntary_exits=sum(v), involuntary_exits=sum(i),
                           retirements=sum(r), hires=sum(hires)))
        closes.append(dict(zip(LEVELS, after)))
        stock = after
    return rows, closes, pooled


def movement_csv(rows):
    return HEADER + "".join(",".join(map(str, row))+"\n" for row in rows)


def snapshot(stock):
    return "occupational_level,department,headcount\n" + "".join(
        f"{level},Synthetic Operations,{n}\n" for level, n in stock.items())


def representation(stock):
    race = {}
    for level, n in stock.items():
        labels = [f"{group} {gender}" for group in ("African", "Coloured", "Indian", "White")
                  for gender in ("Female", "Male")]
        race[level] = dict(zip(labels, allocate(n, [31, 32, 6, 7, 4, 5, 7, 8])))
    # Separate synthetic designation breakdown. Never infer designation from race.
    ee = {level: dict(zip(["Designated groups — Male", "Designated groups — Female",
                           "Remaining workforce"], allocate(stock[key], [36, 39, 25])))
          for level, key in zip(EE_LEVELS, LEVELS)}
    n = sum(stock.values())
    ee["Disability only"] = {"Persons with disabilities — All": round(n*.04),
                             "Remaining workforce": n-round(n*.04)}
    return race, ee


def browser_cases():
    cases = []
    targets = json.loads((BASE/"regulatory_packages/za-ee-sectoral-targets-2025.json").read_text())["targets"]
    for idx, (name, *_) in enumerate(CASES):
        rows, closes, pooled = panel(idx)
        stock = closes[-1]
        _, ee = representation(stock)
        target = next(t["target_percent"] for t in targets if t["sector"] == SECTORS[idx]
                      and t["occupational_level"] == "Skilled Technical"
                      and t["group"] == "Designated groups — Male")
        cases.append(dict(target=target, name="Synthetic"+name, csv=movement_csv(rows), stock=stock,
                          totals=[sum(x.values()) for x in closes], salary=SALARY,
                          payroll=sum(n*SALARY[k] for k, n in stock.items()), sector=SECTORS[idx],
                          ee=ee, exits=sum(x["voluntary_exits"] for x in pooled),
                          exposure=sum(x["opening"] for x in pooled)))
    return cases


def fit(rows, closes, pooled, cut):
    # Slice first. No fitted value may depend on a row from the evaluation period.
    training = pooled[:cut]
    exposure = sum(x["opening"] for x in training)
    rates = [sum(x[k] for x in training)/exposure for k in
             ("voluntary_exits", "involuntary_exits", "retirements")]
    hires = {k: sum(x[-1] for x in rows[:6*cut] if x[1] == k)/cut for k in LEVELS}
    plan = dict(voluntary_turnover_rate=rates[0], involuntary_turnover_rate=rates[1],
                retirement_rate=rates[2], recruitment_by_level=hires, promotions=[])
    train = [sum(x.values()) for x in closes[:cut]]
    y = train[-1]
    predictions = {m: [] for m in ("Last", "Average", "Seasonal", "Drift", "Flow")}
    for h in range(1, 13):
        y = y*(1-sum(rates)) + sum(hires.values())
        for key, value in zip(predictions, (train[-1], sum(train)/cut, train[-13+h],
                                             train[-1]+h*(train[-1]-train[0])/(cut-1), y)):
            predictions[key].append(value)
    return plan, predictions


def scores(train, actual, pred):
    errors = [p-y for y, p in zip(actual, pred, strict=True)]
    n = len(errors)
    sae = sum(map(abs, errors))
    denom = sum(map(abs, actual))
    scale = sum(abs(x-y) for x, y in zip(train, train[1:]))/(len(train)-1)
    return dict(mae=sae/n, rmse=math.sqrt(sum(x*x for x in errors)/n), bias=sum(errors)/n,
                wape=sae/denom if denom else None, mase=sae/n/scale if scale else None,
                errors=[errors[h-1] for h in (1, 3, 6, 12)])


if __name__ == "__main__":
    import sys
    dest = Path(sys.argv[1])
    dest.mkdir(exist_ok=False)
    for case in browser_cases():
        stem = case["name"]
        (dest / (stem+".csv")).write_text(case.pop("csv"))
        (dest / (stem+"Snapshot.csv")).write_text(snapshot(case["stock"]))
        case["race_gender"], _ = representation(case["stock"])
        (dest / (stem+".json")).write_text(json.dumps(case, indent=2))
