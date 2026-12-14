# EquityLens benchmarks

Measured **2026-12-14** in-process on the development machine below,
with `.venv/bin/python` (Python 3.12.3). Every number here is a real
measurement from the run described; nothing is extrapolated or invented.
Re-running on other hardware will differ — treat these as a same-machine
reference point, not a performance guarantee.

## Machine

- OS/platform: Linux 7.0.0-44-generic x86_64 (glibc 2.39)
- CPU: x86_64, 4 logical CPUs visible to the process
- Python: 3.12.3 (project venv)
- Date: 2026-12-14

## Method

Single fresh process. Timings use `time.perf_counter()` around:

1. `import equitylens.app.main` (includes FastAPI/Starlette import).
2. `TestClient(app)` creation plus `GET /api/health` (context-manager entry).
3. `forecast_workforce(opening, periods)` — 120 periods, 6 occupational
   levels (opening total 3,850), exit rates 0.08/0.02/0.01, 7 hires per
   level per period, 3 promotions per adjacent level pair per period.
   Three repetitions; median reported.
4. `simulate_workforce(opening, base, SimulationConfig(n_sims=500, seed=42,
   turnover_sd=0.02, recruitment_sd_fraction=0.15, n_periods=12))` — same
   opening/base shape as (3). Three repetitions; median reported. One
   additional run through `POST /api/simulate` (500×12) via TestClient.
5. Memory: `resource.getrusage(RUSAGE_SELF).ru_maxrss` (peak RSS, KiB on
   Linux) sampled after app start and at process end.

## Results (this run)

| Measurement | Time |
|---|---|
| App import (`import equitylens.app.main`) | 0.806 s |
| TestClient creation + `GET /api/health` (200, `{"status":"ok",...}`) | 0.044 s |
| Deterministic forecast, 120 periods × 6 levels (median of 3: 0.0081 / 0.0089 / 0.0084 s) | **0.0084 s** |
| Monte Carlo simulation, 500 sims × 12 periods (median of 3: 0.5338 / 0.5397 / 0.4730 s) | **0.5338 s** |
| Monte Carlo via API (`POST /api/simulate`, 500×12, single run) | 0.4728 s |

Memory (peak RSS, `ru_maxrss`):

| Point | Peak RSS |
|---|---|
| After app import + TestClient + health check | 52,948 KiB (≈ 51.7 MiB) |
| End of process (after forecast + 3× simulation + API simulation) | 75,504 KiB (≈ 73.7 MiB) |
| Growth during benchmarks | 22,556 KiB (≈ 22.0 MiB) |

## Interpretation / caveats

- The deterministic engine is effectively free at this scale: 120
  periods reconcile in ~8 ms, so interactive forecast calls are
  latency-bound by HTTP/JSON, not maths.
- Monte Carlo dominates cost and scales roughly linearly in
  `n_sims × n_periods × levels` (500×12×6 ≈ 0.5 s here). The hard caps
  (10,000 sims, 120 periods) bound a worst-case single request to the
  order of tens of seconds on this machine — acceptable for a local
  tool, worth knowing before scripting bulk runs.
- `ru_maxrss` is a *peak*, so numbers above are "never exceeded", not
  current usage; the ~22 MiB growth includes NumPy result buffers for
  the simulations.
- First-run imports include bytecode compilation and OS file-cache
  effects; repeated runs on a warm machine will import faster.
