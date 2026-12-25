# Functional acceptance from c812dd4

Only synthetic aggregates and isolated SQLite databases are used. No empirical
forecast accuracy or current legal applicability is established by these tests.

| Area | Evidence | Outstanding |
|---|---|---|
| Numerical engines | 167 focused tests and 3 API cases passed. Two-level fixture closes at 83 + 27 = 110. Pooled turnover is 10/100, inclusive interval coverage 2/3. Finite share scaling, stable RMSE, conservation and quantile validation covered. | Tests exercise mathematical properties, not observed workforce outcomes. |
| Baseline efficiency | On 500 sequential observations with 12 training periods and horizon 1, one local run of rolling scores plus comparison took 0.827 s before and 0.0028 s after reuse. All 488 errors equal −1. | Illustrative engine timing only, excluding HTTP and rendering. |
| Data integrity | 111 focused cases passed for CSV, evidence, API and storage. Invalid dates and mismatched totals are rejected. The two-period test closes at 13 and preserves that value on duplicate import. | Free-text period labels sort lexically. The first and last observed periods must include all relevant levels. |
| Regulatory references | 69 focused checks passed. The synthetic 25/100 example differs from the published 18.6% by +6.4 percentage points on the documented effective date. Earlier dates withhold the gap. The two 2024Q3 Gauteng denominators remain separate. | Scope is the active target package and locally encoded EAP vintages. No inference of employer applicability, legal outcome or subsequent regulatory changes. |
| Planning and persistence UI | Real Chromium and Firefox, 1366 × 768. Verified synthetic selection, 25 + 5 + 5 = 35, dirty result clearing, saved-plan reset and restore, CSV preview, import, comparison, export, movement history, evidence and backup. No page overflow. 34 focused Python checks passed. | Browser checks use DOM events in the real app with synthetic data. No printer or manual assistive-technology review. |
| Model controls | 43 focused tests passed. Independent reference cases cover expected retention 53/60, perfect two-season prediction versus last-value RMSE 10, constant trajectories and clipped promotion availability. Chromium exercised cancellation and sensitivity. | Sensitivity is local to the supplied model and seed. Skill on synthetic history does not imply future accuracy. |
| Reports | 71 focused checks passed. All eight previews and standalone pages exercised in Chromium. Preview parity includes closing 35, 7.69% turnover, +6.4 pp, withheld values, source changes and evidence. A 10-person hiring freeze changes costs by −1,000 with a separate 200 vacancy proxy. Missing closing or partial cost data no longer produce inferred totals. | Source and period descriptions supplied by the operator require review. Full preview includes completed sections and the local register. Browser checks cover HTML and print styles, without physical printing. |
| Reconciliation and numeric inputs | 113 focused engine tests and 108 API/workforce checks passed. An infinite total originally reconciled and a boolean opening was counted as one. Reject non-finite sums, impossible promotion outflow, mismatched pay and training populations, invalid period indexes and JSON type coercion. | Whole numeric openings such as 20.0 remain accepted. Deterministic planning can still produce fractional expected headcount. |
| Seasonal efficiency | Three engine runs per path with history 0–499, minimum training size 12, season 12 and horizon 1. Median time dropped from 155 ms to 2.27 ms. All 488 origin records and metrics matched the original callback path. A separate multi-step example checks overlapping forecasts and repeated cycles. | Local timing excludes HTTP and rendering. |
| Target transcription | Matched all 234 sector, occupational level and group keys and exact decimal percentages to the five table blocks in the stored Gazette 52514 text. | Checks the stored extraction. It cannot establish subsequent amendments or employer applicability. |

## Resumed verification · 19 December 2026

The seven pending files at 84264d4 passed both browser runs before further
startup changes. The earlier Firefox misses did not recur. A separate Node
regression delivers a superseded forecast after a new dataset has finished
loading and verifies both KPIs and reconciliation status remain current.

| Final headless run | Checks passed | Opening after load | Additional time through navigation and comparison | Viewport | Overflow or errors |
|---|---:|---:|---:|---|---|
| Firefox | 65/65 | 12,558 ms | 360 ms | 1366 × 768 | None |
| Chromium | 65/65 | 165 ms | 1,154 ms | 1366 × 768 | None |

Firefox overlapped the regression suite. These are single observations under
different loads. Both browsers checked missing new-level pay, nonfinancial
feasibility, readiness, evidence filters, methodology selection and isolated
package activation and rollback in addition to the workflows above.

