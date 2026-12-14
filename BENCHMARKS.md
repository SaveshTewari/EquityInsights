# EquityLens benchmarks

Measured **2026-12-14** on the same development machine as the v0.1.0
run below, with `.venv/bin/python` (Python 3.12.3). Every v0.2 number
is a real measurement from the run described; nothing is extrapolated
or invented. Re-running on other hardware will differ — treat these
as a same-machine reference point, not a performance guarantee. The
v0.1.0 column is carried from the previous edition of this file
(measured 2026-12-14, same machine class) for delta comparison.

## Machine

- OS/platform: Linux 7.0.0-44-generic x86_64 (glibc 2.39)
- CPU: x86_64, 4 logical CPUs visible to the process
- Python: 3.12.3 (project venv)
- Date: 2026-12-14

## Method (v0.2)

All timings use `time.perf_counter()`. Except where noted, each
measurement is the **median of 3 repetitions** in one fresh process
whose `EQUITYLENS_DB` points at a temporary file (the real
`data/equitylens.db` is never touched):

1. **App import** — a module can only be first-imported once per
   process, so this is measured in 3 fresh subprocesses
   (`import equitylens.app.main`), median reported. The first sample
   (2.466 s) was a cold-cache outlier.
2. **TestClient health** — `TestClient(app)` creation plus
   `GET /api/health` (context-manager entry + request), median of 3.
3. **Deterministic forecast** — `forecast_workforce(opening, [base]*120)`:
   120 periods × 6 occupational levels, opening
   (350/500/700/1000/800/500 in canonical level order, total 3,850),
   exit rates 0.08/0.02/0.01, 7 hires per level per period, 3
   promotions per adjacent level pair per period. Same shape as v0.1.
4. **Monte Carlo** — `simulate_workforce(...)` with
   `SimulationConfig(n_sims=500, seed=42, turnover_sd=0.02,
   recruitment_sd_fraction=0.15, n_periods=12)` on the same
   opening/base as (3). Median of 3.
5. **Data import** — `preview_import` + `import_dataset(commit=True)`
   for (a) the 6-row `workforce_template_csv()` and (b) a generated
   600-row CSV (6 canonical levels × `Dept000`–`Dept099`, headcount
   10 each). Imports go into a **pre-initialised** database (the
   normal app state) under unique dataset names per repetition.
   Preview-only times are also reported. A separate cold probe
   (brand-new DB file per import) is quoted in the caveats.
6. **Backup + restore** — `backup_database(dest, src)` then
   `restore_database(dest, fresh_target)` on a temporary SQLite DB
   holding 1,000 scenario rows (266,240 bytes), fresh destination
   files per repetition. Median of 3.
7. **Concurrency probe (in-process only)** — 8× `GET /api/health`
   with `TestClient`: sequential (one client) vs threaded (8 threads,
   one client per thread), wall-clock median of 3 each. Starlette's
   `TestClient` runs the ASGI app in-process through a portal — this
   measures thread/portal overhead, **not** uvicorn/server
   concurrency (no sockets, no workers, GIL-bound).
8. **Memory** — `resource.getrusage(RUSAGE_SELF).ru_maxrss` (peak
   RSS, KiB on Linux) after imports, after the health repetitions,
   and at process end.

## Results: v0.1.0 vs v0.2.0

| Measurement | v0.1.0 | v0.2.0 (median of 3) | Delta |
|---|---:|---:|---:|
| App import (`import equitylens.app.main`) | 0.806 s | **0.844 s** | +0.038 s (+4.7 %) |
| TestClient creation + `GET /api/health` | 0.044 s (single, cold) | **0.0076 s** warm median; first (cold) sample 0.0437 s | cold samples match; median gap is warm-up, not a speed-up |
| Deterministic forecast, 120 periods × 6 levels | 0.0084 s | **0.0050 s** | −0.0034 s (−41 %; samples overlap, see caveats) |
| Monte Carlo, 500 sims × 12 periods | 0.5338 s | **0.4707 s** | −0.063 s (−12 %) |
| Monte Carlo via API (`POST /api/simulate`, 500×12) | 0.4728 s (single) | not measured | — |
| Dataio preview+import, 6-row snapshot (warm DB) | — (new in v0.2) | **0.177 s** | new |
| Dataio preview+import, 600-row snapshot (warm DB) | — (new in v0.2) | **0.223 s** | new; +0.046 s for 100× rows |
| Dataio preview only, 6 / 600 rows | — | **0.00029 s / 0.0054 s** | new |
| Backup + restore, DB with 1,000 scenario rows (266 KiB) | — (new in v0.2) | **0.482 s** | new |
| 8× `GET /api/health`, sequential (1 TestClient) | — (new probe) | **0.0315 s** | in-process only |
| 8× `GET /api/health`, threaded (8 clients) | — (new probe) | **0.0696 s** | in-process only; ~2.2× slower wall-clock |

