# Equity Insights privacy and disclosure-protection model

Version: v0.3.0 (Agent 6 — Privacy and Disclosure Protection).
Helpers live in `equity_insights/security/disclosure.py`; tests in
`tests/test_privacy_v3.py` (plus the v0.2 suites
`tests/test_security_v2.py` / `tests/test_qa_v2_security_api.py`).
This document complements `SECURITY.md` (authentication, transport,
backup, injection controls): SECURITY.md protects the *system*,
PRIVACY.md protects *people from inference out of aggregate outputs*.

> **Explicit non-claim: this is NOT differential privacy.** There is
> no formal DP guarantee, no noise mechanism, and no privacy-loss
> budget (ε) anywhere in Equity Insights. The safeguards below are
> deterministic small-group suppression, a complementary-suppression
> rule, per-client-string query rate budgets, a heuristic differencing
> lint, and key-based metadata stripping. They reduce casual and
> single-query disclosure; they do not make differencing impossible
> (see Residual risks).

## Scope and status

- Equity Insights is a **local, single-operator, offline-first** tool for
  aggregate employment-equity decision support. All shipped data is
  synthetic and fictional. It must not be used to select, rank,
  dismiss, or otherwise make decisions about individual employees or
  applicants on the basis of protected characteristics (or proxies).
- **Do not enter real personal data.** The disclosure model assumes
  synthetic or already-aggregated inputs. The suppression threshold
  (default 5) is project policy for aggregates, not a statutory
  anonymity guarantee and not a safe harbour for employee-level data.
- Status of the v0.3 helpers: implemented and unit-tested in
  `disclosure.py`. Wiring the persistent budget into the EE endpoint
  (replacing the process-local `QueryBudget`) is the primary
  integrator's step — see "API for integration" below. Until that
  wiring lands, the app still uses the v0.2 in-memory budget, and the
  complementary/differencing/metadata helpers are available but not
  yet applied on every export path. Nothing below claims otherwise.

## Assets

| Asset | Disclosure concern |
|---|---|
| Aggregate representation outputs (counts, shares per level/group) | A small group's count inferred by subtraction, threshold-crossing across queries, or combination with externally known totals |
| Exported reports / CSVs (retained by recipients indefinitely) | Values plus hidden metadata (client IP, raw query, source row ids, credentials) travelling with the report; later reports differenced against earlier ones |
| The SQLite database itself | Underlying aggregates, scenario payloads, audit rows, and `disclosure_queries` (client keys + timestamps); anyone with file read access bypasses every in-app control |
| Query history across sessions | Repeated/cross-filter queries that individually pass suppression but jointly isolate a suppressed cell |

## Threat model

### Intended deployment (assumptions the model depends on)

Single-user, single-machine use on a trusted workstation; server bound
to `127.0.0.1` only; fully offline after installation; local SQLite
database. If the app is exposed on a LAN/shared host the model is
invalid until authentication and TLS are added (Agent 7's domain,
see SECURITY.md) — disclosure budgets keyed by client strings are
not a substitute.

### Adversaries considered

1. **Curious insider with DB/app access** — the operator, or anyone
   who can use the workstation/browser session or read the DB file.
   They can run the app, vary thresholds/filters, retry after
   restarts, and (with file access) read or delete the budget table
   directly. In-app suppression limits what *outputs* reveal; it
   cannot protect data from someone who can open the database, so
   file permissions/encryption carry that part.
2. **Exported-report recipients** — people who receive a report/CSV
   and keep it. They are outside every query budget: they can retain
   reports forever, combine reports from different dates/filters,
   and combine them with totals they know from elsewhere. Controls
   for this adversary are minimisation at export time (suppression,
   visible-only denominators, metadata stripping), not rate limits.
3. **Cross-session / cross-filter differencing analyst** — anyone
   (insider or recipient) who makes repeated queries — across
   restarts, sessions, thresholds, cohorts, or years — and subtracts
   visible sets to isolate a suppressed cell. The persistent budget
   and the heuristic detector target the in-app form of this; the
   exported-report and over-time forms are only mitigated, never
   eliminated (see Residual risks).

Out of scope: a remote network attacker (only valid while bound to
localhost, per above), malware already running as the operator, and
protecting real employee-level data (prohibited input, above).

## Safeguards implemented (v0.3, `disclosure.py`)

