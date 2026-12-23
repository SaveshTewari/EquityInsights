# Equity Insights — Strategic Workforce Intelligence

Offline-first strategic workforce planning, statistical forecasting, financial
modelling and South African Employment Equity intelligence. Built as a
permanent, modular platform: the workforce mathematics never hard-codes
legislation, and regulatory packages are independently versioned, validated,
activatable and rollback-able data artefacts.

> Equity Insights is decision *support* for qualified human analysis. It is not a
> legally authoritative compliance certification system, and it never selects,
> ranks or dismisses individual employees or applicants on the basis of
> protected characteristics.

## Quick start (Linux Mint XFCE target hardware)

```bash
./scripts/install.sh --locked   # project-local venv (.venv), no sudo
./scripts/run.sh            # http://127.0.0.1:8000
```

Runs fully offline after installation (no CDN assets, no telemetry, no AI
API). Default DB: `data/equity_insights.db` (SQLite, WAL). Override with
`EQUITY_INSIGHTS_DB` and port with `EQUITY_INSIGHTS_PORT`. Pre-rebrand
`data/equitylens.db` files are copied non-destructively on first write when
`data/equity_insights.db` does not yet exist, and previously saved
`equitylens-plan/1` scenario payloads remain loadable.

## Tests

```bash
.venv/bin/python -m pytest tests/ -o addopts= -q -ra
```

Optional dashboard acceptance checks use installed browsers and Node.

```bash
node tests/dashboard.mjs
.venv/bin/python scripts/browser_acceptance.py chromium
.venv/bin/python scripts/browser_acceptance.py firefox
```

The browser scripts start a disposable loopback server with a fresh database,
registry, backup directory and browser profile. They check a 1366 × 768
viewport. Browser window decorations can vary by version. See
[the acceptance ledger](ACCEPTANCE.md) for the tested workflows and limits.

## Architecture at a glance

| Layer | Location | Versioned independently |
|---|---|---|
| Core workforce mathematics | `equity_insights/core/workforce.py` | yes |
| Financial modelling | `equity_insights/core/financial.py` | yes |
| Feasibility solver | `equity_insights/core/feasibility.py` | yes |
| Scenario presets | `equity_insights/core/scenarios.py` | yes |
| Monte Carlo statistics | `equity_insights/stats/montecarlo.py` | yes |
| Regulatory packages (data) | `regulatory_packages/` | yes (package version) |
| Regulatory validation/registry | `equity_insights/regulatory/` | yes |
| Persistence (SQLite) | `equity_insights/app/db.py` | schema versioned |
| Presentation (FastAPI + templates) | `equity_insights/app/` | yes |
| Synthetic demo data | `equity_insights/synthetic.py` | dataset id |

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

All workforce data shipped with Equity Insights is **synthetic and fictional**.
Use aggregate inputs only. Imported data, saved scenarios and evidence stay in the local installation. Review exported files and printed reports before sharing.

### Local analysis and printable examples

1. Choose a synthetic example in Data Management or preview and import a
   uniquely named aggregate CSV. Select dataset A in Datasets to use its
   closing headcount. For movements, the latest observed period supplies
   the closing workforce. Check that periods sort chronologically and
   cover the same occupational levels before using a history.
2. In Executive overview, expand Forecast assumptions and horizon. Review
   the repeated period and apply it for 1–12 periods. Imported data starts
   with a no-change plan. Supply salaries per period for opening and new
   levels before costing the plan or applying a budget cap. Enter intended
   zeros explicitly. Capture and save a named plan to restore it later.
3. Run analyses on the selected plan. Scenario comparison applies its own
   named presets to the opening and base hiring. Monte Carlo has its own
   horizon, seed and recruitment distribution. Its P5–P95 band describes
   simulated outcomes. Sensitivity changes one rate at a time.
4. In Executive Report, choose a report, enter a period label and preview
   before printing. Full combines available results and local evidence.
   Check the section sources because the EE snapshot and historical series
   are separate inputs. Changing an input clears the preview.

- Backtesting uses expanding training windows. Leave season length blank
  to score a last-value baseline or specify the number of periods in a
  repeating cycle to compare seasonal and last-value forecasts.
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
  requests an example where available. API clients can POST a
  `sections` object to `/api/reports/{kind}` with the corresponding API
  response under `forecast`, `compare`, `ee`, `succession`, `evidence`,
  `stress`, `turnover`, `simulation` or `backtest`. Optional fields include
  `financial`, `reporting_period` and `source_note`. Use `full` to combine
  sections. The API renders supplied results without independently
  verifying their origin.
- Regulatory changes save the registry file before writing audit records.
  If a response reports `persisted: true` with an audit failure, check the
  active package and repair the audit database before continuing. Repeating
  a rollback can switch the active package again.