Release verification passed 955 tests in 275.76 s. The Gazette transcription
test added after collection passed separately, covering all 956 collected
tests. There were no skips or failures. Starlette issued one deprecation
warning for TestClient with httpx. Node syntax and dashboard tests, offline
locked installation, pip check, imports, compilation and offline asset checks
passed. Diagnostics reported schema v2 and SQLite integrity OK.

## Independent synthetic acceptance · 19 December 2026

Starting from `19edeb5`, eight five-year synthetic organisations passed
19,490 comparisons across application routes, calculations, persistence,
backup and restoration. Chromium and Firefox each passed 203/203 checks at
1366 × 768 using `--portfolio`. The release run passed 982 Python tests with
no skips and one Starlette deprecation warning. Node dashboard regression,
database integrity and offline installation checks passed.

See [the validation report](SYNTHETIC_VALIDATION.md) and
[72-row scorecard](SYNTHETIC_SCORES.csv) for tolerances, timing and the
12-month holdout. Conditional Poisson P5–P95 bands covered 64–65 of 96
case-months. The qualified portfolio pass is limited to synthetic use.

## Independent final acceptance · 25 December 2026

> **Verdict:** **ACCEPTED — READY FOR FINAL RELEASE PRESERVATION**
>
> **Independently tested application commit:** `f152b833a94f40d11e91f210e7afa7931f02452a`
> (`feature/ui-ux-redesign`, rollback baseline tag `pre-ui-redesign-8704e19`).
>
> **Note:** This documentation-only update records the completed independent
> acceptance verdict for `f152b833a94f40d11e91f210e7afa7931f02452a`. It did
> **not** undergo a separate full regression run.

All six authorized remediation defects independently passed:

- `APP-01`
- `APP-02`
- `APP-03`
- `HARNESS-01`
- `HARNESS-02`
- `HARNESS-03`

### Verified independent acceptance results

| Check | Result |
|---|---|
| Python regression | 985/985 passed |
| Database isolation regression | 3/3 passed (included in Python regression) |
| Independent numerical comparisons | 19,490/19,490 passed |
| Synthetic workforce panels | 8/8 panels passed |
| Synthetic scorecard (`SYNTHETIC_SCORES.csv`) | 72 data rows, byte-identical |
| Chromium standard acceptance | 66/66 passed |
| Firefox standard acceptance | 66/66 passed on immediate retry (see disclosure below) |
| Chromium portfolio acceptance | 204/204 passed |
| Firefox portfolio acceptance | 204/204 passed |
| JavaScript dashboard and navigation suites | Passed |
| Analytical workspace layout acceptance | 22/22 workspaces passed |
| Monte Carlo chart persistence | Passed |
| Persistent database, WAL and SHM files | Byte-identical |
| Unexpected browser errors across passing runs | 0 |
| Confirmed outstanding release blockers | 0 |

### Mandatory disclosures and documented limitations

- Initial Firefox standard run passed 65/66 due to one transient cold-start
  simulation polling timeout. Immediate retry passed 66/66; portfolio
  acceptance passed 204/204.
- Persistent database diagnostic was intentionally skipped to protect SQLite
  sidecars.
- Known empty backup-directory (`data/backups/`) timestamp change observed
  during verification.
- Existing Starlette deprecation warning remains present.
- Synthetic validation does not establish empirical workforce forecasting
  accuracy.
- No current legal compliance certification.
- No physical printing verification.
- No manual screen-reader verification.
- No live mobile-device acceptance.

## Targeted remediation verification · 25 December 2026 (implementation-agent)

> **Status:** Implementation-agent corrective verification completed on the
> working tree atop `feature/ui-ux-redesign` (`e7675ee9248885f21ce84fae6a3fb23f1f851616`).
> Independent corrective acceptance and official closure remain **pending**.

Six confirmed audit defects were remediated without modifying analytical
formulas, Python calculation engines, regulatory packages, API contracts or
`SYNTHETIC_SCORES.csv`:

- **HARNESS-03 (`scripts/verify_release.sh`):** Isolates release verification
  with a unique temporary database via `mktemp -d`, overrides any
  caller-supplied `EQUITY_INSIGHTS_DB` before import smoke and pytest, verifies
  that `equity_insights.app.main` stays isolated from `DEFAULT_DB_PATH`, and
  removes the temporary directory and SQLite sidecars on exit/failure/INT/TERM.
  Added `tests/test_verify_release_isolation.py` (3/3 passed).