| Safeguard | Behaviour | Limitations (honest) |
|---|---|---|
| **Primary small-group suppression** — `suppress_small_groups` (v0.2, preserved) | Groups below `MIN_GROUP_SIZE = 5` (or non-numeric) are omitted *entirely*: no label, count, share, placeholder (`suppressed_group_<n>`), or empty level shell. Levels with no visible groups disappear. | One response at a time only; says nothing about combinations of responses. |
| **Complementary suppression** — `complementary_suppression` | After primary suppression, per level: if a level has ≥1 primary-suppressed group and fewer visible groups than `min_visible_per_level` (default 2), the largest visible group (ties by label) is also suppressed, repeatedly, until the minimum is met or none remain. Since removal only shrinks the visible count, such a level always ends fully suppressed — intercepts the "single visible share reveals the complement" anchor. Levels with no primary suppression, or already ≥ the minimum visible, are unchanged. Returns total `suppressed_count` (primary + complementary), the complementary subset, and `levels_fully_suppressed` (non-empty input levels with zero visible groups). Complementary labels are removed entirely. | A level at/above the minimum can still leak the *sum* of its suppressed cells to anyone who knows the true level total from elsewhere — which is why shares must use visible-only denominators (next row). |
| **Visible-only denominators** (EE-endpoint obligation, v0.2 fix per SECURITY.md) | The EE API enforces a minimum of 5. Legacy descriptive shares use the labelled visible-only total. Full workforce shares and target gaps are withheld on affected levels; never over a denominator including suppressed groups (that leaks the suppressed sum by subtraction: `12/(12+3) = 0.8`). Regression-tested at API level in `test_security_v2.py`. | Protects only outputs produced through endpoints that follow the rule; recipients with external totals are covered by the residual-risk note above. |
| **Process-local query budget** — `QueryBudget` (v0.2, preserved) | Sliding window (default 20/60 s per client key), injectable clock, `allow` (pure check) / `record` / `check_and_record` / `remaining` / `reset`. | Forgotten on restart; not shared across processes. Retained for API compatibility and as a fallback. |
| **Persistent query budget** — `PersistentQueryBudget` (v0.3) | Same interface/defaults, timestamps stored in `disclosure_queries(client_key TEXT, ts REAL)` in the app SQLite DB (created idempotently, survives restarts, shared by all processes on that file). Connection-per-operation; `check_and_record` prunes + counts + inserts inside `BEGIN IMMEDIATE`; expired rows (`ts <= now − window`) pruned per key on each operation. Injectable wall-clock (`time.time` default — persisted timestamps must survive restarts, unlike monotonic clocks). `reset(key=None)` for tests/admin only. | Keyed by a caller-supplied **client string, not an identity**: on localhost everyone typically shares `127.0.0.1`, a caller-controlled key can be rotated to evade it, and an insider with DB write access can delete rows. It bounds rate; it does not authenticate. |
| **Differencing-risk detector** — `detect_differencing_risk` (heuristic) | Flags, per level: (a) queries at ≥2 distinct thresholds, (b) ≥3 queries to the same level, (c) two queries with disjoint suppressed sets, at least one non-empty (suppressed = count below that query's effective threshold), so a cell suppressed in one query and visible in another is flagged. Human-readable warnings. | **Heuristic, not proof.** Sees only the history it is shown; no warnings ≠ safe. Cannot see external totals, other levels' arithmetic, or reports already exported. |
| **Metadata stripping for export** — `strip_sensitive_metadata` | Deep copy with keys matching password/token/secret/api_key/client_ip/raw_query/source_row_ids (and close synonyms: credential, authorization, cookie, session_id, ip_address, …) *omitted entirely* (not `"***"`-masked). Delimited-component, case-insensitive matching like `redaction.py` (reused when importable): `Password_Hash`, `client_ip_address`, `my_api_key_id`, `SOURCE_ROW_IDS` match; container keys such as `tokens` are recursed into. Nested dicts in lists/tuples stripped. Input never mutated. | Key-based only: secrets under innocuous keys, free-text identifiers, file names, and format-specific metadata (Excel hidden sheets/comments, PDF metadata) are **not** covered. Deliberately over-strips (e.g. `token_count` matches `token`). |

## Residual risks (stated plainly)

- **Legitimate multi-year / repeated comparisons can still isolate
  small cells over time.** Year-on-year reports with slightly changed
  cohorts are exactly differencing-shaped: a cell suppressed one year
  and visible the next (crossing the threshold), or two filters whose
  visible sets differ by one group, reveals the suppressed value.
  The 60-second budget does nothing against a patient analyst or a
  folder of old exported reports. Pre-plan recurring releases (fixed
  thresholds/filters), and review any cell that crosses the threshold
  between releases before publishing both sides.
- **The persistent budget is keyed by a client string, not an
  identity.** It cannot tell two people sharing `127.0.0.1` apart,
  cannot stop key rotation, and is deletable by anyone with DB file
  access (`reset()` exists for tests/admin — never expose it as an
  endpoint). Treat it as a speed bump against accidental/repeated
  querying, not an access control.
- **No formal privacy guarantee.** Suppression thresholds are policy
  heuristics. Deterministic suppression + rate limiting leaks
  information across many queries by construction; there is no DP
  noise, no composition bound, and no ε to spend (see the non-claim
  at the top). For genuinely sensitive real-world aggregates, raise
  the threshold and get a dedicated disclosure review — or do not
  run them here at all.
- **External totals defeat naive readings of suppression.** Anyone
  who knows a level's true total (HR systems, org charts, prior
  reports) can subtract visible sums to get the suppressed sum even
  when ≥2 groups are visible. Visible-only denominators stop the app
  *emitting* that total; they cannot un-know it for the recipient.
