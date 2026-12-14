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

## Ownership map (v0.1)
core engine `equitylens/core/` · stats `equitylens/stats/` · regulatory
`equitylens/regulatory/` + `regulatory_packages/` · app `equitylens/app/` ·
synthetic `equitylens/synthetic.py` · QA tests in `tests/test_independent_*`,
`tests/test_security_qa.py`, `tests/test_regulatory_qa.py` · docs at root.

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
