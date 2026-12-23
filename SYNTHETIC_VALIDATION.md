# Equity Insights | Independent synthetic workforce validation

**19 December 2026 · Qualified pass for a synthetic portfolio demonstration**

An analyst can demonstrate how aggregate workforce records become reconciled
forecasts, cost projections and printable comparisons. The most important finding
is a limitation of the assumptions. In the expanding organisation, fixed hiring
volumes led to an estimate of 1,367 people against a synthetic outcome of 1,636.
In restructuring, the same method projected 1,063 against 859. Both calculations
matched an independent recurrence. Neither forecast was adequate for that change
in staffing pattern.

The baseline was `19edeb5d6126141fd8541936f82e9ea3ca6899a2`. This exercise used
fictional aggregates only. [The scorecard](SYNTHETIC_SCORES.csv) contains all
72 scenario–model combinations, including signed errors at four horizons.
The [acceptance ledger](ACCEPTANCE.md) records earlier tests separately.

## What was tested

| Question | Finding |
|---|---|
| Do the calculations implement the specified formulas? | 19,490 comparisons passed after correction. This count includes repeat checks across storage and export, and comparison of an entire row or sequence counts once. |
| Does the workflow work? | The same eight panels passed through the dashboard, application API and SQLite. A fresh Python process read the restored database. See browser results below. |
| Which forecasts helped? | Drift had the lowest average absolute error across these eight cases. Repeating the previous year worked best in the seasonal case. No method won everywhere. |
| Will these errors recur in an employer's workforce? | Unknown. An empirical assessment requires frozen forecasts and subsequently observed organisational outcomes. |
| Are these current legal targets for an employer? | Unverified. All comparisons use a dated local package and a user-selected sector. No current legal assessment was made. |

## Independent test population

[The generator](scripts/synthetic_reference.py) imports only the Python standard
library. It emits 60 month ends from January 2021 through December 2025 and six
levels per month. It includes no employee IDs, dates of birth or personal
records. The application templates determine the CSV columns. A second snapshot
represents the last closing balance in one fictional department.

| Organisation | Seed | Opening | Voluntary exits | Involuntary exits | Retirements | Hires | Promotions | Final | Net growth |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Retail | 4700 | 55 | 84 | 8 | 6 | 99 | 11 | 56 | 1.8% |
| Manufacturing | 4701 | 350 | 265 | 60 | 20 | 365 | 57 | 370 | 5.7% |
| Finance | 4702 | 1,200 | 660 | 225 | 83 | 1,009 | 217 | 1,241 | 3.4% |
| Logistics | 4703 | 5,000 | 4,815 | 900 | 304 | 6,097 | 876 | 5,078 | 1.6% |
| Stable | 4704 | 600 | 349 | 111 | 42 | 502 | 0 | 600 | 0.0% |
| Expansion | 4705 | 450 | 642 | 157 | 67 | 2,052 | 160 | 1,636 | 263.6% |
| Restructuring | 4706 | 1,500 | 959 | 511 | 73 | 902 | 223 | 859 | −42.7% |
| Seasonal | 4707 | 800 | 1,134 | 131 | 47 | 1,303 | 125 | 791 | −1.1% |

The six opening weights, senior to junior, are 2/7/18/33/25/15, or
3/12/42/30/10/3 in finance. Cumulative rounding preserves the specified opening.
The monthly voluntary and hiring percentages in table order are 2.5/2.9,
1.2/1.7, 0.9/1.4, 1.6/2.0, 1.0/1.4, 1.2/3.8, 1.3/1.2 and 1.5/1.9.
Uniform multipliers of 0.7–1.3 and 0.75–1.25 vary these volumes by level.
Base involuntary exits, retirement and upward promotions use 0.3%, 0.1%
and 0.3% of opening stock. Counts use stochastic rounding. Promotions cannot
exceed survivors. The top level has no upward destination.

- Stable replaces every exit at the same level and has no promotions.
- Restructuring adds 6.5 percentage points of involuntary exits in October
  2023 and February–April 2025.
- Seasonal adds 6.8 points to October–November hiring and 6.2 points to
  January–February voluntary exits before the random multipliers.
- CSV has no lateral-transfer column. A separate matrix moves 15 people
  east to west, five west to east and five to exit. From 100 and 50, both
  the reference and API give 85 east, 60 west and five exits.

### Source assessment and protected characteristics

