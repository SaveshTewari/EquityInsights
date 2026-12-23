# AGENTS.md — working on Equity Insights

## Hard rules
- Work only in this directory. No other projects, no sudo, no system changes.
- Project-local venv: `.venv/bin/python`. Never commit `.venv/`, DBs, caches.
- Legislation/targets are DATA (`regulatory_packages/*.json`), never code in
  `equity_insights/core/`. Never invent statutory values; mark
  `unverified`/`not_retrieved` instead. Missing ≠ 0.
- Aggregate-only protected-characteristic analysis. No individual selection,
  ranking, dismissal or proxy inference. Small-group suppression default 5.
- Never weaken a test to make it pass. Report defects honestly.
- One owner per file during parallel work; primary integrates and commits.

## Ownership map (v0.3)
core engine `equity_insights/core/` (incl. `transitions.py`, `stress.py`) · stats
`equity_insights/stats/` (incl. `backtesting.py`, `calibration.py`, `shocks.py`) ·
regulatory `equity_insights/regulatory/` + `regulatory_packages/` · dataio
`equity_insights/dataio/` · interop `equity_insights/interop/` · reports
`equity_insights/reports/` · succession `equity_insights/succession/` · evidence
`equity_insights/evidence/` · security `equity_insights/security/` (incl. `auth.py`,
`http_guard.py`, `disclosure.py`) · app `equity_insights/app/` (`db.py` schema v2,
`backup.py`, `main.py` with auth middleware) · synthetic
`equity_insights/synthetic.py` · QA: `tests/test_independent_*`, `tests/test_qa_*`,
`tests/test_security*_qa.py`/`test_security_v2.py`, `test_privacy_v3.py`,
`test_qa_v3_http.py` · scripts: `diagnose.py`, `verify_release.sh` ·
docs at root (+ `DATABASE.md`, `PRIVACY.md`, `REPRODUCIBILITY.md`).
Release checks: `./scripts/install.sh --locked`, `./scripts/diagnose.py`,
`./scripts/verify_release.sh`.

## Commands
```bash
./scripts/install.sh
./scripts/run.sh                      # http://127.0.0.1:8000
.venv/bin/python -m pytest tests/ -q
```

## Contracts
See `ARCHITECTURE.md` + module docstrings. Engines are pure functions;
`forecast_workforce`, `project_financials`, `assess_feasibility`,
`simulate_workforce`, `build_scenario`, `validate_package`,
`activate_package`/`rollback_package` are the stable public APIs.
