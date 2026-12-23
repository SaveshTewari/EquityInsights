# Equity Insights Architecture

Lightweight modular monolith: Python + FastAPI + SQLite + NumPy/SciPy +
Jinja2 templates + vanilla JS (no heavyweight frontend framework, no CDN).

## Principles

1. **Legislation is data, not code.** Sectoral targets live in versioned
   JSON packages under `regulatory_packages/`. The workforce engine knows
   nothing about Employment Equity law. Packages can be imported, validated,
   activated, archived and rolled back without code changes, and historical
   packages remain reproducible.
2. **Reconciliation first.** Every period satisfies
   `closing = opening − exits + hires` per level and in total; promotions
   only move people between levels (net zero on total headcount).
3. **Aggregate only for protected characteristics.** Representation analysis
   is descriptive and aggregate, with small-group suppression. No
   individual-level selection, ranking or inference from proxies (names,
   photos, addresses).
4. **Reproducibility.** Monte Carlo runs record seed, sim count, model and
   dataset identifiers. Same seed → identical output.
5. **Offline & low-resource.** Localhost bind, bounded simulation counts
   (hard cap 10,000 sims), lazy imports, WAL SQLite, no background workers.

## Modules

- `equity_insights/core/workforce.py` — reconciled deterministic flow engine.
- `equity_insights/core/financial.py` — ZAR remuneration/recruitment/training
  cost projection with per-period inflation.
- `equity_insights/core/feasibility.py` — constraint assessment:
  feasible / conditionally feasible / infeasible / insufficient information,
  with binding constraints named.
- `equity_insights/core/scenarios.py` — named scenario presets (baseline, hiring
  freeze, growth, contraction, turnover shifts, retirement wave, promotion
  expansion, custom).
- `equity_insights/stats/montecarlo.py` — Binomial exits + Gaussian rate
  perturbation, P5/P50/P95, probability estimates, OAT sensitivity.
- `equity_insights/regulatory/` — package schema validation, SHA-256 checksums,
  activation/rollback registry (`active.json` with history), EAP packages
  (`eap.py`), currency indicators and package comparison (`currency.py`).
- `equity_insights/core/transitions.py` — conservation-checked transition matrices.
- `equity_insights/stats/backtesting.py` — forecast-error metrics.
- `equity_insights/stats/calibration.py` — rolling-origin evaluation (leakage-safe).
- `equity_insights/stats/shocks.py` — correlated AR(1) economic shocks (opt-in;
  default simulation stream unchanged).
- `equity_insights/core/stress.py` — financial stress laboratory (hypothetical).
- `equity_insights/interop/` — read-only PeopleLens/TalentLens contracts v1.1.
- `equity_insights/reports/` — printable HTML executive reports.
- `equity_insights/security/auth.py` + `http_guard.py` — optional local auth,
  host/CSRF/header middleware helpers (wired in `main.py`).
- `equity_insights/dataio/` — CSV templates/preview/transactional imports,
  versioned exports, PeopleLens/TalentLens integration contract.
- `equity_insights/succession/` — aggregate succession coverage/risk module.
- `equity_insights/evidence/` — EE evidence register with audit trail.
- `equity_insights/security/` — CSV guard, redaction, disclosure control
  (suppression + query budget), audit log, path defence.
- `equity_insights/synthetic.py` — deterministic fictional demo organisations.
- `equity_insights/app/` — FastAPI endpoints, SQLite persistence (schema v2,
  `DATABASE.md`), verified backup/restore (`backup.py`), server-rendered
  UI, methodology inspector data.

## Data flow

UI/API JSON → Pydantic validation → core engine (pure functions, no I/O) →
JSON responses. Scenarios persist in SQLite; regulatory state lives in
`regulatory_packages/active.json`. Engines are pure and independently
testable; the app layer is a thin adapter.