- **Exports outlive every control.** Once a report leaves the app,
  budgets, detectors and complementary rules no longer apply.
  Metadata stripping removes listed keys only. Minimise fields,
  strip metadata, and assume recipients can differencing-combine
  every report they ever receive, with each other and with the future.
- **The DB and its budget table are themselves sensitive.** Underlying
  aggregates bypass all output controls if the file is readable, and
  `disclosure_queries` records which client strings queried when.
  Keep `0600` files / `0700` dirs, OS full-disk encryption, and
  encrypted backups per SECURITY.md; the audit/budget tables are
  accountability records, not tamper-proof storage.
- **Detector false negatives are expected.** `detect_differencing_risk`
  implements three documented rules over supplied history only.
  Absence of warnings must never be reported as "differencing-safe".

## Operational guidance

1. **Inputs:** synthetic or already-aggregated data only; never
   employee-level rows. Keep the default threshold (5) or raise it
   for sensitive aggregates; never lower it to "make a cell appear".
2. **Before any export/share:** run `complementary_suppression`
   (not just primary suppression), confirm denominators are
   visible-only and labelled, run `strip_sensitive_metadata` on the
   payload, read it once as a hostile recipient would (labels,
   stray metadata, totals that enable subtraction), and assume the
   file will be kept and combined with future reports.
3. **Running analyses:** keep one fixed threshold/filter definition
   per reporting series; treat threshold changes and ≥3 queries to a
   level as review triggers (`detect_differencing_risk`); remember
   the budget resets per key/window — slow, spread-out querying is
   not made safe by staying under the limit.
4. **Budget administration:** `PersistentQueryBudget.reset()` is for
   tests/admin recovery only — document any use, never wire it to an
   unauthenticated route, and investigate unexpected resets (they
   mean the tally that was slowing differencing is gone).
5. **Files and backups:** DB, WAL sidecars, backups and exports under
   OS encryption with restrictive permissions; exports stored
   outside the repo; never attach DB files, raw payloads, or secrets
   to reports or bug reports (see SECURITY.md disclosure route).
6. **If a disclosure is suspected:** stop sharing the affected
   outputs, preserve (do not edit) the relevant exports/history,
   note which cells/levels and queries were involved, and report
   privately to the maintainer with synthetic reproductions only.

## API for integration (primary)

All new symbols are importable from `equity_insights.security.disclosure`
(pkg-level re-export via `equity_insights.security.__init__` is a
one-line follow-up for whoever owns that file; the v0.2 exports
there are unchanged):

```python
from equity_insights.security.disclosure import (
    PersistentQueryBudget, DisclosureBudgetExceeded,  # drop-in for QueryBudget
    complementary_suppression, detect_differencing_risk,
    strip_sensitive_metadata,
)

# One instance in create_app(), backed by the app DB file:
budget = PersistentQueryBudget(db_path, max_queries=20, window_seconds=60)
# In ee_analysis, replacing the process-local budget:
try:
    budget.check_and_record(request.client.host or "local")
except DisclosureBudgetExceeded as exc:
    raise HTTPException(status_code=429, detail="...") from exc
```

`PersistentQueryBudget` mirrors `QueryBudget.allow/record/
check_and_record/remaining/reset` and `.max_queries/.window_seconds`,
plus `.db_path`; its clock defaults to `time.time` (wall clock, since
timestamps persist). `complementary_suppression` returns
`{visible, suppressed_count, complementary_suppressed_count,
levels_fully_suppressed}`; `detect_differencing_risk(history)` and
`strip_sensitive_metadata(payload)` are pure functions.

## Verification

```bash
.venv/bin/python -m pytest tests/test_privacy_v3.py tests/test_security_v2.py -q
```

`test_privacy_v3.py` covers persistent budgets across instances
(restart simulation), persisted fake-clock window expiry,
complementary-suppression cases, detector flag/quiet cases, nested
metadata stripping, thread contention, and re-asserts the v0.2
`suppress_small_groups`/`QueryBudget` behaviour unchanged.