Sample triples behind the v0.2 medians (seconds): import
2.466/0.844/0.827; health 0.0437/0.00585/0.00759; forecast
0.00754/0.00399/0.00497; Monte Carlo 0.487/0.467/0.471; dataio 6-row
0.177/0.277/0.156; dataio 600-row 0.166/0.246/0.223; backup+restore
0.464/0.482/0.493; sequential-8 0.0315/0.0281/0.0324;
threaded-8 0.0751/0.0647/0.0696.

Memory (peak RSS, `ru_maxrss`; KiB converted at 1024 B/MiB):

| Point | v0.1.0 | v0.2.0 |
|---|---:|---:|
| After app import + TestClient + health checks | 52,948 KiB (≈ 51.7 MiB) | 64,712 KiB (≈ 63.2 MiB) after the health repetitions* |
| End of process (after forecast/simulation/import/backup probes) | 75,504 KiB (≈ 73.7 MiB) | 71,192 KiB (≈ 69.5 MiB) |
| Growth between the two checkpoints above | 22,556 KiB (≈ 22.0 MiB) | 6,480 KiB (≈ 6.3 MiB)* |

\* Checkpoints are not perfectly like-for-like: the v0.2
"after health" sample is taken after additionally importing the
engines/`TestClient` machinery and running three client creations,
and its end-of-process sample follows a different probe mix. Read
the absolute peaks (≈ 63–70 MiB), not the growth figure, as the
v0.2 memory footprint. (The v0.1 edition's raw KiB values are
preserved above; dividing them by 1000 instead of 1024 gives the
"52.9 → 75.5 MiB" shorthand seen in some summaries.)

## Interpretation / caveats

- **Core maths is unchanged in cost.** Forecast and Monte Carlo
  v0.2 medians sit inside the run-to-run noise band of the v0.1
  numbers (sample triples overlap); the apparent forecast/MC
  "improvements" should not be read as speed-ups. The default
  Monte Carlo draw path is bit-identical to v0.1 by construction
  (see `equitylens/stats/montecarlo.py`). App import grew ~5 %
  (0.81 → 0.84 s), consistent with the larger v0.2 app module.
- **Health-check latency is portal-startup dominated.** The first
  (cold) v0.2 sample (0.0437 s) matches the v0.1 single measurement
  (0.044 s); subsequent creations in the same process reuse warm
  machinery (median 0.0076 s). Neither number describes a bound
  uvicorn server.
- **Data import and backup on this container are fsync-dominated,
  not CPU-dominated.** Preview-only validation is 0.3 ms (6 rows) /
  5.4 ms (600 rows), yet preview+import into a warm DB costs
  ~0.18–0.22 s regardless of row count, and a raw-SQLite probe
  (create WAL DB + insert + commit) costs ~0.67 s median here —
  i.e. each SQLite commit sync to this container's overlay
  filesystem costs roughly 0.15 s. A separate cold probe
  (preview+import into a brand-new DB file per repetition) measured
  0.40–0.59 s medians. On ordinary bare-metal storage these
  absolute times should be far lower; the portable finding is the
  scaling: 6 → 600 rows adds only ~0.05 s warm. Backup+restore
  (0.482 s for a 266 KiB / 1,000-row DB) likewise consists mostly of
  several file creations, integrity checks and syncs, not data
  volume.
- **The threaded probe is not a server-concurrency result.** Eight
  threads each spinning up their own in-process `TestClient` portal
  were ~2.2× slower wall-clock (0.0696 s) than eight sequential
  requests on one client (0.0315 s). That says something about
  portal/thread start-up overhead under the GIL and nothing about
  how a real uvicorn deployment behaves under concurrent HTTP
  load.
- `ru_maxrss` is a *peak*, so memory numbers are "never exceeded",
  not current usage.
- First-run imports include bytecode compilation and OS file-cache
  effects (see the 2.466 s cold import sample); repeated runs on a
  warm machine import faster.
