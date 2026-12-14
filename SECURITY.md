# EquityLens security policy and threat model

## Scope and status

EquityLens is a **local, offline-first decision-support application**.
It is **not a legal compliance certification system**, not a system of
record for employment-equity filings, and must not be used to select,
rank, dismiss, or otherwise make decisions about individual employees
or applicants on the basis of protected characteristics (or proxies
for them). All shipped data is synthetic and fictional.

## Threat model

### Intended deployment

- Single-user, single-machine use on a trusted workstation.
- The server binds to `127.0.0.1` only (`scripts/run.sh`, and the
  `equitylens` console entry point), port 8000 by default.
- Fully offline after installation: server-rendered pages, local
  CSS/JS, no CDN assets, no telemetry, no outbound API calls.
- Persistence is a local SQLite database (`data/equitylens.db`, WAL
  mode, overridable via `EQUITYLENS_DB`) plus JSON regulatory packages
  in `regulatory_packages/`.

### Assets and adversaries considered

| Asset | Concern |
|---|---|
| Scenario database (`scenarios` table) | Accidental or malicious overwrite of saved work; injection via scenario names/payloads |
| Regulatory packages + `active.json` registry state | Activating an incomplete/tampered package and presenting its targets as authoritative |
| Aggregate representation outputs | Disclosure of small groups that could identify individuals in a real workforce |
| CSV export (`/api/synthetic/hospitality.csv`) | Spreadsheet formula injection when opened in Excel/Sheets |
| Local HTTP service | Abuse if the port is exposed beyond localhost, oversized simulation requests exhausting CPU/memory |

Adversaries considered are: a malicious or careless *local* user of the
workstation/browser session, malicious input values (names, numbers,
formula strings), and tampered data files. A remote network attacker is
out of scope **only because** the app binds to localhost; exposing it on
a shared host or LAN without adding authentication would invalidate
this model.

Out of scope: protecting real employee-level data. The application is
designed for synthetic/aggregate data only (see Residual risks).

## Safeguards

- **Input validation at the API boundary.** Pydantic models bound every
  numeric field (turnover/retirement rates in `[0, 1]`, non-negative
  counts, `n_sims` in `[1, 10000]`, `n_periods` in `[1, 120]`), and the
  pure engines raise `ValueError` for invalid combinations (exit-rate
  sums > 1, negative opening counts, promotions exceeding the post-exit
  pool). The API maps these to `400`/`422` — never `200`, never `500`.
  Covered by `tests/test_security_qa.py` and the independent engine
  suites.
- **Bounded work.** Simulation counts and period counts have hard caps
  (10,000 sims / 120 periods), so a single request cannot request
  unbounded CPU or memory.
- **Small-group suppression (default threshold 5).** The EE analysis
  endpoint (`POST /api/ee/analysis`) accepts *aggregate* counts only
  (`representation[level][group] = count`). Groups below the threshold
  are withheld entirely — name, count, and share are never emitted —
  and only a suppressed-group *count* is reported. There is no endpoint
  that accepts individual-level protected-characteristic records.
- **Scenario overwrite protection.** Saving uses `INSERT` against a
  `PRIMARY KEY(name)`; a duplicate name returns `409` and the original
  payload is left unchanged (verified by test). All SQL uses bound
  parameters (`?` placeholders), so scenario names cannot inject SQL.
- **CSV formula-injection guard.** CSV cells beginning with `=`, `+`,
  `-`, or `@` are prefixed with `'` in the export writer. The QA suite
  probes the CSV endpoint and asserts no parsed cell is a live formula.
- **Offline by construction.** The homepage and static assets reference
  no external (`http://`/`https://`/protocol-relative) scripts, styles,
  or links; a test parses the served HTML for external `src`/`href`.
  API responses are JSON (`application/json`), so stored scenario names
  containing markup are not served as HTML.
- **Regulatory package integrity.** Packages are validated data
  (schema, verification status, 0–100 target percents) with SHA-256
  checksums; activation is refused for packages that are not
  `activation_ready`/complete, and nonexistent package ids are refused.
  Rollback restores the previous (or no) active package. See
  `tests/test_regulatory_qa.py`. Legislation/targets live only in
  `regulatory_packages/*.json`, never in engine code, and unverified
  values are labelled `unverified`/`not_retrieved` — missing is never
  encoded as `0`.
- **No authentication, by design, for a localhost tool.** There are no
  accounts, sessions, or credentials to steal; conversely there is no
  protection if you rebind the server to a routable interface (see
  Residual risks).

## Residual risks

- **Do not enter real personal data.** The privacy model (aggregate
  inputs, suppression threshold 5) assumes synthetic or already
  aggregated data. Small-group suppression can still be weakened by
  *differencing* — combining multiple queries, levels, or other
  endpoints' totals to triangulate a suppressed group. Treat outputs
  accordingly; raise the threshold for sensitive real-world aggregates.
- **No encryption at rest.** The SQLite file, its WAL sidecars, backups,
  and `regulatory_packages/` inherit your workstation's file
  permissions. Protect backups the same way.
- **CSV guard covers the first character only.** A cell whose first
  character is whitespace/a tab followed by `=` is a text cell in most
  spreadsheets, but hardening the guard to strip leading whitespace is a
  known improvement. Negative numbers are also prefixed (safe, if
  slightly inconvenient in spreadsheets).
- **Localhost trust.** Any local process/user able to reach
  `127.0.0.1:8000` can use the API. Do not port-forward or bind
  `0.0.0.0` without adding access control and TLS.
- **Model risk is not a security control.** Monte Carlo percentiles are
  model-based estimates (Binomial/Gaussian assumptions), not validated
  predictions. Regulatory targets are only as trustworthy as the
  activated package's `verification_status` and source provenance.
  (Schema validation requires at least one target, so an empty package
  cannot validate or activate; `target_count` is still exposed by
  `GET /api/regulatory/packages` for operator checks.)
- **Denial of service by the operator.** Caps bound single requests,
  but repeated maximal simulations can still saturate a low-resource
  machine; there are no rate limits because there is no multi-user
  exposure by design.

## Reporting a vulnerability

Report privately to the project maintainer (use the repository's
private vulnerability-reporting channel if enabled; otherwise contact
the maintainer directly — do not open a public issue with exploit
details). Include: endpoint/component, a *synthetic* reproduction
payload, expected vs actual behaviour, and impact. **Never** attach
real employee data, database files containing real data, credentials,
or secrets to a report. Coordinated disclosure and a fix before public
details are appreciated; there is no bug-bounty programme.
