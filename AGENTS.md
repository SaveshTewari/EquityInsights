# AGENTS.md — working on EquityLens

## Hard rules
- Work only in this directory. No other projects, no sudo, no system changes.
- Project-local venv: `.venv/bin/python`. Never commit `.venv/`, DBs, caches.
- Legislation/targets are DATA (`regulatory_packages/*.json`), never code in
  `equitylens/core/`. Never invent statutory values; mark
  `unverified`/`not_retrieved` instead. Missing ≠ 0.
- Aggregate-only protected-characteristic analysis. No individual selection,
  ranking, dismissal or proxy inference. Small-group suppression default 5.
- Never weaken a test to make it pass. Report defects honestly.
- One owner per file during parallel work; primary integrates and commits.

## Ownership map (v0.2)
core engine `equitylens/core/` (incl. `transitions.py`) · stats
`equitylens/stats/` (incl. `backtesting.py`) · regulatory
`equitylens/regulatory/` + `regulatory_packages/` · dataio
`equitylens/dataio/` · succession `equitylens/succession/` · evidence
`equitylens/evidence/` · security `equitylens/security/` · app
`equitylens/app/` (`db.py` schema v2, `backup.py`) · synthetic
`equitylens/synthetic.py` · QA: `tests/test_independent_*`,
`tests/test_qa_v2_*`, `tests/test_security*_qa.py`/`test_security_v2.py` ·
docs at root (+ `DATABASE.md`).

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
