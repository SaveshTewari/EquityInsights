# Equity Insights benchmarks

Measured **2026-12-14** on the same development machine as the v0.1.0
and v0.2.0 runs, with `.venv/bin/python` (Python 3.12.3). Every v0.3
number below is a real measurement from the runs described; nothing is
extrapolated or invented. Re-running on other hardware will differ —
treat these as a same-machine reference point, not a performance
guarantee. The v0.1.0/v0.2.0 columns are carried from the previous
edition of this file for delta comparison.

**Measurement conditions caveat (important):** the v0.3 numbers were
measured while several other v0.3 agents were concurrently editing
code and running tests on the same 4-CPU host, and several modules
(`equity_insights/core/stress.py`, `equity_insights/stats/shocks.py`,
`equity_insights/reports/builder.py`, the `/api/stress` and
`/api/reports/{kind}` wiring in `equity_insights/app/main.py`) landed
mid-session. Follow-up probes were run for the late-landing pieces
(shocked Monte Carlo, report builder, corrected backup probe) and are
labelled as such. Sample triples are published for every median so
the reader can see the noise; several triples spread widely
(Monte Carlo, app import, evidence report), consistent with load
from parallel work. Read the v0.3-vs-earlier deltas as indicative,
not as precise regression measurements.

## Machine

- OS/platform: Linux 7.0.0-44-generic x86_64 (glibc 2.39)
- CPU: x86_64, 4 logical CPUs visible to the process
- Python: 3.12.3 (project venv); Node v20.18.0 available for
  `node --check` (see Limitations)
- Date: 2026-12-14

## Method (v0.3)

All timings use `time.perf_counter()`. Except where noted, each
measurement is the **median of 3 repetitions** in one fresh process
whose `EQUITY_INSIGHTS_DB` points at a temporary file (the real
`data/equity_insights.db` is never touched):

1. **App import** — 3 fresh subprocesses timing
   `import equity_insights.app.main` internally; median reported.
2. **TestClient health** — `TestClient(app)` creation plus
   `GET /api/health` (context-manager entry + request), median of 3.
3. **Deterministic forecast** — `forecast_workforce(opening, [base]*120)`:
   120 periods × 6 occupational levels, opening
   (350/500/700/1000/800/500, total 3,850), exit rates
   0.08/0.02/0.01, 7 hires per level per period, 3 promotions per
   adjacent level pair per period. Same shape as v0.1/v0.2.
4. **Monte Carlo (default)** — `simulate_workforce(...)` with
   `SimulationConfig(n_sims=500, seed=42, turnover_sd=0.02,
   recruitment_sd_fraction=0.15, n_periods=12)` (shocks off — the
   default; `shock=None` preserves the pre-v0.3 RNG stream exactly).
5. **Monte Carlo with shocks (new in v0.3)** — same config plus
   `shock=ShockConfig(enabled=True, turnover_shock_sd=0.02,
   recruitment_shock_sd_fraction=0.15, retirement_shock_sd=0.005,
   persistence=0.5, cross_level_correlation=0.5)`: one AR(1) common
   factor per simulation across levels/periods
   (`equity_insights/stats/shocks.py`). Follow-up probe run after the
   shocks module landed. Also measured: Monte Carlo on a
   **downturn-stressed base** (base period transformed by
   `stress.apply_stress(..., STRESS_PRESETS["downturn"])`, i.e.
   turnover ×1.3 etc.) — a stressed input, *not* the common-shock
   option.
6. **Stress run (new in v0.3)** — `run_stress_test(opening, [base]*12,
   financials, STRESS_PRESETS["downturn"])` (two forecast+financial
   engine runs) plus a neutral `StressAssumptions()` run whose
   engine `total_delta` was verified to be exactly 0.0.
7. **Report generation (new in v0.3)** —
   `equity_insights.reports.builder.build_report("full", forecast=…(12
   periods), financial=…, ee=… (real `/api/ee/analysis` response),
   stress=… (downturn report), evidence=…)`, and
   `ee_planning_report(ee_dict)` alone. Follow-up probe run after
   `builder.py` landed (see caveats). For reference, the pre-existing
   endpoints `GET /api/evidence/report` and `POST /api/ee/analysis`
   were also timed via `TestClient` in the main run.
8. **Data import** — `preview_import` and
   `preview_import`+`import_dataset(commit=True)` for (a) the 6-row
   `workforce_template_csv()` and (b) a generated 600-row CSV
   (6 canonical levels × `Dept000`–`Dept099`, headcount 10 each),
   into a pre-initialised DB under unique dataset names. Same shape
   as v0.2.
9. **Backup + restore** — `backup_database(dest, src)` then
   `restore_database(dest, fresh_target)` on an **app-initialised**
   temporary DB (schema v2) holding 1,000 scenario rows
   (417,792 bytes). Follow-up probe (see caveats for the first,
   correctly-refused probe).
