# Equity Insights security policy and threat model

Version: v0.3.0. Helpers live in `equity_insights/security/`; tests in
`tests/test_security_v2.py`, `tests/test_privacy_v3.py`, `tests/test_auth_v3.py`.

**v0.3 additions:** optional local authentication (off by default;
`EQUITY_INSIGHTS_REQUIRE_AUTH=1` after provisioning a user out-of-band via
`AuthStore.create_user` — see PROJECT_HANDOVER), Host allow-list (421),
CSRF origin checks, security headers/CSP — all wired in
`equity_insights/app/main.py`. The EE query budget is now persistent across
restarts (`PersistentQueryBudget`); see `PRIVACY.md` for the privacy
threat model and residual risks (not differential privacy).

## Scope and status

Equity Insights is a **local, offline-first decision-support application**.
It is **not a legal compliance certification system**, not a system of
record for employment-equity filings, and must not be used to select,
rank, dismiss, or otherwise make decisions about individual employees
or applicants on the basis of protected characteristics (or proxies
for them). All shipped data is synthetic and fictional.

## Threat model

### Intended deployment

- Single-user, single-machine use on a trusted workstation.
- The server binds to `127.0.0.1` only (`scripts/run.sh`, and the
  `equity-insights` console entry point), port 8000 by default.
- Fully offline after installation: server-rendered pages, local
  CSS/JS, no CDN assets, no telemetry, no outbound API calls.
- Persistence is a local SQLite database (`data/equity_insights.db`, WAL
  mode, overridable via `EQUITY_INSIGHTS_DB`) plus JSON regulatory packages
  in `regulatory_packages/`.

### Assets and adversaries considered

| Asset | Concern |
|---|---|
| Scenario database (`scenarios` table) | Accidental or malicious overwrite of saved work; injection via scenario names/payloads |
| Regulatory packages + `active.json` registry state | Activating an incomplete/tampered package and presenting its targets as authoritative |
| Aggregate representation outputs | Disclosure of small groups that could identify individuals in a real workforce; differencing across repeated queries |
| CSV export (`/api/synthetic/hospitality.csv`) | Spreadsheet formula injection when opened in Excel/Sheets |
| Backup / restore files | Path traversal via a client-supplied file name escaping the backup directory |
| Audit log (`security_audit`) | Sensitive values leaking into logs; tampering by anyone with DB write access |
| Local HTTP service | Abuse if the port is exposed beyond localhost, oversized simulation requests exhausting CPU/memory |

Adversaries considered are: a malicious or careless *local* user of the
workstation/browser session, malicious input values (names, numbers,
formula strings), and tampered data files. A remote network attacker is
out of scope **only because** the app binds to localhost; exposing it on
a shared host or LAN without adding authentication would invalidate
this model.

Out of scope: protecting real employee-level data. The application is
designed for synthetic/aggregate data only (see Residual risks).

## Safeguards (v0.1, retained)

- **Input validation at the API boundary.** Pydantic models bound every
  numeric field (turnover/retirement rates in `[0, 1]`, non-negative
  counts, `n_sims` in `[1, 10000]`, `n_periods` in `[1, 120]`), and the
  pure engines raise `ValueError` for invalid combinations. The API maps
  these to `400`/`422` — never `200`, never `500`. Covered by
  `tests/test_security_qa.py` and the independent engine suites.
- **Bounded work.** Simulation counts and period counts have hard caps
  (10,000 sims / 120 periods).
- **Scenario overwrite protection.** Saving uses `INSERT` against a
  `PRIMARY KEY(name)`; a duplicate name returns `409` and the original
  payload is left unchanged. All SQL uses bound parameters (`?`
  placeholders) — see the SQL-injection audit below.
- **Offline by construction.** No external scripts/styles/links; a test
  parses the served HTML for external `src`/`href`. API responses are
  JSON (`application/json`).
- **Regulatory package integrity.** Packages are validated data with
  SHA-256 checksums; activation is refused for packages that are not
  `activation_ready`/complete. Legislation/targets live only in
  `regulatory_packages/*.json`, never in engine code.
