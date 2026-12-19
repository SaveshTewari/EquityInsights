# EquityLens — Strategic Workforce Intelligence

Offline-first strategic workforce planning, statistical forecasting, financial
modelling and South African Employment Equity intelligence. Built as a
permanent, modular platform: the workforce mathematics never hard-codes
legislation, and regulatory packages are independently versioned, validated,
activatable and rollback-able data artefacts.

> EquityLens is decision *support* for qualified human analysis. It is not a
> legally authoritative compliance certification system, and it never selects,
> ranks or dismisses individual employees or applicants on the basis of
> protected characteristics.

## Quick start (Linux Mint XFCE target hardware)

```bash
./scripts/install.sh        # project-local venv (.venv), no sudo
./scripts/run.sh            # http://127.0.0.1:8000
```

Runs fully offline after installation (no CDN assets, no telemetry, no AI
API). Default DB: `data/equitylens.db` (SQLite, WAL). Override with
`EQUITYLENS_DB` and port with `EQUITYLENS_PORT`.

## Tests

```bash
.venv/bin/python -m pytest tests/ -q
```

## Architecture at a glance

| Layer | Location | Versioned independently |
|---|---|---|
| Core workforce mathematics | `equitylens/core/workforce.py` | yes |
| Financial modelling | `equitylens/core/financial.py` | yes |
| Feasibility solver | `equitylens/core/feasibility.py` | yes |
| Scenario presets | `equitylens/core/scenarios.py` | yes |
| Monte Carlo statistics | `equitylens/stats/montecarlo.py` | yes |
| Regulatory packages (data) | `regulatory_packages/` | yes (package version) |
| Regulatory validation/registry | `equitylens/regulatory/` | yes |
| Persistence (SQLite) | `equitylens/app/db.py` | schema versioned |
| Presentation (FastAPI + templates) | `equitylens/app/` | yes |
| Synthetic demo data | `equitylens/synthetic.py` | dataset id |

See `ARCHITECTURE.md`, `METHODOLOGY.md`, `DATA_DICTIONARY.md`,
`REGULATORY_SOURCES.md`, `SECURITY.md`, `PROJECT_HANDOVER.md`.

## Status

v0.3.0: everything in v0.2.0 plus the completed EEA8 EAP dataset (CEE 25th
Annual Report, 150 verified records), correlated-shock Monte Carlo,
financial stress laboratory, rolling-origin calibration, persistent privacy
budgets + complementary suppression, optional local authentication and
HTTP hardening, database resilience tooling, versioned PeopleLens/TalentLens
interop contracts, printable executive reports, and a pinned reproducible
install (`requirements-lock.txt`, `scripts/diagnose.py`,
`scripts/verify_release.sh`). Part B EE litigation remains unresolved — see
`REGULATORY_SOURCES.md`. Regulatory activation is refused unless a package
is verified and complete.

## Synthetic data warning

All workforce data shipped with EquityLens is **synthetic and fictional**.
No real employee information is used or transmitted anywhere.

### Local analysis and printable examples

- Backtesting scores a last-value baseline on expanding training windows.
  MAPE excludes zero observations. Turnover calibration requires opening
  headcount, voluntary and involuntary exits, retirements and hires per
  period. Enter known zeros explicitly. The examples are synthetic and
  provide no empirical evidence of predictive accuracy.
- Interoperability shows the installed contract and checks pasted aggregate
  JSON locally without importing it.
- EE analysis requires exhaustive, mutually exclusive groups. Five is the
  minimum disclosure threshold. Use `workforce_share` for full-level shares.
  A null value means suppression prevents disclosure of that share and gap.
  The legacy `representation_share` uses the labelled visible denominator.
- Report links and GET requests render fresh synthetic examples, except
  the evidence report which reads the local register. An empty POST also
  requests an example where available. To print your results, POST a
  `sections` object to `/api/reports/{kind}` with the corresponding API
  response under `forecast`, `compare`, `ee`, `succession`, `evidence`,
  `stress` or `backtest`. Use `full` to combine sections.
- Regulatory changes save the registry file before writing audit records.
  If a response reports `persisted: true` with an audit failure, check the
  active package and repair the audit database before continuing. Repeating
  a rollback can switch the active package again.