10. **Real-HTTP concurrency** — a real `uvicorn` subprocess
    (`equity_insights.app.main:app`, **single worker process**, 127.0.0.1,
    ephemeral port, temp `EQUITY_INSIGHTS_DB`), 96 mixed requests
    (64× `GET /api/health` + 32× `GET /api/synthetic/hospitality`,
    interleaved) from 8 client threads (`urllib`), wall-clock timed.
    Single repetition in the benchmark run (the HTTP test suite ran
    the same 96-request workload once more, all-200, bounded at
    <30 s). Plus 5 sequential `GET /api/health` latencies on the
    warm server.
11. **Memory** — `resource.getrusage(RUSAGE_SELF).ru_maxrss` after
    the health repetitions and at process end.
12. **fsync probe** — create WAL DB + insert 100 rows + commit, per
    repetition (new file each time), as in v0.2.

## Results: v0.1.0 vs v0.2.0 vs v0.3.0

| Measurement | v0.1.0 | v0.2.0 (median of 3) | v0.3.0 (median of 3 unless noted) | Delta vs v0.2 |
|---|---:|---:|---:|---|
| App import (`import equity_insights.app.main`) | 0.806 s | 0.844 s | **1.160 s** (samples 2.477/1.160/1.066; first is a cold-cache outlier in every version) | +0.316 s (+37 %; under parallel-agent load — see caveats) |
| TestClient creation + `GET /api/health` | 0.044 s (single, cold) | 0.0076 s warm median; cold 0.0437 s | **0.0103 s** (0.0278/0.0103/0.0055) | same warm band |
| Deterministic forecast, 120 periods × 6 levels | 0.0084 s | 0.0050 s | **0.0096 s** (0.0108/0.0096/0.0083) | +0.0046 s absolute; ms-scale noise under load |
| Monte Carlo, 500 sims × 12 periods (defaults, shocks off) | 0.5338 s | 0.4707 s | **0.855 s** (0.611/0.855/0.953 — wide spread) | median higher, but samples overlap the earlier range at the low end; load-confounded, not evidence of an algorithmic regression |
| Monte Carlo, 500×12 **with correlated shocks** (new) | — | — | **0.735 s** (0.729/0.735/1.103) | new; same band as default — shocks add no material cost beyond noise |
| Monte Carlo, 500×12 on downturn-stressed base (new) | — | — | **0.722 s** (0.722/0.705/0.795) | new |
| Stress run, downturn preset, 12 periods (new) | — | — | **0.0031 s** (0.0031/0.0045/0.0025) | new; neutral run engine `total_delta` = 0.0 exactly |
| Report build, `build_report("full", …)` (new) | — | — | **0.0043 s** (0.0058/0.0042/0.0043); 14,772 chars, disclaimer present | new |
| Report build, `ee_planning_report` alone (new) | — | — | **0.00023 s** (0.00026/0.00023/0.00023); 4,503 chars | new |
| `GET /api/evidence/report` via TestClient (existing) | — | not measured | **0.125 s** (0.592/0.0088/0.125; first sample cold) | reference only |
| `POST /api/ee/analysis` via TestClient (existing) | — | not measured | **0.0130 s** (0.0151/0.0119/0.0130) | reference only |
| Dataio preview+import, 6-row snapshot (warm DB) | — | 0.177 s | **0.255 s** (0.417/0.255/0.242) | +0.078 s; fsync-dominated (below) |
| Dataio preview+import, 600-row snapshot (warm DB) | — | 0.223 s | **0.273 s** (0.244/0.335/0.273) | +0.050 s; 6→600 rows adds only ~0.018 s |
| Dataio preview only, 6 / 600 rows | — | 0.00029 s / 0.0054 s | **0.00012 s / 0.0058 s** | unchanged order |
| Backup + restore, app DB with 1,000 scenario rows | — | 0.482 s (266 KiB DB) | **0.234 s** (0.243/0.200/0.234) on a 417,792-byte app-initialised DB | not like-for-like (different DB construction/size) — do not read as a speed-up |
| 8× `GET /api/health`, sequential (1 TestClient) | — | 0.0315 s | — (superseded by real-HTTP row below) | in-process only in v0.2 |
| 8× `GET /api/health`, threaded (8 TestClients) | — | 0.0696 s | — (superseded by real-HTTP row below) | in-process only in v0.2 |
| **Real HTTP**, 96 mixed requests, 8 client threads, single uvicorn worker (new) | — | — | **wall 0.142 s; 96/96 HTTP 200; 0× 5xx; avg (wall/96) 0.00148 s/req; throughput ≈674 req/s** (single rep) | new; loopback, health/synthetic payloads only — see caveats |
| Real HTTP, sequential `GET /api/health` (warm server) | — | — | median ≈0.0016 s (samples 0.00111/0.00135/0.00211/0.00218/0.00165) | new |

Memory (peak RSS, `ru_maxrss`; KiB converted at 1024 B/MiB):