- **No authentication, by design, for a localhost tool.** There are no
  accounts or credentials; conversely there is no protection if you
  rebind the server to a routable interface (see Residual risks).

## v0.2.0 fixes implemented in `equity_insights/security/`

All items below are implemented and tested in
`tests/test_security_v2.py`. The app-layer call sites are listed in
"Integration list" — Agent 7 owns `equity_insights/app/main.py` and the
templates/JS, so the helpers are delivered drop-in rather than wired in
by this agent.

| # | Fix | Module / test |
|---|---|---|
| 1 | **CSV formula injection, whitespace/control-char bypass.** v0.1 only checked a cell's first character, so `" =2+5"`, `"\t@SUM(...)"`, `"\x00=+1"`, `"\r=cmd…"` passed through (proven against inline v0.1 logic). `sanitize_cell` inspects the first *non-control* char (`[\s\u0000-\u0020\uFEFF]` skipped/removed) and prefixes `'` if it is `= + - @ \| %`. Plus `sanitize_row` and `safe_csv_writer` (csv module, every cell sanitised). | `csv_guard.py`; `test_old_guard_whitespace_bypass_then_new_guard_blocks`, `test_sanitize_cell_*`, `test_sanitize_row_and_safe_csv_writer` |
| 2 | **Redaction for logging.** `redact_mapping` deep-copies and replaces values under sensitive keys (`password, token, secret, api_key, national_id, id_number, email, phone`; case-insensitive, delimited-component match so `password_hash` matches but a `tokens` container is recursed into) with `"***"`, recursing nested dicts/lists; string leaves also pass through `redact_text` (masks emails and digit runs ≥ 9). The app currently has **no payload logging** (no `print`/`logging` of payloads found by grep) — keep it that way, and route any future log detail through these helpers. | `redaction.py`; `test_redact_mapping_*`, `test_redact_text_*` |
| 3 | **Small-group suppression helper.** `MIN_GROUP_SIZE = 5`; `suppress_small_groups(level→group→count, threshold=5) -> {"visible": {...}, "suppressed_count": n}` — groups below threshold are omitted *entirely* (label, count, share; no `suppressed_group_<n>` placeholder, no empty level shells). | `disclosure.py`; `test_suppress_small_groups_*` (asserts suppressed label absent from `repr(result)`) |
| 4 | **Query budget against differencing.** `QueryBudget` (default 20 queries / 60 s per client key, sliding window, injectable clock): `allow(key) -> bool` (pure check), `record(key)` (raises `DisclosureBudgetExceeded`), `check_and_record(key)`, `remaining(key)`. | `disclosure.py`; `test_query_budget_*` (fake-clock window expiry + sliding) |
| 5 | **Security audit log.** `audit_event(conn_or_path, action, detail_redacted)` writes `(id, ts, action, detail_json)` to `security_audit`, re-redacting detail via `redact_mapping` on write (defence in depth); `read_audit(path_or_conn, limit)` / `read_audit(limit)` returns newest-first rows. Accepts a path or an open `sqlite3.Connection` (not closed). | `audit.py`; `test_audit_*` (write/read, secret absent from stored JSON) |
| 6 | **Safe basename joining** for backup restore: `join_within_base(base, name) -> Path` raises `ValueError` on `..`, any `/` or `\` separator, absolute/POSIX/Windows-drive names, `.`, empty, or NUL — and verifies the resolved parent is the base. | `paths.py`; `test_join_within_base_*` |

CSV caveat (documented, unchanged behaviour): `-2+3` is prefixed
because it is not a plain number and some parsers treat it as a formula.
A plain `-42`/`+42` is also prefixed and will show as text in a
spreadsheet — safe, slightly inconvenient.

## Audits performed for v0.2 (read-only, with evidence)

- **SQL injection — clean.** Grep of `equity_insights/app/` for f-string /
  formatted SQL: every `conn.execute` in `db.py` uses `?` placeholders
  with bound parameters (the only variable-free statements are PRAGMAs
  and the hard-coded schema; `LIMIT ?` binds `int(limit)`), and
  `main.py` contains no SQL. Reproduced via API: a scenario named
  `…'; DROP TABLE scenarios; --` round-trips as a literal name and the
  table survives; a `' OR '1'='1` lookup returns `404` without leaking
  other rows (`test_sqli_*`).