The [IBM attrition example](https://github.com/IBM/employee-attrition-aif360)
identifies Kaggle as the source, ODbL for the database and DbCL for its
contents. Its employee-level attrition classification task lacks the complete
monthly opening, promotion and closing ledger required for this test. No rows
were downloaded, redistributed or used to infer protected attributes.

The generator creates two independent, aggregate closing snapshots. The first
allocates female/male pairs with weights 31/32, 6/7, 4/5 and 7/8 across African,
Coloured, Indian and White categories. The second allocates designated male,
designated female and remaining workforce at 36/39/25 per applicable level.
A separate disability breakdown uses 4% of the full closing workforce, rounded.
These are fictional inputs, independent of the packaged targets. They do not
encode connections between individuals or imply that other attributes establish
designation. The two snapshots are never summed.

The scenario sectors in order are wholesale/retail, manufacturing, finance,
transport/storage, education, information/communication, mining and accommodation.
The test explicitly maps the upper four import levels to the packaged labels,
including Professionally Qualified & Middle Management. Exact sector, level
and group keys select a percentage as of 31 December 2025. The gap in percentage
points is 100 × group count / level count less the packaged percentage.
For retail, 9 of 25 in Skilled Technical gives 36%, versus 48.1% in the
package, a gap of −12.1 points. The disability cell of two is suppressed.

Counts below five are withheld. A visible-only share uses the sum of disclosed
cells. Any suppression at that level withholds workforce shares and gaps.
Absent targets stay unavailable. Existing date tests withhold the gap on
14 April 2025 and compute +6.4 points for 25% versus 18.6% on 15 April.
The [Gazette cross-check](tests/test_gazette_transcription.py) matches all
234 keys and percentages to the stored text. National and provincial EAP
records remain separate. Gauteng's 30.6% share in one reference and 100%
within-province total in the other are different denominators. No EAP is
automatically substituted for a sector target. Employer scope, exclusions,
legal developments and annual plans require independent review.

## Calculation audit

[The runner](scripts/validate_workforce.py) uses separate formulas and exercises
FastAPI routes. It calls the application's last-value and seasonal engines only
to obtain predictions under test. Expected values come from independent code.
Generated histories are available to import and descriptive checks. Forecast
fitting slices the training window before calculating any parameter.

**Comparison rules.** Counts, accounting identities, classifications, missing
values and saved structures require exact equality. Floating-point expected
flows, ratios and money use the larger of 1e−9 absolute and 1e−11 relative
tolerance for accumulation and order-of-operation differences. Rendered values
use the application's displayed precision, up to two decimals. Sampling checks
use the distribution-specific rules below. A failed assertion stops the runner.

| Comparison group | Checks |
|---|---:|
| Import, movement tuples, balances, snapshot equivalence and export | 11,584 |
| Pooled rates, observed transition mass and lateral transfers | 113 |
| EE counts, denominators, suppression, targets, gaps and scaling | 1,978 |
| Scenario presets and planning constraints | 592 |
| Forecast flows, point predictions and rolling evaluation | 3,704 |
| Financial projections and HTML values | 600 |
| Simulation moments and interval ordering | 888 |
| Boundary cases, backup and fresh process | 31 |
| **Total** | **19,490** |

Each level closes at opening less three exit types and promotions out, plus
promotions in and hires. The next opening must match exactly. Pooled rates
divide summed events by summed openings. For retail, total exits are
98 / 3,434 = 2.854% per month of exposure. Promotions cancel in the
organisation total. For the last month, dividing each observed outflow by
source opening gives a transition matrix. Expected retained counts are closing
less external hires. All eight replayed matrices conserved mass.

Planning tests recruit three unskilled workers and promote two skilled workers
to senior management. The promotion contribution to total employment is zero.
Readiness of 60% gives 1.2 expected successors and ZAR 4,000 in training
at ZAR 2,000 per promotion. A recruitment cap of two fails. A cap of three
alone is conditional under the six-dimension contract. Supplying all six
passing limits gives feasible. Freezing the three hires reduces salary cost by
ZAR 28,500 and adds a separate vacancy proxy of ZAR 15,000. The reference
also checks budget excess and cost per unit of output. Nine scenario presets,
including custom defaults, are checked over six periods against independent
survival and hiring recurrences. The preset rates are separate from the
historical estimates.

Monthly salaries in ZAR are 105,000 / 72,000 / 47,000 / 28,000 / 15,500 /
9,500 from highest to lowest level. Monthly cost equals closing payroll
multiplied by 1.004 raised to the zero-based period index, plus ZAR 3,250
per hire, 150 per closing employee and 1,200 per exit. The first period
has no uplift. The following projected costs use fitted flows throughout
the twelve months. These projections describe scenario costs. No expenditure was observed.

| Case | Origin | Expected final | API final | Withheld final | Expected ZAR | API ZAR |
|---|---:|---:|---:|---:|---:|---:|
| Retail | 60 | 60.23 | 60.23 | 56 | 27,839,107.40 | 27,839,107.40 |
| Manufacturing | 364 | 365.33 | 365.33 | 370 | 141,664,907.90 | 141,664,907.90 |
| Finance | 1,229 | 1,233.11 | 1,233.11 | 1,241 | 677,695,645.19 | 677,695,645.19 |
| Logistics | 5,057 | 5,067.79 | 5,067.79 | 5,078 | 2,028,814,088.07 | 2,028,814,088.07 |
| Stable | 600 | 600.00 | 600.00 | 600 | 223,654,173.85 | 223,654,173.85 |
| Expansion | 1,266 | 1,366.55 | 1,366.55 | 1,636 | 540,611,510.76 | 540,611,510.76 |
| Restructuring | 1,111 | 1,062.83 | 1,062.83 | 859 | 430,049,312.52 | 430,049,312.52 |
| Seasonal | 798 | 775.13 | 775.13 | 791 | 317,268,277.39 | 317,268,277.39 |

Maximum unrounded differences were 2.73 × 10⁻¹² people and ZAR 0.0000012
across final headcounts and cumulative costs. The independent accounting
tests for integer movement data have no rounding allowance.

## Forecast performance on unseen synthetic outcomes

**Origin and horizon.** The first 48 monthly closes end in December 2024.
Each model produces one 12-month path without updating from January–December
2025. The fit is identical with the final year physically removed. Rolling
checks inside training use 13 origins ending at months 24 through 36, each
predicting 12 steps. The runner compares every prefix boundary, forecast,
actual slice, pooled MAE, RMSE, bias and MAPE for last-value and seasonal
models. These overlapping scores do not count as additional holdouts.

**Models.** Last repeats the final training count. Average uses all 48
training closes. Seasonal repeats the last 12 months. Drift extrapolates
the change from the first to last training close over 47 intervals. Flow uses
the application's deterministic forecast. Each level starts at its final
training close, loses its share of pooled exits and receives its own mean
monthly hires. No future promotions or shock dates are supplied. Promotions
are tested separately because they conserve overall headcount. The independent
total recurrence is `next = current × (1 − pooled exit rate) + mean monthly hires`.

MC is the Poisson recruitment simulation mean. Gaussian uses hiring SD of
15% with integer rounding and non-negative clipping. NegBin uses dispersion
two. Shock combines Poisson recruitment with a correlated turnover shock
of SD 0.005, persistence 0.6 and cross-level correlation 0.5. Each uses
300 paths, seed 17 and zero additional turnover volatility. Binomial exits
remain random. Average and Drift are external benchmarks. All four simulation
columns use sample means, so small rank differences can reflect sampling noise.

### Mean absolute error in people

| Case | Last | Average | Seasonal | Drift | Flow | MC | Gaussian | NegBin | Shock |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Retail | 2.25 | **1.06** | 2.00 | 2.66 | 2.38 | 2.67 | 1.81 | 2.53 | 2.98 |
| Manufacturing | **2.58** | 10.12 | 3.33 | 2.89 | 2.69 | 2.91 | 2.76 | 2.75 | 2.82 |
| Finance | 4.83 | 21.75 | 7.33 | **2.48** | 3.29 | 3.54 | 2.82 | 2.73 | 2.67 |
| Logistics | 22.33 | 30.37 | 21.50 | 14.38 | 16.44 | 18.07 | **13.26** | 23.17 | 19.31 |
| Stable | **0.00** | **0.00** | **0.00** | **0.00** | **0.00** | 0.40 | 0.10 | 0.74 | 0.77 |
| Expansion | 192.25 | 664.83 | 341.08 | **80.92** | 136.17 | 137.91 | 134.40 | 135.50 | 137.07 |
| Restructuring | 198.25 | 391.19 | 221.42 | **145.97** | 171.35 | 170.96 | 169.99 | 170.08 | 170.41 |
| Seasonal | 72.75 | 28.75 | **8.33** | 78.56 | 65.03 | 64.87 | 66.30 | 63.89 | 64.88 |
| Equal-case mean | 61.91 | 143.51 | 75.62 | 40.98 | 49.67 | 50.17 | 48.93 | 50.17 | 50.11 |

Bold marks the smallest error within numerical tolerance. The equal-case mean
gives each organisation one vote, although errors in people tend to be larger
for bigger employers. A simple selection exercise fitted the five deterministic
candidates on months 1–36 and picked the lowest MAE on months 37–48, breaking
ties in table order. Its final-year mean MAE was 36.23. This is an external
selection exercise on eight series. The dashboard does not automatically
select a winning model.

### Deterministic flow errors and model chosen before the holdout

| Case | H1 | H3 | H6 | H12 | RMSE | Bias | WAPE | MASE | Selected |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Retail | 1.02 | 3.07 | 2.13 | 4.23 | 2.67 | 2.38 | 4.13% | 2.04 | Flow |
| Manufacturing | -1.88 | 4.36 | 1.70 | -4.67 | 3.00 | 0.83 | 0.74% | 1.98 | Drift |
| Finance | -2.63 | -4.91 | 1.14 | -7.89 | 3.84 | -2.55 | 0.27% | 1.68 | Drift |
| Logistics | 2.00 | -25.06 | -21.28 | -10.21 | 19.18 | -16.11 | 0.32% | 2.21 | Seasonal |
| Stable | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00% | — | Last |
| Expansion | -11.86 | -52.01 | -121.29 | -269.45 | 158.91 | -136.17 | 9.34% | 7.95 | Drift |
| Restructuring | -0.43 | 137.94 | 206.59 | 203.83 | 183.32 | 171.28 | 18.77% | 20.81 | Flow |
| Seasonal | 49.76 | 87.48 | 79.52 | -15.87 | 70.44 | 59.67 | 8.97% | 3.87 | Seasonal |

H1, H3, H6 and H12 are signed errors at the stated month, one observation
each per organisation. Positive values indicate overprediction. MAE is mean
absolute error, RMSE is the square root of mean squared error and bias is
mean signed error over all 12 observations. WAPE divides total absolute
error by total absolute actual headcount. MASE divides MAE by the training
mean absolute one-step change. A zero denominator leaves the measure blank.
For a hand check, alternating errors of +3 and −4 yield MAE 3.5, bias −0.5
and RMSE √12.5. WAPE is unavailable if all actuals are zero.

- **Stable staffing.** Every deterministic method reproduced 600 within
  floating-point tolerance. There is no training variation to scale MASE.
- **Small fluctuations.** The historical average won retail and the last
  observation won manufacturing. Finance favoured drift. Gaussian hiring
  produced the lowest observed logistics error, with no significance claim.
- **Expansion and restructuring.** Drift reduced error relative to fixed
  monthly hires in both. A fixed hiring count cannot keep pace with
  proportional expansion, and historical averages cannot anticipate the
  timing of an unannounced exit programme.
- **Seasonality.** Repeating last year's closes reduced MAE from 65.03 for
  flow to 8.33. A separate phase-reversal test of alternating 10 and 20
  gives seasonal RMSE 10, illustrating sensitivity to a changed cycle.

## Distribution and interval checks

For 100 people, 20% exit probability and ten hires, expected closing is 90.
Independent survival variance is 16. Fixed hiring, Poisson hiring and negative
binomial hiring with dispersion two give total variances of 16, 26 and 76.
[The distribution tests](tests/test_synthetic_panel.py) use 1,200 samples for
each distribution and each seed 17, 29 and 41, then repeat the runs. They check
the mean within five standard errors and variance within 30% as a broad
screen for dispersion errors including heavy tails. They recompute population
SD, inclusive linear quantiles and strict-below and inclusive-at-least
probabilities directly from the raw totals. Seeded sample distributions
repeated. Existing tests also cover stochastic promotions, availability
clipping, sensitivity, zero events and shocks.

For the Poisson panel model, let q be one-period survival and H expected
monthly hiring. At horizon h the independent variance is
`N₀ qʰ (1 − qʰ) + H × sum(qⁱ, i = 0…h−1)`. All 288 sample means across
eight organisations, 12 months and three seeds fell within five standard
errors of the deterministic expectation. This checks simulation mechanics.

**Prediction intervals.** Inclusive P5–P95 coverage of the 96 withheld
case-months was 65/96 (67.7%) at seed 17 and 64/96 (66.7%) at seeds 29
and 41. At seed 17 the first five organisations each had 12 hits, expansion
and restructuring had one each, and seasonal had three. Gaussian, NegBin
and Shock gave 63, 66 and 65 hits respectively. These intervals missed the
nominal 90% coverage across this exercise. They describe conditional paths
under the assumed process. Repeating seeds on the same outcomes does not
increase the number of observations. The generator uses stochastic rounding
and different movement dynamics, and the horizons are dependent.

## End-to-end acceptance and resource use

### Feature inventory and scope

- **Data and planning.** CSV preview and commit, validation feedback, synthetic
  and imported source selection, movement history, snapshot comparison,
  JSON export, planning horizon, salary and promotion assumptions, saved plans,
  reset, reload, comparison, feasibility and successor readiness were exercised.
  Six-month preset tests check the totals and final deviation. They cannot
  detect reallocations between levels that leave headcount unchanged. The
  explicit promotion path separately checks each resulting level.
- **Analytics.** The checks cover deterministic and stochastic forecasts,
  transitions, sensitivity, cancellation, stress, turnover pooling, rolling
  evaluation, EE breakdowns, effective dates, methodology lookup, EAP,
  activation and rollback. Synthetic examples exercise the interoperability
  contract. No external HR system was connected.
- **Persistence.** The isolated API test backs up all eight movement histories,
  snapshots and saved stock configurations, creates an extra scenario, restores
  and verifies that the extra scenario disappeared. SQLite integrity returned
  `ok`. A new Python process opened the restored database, verified each saved
  stock dictionary and closing level balance, and rechecked the missing marker.
  The browser tests separately exercise configuration restoration.
- **Evidence and reports.** The shared browser sequence creates evidence,
  checks filtering and an empty result, and previews workforce, scenario, EE,
  succession, evidence, stress, quality and full reports. It checks standalone
  HTML print styling. In the panel sequence a test spy replaces the native
  print dialog and verifies that the print action fires. Physical output,
  printer drivers and manual accessibility review are outside this result.
- **Boundaries and transformations.** Tests cover zero population, no change,
  one level, 100% exits, 100,000 hires, a ten-million-person opening, large
  payroll, zero wages, short series, calendar transitions, phase reversal,
  gaps, missing salary, suppression, row reversal and population scaling.
  Equivalent movement and snapshot closings give a zero comparison delta.
  Scaling can cross the suppression threshold. Stochastic rounding can change
  proportions in small populations. Renaming employee IDs is inapplicable
  because the supported workforce inputs are aggregate.

### Timing and memory

Measured locally on an Intel Core i5-6200U with approximately 3.6 GiB RAM.
Workloads ran sequentially. API figures are wall-clock milliseconds for one
TestClient request per operation and case, including serialization. The
simulation column gives the median of the three Poisson runs. Import is the
commit operation only. RSS is the cumulative Linux process high-water mark
through that case. These measurements exclude browser memory and do not
isolate disk latency. The same 360 aggregate rows represent every organisation,
so changing workforce size is a different test from increasing record count.

| Case | Import ms | Forecast ms | Simulation ms | Report ms | Peak MiB |
|---|---:|---:|---:|---:|---:|
| Retail | 240.1 | 9.8 | 98.7 | 9.0 | 73.2 |
| Manufacturing | 188.8 | 14.4 | 104.0 | 10.8 | 73.9 |
| Finance | 275.3 | 10.2 | 106.3 | 10.7 | 74.2 |
| Logistics | 169.5 | 9.1 | 102.2 | 6.1 | 74.3 |
| Stable | 202.0 | 9.9 | 90.3 | 6.4 | 74.4 |
| Expansion | 193.5 | 14.4 | 106.9 | 9.5 | 74.4 |
| Restructuring | 194.9 | 9.4 | 99.9 | 9.1 | 74.4 |
| Seasonal | 191.2 | 15.7 | 100.5 | 10.6 | 74.4 |

### Browser checks at 1366 × 768

Both headless browsers used the installed application served by uvicorn on
loopback, a new profile and isolated database, backup directory and registry.
Each browser exercised the original 65 checks, two calendar validation checks
and 17 checks per panel. The panel checks compare the displayed opening,
closing, level breakdown, history, pooled voluntary rate, two-hire forecast,
payroll, baseline scenario, simulation median, skilled representation and
target gap, saved controls, report closing, print action and JSON export.
The no-exit browser plan adds two unskilled hires. Its expected one-period
payroll increases by ZAR 19,000 with other unit costs set to zero.

| Browser | Passed | Opening after load | Preview and commit | Select to dashboard | Full panel sequence |
|---|---:|---:|---:|---:|---:|
| Chromium | 203/203 | 376 ms | 496–1,222 ms | 84–238 ms | 2.30–5.52 s |
| Firefox | 203/203 | 256 ms | 383–1,175 ms | 76–78 ms | 2.42–4.27 s |

Neither browser reported errors, clipped controls or section overflow.
Times span the eight cases from one run per browser. The harness polls at
75 ms intervals, limiting its timing resolution. Scripted DOM events and
a single laptop run cannot establish general interactive latency or a
service-level guarantee.

### Defects and follow-up tests

| Reproduction | Correction and verification |
|---|---|
| A January–March gap passed without a warning. Loading an irregular series could treat unequal time steps as equal. | Preview warns on non-consecutive YYYY-MM labels. The history loader blocks uneven month intervals. Tests omit February 2024 and reject 29 February 2025. No missing observations are imputed. |
| Zero baseline cost produced a numeric percentage change. Empty output produced a numeric cost per unit. | The stress API returns null for an undefined ratio. Zero pay with positive output still gives a measured unit cost of zero. |
| A level with no opening or successor demand displayed zero retirement exposure or a coverage cap of 99. | The succession API withholds the affected ratios. A populated level without retirements retains a measured exposure of zero. Print regression checks reject the false 99.00. |
| Switching the opening population left separate EE and historical results visible for the previous organisation. | Source changes invalidate EE, backtest, pooled turnover and transition results and printable output. Editable inputs remain for explicit review. Node and browser checks cover the switch. |

The two API ratio corrections preserve the documented legacy numeric conventions
in direct core calls. Consumers using the core directly should check denominators.
Two test setup findings were resolved separately. Rolling back the only active
package correctly removed targets, so the generated comparisons now precede
rollback. A passing recruitment cap alone gives conditional feasibility. The
test now checks that case and supplies all six constraints for full feasibility.
No forecasting model was tuned on the holdout.

## Reproduce locally

From the project root use Python 3.12 and the locked environment. Run commands
one at a time. The offline install below assumes the pins are already installed
or available locally. A new online environment can omit `PIP_NO_INDEX=1`.
The validation scripts use temporary project-local stores. The optional export
directory must be new. Its CSV files are template-compatible, and its JSON
files contain synthetic companion inputs and expectations for review.

```bash
PIP_NO_INDEX=1 ./scripts/install.sh --locked
.venv/bin/python -m pip check
.venv/bin/python scripts/diagnose.py
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
PYTEST_ADDOPTS='-o addopts= -ra' ./scripts/verify_release.sh
node tests/dashboard.mjs
.venv/bin/python scripts/synthetic_reference.py .pytest_cache/synthetic-panels
.venv/bin/python scripts/validate_workforce.py > .pytest_cache/workforce.json
.venv/bin/python scripts/validate_workforce.py --scorecard < .pytest_cache/workforce.json > .pytest_cache/scores.csv
diff -u SYNTHETIC_SCORES.csv .pytest_cache/scores.csv
.venv/bin/python scripts/browser_acceptance.py chromium --portfolio
.venv/bin/python scripts/browser_acceptance.py firefox --portfolio
```

Two isolated runs produced byte-identical scorecards. All unrounded result
fields also agreed after excluding process memory and elapsed times.
The scorecard omits timings, records WAPE as a fraction and leaves undefined
or inapplicable cells empty. The JSON includes timing samples, memory and
comparison counts. Browser automation needs local browser binaries and
loopback sockets. No public dataset, paid service or additional library is
required.

Release verification passed all 982 Python tests in 233.49 seconds with no
failures or skips. Starlette issued one warning about deprecation of the
current httpx TestClient integration. Node dashboard checks, offline locked
installation, dependency checks, imports, compilation and offline asset checks
passed. Diagnostics reported schema v2 and integrity OK. The comparison count
excludes pytest and browser assertions.

## Acceptance boundary

**Suitable for a portfolio demonstration of aggregate analytics, conditional
planning and reproducible validation.** Present the drift and seasonal comparisons
alongside the planning model and show the missed restructuring shock. Avoid
using the simulated bands as staffing guarantees. A production evaluation
would require independently observed histories, repeated forecast origins,
review of missing periods and scope, and verification of applicable regulatory
sources. Arbitrary text period labels still sort lexically. A uniformly spaced
series with omitted months cannot establish the intended reporting frequency
without operator input.
