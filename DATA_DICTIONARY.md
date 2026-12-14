# EquityLens Data Dictionary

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

## SQLite (`data/equitylens.db`, WAL)
- `scenarios(name PK, payload_json, created_at)` — saved scenarios; duplicate
  names are refused (409), never overwritten.
- `regulatory_audit(id, action, package_id, created_at)` — audit trail.

## Synthetic datasets
`hospitality` (~350 employees, fictional SA hospitality group, 36 months
history), `small`, `large`, `zero_growth`, `high_turnover`, `contraction`,
`constrained_promotions`. All labelled synthetic; deterministic seeds.