| Point | v0.1.0 | v0.2.0 | v0.3.0 |
|---|---:|---:|---:|
| After app import + TestClient + health checks | 52,948 KiB (≈51.7 MiB) | 64,712 KiB (≈63.2 MiB) | **65,676 KiB (≈64.1 MiB)** |
| End of process | 75,504 KiB (≈73.7 MiB) | 71,192 KiB (≈69.5 MiB) | **73,656 KiB (≈71.9 MiB)** |

Checkpoints are not perfectly like-for-like across versions (the
probe mix differs); read the absolute peaks (≈64–72 MiB), not growth
figures, as the footprint. `ru_maxrss` is a peak ("never exceeded"),
not current usage.

## Interpretation / caveats

- **Core maths cost is unchanged in kind.** Forecast and default
  Monte Carlo v0.3 medians are nominally higher than v0.2
  (forecast 0.0096 vs 0.0050 s; MC 0.855 vs 0.471 s), but the v0.3
  runs happened under heavy same-host parallel-agent load and the
  sample triples spread widely (MC 0.61–0.95 s). The default
  (shocks-off) draw path is documented bit-identical to pre-v0.3
  (`shock=None` consumes no extra draws), so the honest reading is:
  no order-of-magnitude change; the median gap is not a reliable
  regression measurement. App import grew similarly (warm samples
  ~1.07–1.16 s vs v0.2's ~0.83–0.84 s) — the app module is materially
  larger in v0.3 (stress/backtest/calibration/interop/report
  endpoints), and the first (cold) sample is ~2.47 s in both v0.2
  and v0.3.
- **New v0.3 surfaces are cheap.** Correlated-shock Monte Carlo sits
  in the same band as the default run; a full stress run (baseline +
  stressed forecast/financials, 12 periods) is ~3 ms; building the
  full HTML executive report is ~4 ms. None of these is a scaling
  concern at the measured sizes.
- **Real-HTTP concurrency (honest scope).** The 96-request result
  (0.142 s wall, all 200, zero 5xx) is for loopback 127.0.0.1
  traffic against a **single** uvicorn worker process with warm
  server, tiny JSON/CSV payloads (`/api/health`,
  `/api/synthetic/hospitality`), and 8 client threads on the same
  host. It replaces the v0.2 in-process `TestClient` threaded probe
  (0.0696 s for 8 requests through a portal — a different thing
  entirely) with a real-socket measurement. It is **not** a
  multi-worker, remote-network, or heavy-endpoint (e.g.
  `POST /api/simulate` at maximum size) load result, and no such
  claim is made. Sequential warm health latency was ~1–2 ms/request.
- **Data import and backup on this container remain
  fsync-dominated.** Preview-only validation is 0.1 ms (6 rows) /
  5.8 ms (600 rows), yet preview+import costs ~0.26–0.27 s
  regardless of row count; the WAL create+insert+commit probe
  medians 0.476 s (samples 0.473/0.476/0.621), i.e. each SQLite
  commit/sync to this container's overlay filesystem still costs
  roughly 0.15–0.5 s. On ordinary bare-metal storage the absolute
  times should be far lower; the portable finding is the scaling —
  6 → 600 rows adds ~0.02 s warm. Backup+restore (0.234 s for a
  418 KiB app DB) likewise consists mostly of file creation,
  integrity checks and syncs.
- **Probe-history notes (transparency).** (a) The report-builder
  probe initially failed because `equity_insights/reports/builder.py`
  was mid-write at that moment (a transient `SyntaxError` observed,
  since fixed by its owner); the builder numbers above are from the
  follow-up probe on the landed file. (b) The first backup probe
  used a raw SQLite file without the app schema; `restore_database`
  correctly refused it ("not a valid database backup …
  schema_version=0") — a reliability positive. The table uses the
  corrected app-initialised-DB probe. (c) A defect was found by the
  v0.3 HTTP tests (not a performance issue): a neutral
  `POST /api/stress` returns correct engine deltas
  (`total_delta`/`delta_percent`/`cost_delta` all 0,
  `stressed_closing == baseline_closing`) but the app-layer
  enrichment aliases `delta_total`/`delta` report −125.432 on the
  test payload because `_extract_baseline_stressed_series` in
  `equity_insights/app/main.py` mixes cost fields
  (`stressed_total_with_shortfall`) into the closing series.
  Recorded in the Agent 14 report; fix belongs to the app owner.
- **Browser-automation limitation.** No Playwright/Selenium/DOM
  runner is available in this environment, so browser QA was done
  at the HTTP/HTML level: real-HTTP status codes, homepage section
  headings, absence of external `src`/`href` and of any
  `http://`/`https://` references (except `127.0.0.1`) in the
  homepage/CSS/JS, and static-asset delivery — all in
  `tests/test_qa_v3_http.py`. The dashboard JavaScript
  (`equity_insights/app/static/app.js`) passes `node --check` (Node
  v20.18.0 present), which verifies syntax only. **JS DOM behaviour
  (rendering, charts, form wiring) was not executed and is not
  claimed as tested.**
- First-run imports include bytecode compilation and OS file-cache
  effects (see the ~2.47 s cold import samples in v0.2/v0.3);
  repeated runs on a warm machine import faster.
