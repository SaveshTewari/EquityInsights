# Equity Insights Project Handover

## Independent final acceptance · 25 December 2026

> **Verdict:** **ACCEPTED — READY FOR FINAL RELEASE PRESERVATION**
>
> **Independently tested application commit:** `f152b833a94f40d11e91f210e7afa7931f02452a`
> (`feature/ui-ux-redesign`, rollback tag `pre-ui-redesign-8704e19`).
>
> This documentation-only update records the completed independent acceptance
> verdict and did **not** undergo a separate full regression run.

All six authorized remediation defects independently passed: `APP-01`,
`APP-02`, `APP-03`, `HARNESS-01`, `HARNESS-02`, and `HARNESS-03`.

Verified acceptance results recorded in [ACCEPTANCE.md](ACCEPTANCE.md):

- Python regression: 985/985 (includes database isolation regression: 3/3).
- Independent numerical comparisons: 19,490/19,490; eight synthetic workforce
  panels passed; `SYNTHETIC_SCORES.csv` (72 data rows) byte-identical.
- Chromium standard acceptance: 66/66; Firefox standard acceptance: 66/66 on
  immediate retry.
- Chromium portfolio acceptance: 204/204; Firefox portfolio acceptance: 204/204.
- JavaScript dashboard and navigation suites passed; all 22 analytical
  workspaces passed layout acceptance; Monte Carlo chart persistence passed.
- Persistent database, WAL and SHM files remained byte-identical; zero
  unexpected browser errors across passing runs; zero confirmed outstanding
  release blockers.

Disclosures and limitations preserved:

- Initial Firefox standard run passed 65/66 due to one transient cold-start
  simulation polling timeout. Immediate retry passed 66/66; portfolio
  acceptance passed 204/204.
- Persistent database diagnostic intentionally skipped to protect SQLite
  sidecars.
- Known empty backup-directory (`data/backups/`) timestamp change.
- Existing Starlette deprecation warning.
- Synthetic validation does not establish empirical workforce forecasting
  accuracy.
- No current legal compliance certification.
- No physical printing verification.
- No manual screen-reader verification.
- No live mobile-device acceptance.

## Targeted remediation handover · 25 December 2026

Six confirmed redesign audit defects (`HARNESS-03`, `APP-01`, `APP-02`,
`APP-03`, `HARNESS-01`, `HARNESS-02`) have been remediated in the working tree
on branch `feature/ui-ux-redesign` atop `e7675ee9248885f21ce84fae6a3fb23f1f851616`
(uncommitted, ready for review and **pending independent corrective acceptance**).

See [ACCEPTANCE.md](ACCEPTANCE.md) for the exact implementation-agent
verification results: `verify_release.sh` isolated DB smoke + 985/985 pytest
tests, 3/3 isolation regression tests, `dashboard.mjs` and `navigation.mjs`,
Chromium/Firefox standard acceptance (66/66 each, 22/22 workspaces checked),
Chromium/Firefox portfolio acceptance (204/204 each, 22/22 workspaces checked),
19,490/19,490 independent synthetic comparisons with byte-identical
`SYNTHETIC_SCORES.csv`, and targeted `1366 × 700` sidebar/locale/KPI/canvas
checks across Chromium and Firefox (`en_ZA.UTF-8` and `en_US.UTF-8`).
Persistent database files (`data/equity_insights.db`, `-shm`, `-wal`) stayed
byte-identical throughout. Note: empty `data/backups/` directory mtime changed
during `pytest` execution (reported without unrelated modification).

## Independent portfolio validation

Read [SYNTHETIC_VALIDATION.md](SYNTHETIC_VALIDATION.md) for the independent
references, limitations and replay commands. The full run passed 982 tests.
Use `--portfolio` on each browser command for the 203-check workflow. Run
the browsers and validation script sequentially. The generator emits eight
aggregate movement files, eight closing snapshots and JSON companion inputs
into a new directory. The committed scorecard excludes machine timings.

When switching organisations, review the separate EE and history inputs
before rerunning analysis. A gap in month labels now produces an import
warning. The dashboard rejects uneven monthly intervals. Stress and
succession API clients should handle null ratios when the denominator is
absent. Direct core calls retain their documented numeric conventions.
Use the holdout for a synthetic demonstration only. Expansion and restructuring
materially exceeded the simulated bands.

## Post-v0.3 development · 19 December 2026

Start with [the operating guide](README.md) and [functional acceptance](ACCEPTANCE.md).
The dashboard supports imported aggregate snapshots and movements, repeated
forecast assumptions, saved plan restoration, financial and succession
analysis, the evidence register, transition matrices, simulation controls,
seasonal backtesting and printable previews. The examples use synthetic data.
Use [the roadmap](ROADMAP.md) for work that needs further evidence.

Verified release state (2026-12-14, v0.3.0): full suite green (see
CHANGELOG/BENCHMARKS for exact count); live uvicorn smoke OK including v0.3
endpoints (stress, backtest, reports, auth login/logout). Regulatory
packages: `za-ee-sectoral-targets-2025` (234 verified targets) **activated**;
`za-eea8-eap-2024q3-complete` (150 verified CEE race×gender records,
activation-ready per EAP validator) supersedes the retained incomplete
`za-eea8-eap-2024q3`. Optional auth is OFF by default
(`EQUITY_INSIGHTS_REQUIRE_AUTH=1` + provision a user out-of-band first — see
SECURITY.md). Reproducible install: `scripts/install.sh --locked` +
`scripts/diagnose.py` + `scripts/verify_release.sh`. Launch:
`./scripts/run.sh` → http://127.0.0.1:8000. Database schema v2; backup
sidecars/retention/diagnostics: see DATABASE.md. Privacy model: PRIVACY.md.

## Run / test / install
```bash
./scripts/install.sh
./scripts/run.sh        # http://127.0.0.1:8000
.venv/bin/python -m pytest tests/ -o addopts= -q -ra
node tests/dashboard.mjs
.venv/bin/python scripts/browser_acceptance.py firefox
.venv/bin/python scripts/browser_acceptance.py chromium
```

## Regulatory package updates
Drop a validated package JSON into `regulatory_packages/`, check
`GET /api/regulatory/packages`, activate via UI/API
(`POST /api/regulatory/{id}/activate`). Incomplete/unverified packages are
refused activation by design. Rollback: `POST /api/regulatory/rollback`.
Provenance and honest retrieval status: `REGULATORY_SOURCES.md`.

## Database backup and restore

Use the dashboard backup controls and the verification and recovery
procedures in [DATABASE.md](DATABASE.md). A copy of a live SQLite file
can omit changes still in the write-ahead log.

## Evaluation limits

The source comparison checks the local Gazette transcription. Review
regulatory currency and employer applicability separately. Keep EAP
denominators distinct. Evaluate model performance using recorded forecast
origins and independent observations before drawing operational conclusions.