- **APP-01 (`equity_insights/app/static/app.js`):** Added
  `renderExecutiveEvidence()` and `refreshExecutiveEvidence(fresh)` with a
  dedicated revision guard (`revisions.executiveEvidence`) and fresh-request
  bypass of `pendingReads` on successful evidence mutations (`addEvidence`,
  `setEvidenceStatus`, `addEvidenceNote`, `expireEvidence`). Initial hydration
  and organisation-switching behaviour are preserved; failed refreshes display
  `unavailable` instead of retaining stale values.
- **APP-02 (`equity_insights/app/static/app.js`):** Added
  `ensureNavLinkVisible()` called from `setActiveNavLink()` to scroll only
  `#sidebar-nav` when an active item lies outside its bounds, preserving
  collapsed mode, mobile drawer behaviour, keyboard accessibility, history,
  and document scroll position without unnecessary jumps.
- **APP-03 (`equity_insights/app/static/app.js`):** Applied the existing
  locale-aware `fmt()` helper to Executive Summary evidence percentages,
  Executive Summary level chart shares, and dataset summary share/count values
  while preserving rounding precision, server-rendered previews, and raw JSON.
- **HARNESS-01 (`scripts/browser_acceptance.js`):** Preserved the existing
  uncommitted `fmt(n)` assertions for client-rendered pooled turnover and EE
  gap results while retaining fixed English assertions for server-rendered
  report previews.
- **HARNESS-02 (`scripts/browser_acceptance.js`):** Updated layout verification
  to activate and verify visibility, horizontal overflow, and clipped controls
  across all 22 workspaces (`workspacesChecked`), reporting per-workspace
  failures and checking that no `<main > section>` is skipped.

| Suite (sequential, `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`) | Result | Notes |
|---|---|---|
| `tests/test_verify_release_isolation.py` | 3/3 passed | Caller DB override, unset env isolation, failure cleanup |
| `scripts/verify_release.sh` (includes `pytest tests/ -q`) | 985/985 passed | 0 failed, 0 skipped, 1 Starlette deprecation warning; isolated import smoke, compileall, offline asset check passed |
| `node tests/dashboard.mjs` | Passed | Includes APP-01 mutation/stale/failure and APP-03 `en-US`/`en-ZA` checks |
| `node tests/navigation.mjs` | Passed | Includes APP-02 700px overflowing `#sidebar-nav`, collapsed mode, and history navigation checks |
| Chromium standard acceptance (`1366 × 768`) | 66/66 passed | 22/22 workspaces checked, `overflow: []`, `errors: []`, live `evidence kpi refresh` passed |
| Firefox standard acceptance (`en_ZA.UTF-8`, `1366 × 768`) | 66/66 passed | 22/22 workspaces checked, `overflow: []`, `errors: []`, live `evidence kpi refresh` passed |
| Chromium portfolio acceptance (`1366 × 768`) | 204/204 passed | 22/22 workspaces checked, `overflow: []`, `errors: []` |
| Firefox portfolio acceptance (`en_ZA.UTF-8`, `1366 × 768`) | 204/204 passed | 22/22 workspaces checked, `overflow: []`, `errors: []` |
| `scripts/validate_workforce.py` + `--scorecard` | 19,490/19,490 passed | 72-row scorecard byte-identical to `SYNTHETIC_SCORES.csv` |
| Targeted short-viewport checks (`1366 × 700`) | Passed | Chromium (`en_ZA.UTF-8`, dot), Firefox (`en_ZA.UTF-8`, comma `11,1%`), Firefox (`en_US.UTF-8`, dot `11.1%`): active sidebar link visible (direct load, top switch, collapsed mode, `window.scrollY === 0`), live evidence KPI refresh (`0%` → `11.1%`/`11,1%`, status `in_review`), dataset summary shares consistent with locale, Monte Carlo canvas persistence verified |

Persistent database files (`data/equity_insights.db`, `-shm`, `-wal`) remained
byte-identical throughout verification (SHA-256 unchanged). Unrelated finding:
`data/backups/` directory mtime updated during pytest execution while
remaining empty; no unrelated fix was applied. All previously documented
empirical-accuracy, regulatory-currency, printing, and assistive-technology
limitations remain in force.