- **XSS — server side safe; JS hardening items for Agent 7.** Starlette
  `Jinja2Templates` uses `select_autoescape()` (enabled for `.html`), and
  the homepage does not server-render scenario names at all (names are
  fetched as JSON and inserted by JS). Probe: POST a scenario named
  `<script>alert(1)</script>`, then `GET /` contains neither the raw
  name nor `alert(1)`; `GET /api/scenarios` is `application/json`
  (`test_xss_scenario_name_not_rendered_unescaped_in_homepage`, a
  passing assertion, not xfail). Manual review of `app/static/app.js`:
  scenario/group/package names reach `innerHTML` sinks only through
  `esc()`/`tableHtml()` (which escape `& < > "`) or `textContent`/canvas
  `fillText`. Two defence-in-depth items remain (Integration list #5).
- **Path traversal — restore endpoint now present, probed.** The v0.2
  tree adds `POST /api/backup`, `GET /api/backups`, `POST /api/restore`
  (Agent 7) backed by `equity_insights/app/backup.py` (Agent 3), whose
  `backup_database`/`restore_database` validate destinations against
  allowed roots. The restore handler's own basename validator
  (`_validate_backup_filename`, 400 on separators/`..`/absolute) was
  probed via TestClient: `../evil.db`, `../../etc/passwd`, `/etc/passwd`,
  `sub\evil.db`, `..`, `a/b.db` all return 400/422, never 200/500
  (`test_restore_endpoint_rejects_traversal_names`). Regulatory
  activation is likewise *not* traversable: `registry._find_package`
  matches `package_id` against package file *contents* and never joins
  it into a path. Recommendation (#4) is defence-in-depth alignment with
  the stricter `join_within_base` (also rejects Windows drives and
  verifies the resolved parent, catching symlinks).
- **Secrets in git — clean, one hygiene gap.** `git log --all` path scan
  found no `.env`/credential/secret-like paths in history; `git grep`
  found no hard-coded secret assignments in tracked files; working tree
  was clean at review start. Gap: `.gitignore` does not yet ignore
  `.env` (Integration #6, primary-owned file).
- **Dependency review — by inspection only.** `.venv/bin/python -m pip
  list` reviewed (pip-audit is not installed and heavy tooling was not
  installed for this task): fastapi 0.168.1, starlette 1.10.0,
  uvicorn 0.57.0, pydantic 2.14.4 / pydantic-core 2.50.5, Jinja2 3.1.6,
  MarkupSafe 3.0.4, python-multipart 0.0.34, numpy 2.5.5, scipy 1.18.1,
  httpx 0.29.0, pytest 9.2.0, pypdf 7.4.0 (optional `regulatory` extra,
  present in the venv). No version sits below the `pyproject.toml`
  floors, and no obviously stale pin was identified *by inspection* —
  this is **not** a vulnerability scan. Residual risk: all requirements
  are `>=` floors with no lockfile/upper bounds, so a future install can
  silently drift; `python-multipart` is a parser attack surface the app
  may not need if no upload endpoint exists. Recommend pinning the
  reviewed versions at release and running `pip-audit`/OSV in CI with
  network access.
- **Encryption at rest — evaluated, not implemented (see below).**

### Encryption-at-rest evaluation

Options considered: (a) **SQLCipher** — requires a native SQLCipher
build/library, key management, and migration of the WAL database; not
available offline/simple in this venv and disproportionate for a local
synthetic-data tool. (b) **Custom/application-level crypto** —
rejected: bespoke crypto and hand-rolled key storage are a common
source of vulnerabilities. (c) **OS full-disk encryption**
(LUKS/FileVault/BitLocker) — protects the DB, WAL sidecars, backups and
`regulatory_packages/` together with no app changes. (d) **File
permissions** — `0600` on `data/*.db*` and backup files, `0700` on
`data/`/backup directories, as a baseline either way.

**Recommendation:** (c) + (d). Keep backups encrypted (e.g. an
OS-encrypted volume or an externally managed encrypted backup tool)
with keys held *outside* the repository. Revisit SQLCipher only if the
deployment model changes to shared/multi-user, which would also
require authentication first — encryption at rest is not a substitute
for access control. Do not implement custom crypto in the app.

## Integration list for Agent 7 / primary (exact call sites)

Line numbers refer to v0.1 `equity_insights/app/main.py` and
`app/static/app.js`; function names are the stable anchors if lines drift.

1. **CSV (`csv_guard`)** — add `from ..security.csv_guard import sanitize_cell`
   near the top imports (`main.py` after `from . import db`). In
   `create_app() → _csv_cell` (v0.1 lines ~780–790) replace:
   ```python
   if text[:1] in ("=", "+", "-", "@"):
       text = "'" + text
   return text
   ```
   with `return sanitize_cell(text)`. (Or, in
   `synthetic_hospitality_csv`, build rows and return
   `PlainTextResponse(safe_csv_writer(rows), …)`.)
2. **EE disclosure (`disclosure`)** — in `ee_analysis` (v0.1 lines
   ~1221–1312):
   - Budget: create one `QueryBudget(max_queries=20, window_seconds=60)`
     in `create_app()` (or `app.state`); change the handler signature to
     `async def ee_analysis(request: Request, body: EEAnalysisIn)`
     (`Request` is already imported) and at the top:
     ```python
     key = request.client.host if request.client else "local"
     try:
         budget.check_and_record(key)
     except DisclosureBudgetExceeded as exc:
         raise HTTPException(status_code=429, detail="…") from exc
     ```
     Note the localhost caveat under Residual risks.
   - Suppression: replace the manual threshold loop with
     `suppressed = suppress_small_groups(representation, threshold=threshold)`,
     `visible = suppressed["visible"]`,
     `suppressed_total = suppressed["suppressed_count"]`, then iterate
     `visible` for share/target computation.
   - **Known defect to fix in the same patch:** v0.1 computes
     `representation_share` over a denominator that *includes* suppressed
     groups (v0.1 lines ~1244, ~1252, ~1307–1310). Probe evidence:
     `{"Visible": 12, "Tiny": 3}` at threshold 5 returns share `0.8`
     (=12/15) with `suppressed_count=1`, so the suppressed count (3) is
     derivable by subtraction even though its label is withheld. Agent 7
     must either suppress the whole level when any group in it is
     suppressed, or compute shares over the visible-only total and label
     the denominator as such. Tracked by the strict-xfail test
     `test_ee_share_denominator_does_not_reveal_suppressed_total` —
     remove its marker when fixed.
3. **Audit + redaction** — import `audit_event`/`redact_mapping`/
   `redact_text` from `..security`. After successful operations call
   `audit_event(db_module.get_db_path(), "<action>", {...low-sensitivity
   context...})` (wrap best-effort in `try/except`): `scenario_save`
   (~1087–1096, e.g. `{"scenario_name": body.name}`), `scenario_delete`
   (~1117–1125), `regulatory_activate`/`regulatory_rollback`
   (~1148–1198; keep the existing `log_regulatory_audit` too). **Never
   pass `body.payload` or raw request bodies**; keep the current
   no-payload-logging posture.
4. **Backup restore (`paths`)** — `POST /api/restore` now exists
   (Agent 7, with `_validate_backup_filename` returning 400 on
   traversal; probed above). Defence-in-depth: resolve the user name
   with `target = join_within_base(BACKUP_DIR, user_filename)` and map
   `ValueError → 400` (strictly stronger: also rejects Windows-drive
   names and verifies the resolved parent, catching a symlink inside
   the backup dir pointing out). Additionally require a regular file,
   an allow-listed suffix (`.db`), a SQLite integrity check, and keep a
   pre-restore copy. Do not refactor regulatory activation to
   path-join `package_id` (currently safe as content-matching, above).
5. **JS XSS hardening (Agent 7 owns `app.js`)** — (a) in `esc()`
   (~lines 22–26) also replace `'` with `&#39;` (current double-quoted
   attribute uses are safe because `"` is escaped, but this removes the
   footgun); (b) in `fmt()` (~lines 10–15) the NaN branch returns
   `String(n)` unescaped while `fmt()` output is interpolated into
   `innerHTML` sinks (simulate/financial results) — return `"—"` instead
   (or `esc()` at the sinks) so a non-numeric server string can never
   become markup. Keep using `esc()`/`tableHtml()`/`textContent` for all
   user-derived values.
6. **Repo hygiene (primary)** — add `.env` (and `.env.*`, keeping
   `!.env.example`) to `.gitignore`; consider pinning reviewed
   dependency versions for release (see dependency audit).

## Residual risks

- **Do not enter real personal data.** The privacy model (aggregate
  inputs, suppression threshold 5) assumes synthetic or already
  aggregated data. Suppression can still be weakened by *differencing* —
  combining multiple queries/levels/totals, or shares whose denominator
  includes suppressed groups (the EE-endpoint defect in Integration #2,
  open until Agent 7 patches it). `QueryBudget` only bounds the rate of
  repeated queries in one process; it resets on restart, is not shared
  across processes, is not authentication, and on localhost all clients
  typically share the `127.0.0.1` key. Raise the threshold for sensitive
  real-world aggregates.
- **No encryption at rest.** The SQLite file, WAL sidecars, backups, and
  `regulatory_packages/` inherit your workstation's file permissions.
  Use OS full-disk encryption + `0600` files (see evaluation above).
  The `security_audit` table is likewise only as trustworthy as DB file
  access — it is an accountability record, not tamper-proof storage.
- **Redaction is best-effort.** `redact_text` masks emails and
  ≥9-digit runs; digit runs split by spaces/hyphens, names, and other
  free-text identifiers are not detected. Never log raw payloads.
- **CSV guard trade-off.** Leading `+`/`-` numbers are prefixed (shown
  as text in spreadsheets); the guard covers formula prefixes after
  leading controls, not every spreadsheet parser quirk (e.g. DDE/journal
  payloads embedded mid-cell are data, and users should still open
  exports from untrusted sources with care).
- **Localhost trust.** Any local process/user able to reach
  `127.0.0.1:8000` can use the API, including FastAPI's `/docs` and
  `/openapi.json`. Do not port-forward or bind `0.0.0.0` without adding
  access control and TLS.
- **Dependency drift.** `>=` floors with no lockfile; no pip-audit/OSV
  scan has been run (offline). Pin and scan at release.
- **Model risk is not a security control.** Monte Carlo percentiles are
  model-based estimates, not validated predictions. Regulatory targets
  are only as trustworthy as the activated package's
  `verification_status`. (Schema validation requires at least one
  target, so an empty package cannot validate or activate.)
- **Denial of service by the operator.** Caps bound single requests,
  but repeated maximal simulations can still saturate a low-resource
  machine; there are no rate limits beyond the EE query budget because
  there is no multi-user exposure by design.

## Secure operations

- Run only on `127.0.0.1`; keep the workstation locked and patched.
- Backups: copy `data/equity_insights.db` *with* its `-wal`/`-shm` sidecars
  (or stop the app / use SQLite's online backup), store them encrypted
  and outside the repo, `0600`. Restores must be basename-only via
  `join_within_base` — a restore name like `../something` must be
  refused, never "cleaned up" into a path.
- Regulatory packages: treat `regulatory_packages/*.json` as data;
  replace them only via the validated activation flow, never by editing
  target values in code.
- Logs/audit: write only redacted detail (`security_audit` does this);
  never attach real employee data, DB files, or secrets to a report.

## Reporting a vulnerability

Report privately to the project maintainer (use the repository's
private vulnerability-reporting channel if enabled; otherwise contact
the maintainer directly — do not open a public issue with exploit
details). Include: endpoint/component, a *synthetic* reproduction
payload, expected vs actual behaviour, and impact. **Never** attach
real employee data, database files containing real data, credentials,
or secrets to a report. Coordinated disclosure and a fix before public
details are appreciated; there is no bug-bounty programme.
