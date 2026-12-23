# Equity Insights Data Dictionary

## Workforce inputs (per period)
| Field | Type | Notes |
|---|---|---|
| `voluntary_turnover_rate` | fraction 0..1 | of opening headcount |
| `involuntary_turnover_rate` | fraction 0..1 | of opening headcount |
| `retirement_rate` | fraction 0..1 | of opening headcount; sum of 3 rates ≤ 1 |
| `recruitment_by_level` | map level→count ≥0 | hires entering that level |
| `promotions` | list of {from_level, to_level, count} | applied post-exit; from≠to |

## Regulatory package (`regulatory_packages/*.json`)
Top level: `package_id`, `version`, `jurisdiction` ("ZA"), `title`,
`activation_ready` (bool), `status` (`draft|verified|incomplete`),
`sources[]`, `targets[]`.
Source: `source_id, title, url, gazette, publication_date, effective_date,
page_or_table, retrieval_date, checksum (sha256), verification_status`.
Target: `sector, occupational_level, group, target_percent (0..100),
denominator, unit, footnote, verification_status`.
`verification_status ∈ {verified, unverified, not_retrieved, not_applicable}`.
Missing/unknown is never encoded as 0.

## SQLite (`data/equity_insights.db`, WAL, schema v2 via `PRAGMA user_version`)
- `scenarios(name PK, payload_json, created_at, archived_at)` — saved
  scenarios; duplicates refused (409); archiving instead of deletion.
- `datasets(id, name UNIQUE, kind, payload_json, source, created_at)` —
  app-level datasets (Agent 3 API).
- `imported_datasets(name PK, kind, payload_json, source, created_at)` —
  CSV-imported datasets (dataio; kind `workforce_snapshot` payload
  `{kind, by_level, by_department, total_headcount, row_count}` or
  `workforce_movements` with `periods/rows/opening_by_level/closing_by_level`).
- `snapshots(id, name UNIQUE, payload_json, created_at)` — named snapshots.
- `evidence_items/evidence_notes/evidence_audit` — EE evidence register.
- `security_audit(id, ts, action, detail_json)` — redacted security events.
- `disclosure_queries(client_key, ts)` — persistent EE query-budget ledger
  (survives restarts; keyed by client string, not identity — see PRIVACY.md).
- `local_users(username PK, pw_hash, created_at)`,
  `local_sessions(token_hash PK, username, expires_at)` — optional auth
  (PBKDF2 hashes; session tokens stored only as SHA-256). Created lazily by
  `AuthStore`; auth off unless `EQUITY_INSIGHTS_REQUIRE_AUTH=1`.
- Backup sidecars `<backup>.db.meta.json` (schema, sha256, size, version);
  `prune_backups`/`diagnose_database`/`recover_interrupted_restore` in
  `equity_insights/app/backup.py` (see DATABASE.md).
- Interop contracts v1.1 (`equity_insights/interop/`): kinds `workforce_snapshot`,
  `workforce_movements`, `scenario_envelope`; 1.0 payloads valid without
  provenance, 1.1 requires `provenance.source`; PII keys rejected.
- `regulatory_audit(id, action, package_id, created_at)` — audit trail.
- Backups are SQLite-online-backup copies verified by SHA-256 + quick_check;
  legacy v0.1 backups (user_version 0, v1 tables) also verify/restore and
  migrate on `init_db()`. See `DATABASE.md`.

## Synthetic datasets
`hospitality` (~350 employees, fictional SA hospitality group, 36 months
history), `small`, `large`, `zero_growth`, `high_turnover`, `contraction`,
`constrained_promotions`. All labelled synthetic; deterministic seeds.

### Movement imports across periods

The opening snapshot uses the earliest supplied period and the closing snapshot
uses the latest. Only levels observed at that boundary are included. Missing
levels are not carried forward. Include all relevant levels in both snapshots
before comparing totals. Numeric periods sort numerically, others lexically.
Use zero-padded ISO months or dates for calendar inputs. Individual rows remain
available for turnover pooling. Versioned JSON exports use the same boundaries
as the dashboard, including when previously stored imports are read.
